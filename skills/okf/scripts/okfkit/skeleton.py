"""Compress source files for the authoring pass.

An authoring agent needs a file's *shape* — what it declares, what it takes,
what it says about itself — not its every statement. Skeletonization keeps
declarations, signatures, type/interface bodies, docstrings, comments and
module-level constants, and replaces executable bodies with an elision marker.

Compression is codebase-dependent: roughly 3-5x on dense implementation code,
closer to 2x on doc-heavy library code where the docstrings are themselves the
knowledge worth reading. Set `doc_lines` to trade docstring prose for ratio.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from .scan import CODE_LANGS, lang_of

MAX_BYTES = 400_000

# Declarations worth keeping wherever they appear — these define the API
# surface, including methods nested inside a class.
DECL_RE = re.compile(
    r"^\s*("
    r"(?:@|#\[)"                                     # decorators / rust attrs
    r"|(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:def|fn|func|function|class|struct|enum|trait|impl|interface|type|record)\b"
    r"|(?:public|private|protected|internal|abstract|final|static|pub|override|readonly)\s"
    r"|constructor\s*\("
    r"|(?:CREATE|ALTER|DROP)\s+(?:TABLE|VIEW|INDEX|TYPE|FUNCTION)\b"
    r"|(?:model|message|service|rpc)\s+\w"
    r")", re.I)

# Declarations worth keeping only at module scope. `const`/`let`/`var` are the
# reason: at depth 0 they are configuration and public constants, but inside a
# function body they are ordinary statements — and in TypeScript that is most
# of the file, which is what makes naive skeletonization barely compress.
TOP_DECL_RE = re.compile(
    r"^\s*("
    r"(?:export\s+)?(?:default\s+)?(?:const|let|var)\b"
    r"|(?:import|from|use|require|include|using|package|namespace)\b"
    r")", re.I)

# A declaration whose *body* is itself pure declaration. Field lists of a type,
# interface, enum or schema are API surface, so the block is kept whole; a
# function body is not, so it is elided.
TYPE_BLOCK_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:pub\s+|public\s+|declare\s+)?"
    r"(?:abstract\s+)?(?:interface|type|struct|enum|record|model|message|schema)\b",
    re.I)

# Brace-language methods carry no leading keyword — `async _get<T>(x: string) {`
# is a declaration, but nothing in DECL_RE matches it. Without this, every
# TypeScript / Java / Go / C# method signature disappears from the skeleton and
# only its class survives, which is worse than useless for an authoring agent.
_CONTROL = r"if|else|for|while|switch|case|catch|try|do|return|throw|await|yield|new|typeof|delete"
BRACE_SIG_RE = re.compile(
    rf"^(?!(?:{_CONTROL})\b)"
    r"(?:(?:public|private|protected|static|readonly|abstract|override|async|"
    r"final|virtual|func|get|set|\*)\s+)*"
    r"[A-Za-z_$#][\w$.]*\s*(?:<[^>{;]*>)?\s*\(")

COMMENT_RE = re.compile(r"^\s*(#|//|/\*|\*|--|<!--)")
DOC_OPEN_RE = re.compile(r"^\s*(\"\"\"|''')")
CLOSER_RE = re.compile(r"^\s*[}\])]+;?,?\s*$")
_STR_RE = re.compile(r"""(['"])(?:\\.|(?!\1).)*\1""")


def _paren_delta(line: str) -> int:
    """Net unclosed ( or [ on a line, ignoring strings and trailing comments.

    Braces are deliberately excluded: `{` opens a *body*, not a parameter list,
    so counting it would keep every statement of every brace-language function.
    """
    code = _STR_RE.sub("''", line)
    for marker in ("#", "//"):
        i = code.find(marker)
        if i >= 0:
            code = code[:i]
    return sum(code.count(c) for c in "([") - sum(code.count(c) for c in ")]")


def _is_brace_decl(line: str) -> bool:
    """A keyword-less method/function signature in a C-family language.

    Requires the line to open a block or leave a parameter list unclosed, which
    is what separates a declaration from an ordinary call statement.
    """
    if not BRACE_SIG_RE.match(line.strip()):
        return False
    code = _STR_RE.sub("''", line)
    for marker in ("//", "#"):
        i = code.find(marker)
        if i >= 0:
            code = code[:i]
    return code.rstrip().endswith("{") or _paren_delta(line) > 0


def _indent_unit(lines: list[str]) -> int:
    widths = []
    for ln in lines:
        stripped = ln.lstrip()
        if not stripped or stripped.startswith(("#", "//", "*")):
            continue
        n = len(ln) - len(stripped)
        if n:
            widths.append(n)
    if not widths:
        return 4
    smallest = min(widths)
    return smallest if smallest in (2, 3, 4, 8) else 4


def skeletonize(text: str, *, keep_depth: int = 0, max_lines: int = 400,
                doc_lines: int = 0) -> str:
    """Reduce source to declarations, signatures, type bodies and comments."""
    lines = text.splitlines()
    if not lines:
        return ""
    unit = _indent_unit(lines)

    out: list[str] = []
    dropped = 0
    prev_was_decl = False
    in_doc = False
    doc_delim = ""
    doc_kept = doc_skipped = 0
    open_parens = 0        # unclosed ( [ of a signature still being read
    type_block = -1        # indent depth of an open type/interface body, else -1

    def flush() -> None:
        """Emit an elision marker only when it is cheaper than the code.

        A marker costs a line, so eliding one or two lines saves nothing and
        shreds the output into noise. Short bodies just disappear.
        """
        nonlocal dropped
        if dropped > 2:
            out.append(" " * unit + f"… {dropped} lines elided")
        dropped = 0

    def emit(line: str) -> None:
        flush()
        out.append(line)

    for raw in lines:
        stripped = raw.strip()
        depth = (len(raw) - len(raw.lstrip())) // unit if stripped else 0

        # --- docstring continuation ------------------------------------
        if in_doc:
            closing = doc_delim in stripped
            if doc_lines and doc_kept >= doc_lines and not closing:
                doc_skipped += 1
            else:
                if doc_skipped:
                    out.append(" " * (unit * 2) + f"… {doc_skipped} doc lines elided")
                    doc_skipped = 0
                out.append(raw)
                doc_kept += 1
            if closing:
                if doc_skipped:
                    pad = " " * (unit * 2)
                    out.append(f"{pad}… {doc_skipped} doc lines elided")
                    out.append(pad + doc_delim)
                    doc_skipped = 0
                in_doc = False
            continue

        # --- blank lines ------------------------------------------------
        # Absorbed into an open elision so one body does not become three markers.
        if not stripped:
            if dropped or not out:
                continue
            out.append(raw)
            prev_was_decl = False
            continue

        # --- docstring opening right after a declaration -----------------
        if prev_was_decl and DOC_OPEN_RE.match(raw):
            doc_delim = stripped[:3]
            out.append(raw)
            in_doc = doc_delim not in stripped[3:]
            doc_kept, doc_skipped = 1, 0
            prev_was_decl = False
            continue

        # --- multi-line signature continuation ---------------------------
        if open_parens > 0:
            emit(raw)
            open_parens += _paren_delta(raw)
            prev_was_decl = open_parens <= 0
            continue

        # --- inside a type/interface/enum body ---------------------------
        if type_block >= 0:
            if depth > type_block:
                emit(raw)
                continue
            type_block = -1     # dedented out of the block

        is_decl = (bool(DECL_RE.match(raw))
                   or _is_brace_decl(raw)
                   or (depth == 0 and TOP_DECL_RE.match(raw) is not None))
        # Closers are kept only near the surface; deep inside an elided body a
        # lone `}` is noise that outnumbers the code it was meant to delimit.
        keep = (is_decl or depth <= keep_depth or COMMENT_RE.match(raw)
                or (CLOSER_RE.match(raw) and depth <= 1))

        if keep:
            emit(raw)
            if is_decl:
                open_parens = max(0, _paren_delta(raw))
                if open_parens == 0 and TYPE_BLOCK_RE.match(raw) and stripped.endswith(("{", ":")):
                    type_block = depth
            prev_was_decl = bool(is_decl) and open_parens == 0
        else:
            dropped += 1
            prev_was_decl = False

    flush()

    cleaned: list[str] = []
    blank = 0
    for ln in out:
        if ln.strip():
            blank = 0
            cleaned.append(ln)
        else:
            blank += 1
            if blank <= 1:
                cleaned.append("")

    if len(cleaned) > max_lines:
        head, tail = cleaned[: max_lines - 20], cleaned[-15:]
        cleaned = head + [f"… {len(cleaned) - len(head) - len(tail)} lines elided …"] + tail
    return "\n".join(cleaned).rstrip() + "\n"


def render(root: Path, paths: Iterable[str], *, keep_depth: int = 0,
           max_lines: int = 400, doc_lines: int = 0, header: bool = True) -> str:
    """Render a skeleton bundle for a set of repo-relative paths."""
    root = Path(root)
    chunks: list[str] = []
    raw_total = skel_total = 0

    for rel in paths:
        p = root / rel
        try:
            if not p.is_file() or p.stat().st_size > MAX_BYTES:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not text.strip():
            continue

        lang = lang_of(rel)
        if lang in CODE_LANGS or lang in ("sql", "protobuf", "terraform"):
            body = skeletonize(text, keep_depth=keep_depth, max_lines=max_lines,
                               doc_lines=doc_lines)
        else:
            body = text if len(text) < 8000 else text[:8000] + "\n… truncated …\n"

        raw_total += len(text)
        skel_total += len(body)
        fence = lang if lang != "other" else ""
        chunks.append(f"### {rel}\n\n```{fence}\n{body}```\n")

    out = "\n".join(chunks)
    if header and raw_total:
        ratio = raw_total / max(skel_total, 1)
        out = (f"<!-- skeleton: {len(chunks)} files, "
               f"{raw_total:,} → {skel_total:,} bytes ({ratio:.1f}x) -->\n\n" + out)
    return out
