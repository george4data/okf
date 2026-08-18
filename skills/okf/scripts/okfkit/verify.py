"""Cross-check a bundle's claims against the codebase it describes.

Every factual claim in a concept footnotes a `sources[]` entry, and a source
that points into the repo carries an anchor:

    sources:
      - id: session-impl
        resource: src/auth/session.py#L40-L88
        title: Session creation
        anchor: "def create_session"      # relocatable handle
        anchor_sha: "9f2a1c4e7b03"        # hash of the anchored span

Line numbers rot on the next commit, so they are never the authority. The hash
decides whether the span still says what it said, and `anchor` relocates it
when the code merely moved. That is what makes `verified` mean something: a
clean run stamps `process:okf-verify/0.1`, which is the machine-confirmed
trust tier of §5.3 — never the human-reviewed one.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from .document import (
    Document,
    RESERVED,
    dump_yaml,
    iter_concepts,
    normalize_sources,
    normalize_verified,
    utc_now,
)

VERIFIER = "process:okf-verify/0.1"
RANGE_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$")


def span_hash(lines: list[str]) -> str:
    norm = "\n".join(ln.rstrip() for ln in lines if ln.strip())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def _read_lines(path: Path) -> list[str] | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None


def _is_scope_descriptor(path_part: str) -> bool:
    """Whether a `sources[].resource` names a scope rather than a followable path.

    Prose contains spaces; a home-relative or absolute path points outside the
    repo the bundle describes. Either way there is nothing here to check, which
    is different from a path that should resolve and does not.
    """
    if not path_part:
        return True
    if any(ch.isspace() for ch in path_part):
        return True
    return path_part.startswith(("~", "/"))


def _find_anchor(lines: list[str], anchor: str) -> int | None:
    """First line index containing the anchor text (whitespace-insensitive)."""
    needle = " ".join(anchor.split())
    for i, ln in enumerate(lines):
        if needle in " ".join(ln.split()):
            return i
    return None


def check_source(repo: Path, bundle: Path, entry: dict[str, Any],
                 concept_ids: set[str]) -> dict[str, Any]:
    raw = str(entry.get("resource") or "")
    out: dict[str, Any] = {"id": entry.get("id", ""), "resource": raw}

    if not raw:
        return {**out, "verdict": "malformed", "detail": "no resource"}
    if "://" in raw:
        return {**out, "verdict": "external", "detail": "not checked"}

    path_part, _, frag = raw.partition("#")
    path_part = path_part.strip()

    # A source pointing at another concept in the bundle. Checked before the
    # descriptor test so a bundle-absolute `/products/redline.md` is resolved
    # as a concept rather than dismissed as an unfollowable path.
    cid = path_part[:-3] if path_part.endswith(".md") else path_part
    if cid.lstrip("/") in concept_ids or cid in concept_ids:
        return {**out, "verdict": "ok", "detail": "bundle concept"}

    # OKF §5.1: a `resource` may name a population or scope descriptor the
    # consumer cannot follow ("all queries in project X", "~/Dev/old_linux/dags/").
    # Those are legitimate provenance, not broken links — reporting them as
    # `missing` would wrongly fail an otherwise clean concept during stamping.
    if _is_scope_descriptor(path_part):
        return {**out, "verdict": "descriptor", "detail": "scope descriptor, not checkable"}

    target = repo / path_part.lstrip("/")
    if not target.exists():
        return {**out, "verdict": "missing", "detail": f"{path_part} not found"}
    if target.is_dir():
        return {**out, "verdict": "ok", "detail": "directory"}

    lines = _read_lines(target)
    if lines is None:
        return {**out, "verdict": "missing", "detail": "unreadable"}

    anchor = str(entry.get("anchor") or "")
    recorded = str(entry.get("anchor_sha") or "")
    m = RANGE_RE.match(frag) if frag else None

    if not frag:
        return {**out, "verdict": "ok", "detail": "file exists"}

    if m:
        start = int(m.group(1))
        end = int(m.group(2) or m.group(1))
        if start < 1 or end > len(lines):
            span = []
        else:
            span = lines[start - 1:end]
        actual = span_hash(span) if span else ""

        if recorded and actual == recorded and span:
            return {**out, "verdict": "ok", "detail": f"L{start}-L{end} intact"}
        if not recorded:
            verdict = "unanchored" if span else "drifted"
            detail = ("no anchor_sha recorded; span exists" if span
                      else f"L{start}-L{end} outside file ({len(lines)} lines)")
            return {**out, "verdict": verdict, "detail": detail,
                    "computed_sha": actual}
        if anchor:
            idx = _find_anchor(lines, anchor)
            if idx is not None:
                new_start = idx + 1
                new_end = min(len(lines), new_start + (end - start))
                new_span = lines[new_start - 1:new_end]
                return {**out, "verdict": "relocated",
                        "detail": f"L{start}-L{end} → L{new_start}-L{new_end}",
                        "new_resource": f"{path_part}#L{new_start}-L{new_end}",
                        "computed_sha": span_hash(new_span)}
        return {**out, "verdict": "drifted",
                "detail": f"content at L{start}-L{end} changed",
                "computed_sha": actual}

    # fragment is a symbol name
    idx = _find_anchor(lines, frag)
    if idx is None:
        return {**out, "verdict": "drifted", "detail": f"symbol `{frag}` not found"}
    return {**out, "verdict": "ok", "detail": f"symbol `{frag}` at L{idx + 1}"}


BAD = {"missing", "drifted", "malformed"}


def verify(bundle_root: Path, repo_root: Path, *, stamp: bool = False) -> dict[str, Any]:
    bundle_root, repo_root = Path(bundle_root), Path(repo_root)
    concepts = dict(iter_concepts(bundle_root))
    ids = set(concepts)

    results: list[dict[str, Any]] = []
    stamped: list[str] = []
    rewritten: list[str] = []

    for cid, doc in concepts.items():
        sources = normalize_sources(doc.frontmatter)
        checks = [check_source(repo_root, bundle_root, s, ids) for s in sources]
        verdicts = [c["verdict"] for c in checks]
        if not sources:
            state = "no-sources"
        elif any(v in BAD for v in verdicts):
            state = "failed"
        elif "relocated" in verdicts:
            state = "relocated"
        elif "unanchored" in verdicts:
            state = "unanchored"
        else:
            state = "ok"

        results.append({"concept": cid, "state": state, "sources": checks})

        # `unanchored` is the first-run state: the sources resolve, we simply
        # had not recorded their hashes yet. Stamping is what records them, so
        # it must be stampable or anchors would never get established.
        if stamp and state in ("ok", "relocated", "unanchored") and sources:
            if _stamp(doc, checks):
                stamped.append(cid)
                if state == "relocated":
                    rewritten.append(cid)

    counts: dict[str, int] = {}
    for r in results:
        counts[r["state"]] = counts.get(r["state"], 0) + 1

    return {
        "bundle": str(bundle_root),
        "repo": str(repo_root),
        "checked_at": utc_now(),
        "concepts": len(concepts),
        "by_state": counts,
        "stamped": stamped,
        "relocated": rewritten,
        "results": results,
    }


def _stamp(doc: Document, checks: list[dict[str, Any]]) -> bool:
    """Record a machine verification, rewriting anchors that merely moved."""
    if doc.path is None:
        return False
    fm = doc.frontmatter
    sources = fm.get("sources")
    if isinstance(sources, dict):
        sources = [sources]
    if not isinstance(sources, list):
        return False

    by_id = {c.get("resource"): c for c in checks}
    for entry in sources:
        if not isinstance(entry, dict):
            continue
        c = by_id.get(entry.get("resource"))
        if not c:
            continue
        if c["verdict"] == "relocated" and c.get("new_resource"):
            entry["resource"] = c["new_resource"]
            entry["anchor_sha"] = c["computed_sha"]
        elif c["verdict"] == "unanchored" and c.get("computed_sha"):
            entry["anchor_sha"] = c["computed_sha"]

    events = [e for e in normalize_verified(fm) if e.get("by") != VERIFIER]
    events.append({"by": VERIFIER, "at": utc_now()})
    fm["verified"] = events

    try:
        doc.path.write_text(doc.serialize(), encoding="utf-8")
    except Exception:
        return False
    return True


# --------------------------------------------------------------------------
# Conformance (OKF v0.2 §11)
# --------------------------------------------------------------------------

def validate(bundle_root: Path) -> dict[str, Any]:
    bundle_root = Path(bundle_root)
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    count = 0

    for md in sorted(bundle_root.rglob("*.md")):
        rel = str(md.relative_to(bundle_root))
        if any(p.startswith(".") for p in md.relative_to(bundle_root).parts):
            continue
        if md.name in RESERVED:
            if md.name == "index.md":
                text = md.read_text(encoding="utf-8", errors="replace")
                is_root = md.parent == bundle_root
                if text.startswith("---") and not is_root:
                    errors.append({"file": rel,
                                   "error": "§8: only the bundle-root index.md may carry frontmatter"})
            continue
        count += 1
        try:
            doc = Document.load(md)
        except Exception as exc:
            errors.append({"file": rel, "error": f"unparseable frontmatter: {exc}"})
            continue
        for problem in doc.validate():
            errors.append({"file": rel, "error": f"§11: {problem}"})
        fm = doc.frontmatter
        if not fm.get("description"):
            warnings.append({"file": rel, "warning": "no description (weakens index.md)"})
        if not fm.get("generated"):
            warnings.append({"file": rel, "warning": "no generated.by (§5.2)"})
        if str(fm.get("type")) == "Attested Computation" and not fm.get("runtime"):
            errors.append({"file": rel, "error": "§10.2: Attested Computation requires `runtime`"})

    return {
        "bundle": str(bundle_root),
        "concepts": count,
        "conformant": not errors,
        "errors": errors,
        "warnings": warnings,
    }
