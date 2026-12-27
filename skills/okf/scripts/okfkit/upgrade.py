"""Versioned migration framework for upgrading OKF bundles across spec versions.

Migrations are registered as ordered `(from_version -> to_version)` steps and
chained automatically (for example `0.1 -> 0.2 -> 0.3`). Future OKF versions
extend this framework by registering a new `MigrationStep`.

Design rules:
- Deterministic and safe: supports `--dry-run` with zero filesystem writes.
- Preserves unknown extension keys and untouched files (minimal diffs, §4).
- Never fabricates human review stamps, timestamps, or replacement targets;
  semantic changes that require judgment are returned as structured
  `review_items`.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote

from . import graph as graph_mod
from . import index as index_mod
from . import state as state_mod
from . import verify as verify_mod
from .document import (
    Document,
    OKF_VERSION,
    OKFError,
    PATH_FIELDS,
    PATH_SUBFIELDS,
    RESERVED,
    bundle_okf_version,
    REPO_SCHEME,
    atomic_write,
    edit_text,
    format_utc,
    is_known_status,
    is_valid_timestamp,
    is_within_root,
    iter_concepts,
    iter_markdown_files,
    normalize_parameters,
    normalize_sources,
    normalize_verified,
    parse_timestamp,
    split_frontmatter,
    stale_state,
    status_of,
    trust_tier,
    utc_now,
    version_tuple,
)
from .sources import locate

UPGRADER_ACTOR = "process:okf-upgrade/0.2"

_CITATIONS_HEADING_RE = re.compile(r"^(#{1,6})\s+Citations\s*$", re.M)
_ANY_HEADING_RE = re.compile(r"^(#{1,6})\s+", re.M)
_BULLET_RE = re.compile(r"^\s*[-*]\s+(.+?)\s*$")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_SPACE_UTC_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}(?:\.\d+)?)([Zz]|[+-]\d{2}:\d{2})$")
_COMPUTATION_HEADING_RE = re.compile(r"^(#{1,6})\s+Computation\s*$", re.M)


@dataclass
class Change:
    file: str
    kind: str
    detail: str


@dataclass
class ReviewItem:
    file: str
    code: str
    detail: str
    action: str


@dataclass
class MigrationStep:
    from_version: str
    to_version: str
    summary: str
    run: Callable[[Path, bool, dict[str, Any]], tuple[list[Change], list[ReviewItem]]]


MIGRATIONS: list[MigrationStep] = []


def register_migration(step: MigrationStep) -> MigrationStep:
    MIGRATIONS.append(step)
    return step


def available_versions() -> list[str]:
    versions = {OKF_VERSION}
    for m in MIGRATIONS:
        versions.add(m.from_version)
        versions.add(m.to_version)
    return sorted(versions, key=lambda v: version_tuple(v) or (0,))


def resolve_migration_path(from_version: str, to_version: str) -> list[MigrationStep]:
    """Find the ordered chain of registered migrations from `from_version` to `to_version`."""
    if from_version == to_version:
        return []
    fv = version_tuple(from_version)
    tv = version_tuple(to_version)
    if fv is not None and tv is not None and fv > tv:
        raise ValueError(f"downgrade from {from_version} to {to_version} is not supported")

    # BFS over registered migration graph so future branches/paths resolve cleanly.
    queue: list[tuple[str, list[MigrationStep]]] = [(from_version, [])]
    visited = {from_version}
    while queue:
        cur, path = queue.pop(0)
        for step in MIGRATIONS:
            if step.from_version != cur or step.to_version in visited:
                continue
            nxt_path = path + [step]
            if step.to_version == to_version:
                return nxt_path
            visited.add(step.to_version)
            queue.append((step.to_version, nxt_path))
    raise ValueError(
        f"no migration path from OKF v{from_version} to v{to_version} "
        f"(available versions: {', '.join(available_versions())})"
    )


def detect_version(bundle_root: Path) -> tuple[str, str]:
    """Detect a bundle's OKF version. Returns `(version, source)` where source is
    `'declared'` or `'inferred'`.
    """
    bundle_root = Path(bundle_root)
    declared = bundle_okf_version(bundle_root)
    if declared:
        return declared, "declared"

    has_v01 = False
    has_v02 = False
    has_v03 = False

    root_idx = bundle_root / "index.md"
    if root_idx.exists() and is_within_root(root_idx, bundle_root):
        try:
            idx_doc = Document.load(root_idx)
            if idx_doc.has_frontmatter and any(
                k in idx_doc.frontmatter for k in ("title", "description", "license")
            ):
                has_v03 = True
        except Exception:
            pass

    for md in iter_markdown_files(bundle_root):
        if md.name in RESERVED:
            continue
        try:
            doc = Document.load(md)
        except Exception:
            continue
        if not doc.is_concept():
            continue
        fm = doc.frontmatter
        if ("timestamp" in fm and "generated" not in fm) or (
            _CITATIONS_HEADING_RE.search(doc.body) and "sources" not in fm
        ):
            has_v01 = True
        if any(k in fm for k in ("generated", "verified", "sources", "stale_after", "usage_window")):
            has_v02 = True
        if "superseded_by" in fm:
            has_v03 = True

    if has_v01 and not has_v02 and not has_v03:
        return "0.1", "inferred"
    if has_v03:
        return "0.3", "inferred"
    return "0.2", "inferred"


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------


def _legacy_v02_trust_tier(fm: dict[str, Any]) -> str:
    """Trust tier under v0.2 rules (ignoring generated.at currency)."""
    events = normalize_verified(fm)
    if not events:
        return "unverified"
    for e in events:
        if str(e.get("by") or "").strip().startswith("human:"):
            return "human-reviewed"
    return "machine-confirmed"


def _normalize_ts_value(raw: Any) -> tuple[str | None, bool]:
    """Return `(normalized_string_or_None, changed)` for RFC 3339 timestamp values.

    Only rewrites unambiguous spellings (such as space-separated UTC datetimes
    emitted by older YAML serializers); never invents an offset for naive values.
    """
    if isinstance(raw, str):
        s = raw.strip()
        m = _SPACE_UTC_RE.match(s)
        if m:
            dt = parse_timestamp(s)
            if dt is not None:
                return format_utc(dt), True
        return s, False
    dt = parse_timestamp(raw)
    if dt is not None:
        return format_utc(dt), True
    return None, False


def _is_bare_bundle_root_path(raw: str, doc_path: Path, bundle_root: Path) -> bool:
    """True if `raw` is a bare path that misses doc-relative lookup but hits bundle root."""
    if not raw or raw.startswith(("/", "#", "~", "..")) or _SCHEME_RE.match(raw):
        return False
    if any(ch.isspace() for ch in raw):
        return False
    target = unquote(raw.split("#", 1)[0].split("?", 1)[0].strip())
    if not target:
        return False

    doc_candidate = doc_path.parent / target
    if is_within_root(doc_candidate, bundle_root) and doc_candidate.exists():
        return False
    if not target.endswith(".md"):
        doc_md = doc_path.parent / f"{target}.md"
        if is_within_root(doc_md, bundle_root) and doc_md.exists():
            return False

    root_candidate = bundle_root / target
    if is_within_root(root_candidate, bundle_root) and root_candidate.exists():
        return True
    if not target.endswith(".md"):
        root_md = bundle_root / f"{target}.md"
        if is_within_root(root_md, bundle_root) and root_md.exists():
            return True
    return False


def _save(doc: Document, fm: dict[str, Any], body: str, rel: str,
          reviews: list[ReviewItem]) -> None:
    changed = body != doc.body
    doc.frontmatter, doc.body = fm, body
    try:
        doc.save(body_changed=changed)
    except OKFError as exc:
        reviews.append(ReviewItem(
            file=rel, code="not_written", detail=str(exc),
            action="The file was left as it was. Make the change by hand, or simplify the frontmatter and run again.",
        ))


def _label_code_sources(bundle_root: Path, repo_root: Path | None,
                        dry_run: bool) -> tuple[list[Change], list[ReviewItem]]:
    """Rewrite bare repo paths in `sources[].resource` as `repo:<path>`.

    §6 resolves `src/auth/session.py` from the concept's own directory, so other
    consumers look for it inside the bundle. Not tied to an OKF version: earlier
    releases of this skill wrote such paths into v0.3 bundles too.
    """
    changes: list[Change] = []
    reviews: list[ReviewItem] = []
    docs = dict(iter_concepts(bundle_root))
    for cid, doc in docs.items():
        rel = f"{cid}.md"
        fm = copy.deepcopy(doc.frontmatter)
        before = len(changes)
        for idx, src in enumerate(normalize_sources(fm)):
            raw = str(src.get("resource") or "")
            loc = locate(raw, doc_id=cid, bundle=bundle_root, repo=repo_root, ids=set(docs))
            if not loc.legacy:
                continue
            is_code = (loc.path is not None and loc.path.exists()) or loc.frag \
                or src.get("anchor") or src.get("anchor_sha")
            if not is_code:
                reviews.append(ReviewItem(
                    file=rel, code="ambiguous_source_path",
                    detail=f"sources[{idx}].resource `{raw}` is in neither the bundle nor the repo",
                    action="Write a repo file as `repo:<path>`, or describe the source in words. Pass --repo if the code is elsewhere.",
                ))
                continue
            src["resource"] = f"{REPO_SCHEME}{raw.lstrip('/')}"
            changes.append(Change(
                file=rel, kind="label_code_source",
                detail=f"sources[{idx}].resource: `{raw}` → `{src['resource']}` (§6)",
            ))
        if len(changes) > before and not dry_run:
            _save(doc, fm, doc.body, rel, reviews)
    return changes, reviews


def _update_root_index_frontmatter(
    bundle_root: Path,
    target_version: str,
    *,
    dry_run: bool,
    metadata: dict[str, Any] | None = None,
) -> list[Change]:
    changes: list[Change] = []
    idx_path = bundle_root / "index.md"
    metadata = metadata or {}

    if idx_path.exists() and is_within_root(idx_path, bundle_root):
        text = idx_path.read_text(encoding="utf-8")
        try:
            doc = Document.parse(text, path=idx_path)
            fm = dict(doc.frontmatter)
        except OKFError as exc:
            # Rewriting it would delete the bundle's metadata (§8.1).
            raise OKFError(f"index.md: {exc}; fix it before upgrading") from exc
    else:
        fm = {}
        text = "# Subdirectories\n"

    before = copy.deepcopy(fm)
    old_v = fm.get("okf_version")
    fm = {"okf_version": str(target_version), **{k: v for k, v in fm.items() if k != "okf_version"}}
    if str(old_v or "") != str(target_version):
        changes.append(Change(
            file="index.md",
            kind="set_okf_version",
            detail=f'okf_version: "{old_v or "(absent)"}" → "{target_version}"',
        ))

    for key in ("title", "description", "license"):
        val = metadata.get(key)
        if val is not None and str(val).strip() and fm.get(key) != str(val).strip():
            fm[key] = str(val).strip()
            changes.append(Change(
                file="index.md",
                kind="set_bundle_metadata",
                detail=f"{key}: {fm[key]}",
            ))

    if not dry_run and (fm != before or not idx_path.exists()):
        atomic_write(idx_path, edit_text(text, fm))

    return changes


def _convert_indented_computation(body: str) -> tuple[str, bool]:
    """Convert a v0.2 indented code block under `# Computation` into a fenced block (§10.3)."""
    m = _COMPUTATION_HEADING_RE.search(body)
    if not m:
        return body, False
    level = len(m.group(1))
    rest = body[m.end():]
    end_idx = len(rest)
    for hm in _ANY_HEADING_RE.finditer(rest):
        if len(hm.group(1)) <= level:
            end_idx = hm.start()
            break
    section = rest[:end_idx]
    if verify_mod.FENCE_BLOCK_RE.search(section):
        return body, False

    lines = section.splitlines()
    start = None
    end = None
    for i, ln in enumerate(lines):
        if ln.startswith("    ") or ln.startswith("\t"):
            if start is None:
                start = i
            end = i
        elif start is not None and not ln.strip():
            # Allow blank lines inside an indented code block if followed by more indented lines.
            if any((l.startswith("    ") or l.startswith("\t")) for l in lines[i + 1:]):
                end = i
                continue
            break
        elif start is not None:
            break

    if start is None or end is None:
        return body, False

    while end > start and not lines[end].strip():
        end -= 1

    dedented = [
        ln[4:] if ln.startswith("    ") else (ln[1:] if ln.startswith("\t") else ln)
        for ln in lines[start:end + 1]
    ]
    new_lines = lines[:start] + ["```"] + dedented + ["```"] + lines[end + 1:]
    new_section = "\n".join(new_lines)
    if section.endswith("\n"):
        new_section += "\n"
    return body[:m.end()] + new_section + rest[end_idx:], True


# --------------------------------------------------------------------------
# Migration 0.1 -> 0.2
# --------------------------------------------------------------------------


def _migrate_0_1_to_0_2(
    bundle_root: Path,
    dry_run: bool,
    options: dict[str, Any],
) -> tuple[list[Change], list[ReviewItem]]:
    changes: list[Change] = []
    reviews: list[ReviewItem] = []

    for md in iter_markdown_files(bundle_root):
        if md.name in RESERVED:
            continue
        rel = str(md.relative_to(bundle_root))
        try:
            doc = Document.load(md)
        except Exception as exc:
            reviews.append(ReviewItem(
                file=rel, code="unparseable_frontmatter",
                detail=str(exc),
                action="Fix YAML frontmatter syntax before upgrading.",
            ))
            continue
        if not doc.is_concept():
            continue

        fm = copy.deepcopy(doc.frontmatter)
        body = doc.body
        modified = False

        # 1. `timestamp` -> `generated: {by, at}` (Appendix B.1)
        if "timestamp" in fm:
            raw_ts = fm.pop("timestamp")
            if "generated" not in fm:
                dt = parse_timestamp(raw_ts)
                gen_at = format_utc(dt) if dt else str(raw_ts)
                fm["generated"] = {"by": UPGRADER_ACTOR, "at": gen_at}
                changes.append(Change(
                    file=rel, kind="convert_v01_timestamp",
                    detail=f"timestamp `{raw_ts}` → generated.at `{gen_at}`",
                ))
                if dt is None:
                    reviews.append(ReviewItem(
                        file=rel, code="malformed_timestamp",
                        detail=f"migrated timestamp `{raw_ts}` is not valid RFC 3339",
                        action="Update generated.at to an RFC 3339 datetime with explicit UTC offset.",
                    ))
            else:
                changes.append(Change(
                    file=rel, kind="remove_v01_timestamp",
                    detail="removed redundant legacy `timestamp` (already has `generated`)",
                ))
            modified = True

        # 2. Body `# Citations` list -> frontmatter `sources` (Appendix B.1)
        cm = _CITATIONS_HEADING_RE.search(body)
        if cm and "sources" not in fm:
            level = len(cm.group(1))
            after = body[cm.end():]
            end_idx = len(after)
            for hm in _ANY_HEADING_RE.finditer(after):
                if len(hm.group(1)) <= level:
                    end_idx = hm.start()
                    break
            section = after[:end_idx]
            items = [
                bm.group(1).strip()
                for ln in section.splitlines()
                if (bm := _BULLET_RE.match(ln))
            ]
            if items:
                fm["sources"] = [
                    {"id": f"citation-{i}", "resource": item}
                    for i, item in enumerate(items, 1)
                ]
                body = (body[:cm.start()].rstrip() + "\n\n" + after[end_idx:].lstrip()).strip() + "\n"
                changes.append(Change(
                    file=rel, kind="convert_v01_citations",
                    detail=f"moved {len(items)} `# Citations` item(s) to frontmatter `sources`",
                ))
                modified = True

        if modified and not dry_run:
            _save(doc, fm, body, rel, reviews)

    changes.extend(_update_root_index_frontmatter(bundle_root, "0.2", dry_run=dry_run))
    return changes, reviews


# --------------------------------------------------------------------------
# Migration 0.2 -> 0.3
# --------------------------------------------------------------------------


def _migrate_0_2_to_0_3(
    bundle_root: Path,
    dry_run: bool,
    options: dict[str, Any],
) -> tuple[list[Change], list[ReviewItem]]:
    changes: list[Change] = []
    reviews: list[ReviewItem] = []

    for md in iter_markdown_files(bundle_root):
        rel = str(md.relative_to(bundle_root))
        text = md.read_text(encoding="utf-8", errors="replace")

        if md.name == "log.md":
            if text.startswith("---\n") or text.strip() == "---":
                reviews.append(ReviewItem(
                    file=rel, code="log_has_frontmatter",
                    detail="§9: log.md carries frontmatter, which OKF v0.3 forbids",
                    action="Remove frontmatter from log.md.",
                ))
            continue
        if md.name == "index.md":
            if md.parent != bundle_root and (text.startswith("---\n") or text.strip() == "---"):
                reviews.append(ReviewItem(
                    file=rel, code="subdir_index_frontmatter",
                    detail="§8: subdirectory index.md carries frontmatter",
                    action="Remove frontmatter from subdirectory index.md or re-run `okf index`.",
                ))
            continue

        try:
            raw_fm, _ = split_frontmatter(text)
            doc = Document.parse(text, path=md)
        except Exception as exc:
            reviews.append(ReviewItem(
                file=rel, code="unparseable_frontmatter",
                detail=str(exc),
                action="Fix YAML frontmatter syntax.",
            ))
            continue

        if not doc.is_concept():
            reason = "no frontmatter" if raw_fm is None else "missing `type`"
            reviews.append(ReviewItem(
                file=rel, code="non_concept_markdown",
                detail=f"§3.2: `{rel}` has {reason}; OKF v0.3 treats it as a non-concept and skips it",
                action="Leave as non-concept (e.g. README.md) or add a non-empty `type` if it is a concept.",
            ))
            continue

        fm = copy.deepcopy(doc.frontmatter)
        body = doc.body
        modified = False

        # 1. §6.2 breaking change: bare bundle-root path fields -> `/`-prefixed
        for key in ("resource", *PATH_FIELDS):
            val = fm.get(key)
            if isinstance(val, str) and _is_bare_bundle_root_path(val, md, bundle_root):
                new_val = "/" + val.lstrip("/")
                fm[key] = new_val
                changes.append(Change(
                    file=rel, kind="rewrite_path_field",
                    detail=f"{key}: `{val}` → `{new_val}` (§6.2)",
                ))
                modified = True

        for key, sub in PATH_SUBFIELDS.items():
            mapping = fm.get(key)
            if isinstance(mapping, dict):
                val = mapping.get(sub)
                if isinstance(val, str) and _is_bare_bundle_root_path(val, md, bundle_root):
                    new_val = "/" + val.lstrip("/")
                    mapping[sub] = new_val
                    changes.append(Change(
                        file=rel, kind="rewrite_path_field",
                        detail=f"{key}.{sub}: `{val}` → `{new_val}` (§6.2)",
                    ))
                    modified = True

        sources_raw = fm.get("sources")
        sources_list = [sources_raw] if isinstance(sources_raw, dict) else (sources_raw if isinstance(sources_raw, list) else [])
        for idx, src in enumerate(sources_list):
            if not isinstance(src, dict):
                continue
            val = src.get("resource")
            if isinstance(val, str) and _is_bare_bundle_root_path(val, md, bundle_root):
                new_val = "/" + val.lstrip("/")
                src["resource"] = new_val
                changes.append(Change(
                    file=rel, kind="rewrite_path_field",
                    detail=f"sources[{idx}].resource: `{val}` → `{new_val}` (§6.2)",
                ))
                modified = True
            lm = src.get("last_modified")
            if lm not in (None, ""):
                norm, ch = _normalize_ts_value(lm)
                if norm is None or not is_valid_timestamp(norm):
                    reviews.append(ReviewItem(
                        file=rel, code="malformed_timestamp",
                        detail=f"sources[{idx}].last_modified `{lm}` is not valid RFC 3339 (§5)",
                        action="Fix to YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ.",
                    ))
                elif ch:
                    src["last_modified"] = norm
                    changes.append(Change(
                        file=rel, kind="normalize_timestamp",
                        detail=f"sources[{idx}].last_modified: `{lm}` → `{norm}`",
                    ))
                    modified = True

        # 2. §5 timestamp normalization and audit
        gen = fm.get("generated")
        if isinstance(gen, dict) and gen.get("at") not in (None, ""):
            raw_at = gen["at"]
            norm, ch = _normalize_ts_value(raw_at)
            if norm is None or not is_valid_timestamp(norm):
                reviews.append(ReviewItem(
                    file=rel, code="malformed_timestamp",
                    detail=f"generated.at `{raw_at}` is not valid RFC 3339 (§5)",
                    action="Fix generated.at to an RFC 3339 datetime with explicit UTC offset.",
                ))
            elif ch:
                gen["at"] = norm
                changes.append(Change(
                    file=rel, kind="normalize_timestamp",
                    detail=f"generated.at: `{raw_at}` → `{norm}`",
                ))
                modified = True

        ver_raw = fm.get("verified")
        ver_list = [ver_raw] if isinstance(ver_raw, dict) else (ver_raw if isinstance(ver_raw, list) else [])
        for idx, ev in enumerate(ver_list):
            if not isinstance(ev, dict):
                continue
            if not str(ev.get("by") or "").strip() or ev.get("at") in (None, ""):
                reviews.append(ReviewItem(
                    file=rel, code="incomplete_verified_event",
                    detail=f"verified[{idx}] is missing required `by` or `at` (§5.2) and will be ignored",
                    action="Add both `by` and RFC 3339 `at`, or remove the incomplete entry.",
                ))
                continue
            raw_at = ev["at"]
            norm, ch = _normalize_ts_value(raw_at)
            if norm is None or not is_valid_timestamp(norm):
                reviews.append(ReviewItem(
                    file=rel, code="malformed_timestamp",
                    detail=f"verified[{idx}].at `{raw_at}` is not valid RFC 3339 (§5)",
                    action="Fix verified.at to an RFC 3339 datetime with explicit UTC offset.",
                ))
            elif ch:
                ev["at"] = norm
                changes.append(Change(
                    file=rel, kind="normalize_timestamp",
                    detail=f"verified[{idx}].at: `{raw_at}` → `{norm}`",
                ))
                modified = True

        if fm.get("stale_after") not in (None, "", []):
            raw_sa = fm["stale_after"]
            norm, ch = _normalize_ts_value(raw_sa)
            if stale_state({"stale_after": norm if ch else raw_sa}) == "malformed":
                reviews.append(ReviewItem(
                    file=rel, code="malformed_stale_after",
                    detail=f"stale_after `{raw_sa}` is unparseable; v0.3 §5.5 never treats it as fresh",
                    action="Fix stale_after to YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ, or omit if unknown.",
                ))
            elif ch and norm:
                fm["stale_after"] = norm
                changes.append(Change(
                    file=rel, kind="normalize_timestamp",
                    detail=f"stale_after: `{raw_sa}` → `{norm}`",
                ))
                modified = True

        uw = fm.get("usage_window")
        if isinstance(uw, dict):
            for k in ("from", "to"):
                if uw.get(k) not in (None, ""):
                    raw_uw = uw[k]
                    norm, ch = _normalize_ts_value(raw_uw)
                    if norm is None or not is_valid_timestamp(norm):
                        reviews.append(ReviewItem(
                            file=rel, code="malformed_timestamp",
                            detail=f"usage_window.{k} `{raw_uw}` is not valid RFC 3339 (§5)",
                            action="Fix usage_window date/datetime to RFC 3339.",
                        ))
                    elif ch:
                        uw[k] = norm
                        changes.append(Change(
                            file=rel, kind="normalize_timestamp",
                            detail=f"usage_window.{k}: `{raw_uw}` → `{norm}`",
                        ))
                        modified = True

        # 3. §5.3 breaking change audit: trust tier drop when verified.at < generated.at
        old_tier = _legacy_v02_trust_tier(fm)
        new_tier = trust_tier(fm)
        if old_tier != new_tier:
            reviews.append(ReviewItem(
                file=rel, code="trust_tier_dropped",
                detail=f"§5.3: trust tier changed `{old_tier}` → `{new_tier}` (latest verification predates generated.at)",
                action="Re-verify content against current sources (run `okf verify --stamp` for machine-confirmed, or request human review). Never fabricate a `human:` stamp.",
            ))

        # 4. §5.4 lifecycle audit: deprecated without superseded_by, unknown status
        st = status_of(fm)
        if st == "deprecated" and not str(fm.get("superseded_by") or "").strip():
            reviews.append(ReviewItem(
                file=rel, code="missing_superseded_by",
                detail="§5.4: deprecated concept has no `superseded_by` target",
                action="Add `superseded_by: <path>` if a replacement concept exists.",
            ))
        elif not is_known_status(st):
            reviews.append(ReviewItem(
                file=rel, code="unknown_status",
                detail=f"§5.4: status `{st}` is outside draft|stable|deprecated and is now excluded from current knowledge",
                action="Verify this custom status is intentional or map it to draft|stable|deprecated.",
            ))

        # 5. §10.2–10.3 Attested Computation upgrades & audit
        if str(fm.get("type")).strip() == "Attested Computation":
            if not fm.get("computation"):
                new_body, converted = _convert_indented_computation(body)
                if converted:
                    body = new_body
                    changes.append(Change(
                        file=rel, kind="fence_computation",
                        detail="converted indented `# Computation` block to fenced code block (§10.3)",
                    ))
                    modified = True
            missing_parts = []
            if not str(fm.get("runtime") or "").strip():
                missing_parts.append("runtime")
            att = fm.get("attester")
            if not isinstance(att, dict) or not str(att.get("resource") or "").strip():
                missing_parts.append("attester.resource")
            if not fm.get("computation") and not verify_mod.has_inline_computation(body):
                missing_parts.append("fenced `# Computation` block or `computation` path")
            for idx, p in enumerate(normalize_parameters(fm)):
                if not str(p.get("name") or "").strip() or not str(p.get("type") or "").strip():
                    missing_parts.append(f"parameters[{idx}].name/type")
            if missing_parts:
                reviews.append(ReviewItem(
                    file=rel, code="attested_computation_incomplete",
                    detail=f"§10.2–10.3: Attested Computation missing {', '.join(missing_parts)} (not attestable)",
                    action="Populate the missing fields so consumers can attest runs.",
                ))

        if modified and not dry_run:
            _save(doc, fm, body, rel, reviews)

    changes.extend(_update_root_index_frontmatter(
        bundle_root, "0.3", dry_run=dry_run, metadata=options.get("metadata"),
    ))
    return changes, reviews


register_migration(MigrationStep(
    from_version="0.1",
    to_version="0.2",
    summary="Migrate `timestamp` -> `generated` and `# Citations` -> `sources` (Appendix B)",
    run=_migrate_0_1_to_0_2,
))

register_migration(MigrationStep(
    from_version="0.2",
    to_version="0.3",
    summary="Prefix bare bundle-root path fields with `/`, normalize RFC 3339 timestamps, fence inline computations, audit v0.3 trust tiers & lifecycle, and bump root `index.md` metadata",
    run=_migrate_0_2_to_0_3,
))


# --------------------------------------------------------------------------
# Public runner
# --------------------------------------------------------------------------


def _append_log(bundle_root: Path, message: str) -> None:
    log = bundle_root / "log.md"
    today = utc_now()[:10]
    entry = f"- **Migration**: {message}"
    if not log.exists():
        log.write_text(f"# Bundle history\n\n## {today}\n\n{entry}\n", encoding="utf-8")
        return
    lines = log.read_text(encoding="utf-8").splitlines()
    heading = f"## {today}"
    if heading in lines:
        i = lines.index(heading)
        j = i + 1
        while j < len(lines) and not lines[j].startswith("## "):
            j += 1
        while j > i + 1 and not lines[j - 1].strip():
            j -= 1
        lines.insert(j, entry)
    else:
        i = next((k for k, ln in enumerate(lines) if ln.startswith("## ")), len(lines))
        lines[i:i] = [heading, "", entry, ""]
    log.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def upgrade(
    bundle_root: Path,
    *,
    target_version: str = OKF_VERSION,
    from_version: str | None = None,
    dry_run: bool = False,
    finish: bool = True,
    log: bool = True,
    metadata: dict[str, Any] | None = None,
    repo_root: Path | None = Path("."),
) -> dict[str, Any]:
    """Plan or apply an OKF version upgrade on `bundle_root`."""
    bundle_root = Path(bundle_root)
    if not bundle_root.is_dir():
        raise FileNotFoundError(f"bundle not found: {bundle_root}")

    if from_version:
        start_version, detect_source = from_version.strip(), "explicit"
    else:
        start_version, detect_source = detect_version(bundle_root)

    steps = resolve_migration_path(start_version, target_version)

    all_changes: list[Change] = []
    all_reviews: list[ReviewItem] = []
    executed_steps: list[dict[str, Any]] = []

    options = {"metadata": metadata or {}}

    for step in steps:
        ch, rev = step.run(bundle_root, dry_run, options)
        all_changes.extend(ch)
        all_reviews.extend(rev)
        executed_steps.append({
            "from": step.from_version,
            "to": step.to_version,
            "summary": step.summary,
            "changes": len(ch),
            "review_items": len(rev),
        })

    # Even if already on target_version, apply explicitly passed bundle metadata
    # (title/description/license) cleanly if requested.
    if not steps and metadata and any(metadata.values()):
        ch = _update_root_index_frontmatter(
            bundle_root, target_version, dry_run=dry_run, metadata=metadata,
        )
        all_changes.extend(ch)

    ch, rev = _label_code_sources(bundle_root, repo_root, dry_run)
    labelled = len(ch)
    all_changes.extend(ch)
    all_reviews.extend(rev)

    post: dict[str, Any] = {}
    if not dry_run and (steps or all_changes):
        # Update .okf/state.json okf_version if present without losing tracked hashes.
        st_path = state_mod.state_path(bundle_root)
        if st_path.exists():
            try:
                st = json.loads(st_path.read_text(encoding="utf-8"))
                if isinstance(st, dict):
                    st["okf_version"] = target_version
                    st["updated_at"] = utc_now()
                    state_mod.save(bundle_root, st)
            except (OSError, json.JSONDecodeError):
                pass

        if finish:
            written = index_mod.regenerate(
                bundle_root, okf_version=target_version, force_version=True,
            )
            scan_data = None
            scan_file = bundle_root / ".okf" / "scan.json"
            if scan_file.exists():
                try:
                    scan_data = json.loads(scan_file.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    pass
            gstats = graph_mod.write(bundle_root, scan=scan_data)
            post["indexes_regenerated"] = len(written)
            post["graph"] = {
                "concepts": gstats["concepts"],
                "edges": gstats["edges"],
                "orphans": gstats["orphans"],
            }

        if log and (steps or labelled):
            chain = " → ".join([start_version] + [s.to_version for s in steps])
            what = f"Upgraded bundle from OKF v{chain}" if steps else "Labelled code sources with `repo:`"
            _append_log(
                bundle_root,
                f"{what} ({len(all_changes)} automatic change(s), {len(all_reviews)} review item(s)).",
            )
            post["logged"] = True

    validation = verify_mod.validate(bundle_root)

    return {
        "bundle": str(bundle_root),
        "dry_run": dry_run,
        "detected_version": start_version,
        "detection_source": detect_source,
        "target_version": target_version,
        "already_current": not steps,
        "steps": executed_steps,
        "changes": [asdict(c) for c in all_changes],
        "review_items": [asdict(r) for r in all_reviews],
        "post": post,
        "conformance": {
            "conformant": validation["conformant"],
            "errors": len(validation["errors"]),
            "warnings": len(validation["warnings"]),
        },
    }
