"""Find claims that a reader cannot trace to a source (OKF v0.3 §5.1).

This checks that citations exist and connect. It cannot tell whether the cited
source supports the sentence. Only a reader can.
"""

from __future__ import annotations

import re
from typing import Any

from .document import normalize_sources

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[`~]*[ \t]*$|\Z)", re.M | re.S)
_INLINE_CODE_RE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)", re.S)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_DEF_RE = re.compile(r"^ {0,3}\[\^([^\]\s]+)\]:.*(?:\n(?: {4}|\t).*)*", re.M)
_REF_RE = re.compile(r"\[\^([^\]\s]+)\]")
_LINK_RE = re.compile(r"\[[^\]^][^\]]*\]\([^)]+\)")


def _blank(m: re.Match) -> str:
    """Remove text but keep its newlines, so line numbers stay right."""
    return "\n" * m.group().count("\n")


def _strip_code(body: str) -> str:
    body = _FENCE_RE.sub(_blank, body)
    body = _COMMENT_RE.sub(_blank, body)
    return _INLINE_CODE_RE.sub(lambda m: "`" + _blank(m) + "`", body)


def audit(fm: dict[str, Any], body: str) -> dict[str, Any]:
    text = _strip_code(body)
    defined = [m.group(1) for m in _DEF_RE.finditer(text)]
    prose = _DEF_RE.sub(_blank, text)
    cited = list(dict.fromkeys(_REF_RE.findall(prose)))
    ids = [str(s["id"]) for s in normalize_sources(fm) if s.get("id") not in (None, "")]

    uncited_lines: list[int] = []
    line = 1
    for block in re.split(r"(\n[ \t]*\n)", prose):
        s = block.strip()
        # A heading or a rule is not a claim. A link attributes to its target.
        words = "\n".join(ln for ln in s.splitlines() if not ln.lstrip().startswith("#"))
        if (len(re.findall(r"\w+", words)) >= 4
                and not _REF_RE.search(words) and not _LINK_RE.search(words)):
            lead = len(block) - len(block.lstrip())
            uncited_lines.append(line + block[:lead].count("\n"))
        line += block.count("\n")

    return {
        "cited": cited,
        "unknown": [c for c in cited if c not in ids],
        "undefined": [c for c in cited if c not in defined],
        "unused": [i for i in dict.fromkeys(ids) if i not in cited],
        "duplicate_ids": sorted({i for i in ids if ids.count(i) > 1}),
        "uncited_lines": uncited_lines,
    }


def warnings(fm: dict[str, Any], body: str) -> list[str]:
    a = audit(fm, body)
    out: list[str] = []
    has_sources = bool(normalize_sources(fm))
    by = str((fm.get("generated") or {}).get("by") or "") if isinstance(fm.get("generated"), dict) else ""
    if a["duplicate_ids"]:
        out.append(f"§5.1: duplicate source id(s) {', '.join(a['duplicate_ids'])}; attribution is ambiguous")
    if a["unknown"]:
        out.append(f"§5.1: footnote(s) {', '.join(a['unknown'])} match no sources[].id")
    if a["undefined"]:
        out.append(f"§5.1: footnote(s) {', '.join(a['undefined'])} have no `[^id]:` definition, so they do not render")
    if not has_sources:
        if a["uncited_lines"] and not by.startswith("human:"):
            out.append("§5.1: no sources; nothing in this concept can be traced")
        return out
    if a["unused"]:
        out.append(f"§5.1: source(s) {', '.join(a['unused'])} never cited in the body")
    if a["uncited_lines"]:
        shown = ", ".join(str(n) for n in a["uncited_lines"][:5])
        more = "" if len(a["uncited_lines"]) <= 5 else f" and {len(a['uncited_lines']) - 5} more"
        out.append(f"§5.1: passage(s) without a citation at body line {shown}{more}")
    return out
