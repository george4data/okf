"""Profiles: what kinds of concept a bundle holds, for one domain.

OKF fixes no types (§4.1), so this vocabulary is ours. A profile is a YAML file
that names types, says where they live, and which `x-okf-*` fields they take.
Adding a domain needs a file, not code. A bundle lists its profiles under
`x-okf-profile` in the root `index.md`, which §8.1 allows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from . import yamlsrc
from .document import Document, OKFError, is_valid_timestamp, is_within_root

BUILTIN = Path(__file__).resolve().parents[2] / "profiles"
PROFILE_KEY = "x-okf-profile"
REPO_KEY = "x-okf-repo"
ACTOR_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:\S+|[^\s:/]+/\S+)$")
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_FOLDER_RE = re.compile(r"^(?:[\w-][\w. -]*(?:/[\w-][\w. -]*)*)?$")
_KINDS = {"choice", "date", "actor", "actors", "text"}
_PROFILE_KEYS = {"name", "title", "description", "scan", "extends", "omit", "types"}
_TYPE_KEYS = {"folder", "purpose", "color", "body", "fields", "dated"}
_FIELD_KEYS = {"kind", "values", "closed", "default", "required", "show"}
STATE_KEY = "x-okf-state"
_USUALLY_CLOSED = {"done", "cancelled", "canceled", "closed", "dropped", "completed"}


@dataclass
class Type:
    name: str
    folder: str = ""
    purpose: str = ""
    color: str = ""
    body: list[str] = field(default_factory=list)
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    dated: str = ""                # field whose date starts the file name


@dataclass
class Profile:
    name: str
    title: str = ""
    description: str = ""
    scan: bool = False
    types: dict[str, Type] = field(default_factory=dict)
    path: Path | None = None


def _custom_dir(bundle: Path) -> Path:
    return Path(bundle) / ".okf" / "profiles"


def _find(name: str, bundle: Path | None) -> Path | None:
    if not _NAME_RE.match(name):
        raise OKFError(f"`{name}` is not a profile name (lowercase letters, digits and dashes)")
    places = ([_custom_dir(bundle)] if bundle is not None else []) + [BUILTIN]
    return next((d / f"{name}.yaml" for d in places if (d / f"{name}.yaml").is_file()), None)


def available(bundle: Path | None = None) -> list[str]:
    names = {p.stem for p in BUILTIN.glob("*.yaml")}
    if bundle is not None and _custom_dir(bundle).is_dir():
        names |= {p.stem for p in _custom_dir(bundle).glob("*.yaml")}
    return sorted(names)


def load(name: str, bundle: Path | None = None) -> Profile:
    path = _find(name, bundle)
    if path is None:
        raise OKFError(f"no profile `{name}`; available: {', '.join(available(bundle))}")
    return read(path, bundle)


def read(path: Path, bundle: Path | None = None, _seen: tuple[str, ...] = ()) -> Profile:
    """Parse and check a profile file."""
    def bad(why: str) -> OKFError:
        return OKFError(f"profile {path.name}: {why}")

    try:
        data = yamlsrc.load(path.read_text(encoding="utf-8"))
    except (yamlsrc.YamlError, UnicodeDecodeError) as exc:
        raise bad(str(exc)) from exc
    if not isinstance(data, dict):
        raise bad("must be a mapping")
    if set(data) - _PROFILE_KEYS:
        raise bad(f"unknown key(s) {', '.join(map(str, sorted(set(data) - _PROFILE_KEYS, key=str)))}")
    name = str(data.get("name") or "")
    if not _NAME_RE.match(name):
        raise bad("`name` must be lowercase letters, digits and dashes")

    prof = Profile(name, str(data.get("title") or name), str(data.get("description") or ""),
                   scan=data.get("scan") is True, path=path)
    parent = data.get("extends")
    if parent:
        if parent == name or parent in _seen:
            raise bad(f"extends itself through `{parent}`")
        base = _find(str(parent), bundle)
        if base is None:
            raise bad(f"extends `{parent}`, which does not exist")
        up = read(base, bundle, (*_seen, name))
        prof.types = dict(up.types)
        prof.scan = prof.scan or up.scan
    for gone in data.get("omit") or []:
        if prof.types.pop(gone, None) is None:
            raise bad(f"omits `{gone}`, which it does not inherit")

    types = data.get("types") or {}
    if not isinstance(types, dict):
        raise bad("`types` must be a mapping")
    for tname, spec in types.items():
        spec = spec or {}
        if not isinstance(spec, dict) or set(spec) - _TYPE_KEYS:
            raise bad(f"type `{tname}` may only have {', '.join(sorted(_TYPE_KEYS))}")
        folder = str(spec.get("folder") or "")
        if not _FOLDER_RE.match(folder):
            raise bad(f"type `{tname}`: folder `{folder}` must be a plain path inside the bundle")
        fields = spec.get("fields") or {}
        for key, f in fields.items() if isinstance(fields, dict) else [("fields", None)]:
            where = f"type `{tname}`, field `{key}`"
            if not str(key).startswith("x-"):
                raise bad(f"{where}: must start with `x-` (§4.1), for example `x-okf-{key}`")
            if not isinstance(f, dict) or f.get("kind") not in _KINDS or set(f) - _FIELD_KEYS:
                raise bad(f"{where}: needs a `kind` of {', '.join(sorted(_KINDS))}")
            if f["kind"] == "choice" and not isinstance(f.get("values"), list):
                raise bad(f"{where}: a choice needs `values`")
            shut = f.get("closed") or []
            if not isinstance(shut, list) or any(v not in (f.get("values") or []) for v in shut):
                raise bad(f"{where}: `closed` must list some of its `values`")
            if f.get("default") is not None and field_problem(str(key), f, f["default"]):
                raise bad(f"{where}: {field_problem(str(key), f, f['default'])}")
        dated = str(spec.get("dated") or "")
        if dated and (fields.get(dated) or {}).get("kind") != "date":
            raise bad(f"type `{tname}`: `dated` must name one of its date fields")
        prof.types[str(tname)] = Type(
            str(tname), folder, str(spec.get("purpose") or ""), str(spec.get("color") or ""),
            [str(h) for h in spec.get("body") or []], dict(fields), dated)
    if not prof.types:
        raise bad("defines no types")
    return prof


# --------------------------------------------------------------------------
# What a bundle declares
# --------------------------------------------------------------------------


def root_metadata(bundle: Path) -> dict[str, Any]:
    idx = Path(bundle) / "index.md"
    if not idx.is_file() or not is_within_root(idx, bundle):
        return {}
    try:
        return dict(Document.load(idx).frontmatter)
    except (OKFError, OSError, UnicodeDecodeError):
        return {}


def declared(bundle: Path) -> list[str]:
    raw = root_metadata(bundle).get(PROFILE_KEY)
    items = raw if isinstance(raw, list) else [raw]
    return [str(x) for x in items if x not in (None, "")]


def active(bundle: Path) -> tuple[list[Profile], list[str]]:
    """The bundle's profiles, and a problem for each that cannot be used.

    Bundles made before profiles existed declare none. They are all code.
    """
    out, problems = [], []
    for name in declared(bundle) or ["code"]:
        try:
            out.append(load(name, bundle))
        except OKFError as exc:
            problems.append(str(exc))
    return out, problems


def types_of(bundle: Path) -> dict[str, Type]:
    """Every type of the active profiles. Where two define one, their fields merge."""
    out: dict[str, Type] = {}
    for prof in active(bundle)[0]:
        for t in prof.types.values():
            have = out.get(t.name)
            out[t.name] = t if have is None else replace(
                have, body=have.body or t.body, dated=have.dated or t.dated,
                fields={**t.fields, **have.fields})
    return out


def display_types(bundle: Path) -> dict[str, Type]:
    """Active types first, then every other built-in, for order and colour only."""
    out = types_of(bundle)
    for name in available():
        for t in load(name).types.values():
            out.setdefault(t.name, replace(t, fields={}))
    return out


def resolve_repo(bundle: Path, explicit: str | None) -> tuple[Path | None, str]:
    """The repo a bundle describes, and a note when the recorded one is missing.

    Order: `--repo`; then `x-okf-repo` in the root `index.md`, relative to the
    bundle; then the working directory, but only for a bundle about code.
    """
    if explicit is not None:
        path = Path(explicit).resolve()
        if not path.is_dir():
            raise OKFError(f"--repo {explicit}: no such directory")
        return path, ""
    recorded = root_metadata(bundle).get(REPO_KEY)
    if recorded not in (None, ""):
        path = (Path(bundle).resolve() / str(recorded)).resolve()
        if path.is_dir():
            return path, ""
        return None, f"the repo this bundle records ({recorded}) is not on this machine; pass --repo"
    if any(p.scan for p in active(bundle)[0]):
        return Path(".").resolve(), ""
    return None, ""


# --------------------------------------------------------------------------
# Fields
# --------------------------------------------------------------------------


def field_problem(key: str, spec: dict[str, Any], value: Any) -> str:
    kind = spec["kind"]
    if kind == "choice" and value not in spec["values"]:
        return f"`{key}: {value}` must be one of {', '.join(map(str, spec['values']))}"
    if kind == "date" and not (isinstance(value, str) and is_valid_timestamp(value)):
        return f"`{key}: {value}` must be YYYY-MM-DD, or a date-time with an offset"
    if kind == "actor" and not ACTOR_RE.match(str(value)):
        return f"`{key}: {value}` must look like `human:name` or `team:name` (§7)"
    if kind == "actors":
        items = value if isinstance(value, list) else [value]
        if not all(ACTOR_RE.match(str(v)) for v in items):
            return f"`{key}` must be a list of names like `human:name` (§7)"
    if kind == "text" and not isinstance(value, str):
        return f"`{key}` must be text; quote it"
    return ""


def check_fields(t: Type | None, fm: dict[str, Any]) -> tuple[list[str], list[str]]:
    """`(wrong values, missing required fields)` for a concept of type `t`."""
    wrong: list[str] = []
    missing: list[str] = []
    for key, spec in (t.fields if t else {}).items():
        value = fm.get(key)
        if value in (None, "", []):
            if spec.get("required"):
                missing.append(f"a {t.name} needs `{key}`")
        else:
            why = field_problem(key, spec, value)
            if why:
                wrong.append(why)
    return wrong, missing


def is_closed(t: Type | None, fm: dict[str, Any]) -> bool:
    """Whether the work a concept tracks is over, so nobody needs a reminder."""
    state = fm.get(STATE_KEY)
    if state in (None, ""):
        return False
    spec = (t.fields if t else {}).get(STATE_KEY)
    return state in (spec["closed"] if spec and "closed" in spec else _USUALLY_CLOSED)


def shown(t: Type | None, fm: dict[str, Any]) -> list[str]:
    """Short `state: waiting` labels for index entries."""
    out = []
    for key, spec in (t.fields if t else {}).items():
        value = fm.get(key)
        if spec.get("show") and value not in (None, "", []):
            text = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
            if spec["kind"] in ("actor", "actors"):
                text = text.replace("human:", "")
            out.append(f"{key.replace('x-okf-', '', 1)}: {text}")
    return out
