"""Work out what a `sources[].resource` points at (OKF v0.3 §5.1, §6)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from .document import REPO_SCHEME, code_path, is_within_root
from .graph import resolve_target

_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_LINES_RE = re.compile(r"^L\d+(?:-L?\d+)?$")


@dataclass
class Located:
    kind: str                 # empty | external | descriptor | concept | asset | repo
    detail: str = ""
    path: Path | None = None  # the file or directory, for `asset` and `repo`
    rel: str = ""             # repo-relative path, for `repo`
    frag: str = ""
    legacy: bool = False      # a bare repo path, which other consumers misread


def locate(raw: str, *, doc_id: str, bundle: Path, repo: Path,
           ids: set[str], root_fallback: bool = False) -> Located:
    raw = str(raw or "").strip()
    if not raw:
        return Located("empty", "no resource")
    head, _, frag = raw.partition("#")
    head, frag = head.strip(), unquote(frag)

    if raw.startswith(REPO_SCHEME):
        rel = code_path(raw)
        if rel is None:
            return Located("external", "named repositories are not checked")
        target = repo / rel
        if not is_within_root(target, repo):
            return Located("descriptor", "path outside the repo root, not checked")
        return Located("repo", path=target, rel=rel, frag=frag)

    # A URI never contains spaces, so anything that does is prose (§5.1).
    if any(ch.isspace() for ch in head) or head.startswith("~"):
        return Located("descriptor", "scope descriptor, not checkable")
    if _SCHEME_RE.match(head):
        return Located("external", "external, not checked")
    if resolve_target(raw, doc_id, ids, root_fallback=root_fallback):
        return Located("concept", "bundle concept", frag=frag)

    path = unquote(head)
    if path.startswith("/"):
        target = bundle / path.lstrip("/")
        if is_within_root(target, bundle) and target.exists():
            return Located("asset", "bundle asset", path=target, frag=frag)
        # Older bundles also wrote repo files as `/apps/main.dart`.
        target = repo / path.lstrip("/")
        if path.strip("/") and is_within_root(target, repo) and target.exists():
            return Located("repo", path=target, rel=path.lstrip("/"), frag=frag, legacy=True)
        return Located("descriptor", "not found in the bundle")

    # §6 rule 3: relative to the directory of the file that contains it.
    beside = Path(os.path.normpath(bundle / Path(doc_id).parent / path))
    if beside.exists() and path:
        if is_within_root(beside, bundle):
            return Located("asset", "bundle asset", path=beside, frag=frag)
        if is_within_root(beside, repo):
            rel = beside.resolve().relative_to(repo.resolve()).as_posix()
            return Located("repo", path=beside, rel=rel, frag=frag)

    # Bundles written before 0.3.0 of this skill used bare repo paths.
    target = repo / path
    if not is_within_root(target, repo):
        return Located("descriptor", "path outside the repo root, not checked")
    if not target.exists() and not ("/" in path or "." in path or _LINES_RE.match(frag)):
        return Located("descriptor", "scope descriptor, not checkable")
    return Located("repo", path=target, rel=path, frag=frag, legacy=True)
