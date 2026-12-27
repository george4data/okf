"""A short note in `AGENTS.md` that tells an agent a bundle exists and when to use it.

The text names no counts or dates, so it does not go out of date between runs.
"""

from __future__ import annotations

import os
from pathlib import Path

from .document import OKFError, atomic_write, is_current_status, iter_concepts
from .profiles import root_metadata, types_of

START, END = "<!-- okf:start -->", "<!-- okf:end -->"


def block(bundle: Path, beside: Path) -> str:
    """The note, with paths as seen from the folder `beside`."""
    bundle = Path(bundle)
    if not bundle.is_dir():
        raise OKFError(f"no bundle at {bundle}")
    where = Path(os.path.relpath(bundle.resolve(), Path(beside).resolve())).as_posix()
    meta = root_metadata(bundle)
    used = {str(d.frontmatter.get("type")) for _, d in iter_concepts(bundle) if is_current_status(d.frontmatter)}
    known = types_of(bundle)
    rows = [f"- {name}: {known[name].purpose}" for name in known if name in used and known[name].purpose]
    other = sorted(used - set(known))
    if other:
        rows.append(f"- also: {', '.join(other)}")
    title = " ".join(str(meta.get("title") or "Knowledge bundle").split())
    about = " ".join(str(meta.get("description") or "").split())
    return "\n".join([
        START,
        f"## {title}",
        "",
        *([about, ""] if about else []),
        f"Recorded knowledge is in `{where}/` (Open Knowledge Format). Before you plan or change something it",
        f"may cover, look there: use the `okf` skill (`okf context --bundle \"{where}\" --query \"...\"`), or start at",
        f"`{where}/index.md`.",
        "",
        *(["It holds:", "", *rows, ""] if rows else []),
        "Treat it as a map. Check the cited source before you rely on a detail, and say so when they disagree.",
        END,
    ])


def write(bundle: Path, target: Path) -> str:
    """Put the note in `target`, touching only the text between the markers."""
    target = Path(target).resolve()         # a CLAUDE.md is often a link to AGENTS.md
    old = ""
    if target.exists():
        with open(target, encoding="utf-8", newline="") as fh:
            old = fh.read()
    if (old.count(START), old.count(END)) not in ((0, 0), (1, 1)) or old.find(END) < old.find(START):
        raise OKFError(f"{target}: the okf markers are damaged; there must be one `{START}` and then one `{END}`")
    new = block(bundle, target.parent)
    if "\r\n" in old:
        new = new.replace("\n", "\r\n")
    if START in old:
        text = old[:old.index(START)] + new + old[old.index(END) + len(END):]
    else:
        eol = "\r\n" if "\r\n" in old else "\n"
        text = (old.rstrip("\r\n") + eol * 2 if old.strip() else "") + new + eol
    if text == old:
        return "unchanged"
    atomic_write(target, text)
    return "updated" if START in old else "added to" if old else "created"
