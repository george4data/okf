"""Integration with the `mermaid-design` skill for OKF Markdown concepts.

OKF bundles stay 100% Markdown (`.md` concepts with YAML frontmatter). Visual
views live inside native ```` ```mermaid ```` fences authored via the companion
`mermaid-design` skill (https://github.com/george4data/mermaid-design).

This module provides deterministic, read-only helpers:
- Extract Mermaid blocks from concepts (grammar, `accTitle`, `accDescr`, line).
- Suggest `mermaid-design` blueprints for high-value concepts lacking diagrams.
- Locate an installed `mermaid-design` skill and run its read-only static
  checker (`scripts/mermaid-design.mjs check <file> --json`) when available.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .document import iter_concepts, status_of

MERMAID_DESIGN_REPO = "https://github.com/george4data/mermaid-design"

# Match fenced ```mermaid or ~~~mermaid blocks (captured with start line).
_MERMAID_FENCE_RE = re.compile(
    r"^(?P<fence>`{3,}|~{3,})[ \t]*mermaid\b[^\n]*\n(?P<body>.*?)^(?P=fence)[ \t]*$",
    re.M | re.S,
)
_ACC_TITLE_RE = re.compile(r"^\s*accTitle\s*:\s*(.+?)\s*$", re.M)
_ACC_DESCR_RE = re.compile(r"^\s*accDescr(?:\s*:\s*(.+?)|\s*\{([^}]*)\})\s*$", re.M | re.S)

# Mapping from OKF codebase concept types to recommended `mermaid-design`
# blueprints (https://github.com/george4data/mermaid-design).
BLUEPRINT_RECOMMENDATIONS: dict[str, dict[str, str]] = {
    "Architecture": {
        "blueprint": "service-topology",
        "grammar": "flowchart LR (grouped)",
        "when": "Show runtime boundaries, services, data stores, and directed dependencies.",
    },
    "Workflow": {
        "blueprint": "process or request-response",
        "grammar": "flowchart LR or sequenceDiagram",
        "when": "Show cross-subsystem steps, handoffs, replies, and failure/retry paths.",
    },
    "Subsystem": {
        "blueprint": "service-topology or data-pipeline",
        "grammar": "flowchart LR",
        "when": "Clarify internal components, external boundaries, or data transformations.",
    },
    "Interface": {
        "blueprint": "request-response",
        "grammar": "sequenceDiagram",
        "when": "Show caller/handler message order, status codes, auth, and error replies.",
    },
    "Business Rule": {
        "blueprint": "decision",
        "grammar": "flowchart TB",
        "when": "Show branching policy rules, guards, and explicit outcomes.",
    },
    "Data Store": {
        "blueprint": "data-pipeline or erDiagram",
        "grammar": "erDiagram or flowchart LR",
        "when": "Show entity relationships, retention flow, or ingestion/replication paths.",
    },
}


def extract_mermaid_blocks(body: str) -> list[dict[str, Any]]:
    """Extract all native ```` ```mermaid ```` fences from a concept body."""
    blocks: list[dict[str, Any]] = []
    for idx, m in enumerate(_MERMAID_FENCE_RE.finditer(body), 1):
        src = m.group("body")
        line_no = body[:m.start()].count("\n") + 1
        first_line = ""
        for ln in src.splitlines():
            s = ln.strip()
            if s and not s.startswith("%%"):
                first_line = s
                break
        grammar = first_line.split()[0] if first_line else ""
        t_match = _ACC_TITLE_RE.search(src)
        d_match = _ACC_DESCR_RE.search(src)
        acc_title = t_match.group(1).strip() if t_match else ""
        acc_descr = ""
        if d_match:
            acc_descr = (d_match.group(1) or d_match.group(2) or "").strip()
        blocks.append({
            "block": idx,
            "line": line_no,
            "grammar": grammar,
            "empty": not bool(first_line),
            "acc_title": acc_title,
            "acc_descr": acc_descr,
            "lines": len(src.splitlines()),
        })
    return blocks


def locate_mermaid_design(repo_root: Path | None = None) -> Path | None:
    """Locate an installed `mermaid-design` skill directory containing SKILL.md."""
    candidates: list[Path] = []
    env_path = os.environ.get("MERMAID_DESIGN_SKILL")
    if env_path:
        candidates.append(Path(env_path))

    if repo_root is not None:
        r = Path(repo_root).resolve()
        candidates.extend([
            r / ".agents" / "skills" / "mermaid-design",
            r / ".agents" / "plugins" / "mermaid-design" / "skills" / "mermaid-design",
            r / ".claude" / "skills" / "mermaid-design",
            r / "skills" / "mermaid-design",
        ])

    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex"))
    candidates.extend([
        home / ".gemini" / "config" / "plugins" / "mermaid-design" / "skills" / "mermaid-design",
        home / ".gemini" / "config" / "skills" / "mermaid-design",
        home / ".agents" / "skills" / "mermaid-design",
        home / ".claude" / "skills" / "mermaid-design",
        codex_home / "skills" / "mermaid-design",
        home / ".cursor" / "skills" / "mermaid-design",
    ])

    for cand in candidates:
        try:
            if (cand / "SKILL.md").is_file():
                return cand.resolve()
        except OSError:
            continue
    return None


def _run_external_checker(skill_dir: Path, md_path: Path) -> dict[str, Any]:
    """Run `mermaid-design`'s read-only static checker on one Markdown file."""
    checker = skill_dir / "scripts" / "mermaid-design.mjs"
    if not checker.is_file():
        return {"ran": False, "reason": f"checker script not found at {checker}"}
    node = shutil.which("node")
    if not node:
        return {"ran": False, "reason": "node not found on PATH (Node 22.13+ required)"}
    try:
        proc = subprocess.run(
            [node, str(checker), "check", str(md_path), "--json"],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ran": False, "reason": str(exc)}

    parsed: Any = None
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            parsed = {"raw": proc.stdout.strip()[:500]}

    return {
        "ran": True,
        "exit_code": proc.returncode,
        "ok": proc.returncode == 0,
        "report": parsed,
        "stderr": proc.stderr.strip()[:300] if proc.stderr else "",
    }


def audit(
    bundle_root: Path,
    *,
    repo_root: Path | None = None,
    run_checker: bool = False,
) -> dict[str, Any]:
    """Inventory Mermaid diagrams in a bundle, suggest missing ones, and optionally run checks."""
    bundle_root = Path(bundle_root)
    if not bundle_root.is_dir():
        raise FileNotFoundError(f"bundle not found: {bundle_root}")

    skill_dir = locate_mermaid_design(repo_root)
    concepts_with_diagrams: list[dict[str, Any]] = []
    missing_candidates: list[dict[str, Any]] = []
    hygiene_warnings: list[dict[str, str]] = []
    checker_results: list[dict[str, Any]] = []
    total_blocks = 0

    for cid, doc in iter_concepts(bundle_root):
        fm = doc.frontmatter
        ctype = str(fm.get("type") or "")
        st = status_of(fm)
        blocks = extract_mermaid_blocks(doc.body)

        if blocks:
            total_blocks += len(blocks)
            concepts_with_diagrams.append({
                "concept": cid,
                "type": ctype,
                "blocks": blocks,
            })
            for b in blocks:
                if b["empty"]:
                    hygiene_warnings.append({
                        "concept": cid,
                        "warning": f"block {b['block']} (body line {b['line']}): empty mermaid fence",
                    })
                else:
                    if not b["acc_title"]:
                        hygiene_warnings.append({
                            "concept": cid,
                            "warning": f"block {b['block']} (body line {b['line']}): missing `accTitle:` (recommended by mermaid-design)",
                        })
                    if not b["acc_descr"]:
                        hygiene_warnings.append({
                            "concept": cid,
                            "warning": f"block {b['block']} (body line {b['line']}): missing `accDescr:` (recommended by mermaid-design)",
                        })
            if run_checker and skill_dir is not None and doc.path is not None:
                res = _run_external_checker(skill_dir, doc.path)
                checker_results.append({"concept": cid, **res})
        elif st != "deprecated" and ctype in BLUEPRINT_RECOMMENDATIONS:
            rec = BLUEPRINT_RECOMMENDATIONS[ctype]
            missing_candidates.append({
                "concept": cid,
                "type": ctype,
                "blueprint": rec["blueprint"],
                "grammar": rec["grammar"],
                "when": rec["when"],
            })

    return {
        "bundle": str(bundle_root),
        "mermaid_design_skill": str(skill_dir) if skill_dir else None,
        "mermaid_design_repo": MERMAID_DESIGN_REPO,
        "total_diagrams": total_blocks,
        "concepts_with_diagrams": concepts_with_diagrams,
        "missing_candidates": missing_candidates,
        "hygiene_warnings": hygiene_warnings,
        "checker_ran": bool(checker_results),
        "checker_results": checker_results,
    }
