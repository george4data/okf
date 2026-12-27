"""Source-preserving YAML for OKF frontmatter. Standard library only.

Two jobs:

1. `load()` parses the block/flow YAML that frontmatter uses, with YAML 1.2
   core-schema scalars (OKF v0.3 §4). It raises `YamlError` on anything it does
   not understand. It never guesses, because a guess that is later written back
   to disk is silent data loss.

2. `patch()` rewrites only the values that changed. §4: "A producer that
   modifies an existing file SHOULD NOT re-serialize values that it did not
   change." Comments, quoting, block scalars and key order all survive. Every
   patch is parsed again and compared with the requested result, so an edit that
   cannot be made safely raises instead of being written.

Timestamps stay strings, so a round trip never respells an instant.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any


class YamlError(ValueError):
    pass


# --------------------------------------------------------------------------
# YAML 1.2 core schema
# --------------------------------------------------------------------------

NULL_RE = re.compile(r"^(?:~|null|Null|NULL|)$")
BOOL_RE = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")
INT_RE = re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$")
FLOAT_RE = re.compile(
    r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?"
    r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"
)
# Plain words that YAML 1.1 parsers read as booleans. We read them as strings,
# and quote them on output so that every parser agrees.
_YAML11_BOOL = {"yes", "no", "on", "off", "y", "n"}
_TIMESTAMP_LIKE_RE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}(?:[Tt ].*)?$")


def to_int(s: str) -> int:
    if s.startswith("0o"):
        return int(s[2:], 8)
    if s.startswith("0x"):
        return int(s[2:], 16)
    return int(s, 10)


def to_float(s: str) -> float:
    low = s.lower()
    if low.endswith(".inf"):
        return float("-inf") if low.startswith("-") else float("inf")
    if low == ".nan":
        return float("nan")
    return float(s)


def resolve_plain(s: str) -> Any:
    if NULL_RE.match(s):
        return None
    if BOOL_RE.match(s):
        return s.lower() == "true"
    if INT_RE.match(s):
        return to_int(s)
    if FLOAT_RE.match(s):
        return to_float(s)
    return s


def same(a: Any, b: Any) -> bool:
    """Deep equality that does not confuse `1`, `1.0` and `true`."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if type(a) is not type(b):
        return False
    return a == b or (a != a and b != b)


# --------------------------------------------------------------------------
# Nodes: values plus the source span they came from
# --------------------------------------------------------------------------


@dataclass
class Node:
    kind: str                      # "scalar" | "map" | "seq"
    start: int                     # offset of the value's first character
    end: int                       # offset just past the value's last character
    value: Any = None              # scalars only
    flow: bool = False
    block_scalar: bool = False
    col: int = 0                   # column of the keys / dashes, block nodes only
    entries: list["Entry"] = field(default_factory=list)

    def py(self) -> Any:
        if self.kind == "map":
            return {e.key: e.node.py() for e in self.entries}
        if self.kind == "seq":
            return [e.node.py() for e in self.entries]
        return self.value


@dataclass
class Entry:
    node: Node
    start: int                     # offset of the key or the dash
    after: int                     # offset just past the `:` or the dash
    key: Any = None


_ESCAPES = {
    "0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n",
    "v": "\v", "f": "\f", "r": "\r", "e": "\x1b", " ": " ", '"': '"',
    "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}
_HEX = {"x": 2, "u": 4, "U": 8}


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.lines = text.split("\n")
        self.offs: list[int] = []
        off = 0
        for ln in self.lines:
            self.offs.append(off)
            off += len(ln) + 1
        self.duplicates: list[str] = []

    # -- helpers -----------------------------------------------------------

    def fail(self, i: int, why: str) -> YamlError:
        return YamlError(f"frontmatter line {i + 1}: {why}")

    def line_at(self, off: int) -> int:
        lo, hi = 0, len(self.offs) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.offs[mid] <= off:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def next_content(self, i: int) -> int | None:
        """First line at or after `i` that is neither blank nor a comment."""
        while i < len(self.lines):
            s = self.lines[i].strip()
            if s and not s.startswith("#"):
                return i
            i += 1
        return None

    def indent(self, i: int) -> int:
        ln = self.lines[i]
        n = len(ln) - len(ln.lstrip(" "))
        if ln[n:n + 1] == "\t":
            raise self.fail(i, "tab used for indentation")
        return n

    def expect_line_end(self, off: int) -> int:
        """Only whitespace or a comment may follow. Returns the next line index."""
        i = self.line_at(off)
        rest = self.lines[i][off - self.offs[i]:]
        if rest.strip() and not re.match(r"^\s+#", rest):
            raise self.fail(i, f"unexpected text after value: {rest.strip()[:40]!r}")
        return i + 1

    # -- entry point -------------------------------------------------------

    def parse(self) -> Node:
        i = self.next_content(0)
        if i is None:
            return Node("map", 0, 0, col=0)
        col = self.indent(i)
        if self.lines[i][col] == "{":
            node, nxt = self.inline(i, col, -1)
        else:
            node, nxt = self.block(i, col, -1)
        j = self.next_content(nxt)
        if j is not None:
            raise self.fail(j, "unexpected content (check the indentation)")
        return node

    # -- block collections -------------------------------------------------

    @staticmethod
    def is_dash(s: str) -> bool:
        return s == "-" or s.startswith("- ")

    def split_key(self, i: int, col: int) -> tuple[Any, int] | None:
        """`(key, column just past the colon)` when a mapping key starts here."""
        ln = self.lines[i]
        c = ln[col:col + 1]
        if c in ('"', "'"):
            try:
                val, end = self.quoted(self.offs[i] + col)
            except YamlError:
                return None
            if self.line_at(end) != i:
                return None
            m = re.match(r"\s*:(?=\s|$)", ln[end - self.offs[i]:])
            return (val, end - self.offs[i] + m.end()) if m else None
        if c in ("[", "{", "#", "|", ">", "&", "*", "!", "%", "@", "`"):
            return None
        for m in re.finditer(r":(?=\s|$)|\s#", ln[col:]):
            if m.group().strip() == "#":
                return None
            return resolve_plain(ln[col:col + m.start()].strip()), col + m.end()
        return None

    def block(self, i: int, col: int, parent: int) -> tuple[Node, int]:
        s = self.lines[i][col:]
        if self.is_dash(s):
            return self.seq(i, col)
        if s.startswith("? ") or s == "?":
            raise self.fail(i, "complex mapping keys are not supported")
        if self.split_key(i, col) is not None:
            return self.map(i, col)
        return self.inline(i, col, parent)

    def map(self, i: int, col: int) -> tuple[Node, int]:
        node = Node("map", self.offs[i] + col, self.offs[i] + col, col=col)
        seen: set[Any] = set()
        cur: int | None = i
        first = True
        while cur is not None:
            if not first:
                ind = self.indent(cur)
                if ind < col:
                    break
                if ind > col:
                    raise self.fail(cur, "unexpected indentation")
            hit = self.split_key(cur, col)
            if hit is None:
                if not first and self.is_dash(self.lines[cur][col:]):
                    break
                raise self.fail(cur, "expected `key: value`")
            first = False
            key, vcol = hit
            if key in seen:
                self.duplicates.append(str(key))
            seen.add(key)
            child, nxt = self.after_indicator(cur, vcol, col, seq_same_indent=True)
            node.entries.append(Entry(child, self.offs[cur] + col, self.offs[cur] + vcol, key))
            node.end = child.end
            cur = self.next_content(nxt)
        return node, len(self.lines) if cur is None else cur

    def seq(self, i: int, col: int) -> tuple[Node, int]:
        node = Node("seq", self.offs[i] + col, self.offs[i] + col, col=col)
        cur: int | None = i
        first = True
        while cur is not None:
            if not first:
                ind = self.indent(cur)
                if ind < col:
                    break
                if ind > col:
                    raise self.fail(cur, "unexpected indentation")
            if not self.is_dash(self.lines[cur][col:]):
                break
            first = False
            child, nxt = self.after_indicator(cur, col + 1, col, compact=True)
            node.entries.append(Entry(child, self.offs[cur] + col, self.offs[cur] + col + 1))
            node.end = child.end
            cur = self.next_content(nxt)
        return node, len(self.lines) if cur is None else cur

    def after_indicator(self, i: int, vcol: int, col: int, *,
                        compact: bool = False,
                        seq_same_indent: bool = False) -> tuple[Node, int]:
        """The value after a `:` or a `-`."""
        rest = self.lines[i][vcol:]
        stripped = rest.lstrip()
        if stripped and not stripped.startswith("#"):
            c = vcol + len(rest) - len(stripped)
            if compact:
                return self.block(i, c, col)
            if self.is_dash(stripped):
                raise self.fail(i, "a list must start on its own line")
            return self.inline(i, c, col)
        empty = Node("scalar", self.offs[i] + vcol, self.offs[i] + vcol)
        j = self.next_content(i + 1)
        if j is None:
            return empty, i + 1
        ind = self.indent(j)
        if ind > col:
            return self.block(j, ind, col)
        if seq_same_indent and ind == col and self.is_dash(self.lines[j][ind:]):
            return self.seq(j, ind)
        return empty, i + 1

    # -- scalars and flow --------------------------------------------------

    def inline(self, i: int, c: int, parent: int) -> tuple[Node, int]:
        ch = self.lines[i][c]
        off = self.offs[i] + c
        if ch in "|>":
            return self.block_scalar(i, c, parent)
        if ch in "&*!":
            raise self.fail(i, "anchors, aliases and tags are not supported")
        if ch in "@`%":
            raise self.fail(i, f"a plain value cannot start with {ch!r}; quote it")
        if ch in "{[":
            node, end = self.flow(off)
            return node, self.expect_line_end(end)
        if ch in "\"'":
            val, end = self.quoted(off)
            return Node("scalar", off, end, val), self.expect_line_end(end)
        return self.plain(i, c, parent)

    def plain(self, i: int, c: int, parent: int) -> tuple[Node, int]:
        def clean(s: str, ln: int) -> tuple[str, bool]:
            m = re.search(r"\s#", s)
            commented = m is not None
            s = (s[:m.start()] if m else s).rstrip()
            if re.search(r":(?=\s|$)", s):
                raise self.fail(ln, "`: ` inside an unquoted value; quote the value")
            return s, commented

        first, commented = clean(self.lines[i][c:], i)
        parts, end = [first], self.offs[i] + c + len(first)
        j, blanks = i + 1, 0
        while not commented and j < len(self.lines):
            s = self.lines[j].strip()
            if not s:
                blanks += 1
                j += 1
                continue
            if s.startswith("#") or self.indent(j) <= parent:
                break
            ind = self.indent(j)
            txt, commented = clean(self.lines[j][ind:], j)
            parts.append("\n" * blanks if blanks else " ")
            parts.append(txt)
            end = self.offs[j] + ind + len(txt)
            blanks = 0
            j += 1
        val = "".join(parts)
        multi = len(parts) > 1
        node = Node("scalar", self.offs[i] + c, end, val if multi else resolve_plain(val))
        return node, self.line_at(end) + 1

    def block_scalar(self, i: int, c: int, parent: int) -> tuple[Node, int]:
        m = re.match(r"^([|>])([-+]?)([1-9]?)([-+]?)\s*(?:\s#.*)?$", self.lines[i][c:])
        if not m or (m.group(2) and m.group(4)):
            raise self.fail(i, "malformed block scalar header")
        style, chomp = m.group(1), m.group(2) or m.group(4)
        base = max(parent, 0)
        want = base + int(m.group(3)) if m.group(3) else None
        rows: list[str] = []
        j, last = i + 1, i
        while j < len(self.lines):
            ln = self.lines[j]
            if not ln.strip(" "):
                rows.append(ln[want:] if want is not None else "")
                j += 1
                continue
            ind = len(ln) - len(ln.lstrip(" "))
            if want is None:
                if ind <= parent:
                    break
                want = ind
            if ind < want:
                break
            rows.append(ln[want:])
            last = j
            j += 1
        body, trail = list(rows), 0
        while body and not body[-1]:
            body.pop()
            trail += 1
        # `lines` has one artificial empty string after a final newline.
        if j == len(self.lines) and trail and self.text.endswith("\n"):
            trail -= 1
        text = "\n".join(body) if style == "|" else self._fold(body)
        if chomp == "+":
            text += "\n" * (trail + (1 if body else 0))
            last += trail
        elif chomp != "-" and body:
            text += "\n"
        end = self.offs[last] + len(self.lines[last])
        return Node("scalar", self.offs[i] + c, end, text, block_scalar=True), j

    @staticmethod
    def _fold(rows: list[str]) -> str:
        out, prev_more, blanks, started = "", False, 0, False
        for r in rows:
            if not r:
                blanks += 1
                continue
            more = r[0] in " \t"
            if not started:
                out += "\n" * blanks
            elif more or prev_more:
                out += "\n" * (blanks + 1)
            else:
                out += "\n" * blanks if blanks else " "
            out += r
            prev_more, blanks, started = more, 0, True
        return out

    def quoted(self, off: int) -> tuple[str, int]:
        q, t = self.text[off], self.text
        i, buf = off + 1, []
        while i < len(t):
            c = t[i]
            if c == q:
                if q == "'" and t[i + 1:i + 2] == "'":
                    buf.append("'")
                    i += 2
                    continue
                return "".join(buf), i + 1
            if c == "\\" and q == '"':
                e = t[i + 1:i + 2]
                if e in _HEX:
                    digits = t[i + 2:i + 2 + _HEX[e]]
                    try:
                        code = int(digits, 16)
                    except ValueError:
                        raise self.fail(self.line_at(i), "bad escape in quoted value") from None
                    i += 2 + _HEX[e]
                    # JSON writes astral characters as surrogate pairs.
                    if 0xD800 <= code < 0xDC00 and t[i:i + 2] == "\\u":
                        low = int(t[i + 2:i + 6], 16)
                        code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                        i += 6
                    buf.append(chr(code))
                elif e == "\n":
                    i += 2
                    while t[i:i + 1] in (" ", "\t"):
                        i += 1
                elif e and e in _ESCAPES:
                    buf.append(_ESCAPES[e])
                    i += 2
                else:
                    raise self.fail(self.line_at(i), "bad escape in quoted value")
                continue
            if c == "\n":
                while buf and buf[-1] in (" ", "\t"):
                    buf.pop()
                n = 0
                while i < len(t) and t[i] in " \t\n":
                    n += t[i] == "\n"
                    i += 1
                buf.append(" " if n == 1 else "\n" * (n - 1))
                continue
            buf.append(c)
            i += 1
        raise self.fail(self.line_at(off), "unterminated quoted value")

    def _flow_ws(self, i: int) -> int:
        t = self.text
        while i < len(t):
            if t[i] in " \t\n":
                i += 1
            elif t[i] == "#" and t[i - 1] in " \t\n":
                while i < len(t) and t[i] != "\n":
                    i += 1
            else:
                break
        return i

    def flow(self, off: int) -> tuple[Node, int]:
        t = self.text
        start = off
        bad = lambda why: self.fail(self.line_at(min(off, len(t) - 1)), why)  # noqa: E731
        c = t[off:off + 1]
        if c in ("{", "["):
            is_map = c == "{"
            close = "}" if is_map else "]"
            node = Node("map" if is_map else "seq", start, start, flow=True)
            seen: set[Any] = set()
            off = self._flow_ws(off + 1)
            while True:
                if off >= len(t):
                    raise self.fail(self.line_at(start), f"unterminated {c!r}")
                if t[off] == close:
                    node.end = off + 1
                    return node, off + 1
                item_start = off
                item, off = self.flow(off)
                off = self._flow_ws(off)
                colon = t[off:off + 1] == ":"
                if is_map:
                    if item.kind != "scalar":
                        raise bad("complex mapping keys are not supported")
                    after = off
                    child = Node("scalar", off, off)
                    if colon:
                        after = off + 1
                        off = self._flow_ws(off + 1)
                        child = Node("scalar", after, after)
                        if t[off:off + 1] not in (",", close):
                            child, off = self.flow(off)
                            off = self._flow_ws(off)
                    if item.value in seen:
                        self.duplicates.append(str(item.value))
                    seen.add(item.value)
                    node.entries.append(Entry(child, item_start, after, item.value))
                else:
                    if colon:
                        raise bad("`key: value` directly inside a list; wrap it in { }")
                    node.entries.append(Entry(item, item_start, item_start))
                nxt = t[off:off + 1]
                if nxt == ",":
                    off = self._flow_ws(off + 1)
                elif nxt != close:
                    raise bad("expected `,` or a closing bracket")
        if c in ('"', "'"):
            val, end = self.quoted(off)
            return Node("scalar", off, end, val), end
        if not c or c in ",]}:" and not re.match(r":[^\s,\[\]{}]", t[off:off + 2]):
            raise bad("empty value")
        if c in "&*!|>@`%":
            raise bad(f"unsupported {c!r} in an inline collection; quote the value")
        i = off
        parts: list[str] = []
        while True:
            j = i
            while j < len(t):
                ch = t[j]
                if ch in ",[]{}\n":
                    break
                if ch == ":" and (j + 1 >= len(t) or t[j + 1] in " \t\n,[]{}"):
                    break
                if ch == "#" and t[j - 1] in " \t":
                    break
                j += 1
            raw = t[i:j].rstrip()
            parts.append(raw)
            end = i + len(raw)
            if t[j:j + 1] != "\n":
                break
            # A plain value may continue on the next line, folded to a space.
            k = j
            while t[k:k + 1] and t[k] in " \t\n":
                k += 1
            if not t[k:k + 1] or t[k] in ",[]{}:#":
                break
            breaks = t.count("\n", j, k)
            parts.append(" " if breaks == 1 else "\n" * (breaks - 1))
            i = k
        val = "".join(parts)
        return Node("scalar", off, end, val if len(parts) > 1 else resolve_plain(val)), j


def parse(text: str) -> tuple[Node, list[str]]:
    """Parse frontmatter text. Returns `(root node, duplicate keys)`."""
    p = _Parser(text)
    return p.parse(), p.duplicates


def load(text: str) -> Any:
    return parse(text)[0].py()


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def scalar(val: Any, *, flow: bool = False) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, float):
        if val != val:
            return ".nan"
        if val in (float("inf"), float("-inf")):
            return ".inf" if val > 0 else "-.inf"
        return repr(val)
    if isinstance(val, int):
        return str(val)
    s = str(val)
    plain_ok = (
        s
        and s == s.strip()
        and isinstance(resolve_plain(s), str)
        and s.lower() not in _YAML11_BOOL
        and not _TIMESTAMP_LIKE_RE.match(s)
        and not re.match(r"^[-+]?[0-9][0-9_,.:]*$", s)       # 12:30, 1_000 in YAML 1.1
        and s[0] not in "-?:,[]{}#&*!|>'\"%@`="
        and not re.search(r":(?:\s|$)|\s#", s)
        and not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ufeff]", s)
        and not (flow and re.search(r"[,\[\]{}:]", s))
    )
    if plain_ok:
        return s
    # JSON strings are valid YAML double-quoted scalars.
    out = json.dumps(s, ensure_ascii=False)
    return re.sub(r"[\x7f-\x9f\u2028\u2029\ufeff]", lambda m: f"\\u{ord(m.group()):04x}", out)


def _is_scalar(v: Any) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _flow(v: Any) -> str:
    if isinstance(v, dict):
        if not v:
            return "{}"
        return "{ " + ", ".join(f"{scalar(k, flow=True)}: {_flow(x)}" for k, x in v.items()) + " }"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_flow(x) for x in v) + "]"
    return scalar(v, flow=True)


def _short(v: Any) -> bool:
    """Small and scalar-only, so it reads best on one line, as in the spec."""
    if isinstance(v, dict):
        return not v or (len(v) <= 3 and all(map(_is_scalar, v.values())) and len(_flow(v)) < 90)
    if isinstance(v, list):
        return not v or (all(map(_is_scalar, v)) and len(_flow(v)) < 90)
    return True


def _render_map(d: dict[Any, Any], col: int) -> str:
    """Lines joined by newlines. The first line has no indentation."""
    pad = "\n" + " " * col
    return pad.join(f"{scalar(k)}:{_render_value(v, col)}" for k, v in d.items())


def _render_seq(items: list[Any], col: int) -> str:
    pad = "\n" + " " * col
    out = []
    for v in items:
        if isinstance(v, dict) and not (_short(v) and "resource" not in v):
            out.append("- " + _render_map(v, col + 2))
        else:
            out.append("- " + (_flow(v) if not _is_scalar(v) else scalar(v)))
    return pad.join(out)


def _render_value(v: Any, col: int) -> str:
    """What follows `key:` for a key that sits at column `col`."""
    if _is_scalar(v):
        return " " + scalar(v)
    if _short(v):
        return " " + _flow(v)
    pad = "\n" + " " * (col + 2)
    return pad + (_render_map(v, col + 2) if isinstance(v, dict) else _render_seq(v, col + 2))


def dump(data: dict[str, Any]) -> str:
    return _render_map(data, 0) if data else ""


# --------------------------------------------------------------------------
# Patching
# --------------------------------------------------------------------------


def _line_start(text: str, off: int) -> int:
    return text.rfind("\n", 0, off) + 1


def _line_end(text: str, off: int) -> int:
    """Offset of the newline that ends the line `off` is on."""
    n = text.find("\n", off)
    return len(text) if n < 0 else n


class _Patcher:
    def __init__(self, text: str):
        self.text = text
        self.edits: list[tuple[int, int, str]] = []

    def replace(self, start: int, end: int, new: str) -> None:
        self.edits.append((start, end, new))

    def apply(self) -> str:
        # Back to front. Where two insertions share an offset, the one recorded
        # first is the more deeply nested, so it has to end up first in the text.
        out = self.text
        order = sorted(enumerate(self.edits), key=lambda e: (e[1][0], e[1][1], e[0]), reverse=True)
        for _, (start, end, new) in order:
            out = out[:start] + new + out[end:]
        return out

    def drop(self, entry: Entry) -> None:
        """Remove an entry's lines, taking the newline before them if there is one."""
        ls, le = _line_start(self.text, entry.start), _line_end(self.text, entry.node.end)
        if ls:
            self.replace(ls - 1, le, "")
        else:
            self.replace(0, min(le + 1, len(self.text)), "")

    def value(self, entry: Entry, new: Any, col: int, in_flow: bool) -> None:
        node = entry.node
        if same(node.py(), new):
            return
        if node.kind == "map" and isinstance(new, dict) and new and self.map(node, new):
            return
        if node.kind == "seq" and isinstance(new, list) and new and self.seq(node, new):
            return
        if in_flow:
            lead = " " if node.start == entry.after and entry.key is not None else ""
            self.replace(node.start, node.end, lead + _flow(new))
            return
        if node.kind == "scalar" and not node.block_scalar and _is_scalar(new):
            lead = " " if node.start == entry.after else ""
            self.replace(node.start, node.end, lead + scalar(new))
            return
        self.replace(entry.after, node.end, _render_value(new, col))

    def map(self, node: Node, new: dict[Any, Any]) -> bool:
        old_keys = [e.key for e in node.entries]
        if len(set(map(repr, old_keys))) != len(old_keys):
            raise YamlError("duplicate keys; fix them before editing")
        added = [k for k in new if k not in old_keys]
        removed = [e for e in node.entries if e.key not in new]
        if node.flow:
            if added or removed:
                return False
            for e in node.entries:
                self.value(e, new[e.key], 0, True)
            return True
        if len(removed) == len(node.entries):
            return False
        for e in removed:
            ls = _line_start(self.text, e.start)
            if self.text[ls:e.start].strip():
                return False                       # shares its line with a `- `
            self.drop(e)
        for e in node.entries:
            if e.key in new:
                self.value(e, new[e.key], node.col, False)
        # New keys go after the key that precedes them in `new`.
        kept = {repr(e.key): e for e in node.entries if e.key in new}
        anchor: Entry | None = None
        pending: dict[int, list[str]] = {}
        spots: dict[int, Entry] = {}
        for k in new:
            if repr(k) in kept:
                anchor = kept[repr(k)]
                continue
            tgt = anchor or next(iter(kept.values()))
            spots[id(tgt)] = tgt
            pending.setdefault(id(tgt), []).append(f"{scalar(k)}:{_render_value(new[k], node.col)}")
        pad = "\n" + " " * node.col
        for key, chunks in pending.items():
            at = _line_end(self.text, spots[key].node.end)
            self.replace(at, at, "".join(pad + c for c in chunks))
        return True

    def seq(self, node: Node, new: list[Any]) -> bool:
        if node.flow:
            if len(new) != len(node.entries):
                return False
            for e, v in zip(node.entries, new):
                self.value(e, v, 0, True)
            return True
        n = min(len(new), len(node.entries))
        for e, v in zip(node.entries[:n], new[:n]):
            if same(e.node.py(), v):
                continue
            if e.node.kind == "map" and isinstance(v, dict) and v and self.map(e.node, v):
                continue
            if e.node.kind == "map" or isinstance(v, (dict, list)):
                body = _render_seq([v], node.col)[1:]
                self.replace(e.after, e.node.end, body)
            else:
                self.value(e, v, node.col, False)
        for e in node.entries[n:]:
            self.drop(e)
        if len(new) > n:
            at = _line_end(self.text, node.entries[-1].node.end)
            pad = "\n" + " " * node.col
            self.replace(at, at, pad + _render_seq(new[n:], node.col))
        return True


def patch(text: str, new: dict[str, Any]) -> str:
    """Return `text` edited so that it parses to `new`, touching nothing else.

    Raises `YamlError` when the text cannot be parsed, or when the edited text
    does not read back as exactly `new`.
    """
    had_newline = text.endswith("\n")
    src = text if had_newline or not text else text + "\n"
    root, dups = parse(src)
    if dups:
        raise YamlError(f"duplicate key(s): {', '.join(dups)}; fix them before editing")
    if same(root.py(), new):
        return text
    if root.kind != "map":
        raise YamlError("frontmatter must be a mapping")
    if not root.entries or not new or (root.flow and root.py().keys() != new.keys()):
        out = dump(new) + ("\n" if new else "")
    else:
        p = _Patcher(src)
        if not p.map(root, new):
            raise YamlError("cannot edit this frontmatter in place")
        out = p.apply()
    try:
        back = load(out)
    except YamlError as exc:
        raise YamlError(f"edit would corrupt the frontmatter ({exc})") from exc
    if not same(back, new):
        raise YamlError("edit would change values that were not meant to change")
    return out if had_newline or not out.endswith("\n") else out[:-1]
