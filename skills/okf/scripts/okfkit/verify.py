"""Cross-check a bundle's claims against the codebase and validate OKF v0.3 conformance.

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
when the code merely moved. A clean run stamps `process:okf-verify/0.1`, which
is the machine-confirmed trust tier of §5.3 — never the human-reviewed one.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .document import (
    Document,
    OKF_VERSION,
    PATH_FIELDS,
    PATH_SUBFIELDS,
    RESERVED,
    allows_v02_root_fallback,
    bundle_okf_version,
    find_duplicate_keys,
    is_known_status,
    is_valid_timestamp,
    is_within_root,
    iter_concepts,
    iter_markdown_files,
    normalize_parameters,
    normalize_sources,
    normalize_verified,
    split_frontmatter,
    stale_state,
    status_of,
    utc_now,
)
from .diagrams import extract_mermaid_blocks
from .graph import resolve_target

VERIFIER = "process:okf-verify/0.1"
RANGE_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$")
LOG_DATE_RE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\s*$")
COMPUTATION_HEADING_RE = re.compile(r"^(#{1,6})\s+Computation\s*$", re.M)
ANY_HEADING_RE = re.compile(r"^(#{1,6})\s+", re.M)
FENCE_BLOCK_RE = re.compile(r"^(```|~~~)[^\n]*\n.*?\n\1[ \t]*$", re.M | re.S)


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


def check_source(
    repo: Path,
    bundle: Path,
    entry: dict[str, Any],
    concept_ids: set[str],
    *,
    doc_id: str = "",
    root_fallback: bool = False,
) -> dict[str, Any]:
    raw = str(entry.get("resource") or "")
    out: dict[str, Any] = {"id": entry.get("id", ""), "resource": raw}

    if not raw:
        return {**out, "verdict": "malformed", "detail": "no resource"}
    if "://" in raw:
        return {**out, "verdict": "external", "detail": "not checked"}

    path_part, _, frag = raw.partition("#")
    path_part = unquote(path_part.strip())

    # A source pointing at another concept in the bundle (§6 / §6.2).
    if resolve_target(raw, doc_id, concept_ids, root_fallback=root_fallback):
        return {**out, "verdict": "ok", "detail": "bundle concept"}

    # Check if it points to an asset file inside the bundle (e.g. /references/...).
    if path_part.startswith("/"):
        bundle_asset = bundle / path_part.lstrip("/")
        if is_within_root(bundle_asset, bundle) and bundle_asset.exists():
            return {**out, "verdict": "ok", "detail": "bundle asset"}

    # OKF §5.1: a `resource` may name a population or scope descriptor the
    # consumer cannot follow ("all queries in project X", "~/Dev/old_linux/dags/").
    if _is_scope_descriptor(path_part):
        return {**out, "verdict": "descriptor", "detail": "scope descriptor, not checkable"}

    target = repo / path_part.lstrip("/")
    if not is_within_root(target, repo):
        return {**out, "verdict": "descriptor", "detail": "path outside repo root, not checked"}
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
    use_v02_fallback = allows_v02_root_fallback(bundle_okf_version(bundle_root))

    results: list[dict[str, Any]] = []
    stamped: list[str] = []
    rewritten: list[str] = []

    for cid, doc in concepts.items():
        sources = normalize_sources(doc.frontmatter)
        checks = [
            check_source(
                repo_root, bundle_root, s, ids,
                doc_id=cid, root_fallback=use_v02_fallback,
            )
            for s in sources
        ]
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

    by_res = {c.get("resource"): c for c in checks}
    for entry in sources:
        if not isinstance(entry, dict):
            continue
        c = by_res.get(entry.get("resource"))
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


def has_inline_computation(body: str) -> bool:
    """§10.3: first fenced code block under a `Computation` heading (any ATX level)."""
    m = COMPUTATION_HEADING_RE.search(body)
    if not m:
        return False
    level = len(m.group(1))
    rest = body[m.end():]
    end_idx = len(rest)
    for hm in ANY_HEADING_RE.finditer(rest):
        if len(hm.group(1)) <= level:
            end_idx = hm.start()
            break
    section = rest[:end_idx]
    return bool(FENCE_BLOCK_RE.search(section))


def _resolve_in_bundle_file(raw: str, doc_path: Path, bundle_root: Path) -> Path | None:
    if not raw or "://" in raw or raw.startswith("#"):
        return None
    target = unquote(raw.split("#", 1)[0].split("?", 1)[0].strip())
    if not target:
        return None
    candidate = (bundle_root / target.lstrip("/")) if target.startswith("/") else (doc_path.parent / target)
    if not is_within_root(candidate, bundle_root):
        return None
    return candidate


# --------------------------------------------------------------------------
# Conformance (OKF v0.3 §11)
# --------------------------------------------------------------------------

def validate(bundle_root: Path) -> dict[str, Any]:
    bundle_root = Path(bundle_root)
    declared_version = bundle_okf_version(bundle_root)
    use_v02_fallback = allows_v02_root_fallback(declared_version)
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    concept_count = 0
    non_concept_count = 0

    for md in iter_markdown_files(bundle_root):
        rel = str(md.relative_to(bundle_root))
        text = md.read_text(encoding="utf-8", errors="replace")

        if md.name in RESERVED:
            if md.name == "index.md":
                is_root = md.parent == bundle_root
                try:
                    raw_fm, _ = split_frontmatter(text)
                except Exception as exc:
                    errors.append({"file": rel, "error": f"§8: unparseable frontmatter: {exc}"})
                    continue
                if raw_fm is not None:
                    if not is_root:
                        errors.append({"file": rel,
                                       "error": "§8: only the bundle-root index.md may carry frontmatter"})
                    else:
                        dups = find_duplicate_keys(raw_fm)
                        if dups:
                            errors.append({"file": rel, "error": f"§4: duplicate frontmatter key(s): {', '.join(dups)}"})
                        try:
                            Document.parse(text, path=md)
                        except Exception as exc:
                            errors.append({"file": rel, "error": f"§8.1: unparseable frontmatter: {exc}"})
            elif md.name == "log.md":
                if text.startswith("---\n") or text.strip() == "---":
                    errors.append({"file": rel, "error": "§9: log.md MUST NOT carry frontmatter"})
                for ln in text.splitlines():
                    if ln.startswith("## ") and not LOG_DATE_RE.match(ln):
                        errors.append({"file": rel, "error": f"§9: log.md date heading must be YYYY-MM-DD, got `{ln}`"})
            continue

        try:
            raw_fm, _ = split_frontmatter(text)
        except Exception as exc:
            errors.append({"file": rel, "error": f"§11.1: unparseable frontmatter: {exc}"})
            continue

        if raw_fm is not None:
            dups = find_duplicate_keys(raw_fm)
            if dups:
                errors.append({"file": rel, "error": f"§4: duplicate frontmatter key(s): {', '.join(dups)}"})

        try:
            doc = Document.parse(text, path=md)
        except Exception as exc:
            errors.append({"file": rel, "error": f"§11.1: unparseable frontmatter: {exc}"})
            continue

        # OKF v0.3 §3.2 / §11.1: a `.md` without frontmatter or without `type`
        # is not a concept. It does not fail bundle conformance; warn instead.
        if not doc.is_concept():
            non_concept_count += 1
            reason = "no frontmatter" if not doc.has_frontmatter else "missing non-empty `type`"
            warnings.append({"file": rel, "warning": f"§3.2: skipped as non-concept ({reason})"})
            continue

        concept_count += 1
        fm = doc.frontmatter

        if not fm.get("description"):
            warnings.append({"file": rel, "warning": "no description (weakens index.md)"})

        gen = fm.get("generated")
        if not isinstance(gen, dict) or not str(gen.get("by") or "").strip():
            warnings.append({"file": rel, "warning": "no generated.by (§5.2)"})
        elif gen.get("at") not in (None, "") and not is_valid_timestamp(gen.get("at")):
            warnings.append({"file": rel, "warning": f"§5: invalid RFC 3339 generated.at `{gen.get('at')}`"})

        for idx, ev in enumerate(normalize_verified(fm)):
            if not str(ev.get("by") or "").strip() or not ev.get("at"):
                warnings.append({"file": rel, "warning": f"§5.2: verified[{idx}] requires both `by` and `at`"})
            elif not is_valid_timestamp(ev.get("at")):
                warnings.append({"file": rel, "warning": f"§5: invalid RFC 3339 verified[{idx}].at `{ev.get('at')}`"})

        if stale_state(fm) == "malformed":
            warnings.append({"file": rel, "warning": f"§5.5: malformed stale_after `{fm.get('stale_after')}` (treated as not fresh)"})

        st = status_of(fm)
        if not is_known_status(st):
            warnings.append({"file": rel, "warning": f"§5.4: unknown status `{st}` (excluded from current knowledge)"})
        if fm.get("superseded_by") and st != "deprecated":
            warnings.append({"file": rel, "warning": "§5.4: superseded_by only has meaning with status: deprecated"})

        uw = fm.get("usage_window")
        if isinstance(uw, dict):
            for k in ("from", "to"):
                if uw.get(k) not in (None, "") and not is_valid_timestamp(uw.get(k)):
                    warnings.append({"file": rel, "warning": f"§5: invalid RFC 3339 usage_window.{k} `{uw.get(k)}`"})

        for idx, src in enumerate(normalize_sources(fm)):
            if not str(src.get("resource") or "").strip():
                warnings.append({"file": rel, "warning": f"§5.1: sources[{idx}] missing required `resource`"})
            if src.get("last_modified") not in (None, "") and not is_valid_timestamp(src.get("last_modified")):
                warnings.append({"file": rel, "warning": f"§5: invalid RFC 3339 sources[{idx}].last_modified `{src.get('last_modified')}`"})

        # §6.2: warn when v0.3+ bundle has a bare path field that resolves only from bundle root.
        if not use_v02_fallback:
            for field_name, val in _iter_bare_path_fields(fm):
                doc_rel = _resolve_in_bundle_file(val, md, bundle_root)
                root_rel = bundle_root / unquote(val.split("#", 1)[0].strip())
                if (doc_rel is None or not doc_rel.exists()) and is_within_root(root_rel, bundle_root) and root_rel.exists():
                    warnings.append({
                        "file": rel,
                        "warning": f"§6.2: `{field_name}: {val}` resolves only from bundle root; prefix with `/` in OKF v0.3",
                    })

        # Mermaid fence hygiene warnings (matches mermaid-design guidelines; never fails conformance).
        for mb in extract_mermaid_blocks(doc.body):
            if mb["empty"]:
                warnings.append({"file": rel, "warning": f"mermaid block {mb['block']}: empty mermaid fence"})
            else:
                if not mb["acc_title"]:
                    warnings.append({"file": rel, "warning": f"mermaid block {mb['block']}: missing `accTitle:` (mermaid-design)"})
                if not mb["acc_descr"]:
                    warnings.append({"file": rel, "warning": f"mermaid block {mb['block']}: missing `accDescr:` (mermaid-design)"})

        # §10: Attested Computation checks (non-attestable warnings per §10.2–10.3 / §11.2).
        if str(fm.get("type")).strip() == "Attested Computation":
            if not str(fm.get("runtime") or "").strip():
                warnings.append({"file": rel, "warning": "§10.2: Attested Computation missing `runtime` (not attestable)"})
            att = fm.get("attester")
            if not isinstance(att, dict) or not str(att.get("resource") or "").strip():
                warnings.append({"file": rel, "warning": "§10.2: Attested Computation missing `attester.resource` (not attestable)"})
            for idx, param in enumerate(normalize_parameters(fm)):
                if not str(param.get("name") or "").strip() or not str(param.get("type") or "").strip():
                    warnings.append({"file": rel, "warning": f"§10.2: parameters[{idx}] requires `name` and `type`"})
            comp_path = fm.get("computation")
            if isinstance(comp_path, str) and comp_path.strip():
                resolved_comp = _resolve_in_bundle_file(comp_path, md, bundle_root)
                if resolved_comp is None or not resolved_comp.exists():
                    warnings.append({"file": rel, "warning": f"§10.3: computation file `{comp_path}` not found (not attestable)"})
            elif not has_inline_computation(doc.body):
                warnings.append({"file": rel, "warning": "§10.3: no `computation` path and no fenced code block under `# Computation` (not attestable)"})

    return {
        "bundle": str(bundle_root),
        "okf_version": declared_version or OKF_VERSION,
        "concepts": concept_count,
        "non_concepts": non_concept_count,
        "conformant": not errors,
        "errors": errors,
        "warnings": warnings,
    }


def _iter_bare_path_fields(fm: dict[str, Any]):
    for key in PATH_FIELDS:
        val = fm.get(key)
        if isinstance(val, str) and val.strip() and not val.startswith("/") and "://" not in val:
            yield key, val.strip()
    for key, sub in PATH_SUBFIELDS.items():
        val = fm.get(key)
        if isinstance(val, dict):
            sv = val.get(sub)
            if isinstance(sv, str) and sv.strip() and not sv.startswith("/") and "://" not in sv:
                yield f"{key}.{sub}", sv.strip()
