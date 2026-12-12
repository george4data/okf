"""OKF v0.3 document model: frontmatter parsing, timestamps, trust tiers, staleness.

Dependency-light on purpose. Uses PyYAML when available, and falls back to a
small stdlib parser/serializer that covers the subset of YAML OKF frontmatter
uses (scalars, inline mappings, block mappings, block/inline sequences).
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:  # pragma: no cover - environment dependent
    import yaml as _yaml
except ImportError:  # pragma: no cover
    _yaml = None

OKF_VERSION = "0.3"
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
# Minimal YAML fallback (parse + dump)
# --------------------------------------------------------------------------

_INLINE_MAP = re.compile(r"^\{(.*)\}$", re.S)
_INLINE_SEQ = re.compile(r"^\[(.*)\]$", re.S)


def _coerce(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return ""
    if (s[0] == s[-1]) and s[0] in "\"'" and len(s) >= 2:
        inner = s[1:-1]
        if s[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        else:
            inner = inner.replace("''", "'")
        return inner
    m = _INLINE_MAP.match(s)
    if m:
        return _parse_inline_pairs(m.group(1))
    m = _INLINE_SEQ.match(s)
    if m:
        return [_coerce(p) for p in _split_top(m.group(1)) if p.strip()]
    low = s.lower()
    if low in ("true",):
        return True
    if low in ("false",):
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def _split_top(text: str) -> list[str]:
    """Split on commas that are not nested inside {}/[]/quotes."""
    out, buf, depth, quote = [], [], 0, ""
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in "{[":
            depth += 1
            buf.append(ch)
        elif ch in "}]":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf))
    return out


def _strip_inline_comment(text: str) -> str:
    quote = ""
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1].isspace()):
            return text[:i].rstrip()
    return text


def _parse_inline_pairs(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for part in _split_top(text):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        out[k.strip()] = _coerce(v)
    return out


def _fallback_parse(text: str) -> dict[str, Any]:
    """Parse the block-YAML subset OKF frontmatter uses."""
    lines = [
        _strip_inline_comment(ln)
        for ln in text.splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    root: dict[str, Any] = {}
    # stack of (indent, container, parent_dict, parent_key)
    stack: list[tuple[int, Any, dict[str, Any] | None, str | None]] = [(-1, root, None, None)]

    for line in lines:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            # A list item indented at the same level as its owning key belongs
            # to that key (common YAML style: `sources:\n- id: foo`).
            if stripped.startswith("- ") and indent == stack[-1][0] and isinstance(stack[-1][1], (list, dict)) and stack[-1][2] is not None:
                break
            stack.pop()
        top_indent, container, parent_dict, parent_key = stack[-1]

        if stripped.startswith("- "):
            item_text = stripped[2:].strip()
            if isinstance(container, dict) and not container and parent_dict is not None and parent_key is not None:
                new_list: list[Any] = []
                parent_dict[parent_key] = new_list
                stack[-1] = (top_indent, new_list, parent_dict, parent_key)
                container = new_list
            if not isinstance(container, list):
                continue
            if item_text.startswith("{") or ":" not in item_text:
                container.append(_coerce(item_text))
            else:
                item: dict[str, Any] = {}
                k, v = item_text.split(":", 1)
                item[k.strip()] = _coerce(v)
                container.append(item)
                stack.append((indent + 1, item, None, None))
            continue

        if ":" not in stripped:
            continue
        key, rest = stripped.split(":", 1)
        key, rest = key.strip(), rest.strip()
        if not isinstance(container, dict):
            continue
        if rest:
            container[key] = _coerce(rest)
        else:
            child: Any = {}
            container[key] = child
            stack.append((indent, child, container, key))
    return root


def _fallback_scalar(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val)
    if not s:
        return '""'
    needs_quote = (
        bool(_TIMESTAMP_LIKE_RE.match(s))
        or s.lower() in ("true", "false", "null", "yes", "no", "on", "off", "~")
        or bool(re.fullmatch(r"-?\d+(?:\.\d+)?", s))
        or any(ch in s for ch in (":", "#", "{", "}", "[", "]", ",", '"', "'", "\n"))
        or s[0] in ("-", "?", "*", "&", "!", "|", ">", "%", "@", "`", " ")
        or s[-1] == " "
    )
    if needs_quote:
        escaped = s.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return s


def _fallback_dump(data: Any, indent: int = 0) -> str:
    pad = " " * indent
    if isinstance(data, dict):
        lines: list[str] = []
        for k, v in data.items():
            if isinstance(v, dict):
                if (
                    len(v) <= 3
                    and all(x is None or isinstance(x, (str, int, float, bool)) for x in v.values())
                    and sum(len(str(kk)) + len(str(vv)) + 4 for kk, vv in v.items()) < 80
                ):
                    inner = ", ".join(f"{kk}: {_fallback_scalar(vv)}" for kk, vv in v.items())
                    lines.append(f"{pad}{k}: {{{inner}}}")
                else:
                    lines.append(f"{pad}{k}:")
                    lines.append(_fallback_dump(v, indent + 2))
            elif isinstance(v, list):
                if (
                    v
                    and all(isinstance(x, (str, int, float, bool)) for x in v)
                    and sum(len(str(x)) + 2 for x in v) < 76
                ):
                    inner = ", ".join(_fallback_scalar(x) for x in v)
                    lines.append(f"{pad}{k}: [{inner}]")
                elif not v:
                    lines.append(f"{pad}{k}: []")
                else:
                    lines.append(f"{pad}{k}:")
                    lines.append(_fallback_dump(v, indent + 2))
            else:
                lines.append(f"{pad}{k}: {_fallback_scalar(v)}")
        return "\n".join(lines)
    if isinstance(data, list):
        lines = []
        for item in data:
            if isinstance(item, dict):
                if (
                    len(item) <= 3
                    and all(x is None or isinstance(x, (str, int, float, bool)) for x in item.values())
                    and sum(len(str(kk)) + len(str(vv)) + 4 for kk, vv in item.items()) < 76
                ):
                    inner = ", ".join(f"{kk}: {_fallback_scalar(vv)}" for kk, vv in item.items())
                    lines.append(f"{pad}- {{{inner}}}")
                else:
                    first = True
                    for kk, vv in item.items():
                        prefix = f"{pad}- " if first else f"{pad}  "
                        first = False
                        if isinstance(vv, (dict, list)):
                            lines.append(f"{prefix}{kk}:")
                            lines.append(_fallback_dump(vv, indent + 4))
                        else:
                            lines.append(f"{prefix}{kk}: {_fallback_scalar(vv)}")
            else:
                lines.append(f"{pad}- {_fallback_scalar(item)}")
        return "\n".join(lines)
    return f"{pad}{_fallback_scalar(data)}"


if _yaml is not None:
    class _StrDateLoader(_yaml.SafeLoader):
        """SafeLoader that leaves timestamps as strings.

        YAML would otherwise turn `at: 2026-08-17T00:00:00Z` into a datetime,
        and re-serializing that yields `2026-08-17 00:00:00+00:00` — a
        different spelling of the same instant. Round-tripping a bundle would
        then rewrite every `generated`/`verified`/`last_modified` value it
        touched, churning git diffs for no semantic change.
        """

    _StrDateLoader.yaml_implicit_resolvers = {
        k: [(tag, regexp) for tag, regexp in v if tag != "tag:yaml.org,2002:timestamp"]
        for k, v in _yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    class _DupKeyLoader(_StrDateLoader):
        """Loader that records any duplicate YAML mapping keys (§4)."""

        def __init__(self, stream):
            super().__init__(stream)
            self.duplicate_keys: list[str] = []

    def _construct_mapping_check_dups(loader: _DupKeyLoader, node, deep: bool = False):
        mapping = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in mapping:
                loader.duplicate_keys.append(str(key))
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    _DupKeyLoader.add_constructor(
        _yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
        _construct_mapping_check_dups,
    )

    class _OKFDumper(_yaml.SafeDumper):
        """Emit the frontmatter style the spec's own examples use.

        Small all-scalar mappings stay inline — `generated: {by: …, at: "…"}` —
        while anything larger, such as a `sources` entry, goes block-style so
        it stays readable and diffs one field at a time.
        """

    def _represent_str(dumper, data):
        # OKF v0.3 §4/§5: quote RFC 3339 timestamps so every YAML parser reads
        # identical strings and diffs stay clean.
        if _TIMESTAMP_LIKE_RE.match(data):
            return dumper.represent_scalar("tag:yaml.org,2002:str", data, style='"')
        return dumper.represent_scalar("tag:yaml.org,2002:str", data)

    def _represent_dict(dumper, data):
        inline = (
            len(data) <= 3
            and all(v is None or isinstance(v, (str, int, float, bool))
                    for v in data.values())
            and sum(len(str(k)) + len(str(v)) + 4 for k, v in data.items()) < 80
        )
        return dumper.represent_mapping("tag:yaml.org,2002:map", data,
                                        flow_style=inline)

    def _represent_list(dumper, data):
        # `tags: [a, b, c]` and `receipt: [job_id, executed_sql]` read better
        # inline; a list of mappings never does.
        inline = (
            bool(data)
            and all(isinstance(v, (str, int, float, bool)) for v in data)
            and sum(len(str(v)) + 2 for v in data) < 76
        )
        return dumper.represent_sequence("tag:yaml.org,2002:seq", data,
                                         flow_style=inline)

    _OKFDumper.add_representer(str, _represent_str)
    _OKFDumper.add_representer(dict, _represent_dict)
    _OKFDumper.add_representer(list, _represent_list)


def parse_yaml(text: str) -> dict[str, Any]:
    if _yaml is not None:
        try:
            data = _yaml.load(text, Loader=_StrDateLoader)
        except Exception as exc:
            raise OKFError(str(exc)) from exc
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise OKFError("Frontmatter must be a YAML mapping")
        return data
    return _fallback_parse(text)


def find_duplicate_keys(text: str) -> list[str]:
    """Return any duplicate mapping keys in a YAML frontmatter block (§4)."""
    if _yaml is not None:
        loader = _DupKeyLoader(text)
        try:
            loader.get_single_data()
            return list(loader.duplicate_keys)
        except Exception:
            return []
        finally:
            loader.dispose()
    # Stdlib best-effort top-level duplicate check
    seen: set[str] = set()
    dups: list[str] = []
    for line in text.splitlines():
        if not line.strip() or line.startswith((" ", "\t", "#", "-")):
            continue
        if ":" in line:
            k = line.split(":", 1)[0].strip()
            if k in seen:
                dups.append(k)
            seen.add(k)
    return dups


def dump_yaml(data: dict[str, Any]) -> str:
    if _yaml is not None:
        return _yaml.dump(data, Dumper=_OKFDumper, sort_keys=False,
                          allow_unicode=True, default_flow_style=False,
                          width=100).rstrip()
    return _fallback_dump(data).rstrip()


# --------------------------------------------------------------------------
# Document
# --------------------------------------------------------------------------


def split_frontmatter(text: str) -> tuple[str | None, str]:
    """Return (raw_frontmatter_yaml_or_None, body).

    OKF v0.3 §4: frontmatter starts with a line that is exactly `---` and ends
    at the next line that is exactly `---`.
    """
    lines = text.splitlines()
    if not lines or lines[0] != DELIM:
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


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
