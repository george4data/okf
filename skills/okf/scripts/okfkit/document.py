"""OKF v0.2 document model: frontmatter parsing, trust tiers, staleness.

Dependency-light on purpose. Uses PyYAML when available, and falls back to a
small parser that covers the subset of YAML OKF frontmatter actually uses
(scalars, inline mappings, block mappings, block/inline sequences).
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

DELIM = "---"
RESERVED = {"index.md", "log.md"}

# OKF v0.2 §11: `type` is the only always-required key.
REQUIRED_KEYS = ("type",)

# Path-valued frontmatter fields that express a relationship to another
# concept or artifact (OKF v0.2 §6.2). The graph builder walks these.
PATH_FIELDS = ("computation",)
PATH_SUBFIELDS = {
    "executor": "resource",
    "attester": "resource",
}


class OKFError(ValueError):
    pass


# --------------------------------------------------------------------------
# Minimal YAML fallback
# --------------------------------------------------------------------------

_INLINE_MAP = re.compile(r"^\{(.*)\}$", re.S)
_INLINE_SEQ = re.compile(r"^\[(.*)\]$", re.S)


def _coerce(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return ""
    if (s[0] == s[-1]) and s[0] in "\"'" and len(s) >= 2:
        return s[1:-1]
    m = _INLINE_MAP.match(s)
    if m:
        return _parse_inline_pairs(m.group(1))
    m = _INLINE_SEQ.match(s)
    if m:
        return [_coerce(p) for p in _split_top(m.group(1)) if p.strip()]
    low = s.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~", "none"):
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
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    root: dict[str, Any] = {}
    # stack of (indent, container)
    stack: list[tuple[int, Any]] = [(-1, root)]

    for line in lines:
        indent = len(line) - len(line.lstrip())
        stripped = line.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        container = stack[-1][1]

        if stripped.startswith("- "):
            item_text = stripped[2:].strip()
            if not isinstance(container, list):
                continue
            if item_text.startswith("{") or ":" not in item_text:
                container.append(_coerce(item_text))
            else:
                item: dict[str, Any] = {}
                k, v = item_text.split(":", 1)
                item[k.strip()] = _coerce(v)
                container.append(item)
                stack.append((indent, item))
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
            stack.append((indent, child))
            # A following "- " line converts this to a list.
            stack[-1] = (indent, child)
    return _promote_lists(root)


def _promote_lists(node: Any) -> Any:
    """Empty dicts created for keys whose children were `- ` items become lists."""
    if isinstance(node, dict):
        return {k: _promote_lists(v) for k, v in node.items()}
    return node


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

    class _OKFDumper(_yaml.SafeDumper):
        """Emit the frontmatter style the spec's own examples use.

        Small all-scalar mappings stay inline — `generated: {by: …, at: …}` —
        while anything larger, such as a `sources` entry, goes block-style so
        it stays readable and diffs one field at a time.
        """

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

    _OKFDumper.add_representer(dict, _represent_dict)
    _OKFDumper.add_representer(list, _represent_list)


def parse_yaml(text: str) -> dict[str, Any]:
    if _yaml is not None:
        data = _yaml.load(text, Loader=_StrDateLoader) or {}
        if not isinstance(data, dict):
            raise OKFError("Frontmatter must be a YAML mapping")
        return data
    return _fallback_parse(text)


def dump_yaml(data: dict[str, Any]) -> str:
    if _yaml is not None:
        return _yaml.dump(data, Dumper=_OKFDumper, sort_keys=False,
                          allow_unicode=True, default_flow_style=False,
                          width=100).rstrip()
    raise OKFError("Writing frontmatter requires PyYAML (pip install pyyaml)")


# --------------------------------------------------------------------------
# Document
# --------------------------------------------------------------------------


@dataclass
class Document:
    frontmatter: dict[str, Any] = field(default_factory=dict)
    body: str = ""
    path: Path | None = None

    @classmethod
    def parse(cls, text: str, path: Path | None = None) -> "Document":
        lines = text.splitlines()
        if not lines or lines[0].strip() != DELIM:
            return cls(frontmatter={}, body=text, path=path)
        end = None
        for i in range(1, len(lines)):
            if lines[i].strip() == DELIM:
                end = i
                break
        if end is None:
            raise OKFError("Unterminated YAML frontmatter block")
        fm = parse_yaml("\n".join(lines[1:end]))
        body = "\n".join(lines[end + 1:])
        if body.startswith("\n"):
            body = body[1:]
        return cls(frontmatter=fm, body=body, path=path)

    @classmethod
    def load(cls, path: Path) -> "Document":
        return cls.parse(Path(path).read_text(encoding="utf-8"), path=Path(path))

    def serialize(self) -> str:
        body = self.body if self.body.endswith("\n") else self.body + "\n"
        if not self.frontmatter:
            return body
        return f"{DELIM}\n{dump_yaml(self.frontmatter)}\n{DELIM}\n\n{body}"

    def validate(self) -> list[str]:
        return [f"missing required frontmatter key: {k}"
                for k in REQUIRED_KEYS if not self.frontmatter.get(k)]


# --------------------------------------------------------------------------
# Trust, lifecycle (OKF v0.2 §5)
# --------------------------------------------------------------------------


def normalize_verified(fm: dict[str, Any]) -> list[dict[str, Any]]:
    """§5.2: a bare `verified` mapping MUST be treated as a one-element list."""
    v = fm.get("verified")
    if isinstance(v, dict):
        return [v]
    if isinstance(v, list):
        return [e for e in v if isinstance(e, dict)]
    return []


def normalize_sources(fm: dict[str, Any]) -> list[dict[str, Any]]:
    s = fm.get("sources")
    if isinstance(s, dict):
        return [s]
    if isinstance(s, list):
        return [e for e in s if isinstance(e, dict)]
    return []


def trust_tier(fm: dict[str, Any]) -> str:
    """§5.3: unverified < machine-confirmed < human-reviewed."""
    events = normalize_verified(fm)
    if not events:
        return "unverified"
    for e in events:
        if str(e.get("by") or "").startswith("human:"):
            return "human-reviewed"
    return "machine-confirmed"


def is_stale(fm: dict[str, Any], today: _dt.date | None = None) -> bool:
    """§5.5: stale when today >= stale_after."""
    raw = fm.get("stale_after")
    if not raw:
        return False
    if isinstance(raw, _dt.date):
        cutoff = raw
    else:
        try:
            cutoff = _dt.date.fromisoformat(str(raw)[:10])
        except ValueError:
            return False
    return (today or _dt.date.today()) >= cutoff


def status_of(fm: dict[str, Any]) -> str:
    """§5.4: absent status ⇒ stable."""
    return str(fm.get("status") or "stable")


# --------------------------------------------------------------------------
# Bundle walking
# --------------------------------------------------------------------------


def concept_id(path: Path, root: Path) -> str:
    return "/".join(path.relative_to(root).with_suffix("").parts)


def iter_concepts(root: Path):
    """Yield (concept_id, Document) for every concept doc in the bundle.

    Reserved filenames (index.md, log.md) are skipped — §3.1 says they are not
    concept documents, so they must not appear as graph nodes.
    """
    root = Path(root)
    for md in sorted(root.rglob("*.md")):
        if md.name in RESERVED:
            continue
        if any(part.startswith(".") for part in md.relative_to(root).parts):
            continue
        try:
            doc = Document.load(md)
        except (OKFError, UnicodeDecodeError):
            continue
        yield concept_id(md, root), doc


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
