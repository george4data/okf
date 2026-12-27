"""Create and edit concepts so that they satisfy OKF v0.3 when they are written.

Agents that write YAML by hand find out about mistakes later, or never. These
functions refuse a bad concept, say why, and leave the bundle as it was.
"""

from __future__ import annotations

import copy
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any

from . import citations, privacy
from .document import (
    Document,
    KNOWN_STATUSES,
    OKFError,
    REPO_SCHEME,
    RESERVED,
    TOOL_ACTOR,
    atomic_write,
    dump_yaml,
    edit_text,
    is_valid_timestamp,
    is_within_root,
    iter_concepts,
    iter_markdown_files,
    normalize_sources,
    parse_timestamp,
    utc_now,
)
from .graph import resolve_target
from .profiles import ACTOR_RE, check_fields, declared, types_of
from .sources import locate
from .yamlsrc import same

# Keys that OKF v0.3 defines on a concept, in the order the spec shows them.
SPEC_KEYS = (
    "type", "title", "description", "resource", "tags", "status", "superseded_by",
    "runtime", "parameters", "computation", "executor", "attester",
    "generated", "verified", "stale_after", "sources", "usage_window",
)
_SOURCE_KEYS = {"id", "resource", "title", "author", "usage_count", "last_modified",
                "usage_window", "anchor", "anchor_sha"}
# Written by this skill before OKF v0.3 recommended the `x-` prefix.
_LEGACY_KEYS = {"not"}
TEXT_KEYS = ("title", "description", "resource", "runtime", "computation", "superseded_by")
_ID_RE = re.compile(r"^[^\s\]\[^]+$")


class Refused(OKFError):
    """The concept would break the contract. `problems` lists every reason."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def slug(title: str) -> str:
    return re.sub(r"[\W_]+", "-", title.casefold()).strip("-")


def clean_id(raw: str) -> str:
    cid = raw.strip()
    cid = cid[1:] if cid.startswith("/") else cid
    cid = cid[:-3] if cid.endswith(".md") else cid
    parts = PurePosixPath(cid).parts
    if not parts or cid.endswith("/") or "\\" in cid or any(p.startswith(".") for p in parts):
        raise Refused([f"`{raw}` is not a usable concept id"])
    if f"{parts[-1]}.md" in RESERVED:
        raise Refused([f"§3.1: `{parts[-1]}.md` is reserved"])
    if re.search(r"[\x00-\x1f<>:\"|?*#%]", cid):
        raise Refused([f"concept id `{cid}` contains a character that is unsafe in a path or link"])
    return "/".join(parts)


def _check(fm: dict[str, Any], cid: str, ids: set[str], before: dict[str, Any]) -> list[str]:
    bad: list[str] = []
    if not isinstance(fm.get("type"), str) or not fm["type"].strip():
        bad.append("§4.1: `type` is required")
    for key in fm:
        if key not in SPEC_KEYS and key not in _LEGACY_KEYS \
                and not str(key).startswith("x-") and key not in before:
            bad.append(f"§4.1: OKF does not define `{key}`; use `x-okf-{slug(str(key))}`")
    for key in TEXT_KEYS:
        if fm.get(key) is not None and not isinstance(fm[key], str):
            bad.append(f"`{key}` must be text; quote it")
    status = fm.get("status")
    if status not in (None, "") and status not in KNOWN_STATUSES:
        bad.append(f"§5.4: `status: {status}` is not draft, stable or deprecated, and would hide the "
                   "concept from retrieval; keep a task's progress in `x-okf-state`")
    if fm.get("superseded_by"):
        if status != "deprecated":
            bad.append("§5.4: `superseded_by` needs `status: deprecated`")
        if not resolve_target(str(fm["superseded_by"]), cid, ids):
            bad.append(f"§5.4: `superseded_by: {fm['superseded_by']}` is not a concept in this bundle")
    if fm.get("stale_after") not in (None, "") and not is_valid_timestamp(fm["stale_after"]):
        bad.append(f"§5: `stale_after: {fm['stale_after']}` must be YYYY-MM-DD, or a date-time with an offset")
    gen = fm.get("generated")
    if gen is not None:
        if not isinstance(gen, dict) or not ACTOR_RE.match(str(gen.get("by") or "")):
            bad.append("§7: `generated.by` must look like `producer/version` or `human:name`")
        elif gen.get("at") is not None and not is_valid_timestamp(gen["at"]):
            bad.append(f"§5: `generated.at: {gen['at']}` is not an RFC 3339 date-time")

    raw_sources = fm.get("sources")
    if raw_sources is not None and not isinstance(raw_sources, (dict, list)):
        bad.append("§5.1: `sources` must be a list")
    if isinstance(raw_sources, list) and any(not isinstance(s, dict) for s in raw_sources):
        bad.append("§5.1: each source must be a mapping with a `resource`")
    seen: set[str] = set()
    old = [k for s in normalize_sources(before) for k in s]
    for i, src in enumerate(normalize_sources(fm)):
        if not str(src.get("resource") or "").strip():
            bad.append(f"§5.1: sources[{i}] needs a `resource`")
        sid = src.get("id")
        if sid is not None:
            if not _ID_RE.match(str(sid)):
                bad.append(f"§5.1: source id `{sid}` cannot be used as a footnote label")
            if str(sid) in seen:
                bad.append(f"§5.1: source id `{sid}` is used twice")
            seen.add(str(sid))
        if src.get("last_modified") not in (None, "") and not is_valid_timestamp(src["last_modified"]):
            bad.append(f"§5: sources[{i}].last_modified `{src['last_modified']}` is not RFC 3339")
        if src.get("author") and not ACTOR_RE.match(str(src["author"])):
            bad.append(f"§7: sources[{i}].author `{src['author']}` must look like `human:name` or `team:name`")
        for k in src:
            if k not in _SOURCE_KEYS and not str(k).startswith("x-") and k not in old:
                bad.append(f"§4.1: OKF does not define `sources[{i}].{k}`; use `x-okf-{slug(str(k))}`")
    if not same(fm.get("verified"), before.get("verified")):
        bad.append("§5.2: `verified` records a check that happened. Use `okf verify --stamp`; "
                   "only a person can add their own `human:` entry")
    return bad


def _tidy_sources(fm: dict[str, Any], cid: str, bundle: Path, repo: Path | None, ids: set[str]) -> None:
    """Label repo files, so that they do not read as files in the bundle (§6)."""
    for src in normalize_sources(fm):
        raw = src.get("resource")
        if not isinstance(raw, str):
            continue
        loc = locate(raw, doc_id=cid, bundle=bundle, repo=repo, ids=ids)
        if loc.legacy and loc.path is not None and loc.path.exists():
            src["resource"] = f"{REPO_SCHEME}{raw.lstrip('/')}"


def _with_definitions(fm: dict[str, Any], body: str) -> str:
    """Add the `[^id]: title` lines that cited sources need in order to render."""
    titles = {str(s["id"]): str(s.get("title") or s.get("resource") or s["id"])
              for s in normalize_sources(fm) if s.get("id") not in (None, "")}
    missing = [c for c in citations.audit(fm, body)["undefined"] if c in titles]
    if not missing:
        return body
    lines = [f"[^{c}]: {' '.join(titles[c].split())}" for c in missing]
    return body.rstrip() + "\n\n" + "\n".join(lines) + "\n"


def _body_problems(fm: dict[str, Any], body: str) -> list[str]:
    unknown = citations.audit(fm, body)["unknown"]
    return [f"§5.1: footnote `[^{u}]` matches no sources[].id" for u in unknown]


def _private(fm: dict[str, Any], body: str, sensitive: str, before: str = "") -> tuple[list[str], list[str]]:
    """`(reasons to refuse, warnings)` about text that git would keep for ever.

    `sensitive` is `warn` (refuse only what is surely a credential), `refuse`
    (anything suspicious, for text from messages) or `allow`.
    """
    if sensitive == "allow":
        return [], []
    text = privacy.text_of(fm, body)
    sure = list(dict.fromkeys(privacy.credentials(text, before)))
    maybe = list(dict.fromkeys(privacy.suspicious(text, before)))
    return (sure + maybe, []) if sensitive == "refuse" else (sure, maybe)


def _require_bundle(bundle: Path) -> Path:
    bundle = Path(bundle)
    if not bundle.is_dir():
        raise Refused([f"no bundle at {bundle}; run `okf init` first"])
    return bundle


def _now_after(before: dict[str, Any]) -> str:
    """Now, but never earlier than the last recorded change."""
    now = utc_now()
    gen = before.get("generated")
    prev = parse_timestamp(gen.get("at")) if isinstance(gen, dict) else None
    return str(gen["at"]) if prev and prev > parse_timestamp(now) else now


def add(bundle: Path, fields: dict[str, Any], body: str, *, cid: str | None = None,
        by: str = TOOL_ACTOR, repo: Path | None = Path("."),
        dry_run: bool = False, sensitive: str = "warn") -> dict[str, Any]:
    """Create a concept. Raises `Refused`, and writes nothing, if it is not valid."""
    bundle = _require_bundle(bundle)
    fm = copy.deepcopy(fields)
    types = types_of(bundle)
    kind = types.get(str(fm.get("type")))
    for key, spec in (kind.fields if kind else {}).items():
        if spec.get("default") is not None:
            fm.setdefault(key, spec["default"])
    if not cid:
        cid = _default_id(fm, kind)
    cid = clean_id(cid)
    path = bundle / f"{cid}.md"
    if not is_within_root(path, bundle):
        raise Refused([f"`{cid}` is outside the bundle"])
    taken = {m.relative_to(bundle).as_posix()[:-3] for m in iter_markdown_files(bundle)}
    clash = next((t for t in taken if t.casefold() == cid.casefold()), None)
    if clash or path.exists():
        raise Refused([f"`{clash or cid}` already exists; use `okf set`, or choose another --id"])

    ids = {c for c, _ in iter_concepts(bundle)}
    fm.setdefault("generated", {"by": by, "at": utc_now()})
    _tidy_sources(fm, cid, bundle, repo, ids)
    wrong, missing = check_fields(kind, fm)
    private, doubts = _private(fm, body, sensitive)
    problems = _check(fm, cid, ids, {}) + wrong + missing + _body_problems(fm, body) + private
    if problems:
        raise Refused(problems)

    ordered = {k: fm[k] for k in SPEC_KEYS if k in fm}
    ordered.update({k: v for k, v in fm.items() if k not in ordered})
    body = _with_definitions(fm, body.replace("\r\n", "\n")).strip("\n")
    text = f"---\n{dump_yaml(ordered)}\n---\n" + (f"\n{body}\n" if body else "")
    doc = Document.parse(text)
    if not same(doc.frontmatter, ordered):
        raise OKFError("internal error: the concept does not read back as written")
    if not dry_run:
        atomic_write(path, text)
    notes = doubts + citations.warnings(fm, doc.body)
    if kind is None and declared(bundle):
        notes.append(f"type `{fm['type']}` is not in this bundle's profiles "
                     f"({', '.join(types)}); that is allowed, but check the spelling")
    return {"id": cid, "path": str(path), "action": "add", "written": not dry_run,
            "warnings": notes}


def _default_id(fm: dict[str, Any], kind: Any) -> str:
    """`<folder>/<title>`, with the date in front for things that happened once."""
    name = slug(str(fm.get("title") or ""))
    if not name:
        raise Refused(["give --id, or a title to make one from"])
    if kind and kind.dated and isinstance(fm.get(kind.dated), str):
        day = fm[kind.dated][:10]
        name = name if name.startswith(day) else f"{day}-{name}"
    folder = kind.folder if kind else slug(str(fm.get("type") or "concept"))
    return f"{folder}/{name}" if folder else name


def assign(fm: dict[str, Any], dotted: str, value: Any, op: str) -> None:
    """Apply one change. Paths look like `title`, `generated.by`, `sources.ga4.title`."""
    keys = dotted.split(".")
    cur: Any = fm
    for i, key in enumerate(keys):
        last = i == len(keys) - 1
        if isinstance(cur, list):
            # Lists are addressed by `id`, because positions change (§5.1).
            hit = next((n for n, e in enumerate(cur)
                        if isinstance(e, dict) and str(e.get("id")) == key), None)
            if hit is None:
                raise Refused([f"`{dotted}`: nothing with id `{key}`"])
            if last:
                if op != "unset":
                    raise Refused([f"`{dotted}`: name a field of `{key}`"])
                del cur[hit]
                return
            cur = cur[hit]
            continue
        if not isinstance(cur, dict):
            raise Refused([f"`{dotted}`: `{key}` is not inside a mapping"])
        if not last:
            if key not in cur:
                if op == "unset":
                    return
                cur[key] = {}
            cur = cur[key]
        elif op == "unset":
            cur.pop(key, None)
        elif op == "append":
            old = cur.get(key)
            items = [] if old in (None, "") else list(old) if isinstance(old, list) else [old]
            if not any(same(value, x) for x in items):
                items.append(value)
            cur[key] = items
        else:
            cur[key] = value


def update(bundle: Path, cid: str, *, changes: list[tuple[str, str, Any]] = (),
           body: str | None = None, by: str = TOOL_ACTOR, minor: bool = False,
           repo: Path | None = Path("."), dry_run: bool = False,
           sensitive: str = "warn") -> dict[str, Any]:
    """Change a concept. `changes` holds `(op, key, value)`; op is set, append or unset.

    A meaningful change moves `generated`, which ends earlier verifications
    (§5.3). `minor` is for format, whitespace and link repair (§5.2).
    """
    bundle = _require_bundle(bundle)
    cid = clean_id(cid)
    docs = dict(iter_concepts(bundle))
    if cid not in docs:
        raise Refused([f"no concept `{cid}` in {bundle}"])
    doc = docs[cid]
    before = copy.deepcopy(doc.frontmatter)
    fm = copy.deepcopy(before)
    for op, key, value in changes:
        assign(fm, key, value, op)
    _tidy_sources(fm, cid, bundle, repo, set(docs))

    new_body = doc.body if body is None else _with_definitions(fm, body.replace("\r\n", "\n"))
    body_changed = new_body.strip("\n") != doc.body.strip("\n")
    if same(fm, before) and not body_changed:
        return {"id": cid, "path": str(doc.path), "action": "set", "written": False,
                "changed": [], "warnings": []}
    if not minor and same(fm.get("generated"), before.get("generated")):
        gen = fm.get("generated")
        gen = {**gen} if isinstance(gen, dict) else {}
        gen.update({"by": by, "at": _now_after(before)})
        fm["generated"] = gen

    # A problem the concept already had must not block an unrelated edit.
    types = types_of(bundle)

    def every(meta: dict[str, Any]) -> list[str]:
        wrong, missing = check_fields(types.get(str(meta.get("type"))), meta)
        return _check(meta, cid, set(docs), before) + wrong + missing

    had = every(before)
    problems = [p for p in every(fm) if p not in had]
    if body_changed or not same(fm.get("sources"), before.get("sources")):
        problems += _body_problems(fm, new_body)
    private, doubts = _private(fm, new_body, sensitive, privacy.text_of(before, doc.body))
    problems += private
    if problems:
        raise Refused(problems)

    changed = [k for k in dict.fromkeys([*before, *fm]) if not same(before.get(k), fm.get(k))]
    doc.frontmatter, doc.body = fm, new_body
    if dry_run:
        with open(doc.path, encoding="utf-8", newline="") as fh:
            edit_text(fh.read(), fm, new_body if body_changed else None)
    else:
        doc.save(body_changed=body_changed)
    return {"id": cid, "path": str(doc.path), "action": "set", "written": not dry_run,
            "changed": changed + (["body"] if body_changed else []),
            "warnings": doubts + citations.warnings(fm, new_body)}


def default_actor() -> str:
    return os.environ.get("OKF_ACTOR") or TOOL_ACTOR
