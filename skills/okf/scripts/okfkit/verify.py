"""Cross-check a bundle's claims against its sources and validate OKF v0.3 conformance.

Every factual claim in a concept footnotes a `sources[]` entry, and a source
that points into the repo carries an anchor:

    sources:
      - id: session-impl
        resource: repo:src/auth/session.py#L40-L88
        title: Session creation
        anchor: "def create_session"      # text inside the span
        anchor_sha: "9f2a1c4e7b03"        # hash of the span

Line numbers rot on the next commit, so they are never the authority. The hash
is: a span that merely moved is found again by its content, and a span whose
content changed is reported as drifted, even when its `anchor` text survives.

A stamp (`process:okf-verify`, the machine-confirmed tier of §5.3) means every
source was opened and matched, and the body cites them. A web page, an email or
a whole file cannot be matched, so a concept that relies on one is not stamped.
A stamp never says that the prose is right. That takes a reader.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote

from . import citations, privacy
from .document import (
    Document,
    OKF_VERSION,
    OKFError,
    PATH_FIELDS,
    PATH_SUBFIELDS,
    RESERVED,
    allows_v02_root_fallback,
    bundle_okf_version,
    current_verified,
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
from .profiles import active, check_fields, types_of
from .sources import locate

VERIFIER = "process:okf-verify/0.3"
_OWN_VERIFIER = "process:okf-verify/"
RANGE_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$")
LOG_DATE_RE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\s*$")
COMPUTATION_HEADING_RE = re.compile(r"^(#{1,6})\s+Computation\s*$", re.M)
ANY_HEADING_RE = re.compile(r"^(#{1,6})\s+", re.M)
FENCE_BLOCK_RE = re.compile(r"^(```|~~~)[^\n]*\n.*?\n\1[ \t]*$", re.M | re.S)

# Without an anchor, a moved span is looked for in the whole file. This caps
# the work (window lines x file lines) on very large files.
_MAX_SCAN = 2_000_000


def span_hash(lines: list[str]) -> str:
    norm = "\n".join(ln.rstrip() for ln in lines if ln.strip())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def _read_lines(path: Path) -> list[str] | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None


def _anchor_lines(lines: list[str], anchor: str) -> list[int]:
    """Indexes of the lines that contain the anchor text (whitespace-insensitive)."""
    needle = " ".join(anchor.split())
    if not needle:
        return []
    return [i for i, ln in enumerate(lines) if needle in " ".join(ln.split())]


def _find_moved(lines: list[str], sha: str, start: int, length: int, anchor: str) -> int | None:
    """Index where a span with this exact content now starts, or None."""
    last = len(lines) - length
    if last < 0:
        return None
    if anchor:
        tries = {s for i in _anchor_lines(lines, anchor)
                 for s in range(max(0, i - length + 1), min(i, last) + 1)}
    elif length * len(lines) <= _MAX_SCAN:
        tries = set(range(last + 1))
    else:
        return None
    hits = [s for s in sorted(tries, key=lambda s: (abs(s - start), s))
            if span_hash(lines[s:s + length]) == sha]
    # Text such as a lone `}` occurs everywhere. Without an anchor, only an
    # unambiguous match counts.
    if not hits or (not anchor and len(hits) > 1):
        return None
    return hits[0]


def check_source(
    repo: Path | None,
    bundle: Path,
    entry: dict[str, Any],
    concept_ids: set[str],
    *,
    doc_id: str = "",
    root_fallback: bool = False,
) -> dict[str, Any]:
    """Compare one source with what it points at.

    `checked` is True only when the cited content was opened and matched.
    """
    raw = str(entry.get("resource") or "")
    out: dict[str, Any] = {"id": entry.get("id", ""), "resource": raw, "checked": False}
    loc = locate(raw, doc_id=doc_id, bundle=bundle, repo=repo,
                 ids=concept_ids, root_fallback=root_fallback)
    out["kind"] = loc.kind

    if loc.kind == "empty":
        return {**out, "verdict": "malformed", "detail": loc.detail}
    if loc.kind in ("external", "descriptor"):
        return {**out, "verdict": loc.kind, "detail": loc.detail}
    if loc.kind == "repo" and loc.path is None:
        return {**out, "verdict": "unreachable", "detail": loc.detail}
    if loc.kind == "concept" or loc.path is None:
        return {**out, "verdict": "exists", "detail": loc.detail}
    if not loc.path.exists():
        return {**out, "verdict": "missing", "detail": f"{loc.rel} not found"}
    if loc.path.is_dir():
        return {**out, "verdict": "exists", "detail": "directory; cite a file and lines to make it checkable"}
    if not loc.frag:
        return {**out, "verdict": "exists", "detail": "whole file; cite lines (#Lx-Ly) to make it checkable"}

    lines = _read_lines(loc.path)
    if lines is None:
        return {**out, "verdict": "missing", "detail": "unreadable"}

    anchor = str(entry.get("anchor") or "")
    recorded = str(entry.get("anchor_sha") or "")
    prefix = raw.split("#", 1)[0]
    m = RANGE_RE.match(loc.frag)

    if not m:
        hits = _anchor_lines(lines, loc.frag)
        if not hits:
            return {**out, "verdict": "drifted", "detail": f"symbol `{loc.frag}` not found"}
        return {**out, "verdict": "ok", "checked": True,
                "detail": f"symbol `{loc.frag}` at L{hits[0] + 1}"}

    start, end = int(m.group(1)), int(m.group(2) or m.group(1))
    here = f"L{start}-L{end}"
    length = end - start + 1
    span = lines[start - 1:end] if 1 <= start <= end <= len(lines) else []
    actual = span_hash(span) if span else ""
    found = _anchor_lines(lines, anchor)

    if recorded:
        if span and actual == recorded:
            return {**out, "verdict": "ok", "checked": True, "detail": f"{here} intact"}
        moved = _find_moved(lines, recorded, start - 1, length, anchor) if length > 0 else None
        if moved is not None:
            to = f"L{moved + 1}-L{moved + length}"
            return {**out, "verdict": "relocated", "checked": True, "detail": f"{here} → {to}",
                    "new_resource": f"{prefix}#{to}", "computed_sha": recorded}
        detail = f"content of {here} changed; re-read it"
        if found:
            detail += f" (anchor is now at L{found[0] + 1})"
        elif anchor:
            detail += " (anchor text is gone)"
        return {**out, "verdict": "drifted", "detail": detail}

    if not span:
        return {**out, "verdict": "drifted", "detail": f"{here} outside file ({len(lines)} lines)"}
    if anchor and not any(start - 1 <= i < end for i in found):
        where = f"it is at L{found[0] + 1}" if found else "it is not in the file"
        return {**out, "verdict": "misanchored", "detail": f"anchor text is not inside {here}; {where}"}
    return {**out, "verdict": "baseline", "checked": True, "computed_sha": actual,
            "detail": f"{here} exists; no hash recorded yet"}


BAD = {"missing", "drifted", "malformed", "misanchored"}


def _concept_state(sources: list[dict[str, Any]], checks: list[dict[str, Any]],
                   cites: dict[str, Any]) -> str:
    if not sources:
        return "no-sources"
    if any(c["verdict"] in BAD for c in checks):
        return "failed"
    if any(c["verdict"] == "unreachable" for c in checks):
        return "unreachable"
    if not all(c["checked"] for c in checks):
        return "partial"
    if not set(cites["cited"]) - set(cites["unknown"]) or cites["unknown"]:
        return "uncited"
    return "ok"


def _accept(entry: dict[str, Any], repo: Path | None, bundle: Path, ids: set[str],
            doc_id: str, root_fallback: bool) -> None:
    """Forget the old hash of a drifted span, following its anchor if it moved."""
    raw = str(entry.get("resource") or "")
    prefix, _, frag = raw.partition("#")
    m = RANGE_RE.match(frag)
    loc = locate(raw, doc_id=doc_id, bundle=bundle, repo=repo, ids=ids, root_fallback=root_fallback)
    lines = _read_lines(loc.path) if loc.path is not None and loc.path.is_file() else None
    if not m or lines is None:
        return
    start, end = int(m.group(1)), int(m.group(2) or m.group(1))
    found = _anchor_lines(lines, str(entry.get("anchor") or ""))
    if found and not any(start - 1 <= i < end for i in found):
        new = found[0] + 1
        entry["resource"] = f"{prefix}#L{new}-L{min(len(lines), new + end - start)}"
    entry.pop("anchor_sha", None)


def verify(bundle_root: Path, repo_root: Path | None, *, stamp: bool = False,
           accept: Iterable[str] = ()) -> dict[str, Any]:
    """Check every source. Writes only with `stamp`, or to the `accept`ed concepts.

    `accept` names concepts whose changed sources somebody has re-read; their
    hashes are recorded again. Without a `repo_root`, concepts that cite code are
    `unreachable`, and keep whatever stamps they have.
    """
    bundle_root = Path(bundle_root)
    repo_root = Path(repo_root) if repo_root is not None else None
    concepts = dict(iter_concepts(bundle_root))
    ids = set(concepts)
    accepted = {a[:-3] if a.endswith(".md") else a for a in accept}
    if accepted - ids:
        raise OKFError(f"no such concept: {', '.join(sorted(accepted - ids))}")
    fallback = allows_v02_root_fallback(bundle_okf_version(bundle_root))

    results: list[dict[str, Any]] = []
    stamped: list[str] = []
    relocated: list[str] = []
    withdrawn: list[str] = []
    unwritable: list[dict[str, str]] = []

    def run(cid: str, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [check_source(repo_root, bundle_root, e, ids, doc_id=cid, root_fallback=fallback)
                for e in entries]

    first = {cid: run(cid, normalize_sources(doc.frontmatter)) for cid, doc in concepts.items()}
    if stamp and repo_root is not None:
        _refuse_wrong_repo((c for cs in first.values() for c in cs), repo_root)

    for cid, doc in concepts.items():
        entries = normalize_sources(doc.frontmatter)     # the live entries, not copies
        checks = first[cid]
        if cid in accepted:
            for e, c in zip(entries, checks):
                if c["verdict"] == "drifted":
                    _accept(e, repo_root, bundle_root, ids, cid, fallback)
            checks = run(cid, entries)
        state = _concept_state(entries, checks, citations.audit(doc.frontmatter, doc.body))
        result = {"concept": cid, "state": state, "sources": checks}
        results.append(result)
        if not (stamp or cid in accepted):
            continue

        moved = False
        for e, c in zip(entries, checks):
            if c["verdict"] == "relocated":
                e["resource"] = c["new_resource"]
                moved = True
            elif c["verdict"] == "baseline":
                e["anchor_sha"] = c["computed_sha"]
        took_back = False
        if state == "ok":
            _stamp(doc.frontmatter)
        elif state != "unreachable":
            took_back = _withdraw(doc.frontmatter)
        try:
            doc.save()
        except OKFError as exc:
            unwritable.append({"concept": cid, "reason": str(exc)})
            continue
        if state == "ok":
            stamped.append(cid)
        if moved:
            relocated.append(cid)
        if took_back:
            withdrawn.append(cid)

    counts: dict[str, int] = {}
    for r in results:
        counts[r["state"]] = counts.get(r["state"], 0) + 1

    return {
        "bundle": str(bundle_root),
        "repo": str(repo_root) if repo_root is not None else None,
        "checked_at": utc_now(),
        "concepts": len(concepts),
        "by_state": counts,
        "stamped": stamped,
        "relocated": relocated,
        "withdrawn": withdrawn,
        "unwritable": unwritable,
        "results": results,
    }


def _refuse_wrong_repo(checks: Iterable[dict[str, Any]], repo: Path) -> None:
    """Stop before every stamp is withdrawn because `--repo` names another project."""
    code = [c for c in checks if c["kind"] == "repo"]
    if len(code) >= 3 and all(c["verdict"] == "missing" for c in code):
        raise OKFError(f"none of the {len(code)} cited files exist under {repo}; "
                       "is --repo right? Nothing was changed")


def _own_current(fm: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in current_verified(fm) if str(e.get("by") or "").startswith(_OWN_VERIFIER)]


def _stamp(fm: dict[str, Any]) -> None:
    """Record a machine check.

    Events from before the last content change are history and stay (§5.3). A
    second check of the same content refreshes our own event, so that a nightly
    run does not grow the list without limit.
    """
    event = {"by": VERIFIER, "at": utc_now()}
    mine = _own_current(fm)
    if mine:
        mine[-1].update(event)
    elif isinstance(fm.get("verified"), list):
        fm["verified"].append(event)
    else:
        fm["verified"] = normalize_verified(fm) + [event]


def _withdraw(fm: dict[str, Any]) -> bool:
    """Take back our own current stamp when the check no longer passes.

    Leaving it would keep the concept machine-confirmed (§5.3) on the strength
    of a check that now fails. Events by any other actor are never touched.
    """
    mine = _own_current(fm)
    if not mine:
        return False
    rest = [e for e in normalize_verified(fm) if not any(e is m for m in mine)]
    if rest:
        fm["verified"] = rest
    else:
        fm.pop("verified", None)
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
    ids = {cid for cid, _ in iter_concepts(bundle_root)}
    types = types_of(bundle_root)
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    concept_count = 0
    non_concept_count = 0
    for problem in active(bundle_root)[1]:
        warnings.append({"file": "index.md", "warning": problem})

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

        wrong, missing = check_fields(types.get(str(fm.get("type"))), fm)
        for w in wrong + missing:
            warnings.append({"file": rel, "warning": w})

        said = privacy.text_of(fm, doc.body)
        for w in dict.fromkeys(privacy.credentials(said) + privacy.suspicious(said)):
            warnings.append({"file": rel, "warning": w})

        for w in citations.warnings(fm, doc.body):
            warnings.append({"file": rel, "warning": w})

        if not use_v02_fallback:
            # With no repo, this finds only what any other OKF consumer would.
            cid = rel[:-3]
            bare = [str(src.get("resource")) for src in normalize_sources(fm)
                    if locate(str(src.get("resource") or ""), doc_id=cid, bundle=bundle_root,
                              repo=None, ids=ids).legacy]
            if bare:
                warnings.append({"file": rel, "warning":
                                 f"§6: `{bare[0]}`{f' and {len(bare) - 1} more' if len(bare) > 1 else ''} "
                                 "resolves from this concept's directory and is not there; "
                                 "write repo paths as `repo:<path>` (`okf upgrade` does this)"})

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
