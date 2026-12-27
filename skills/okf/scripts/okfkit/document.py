"""OKF v0.3 document model: frontmatter parsing, timestamps, trust tiers, staleness.

Dependency-light on purpose. Reads with PyYAML when available, and otherwise
with the stdlib parser in `yamlsrc`, which raises on YAML it does not support
instead of guessing. All writes to existing files go through `Document.save`,
which edits only the values that changed (§4).
"""

from __future__ import annotations

import datetime as _dt
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

try:  # pragma: no cover - environment dependent
    import yaml as _yaml
except ImportError:  # pragma: no cover
    _yaml = None

from . import yamlsrc

OKF_VERSION = "0.3"
TOOL_ACTOR = "okf-skill/0.6"
DELIM = "---"
RESERVED = {"index.md", "log.md"}

# OKF v0.3 §4.1: `type` is the only always-required key on a concept.
REQUIRED_KEYS = ("type",)

KNOWN_STATUSES = frozenset({"draft", "stable", "deprecated"})

# Path-valued frontmatter fields that express a relationship to another
# concept or artifact (OKF v0.3 §6.2). The graph builder walks these.
PATH_FIELDS = ("computation", "superseded_by")
PATH_SUBFIELDS = {
    "executor": "resource",
    "attester": "resource",
}

_RFC3339_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_RFC3339_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?([Zz]|[+-]\d{2}:\d{2})$"
)
_TIMESTAMP_LIKE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})?)?$"
)


class OKFError(ValueError):
    pass


# --------------------------------------------------------------------------
# RFC 3339 Timestamps (OKF v0.3 §5)
# --------------------------------------------------------------------------


def parse_timestamp(raw: Any) -> _dt.datetime | None:
    """Parse an OKF v0.3 RFC 3339 date-time or full-date into a UTC datetime.

    Returns None when the value is absent or invalid (including a date-time
    lacking an explicit UTC offset, which §5 forbids).
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, _dt.datetime):
        if raw.tzinfo is None or raw.utcoffset() is None:
            return None
        return raw.astimezone(_dt.timezone.utc)
    if isinstance(raw, _dt.date):
        return _dt.datetime(raw.year, raw.month, raw.day, tzinfo=_dt.timezone.utc)
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None

    m_date = _RFC3339_DATE_RE.match(s)
    if m_date:
        try:
            y, mo, d = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
            return _dt.datetime(y, mo, d, tzinfo=_dt.timezone.utc)
        except ValueError:
            return None

    m_dt = _RFC3339_DATETIME_RE.match(s)
    if m_dt:
        try:
            y, mo, d = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
            hh, mm, ss = int(m_dt.group(4)), int(m_dt.group(5)), int(m_dt.group(6))
            frac = m_dt.group(7)
            us = int((frac[:6]).ljust(6, "0")) if frac else 0
            tz_raw = m_dt.group(8)
            if tz_raw in ("Z", "z"):
                tz = _dt.timezone.utc
            else:
                sign = 1 if tz_raw[0] == "+" else -1
                tzh, tzm = int(tz_raw[1:3]), int(tz_raw[4:6])
                if tzh > 23 or tzm > 59:
                    return None
                tz = _dt.timezone(sign * _dt.timedelta(hours=tzh, minutes=tzm))
            dt = _dt.datetime(y, mo, d, hh, mm, ss, us, tzinfo=tz)
            return dt.astimezone(_dt.timezone.utc)
        except ValueError:
            return None

    return None


def is_valid_timestamp(raw: Any) -> bool:
    return parse_timestamp(raw) is not None


def format_utc(dt: _dt.datetime) -> str:
    return dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# YAML (1.2 core schema, §4)
# --------------------------------------------------------------------------

if _yaml is not None:
    class _CoreLoader(_yaml.SafeLoader):
        """SafeLoader restricted to the YAML 1.2 core schema.

        PyYAML implements YAML 1.1, where `no` is false, `12:30` is 750 and
        `010` is 8. §4 requires the 1.2 core schema, where they are a string, a
        string and 10. Timestamps stay strings so that a round trip never
        respells an instant.
        """

        def __init__(self, stream):
            super().__init__(stream)
            self.duplicate_keys: list[str] = []

    _CoreLoader.yaml_implicit_resolvers = {}
    _CoreLoader.add_implicit_resolver("tag:yaml.org,2002:null", yamlsrc.NULL_RE, ["~", "n", "N", ""])
    _CoreLoader.add_implicit_resolver("tag:yaml.org,2002:bool", yamlsrc.BOOL_RE, list("tTfF"))
    _CoreLoader.add_implicit_resolver("tag:yaml.org,2002:int", yamlsrc.INT_RE, list("-+0123456789"))
    _CoreLoader.add_implicit_resolver("tag:yaml.org,2002:float", yamlsrc.FLOAT_RE, list("-+.0123456789"))
    _CoreLoader.add_constructor(
        "tag:yaml.org,2002:int", lambda ld, n: yamlsrc.to_int(ld.construct_scalar(n)))
    _CoreLoader.add_constructor(
        "tag:yaml.org,2002:float", lambda ld, n: yamlsrc.to_float(ld.construct_scalar(n)))

    def _construct_mapping(loader: _CoreLoader, node, deep: bool = False):
        mapping = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=True)
            if key in mapping:
                loader.duplicate_keys.append(str(key))
            mapping[key] = loader.construct_object(value_node, deep=True)
        return mapping

    _CoreLoader.add_constructor(_yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _load_yaml(text: str) -> tuple[Any, list[str]]:
    """Parse frontmatter. Returns `(data, duplicate keys)`."""
    text = text if text.endswith("\n") else text + "\n"
    try:
        if _yaml is None:
            node, dups = yamlsrc.parse(text)
            return node.py(), dups
        loader = _CoreLoader(text)
        try:
            return loader.get_single_data(), list(loader.duplicate_keys)
        finally:
            loader.dispose()
    except Exception as exc:
        raise OKFError(str(exc)) from exc


def parse_yaml(text: str) -> dict[str, Any]:
    data, _ = _load_yaml(text)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise OKFError("Frontmatter must be a YAML mapping")
    return data


def find_duplicate_keys(text: str) -> list[str]:
    """Return any duplicate mapping keys in a YAML frontmatter block (§4)."""
    try:
        return _load_yaml(text)[1]
    except OKFError:
        return []


def dump_yaml(data: dict[str, Any]) -> str:
    """Serialize a new frontmatter block. Edit existing files with `Document.save`."""
    return yamlsrc.dump(data)


def atomic_write(path: Path, text: str) -> None:
    """Replace a file in one step, so an interrupted run never leaves half of it."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        else:
            mask = os.umask(0)
            os.umask(mask)
            os.chmod(tmp, 0o666 & ~mask)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------
# Document
# --------------------------------------------------------------------------


def split_frontmatter(text: str) -> tuple[str | None, str]:
    """Return (raw_frontmatter_yaml_or_None, body).

    OKF v0.3 §4: frontmatter starts with a line that is exactly `---` and ends
    at the next line that is exactly `---`.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[0] != DELIM:
        return None, text
    end = None
    for i in range(1, len(lines)):
        if lines[i] == DELIM:
            end = i
            break
    if end is None:
        raise OKFError("Unterminated YAML frontmatter block")
    raw_fm = "\n".join(lines[1:end])
    body = "\n".join(lines[end + 1:])
    if body.startswith("\n"):
        body = body[1:]
    return raw_fm, body


def _split_raw(text: str) -> tuple[str, str, str] | None:
    """`(opening line, frontmatter, closing line + body)` as exact slices of `text`."""
    m = re.match(r"---\r?\n", text)
    if not m:
        return None
    close = re.compile(r"^---(?=\r?\n|\Z)", re.M).search(text, m.end())
    if not close:
        raise OKFError("Unterminated YAML frontmatter block")
    return text[:m.end()], text[m.end():close.start()], text[close.start():]


def edit_text(text: str, fm: dict[str, Any], body: str | None = None) -> str:
    """`text` with its frontmatter values set to `fm`, and optionally a new body.

    Values that did not change keep their exact source, and so does the body
    unless one is given (§4). Raises `OKFError` when that cannot be guaranteed.
    """
    parts = _split_raw(text)
    if parts is None:
        head, raw, tail = f"{DELIM}\n", "", f"{DELIM}\n\n{text}"
    else:
        head, raw, tail = parts
    crlf = "\r\n" in head
    src = raw.replace("\r\n", "\n")
    if raw and not yamlsrc.same(parse_yaml(src), fm):
        try:
            understood = yamlsrc.same(yamlsrc.load(src), parse_yaml(src))
        except yamlsrc.YamlError as exc:
            raise OKFError(f"cannot edit safely: {exc}") from exc
        if not understood:
            raise OKFError("cannot edit safely: ambiguous YAML in the frontmatter")
    try:
        new_raw = yamlsrc.patch(src, fm)
    except yamlsrc.YamlError as exc:
        raise OKFError(f"cannot edit safely: {exc}") from exc
    if new_raw and not new_raw.endswith("\n"):
        new_raw += "\n"
    if new_raw == src:
        new_raw = raw
    else:
        if not yamlsrc.same(parse_yaml(new_raw), fm):
            raise OKFError("cannot edit safely: the result would not read back the same")
        if crlf:
            new_raw = new_raw.replace("\n", "\r\n")
    if body is not None:
        body = body.replace("\r\n", "\n").lstrip("\n")
        tail = f"{DELIM}\n\n{body}" + ("" if body.endswith("\n") else "\n")
        if crlf:
            tail = tail.replace("\n", "\r\n")
    return head + new_raw + tail


@dataclass
class Document:
    frontmatter: dict[str, Any] = field(default_factory=dict)
    body: str = ""
    path: Path | None = None
    has_frontmatter: bool = False

    @classmethod
    def parse(cls, text: str, path: Path | None = None) -> "Document":
        raw_fm, body = split_frontmatter(text)
        if raw_fm is None:
            return cls(frontmatter={}, body=text, path=path, has_frontmatter=False)
        fm = parse_yaml(raw_fm)
        return cls(frontmatter=fm, body=body, path=path, has_frontmatter=True)

    @classmethod
    def load(cls, path: Path) -> "Document":
        return cls.parse(Path(path).read_text(encoding="utf-8"), path=Path(path))

    def is_concept(self) -> bool:
        """OKF v0.3 §3.2: a non-reserved .md with frontmatter and non-empty `type`."""
        t = self.frontmatter.get("type")
        return self.has_frontmatter and isinstance(t, str) and bool(t.strip())

    def serialize(self) -> str:
        body = self.body if self.body.endswith("\n") else self.body + "\n"
        if not self.frontmatter:
            return body
        return f"{DELIM}\n{dump_yaml(self.frontmatter)}\n{DELIM}\n\n{body}"

    def save(self, *, body_changed: bool = False) -> bool:
        """Write changes back to `path`. Returns False when nothing changed.

        Raises `OKFError`, and leaves the file alone, when the edit cannot be
        made without disturbing values that did not change.
        """
        if self.path is None:
            raise OKFError("document has no path")
        with open(self.path, encoding="utf-8", newline="") as fh:
            old = fh.read()
        new = edit_text(old, self.frontmatter, self.body if body_changed else None)
        if new == old:
            return False
        atomic_write(self.path, new)
        return True

    def validate(self) -> list[str]:
        return [f"missing required frontmatter key: {k}"
                for k in REQUIRED_KEYS if not str(self.frontmatter.get(k) or "").strip()]


# --------------------------------------------------------------------------
# Trust, lifecycle, consumer normalization (OKF v0.3 §5, §11.2)
# --------------------------------------------------------------------------


def normalize_tags(fm: dict[str, Any]) -> list[str]:
    """§11.2: scalar `tags` is one tag (never split on commas); empty/null ⇒ absent."""
    raw = fm.get("tags")
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        return [str(t) for t in raw if t is not None and str(t) != ""]
    return [str(raw)]


def normalize_verified(fm: dict[str, Any]) -> list[dict[str, Any]]:
    """§5.2 / §11.2: a bare `verified` mapping MUST be treated as a one-element list."""
    v = fm.get("verified")
    if isinstance(v, dict):
        return [v]
    if isinstance(v, list):
        return [e for e in v if isinstance(e, dict)]
    return []


def valid_verified(fm: dict[str, Any]) -> list[dict[str, Any]]:
    """§5.2: each verification event requires both `by` and a valid RFC 3339 `at`."""
    out: list[dict[str, Any]] = []
    for e in normalize_verified(fm):
        actor = e.get("by")
        if not isinstance(actor, str) or not actor.strip():
            continue
        if parse_timestamp(e.get("at")) is None:
            continue
        out.append(e)
    return out


def current_verified(fm: dict[str, Any]) -> list[dict[str, Any]]:
    """§5.3: a verification event is current when `at >= generated.at` (or no `generated`)."""
    events = valid_verified(fm)
    if not events:
        return []
    gen = fm.get("generated")
    if isinstance(gen, dict):
        raw_gen_at = gen.get("at")
        if raw_gen_at is not None and str(raw_gen_at).strip() != "":
            gen_at = parse_timestamp(raw_gen_at)
            if gen_at is None:
                # Malformed generated.at — cannot confirm any event is current.
                return []
            return [e for e in events if (parse_timestamp(e.get("at")) or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)) >= gen_at]
    return events


def normalize_sources(fm: dict[str, Any]) -> list[dict[str, Any]]:
    s = fm.get("sources")
    if isinstance(s, dict):
        return [s]
    if isinstance(s, list):
        return [e for e in s if isinstance(e, dict)]
    return []


REPO_SCHEME = "repo:"


def code_path(resource: Any) -> str | None:
    """The repo-relative path that a `sources[].resource` names, or None.

    Code is written `repo:src/auth/session.py#L40-L88`. §6 resolves a value
    without a scheme from the concept's own directory, so a bare
    `src/auth/session.py` names a file inside the bundle to every other OKF
    consumer. A URI scheme makes the value unambiguous and lets the bundle live
    outside the repo. Bare paths from older bundles are still read.
    """
    raw = str(resource or "").strip()
    if raw.startswith(REPO_SCHEME):
        raw = raw[len(REPO_SCHEME):]
        if raw.startswith("//"):
            return None
    elif re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", raw):
        return None
    path = unquote(raw.split("#", 1)[0].strip()).lstrip("/")
    return path or None


def normalize_parameters(fm: dict[str, Any]) -> list[dict[str, Any]]:
    p = fm.get("parameters")
    if isinstance(p, dict):
        return [p]
    if isinstance(p, list):
        return [e for e in p if isinstance(e, dict)]
    return []


def trust_tier(fm: dict[str, Any]) -> str:
    """§5.3: unverified < machine-confirmed < human-reviewed, from current events only."""
    events = current_verified(fm)
    if not events:
        return "unverified"
    for e in events:
        if str(e.get("by") or "").strip().startswith("human:"):
            return "human-reviewed"
    return "machine-confirmed"


def stale_state(fm: dict[str, Any], now: _dt.datetime | _dt.date | None = None) -> str:
    """§5.5 / §11.2: returns 'none' | 'fresh' | 'stale' | 'malformed'.

    An absent, null, or empty `stale_after` yields 'none'. A value that cannot
    be parsed as RFC 3339 yields 'malformed' and MUST NOT be treated as fresh.
    """
    raw = fm.get("stale_after")
    if raw is None or raw == "" or raw == []:
        return "none"
    cutoff = parse_timestamp(raw)
    if cutoff is None:
        return "malformed"
    if now is None:
        ref = _dt.datetime.now(_dt.timezone.utc)
    elif isinstance(now, _dt.datetime):
        ref = now.astimezone(_dt.timezone.utc) if now.tzinfo else now.replace(tzinfo=_dt.timezone.utc)
    else:
        ref = _dt.datetime(now.year, now.month, now.day, tzinfo=_dt.timezone.utc)
    return "stale" if ref >= cutoff else "fresh"


def is_stale(fm: dict[str, Any], today: _dt.date | _dt.datetime | None = None) -> bool:
    """§5.5: stale when now >= stale_after. Malformed values are never fresh."""
    return stale_state(fm, now=today) in ("stale", "malformed")


def status_of(fm: dict[str, Any]) -> str:
    """§5.4: absent/null/empty status ⇒ stable; unknown values preserved raw."""
    raw = fm.get("status")
    if raw is None:
        return "stable"
    s = str(raw).strip()
    return s if s else "stable"


def is_known_status(status: str) -> bool:
    return status in KNOWN_STATUSES


def is_current_status(fm: dict[str, Any]) -> bool:
    """§5.4: current knowledge includes draft and stable; excludes deprecated and unknown."""
    return status_of(fm) in ("draft", "stable")


# --------------------------------------------------------------------------
# Versioning & Bundle walking (OKF v0.3 §3.2, §8.1, §12.1)
# --------------------------------------------------------------------------


def is_within_root(path: Path, root: Path) -> bool:
    """§3.2 rule 5: do not follow symbolic links that resolve outside the bundle root."""
    try:
        resolved_root = Path(root).resolve()
        resolved_path = Path(path).resolve()
        resolved_path.relative_to(resolved_root)
        return True
    except (OSError, ValueError):
        return False


def bundle_okf_version(bundle_root: Path) -> str | None:
    """Read `okf_version` from bundle-root `index.md` frontmatter, if declared."""
    idx = Path(bundle_root) / "index.md"
    if not idx.exists() or not is_within_root(idx, bundle_root):
        return None
    try:
        doc = Document.load(idx)
    except (OKFError, OSError, UnicodeDecodeError):
        return None
    v = doc.frontmatter.get("okf_version")
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def version_tuple(version: str | None) -> tuple[int, ...] | None:
    if not version:
        return None
    parts = version.strip().split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def allows_v02_root_fallback(version: str | None) -> bool:
    """§6.2 / §12.1: bundle-root fallback for bare path fields only on <=0.2 or unversioned."""
    vt = version_tuple(version)
    return vt is None or vt <= (0, 2)


def concept_id(path: Path, root: Path) -> str:
    return "/".join(path.relative_to(root).with_suffix("").parts)


def iter_markdown_files(root: Path):
    """Yield every non-dot, in-root `.md` file under `root` (§3.2)."""
    root = Path(root)
    for md in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in md.relative_to(root).parts):
            continue
        if not is_within_root(md, root):
            continue
        yield md


def iter_concepts(root: Path):
    """Yield (concept_id, Document) for every concept doc in the bundle.

    OKF v0.3 §3.1 & §3.2:
    - Reserved filenames (index.md, log.md) are skipped.
    - Dot-paths and symlinks resolving outside the bundle root are skipped.
    - `.md` files without frontmatter or without a non-empty `type` are not
      concepts and are skipped.
    """
    root = Path(root)
    for md in iter_markdown_files(root):
        if md.name in RESERVED:
            continue
        try:
            doc = Document.load(md)
        except (OKFError, OSError, UnicodeDecodeError):
            continue
        if not doc.is_concept():
            continue
        yield concept_id(md, root), doc


def unparseable(root: Path) -> list[str]:
    """Files that `iter_concepts` leaves out because their frontmatter is broken."""
    root = Path(root)
    out = []
    for md in iter_markdown_files(root):
        if md.name not in RESERVED:
            try:
                Document.load(md)
            except (OKFError, OSError, UnicodeDecodeError):
                out.append(md.relative_to(root).as_posix())
    return sorted(out)


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
