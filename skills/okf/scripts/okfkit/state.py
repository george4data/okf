"""Incremental-update bookkeeping for a bundle.

`.okf/state.json` records what the bundle was built from: the commit scanned
and a content hash per source file. `/okf update` diffs that against the
working tree and re-authors only the concepts whose sources actually moved,
which is what keeps an update proportional to the change rather than to the
size of the repo.

Concept ownership is read live from each concept's `sources[]` rather than
trusted from the state file, so a hand-edited bundle still maps correctly.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from .document import (
    OKF_VERSION,
    TOOL_ACTOR,
    allows_v02_root_fallback,
    bundle_okf_version,
    iter_concepts,
    normalize_sources,
    utc_now,
)
from .sources import locate

STATE_DIR = ".okf"
STATE_FILE = "state.json"


def state_path(bundle_root: Path) -> Path:
    return Path(bundle_root) / STATE_DIR / STATE_FILE


def load(bundle_root: Path) -> dict[str, Any]:
    p = state_path(bundle_root)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save(bundle_root: Path, state: dict[str, Any]) -> Path:
    p = state_path(bundle_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2, sort_keys=False, default=str) + "\n",
                 encoding="utf-8")
    return p


MAX_HASH_BYTES = 8_000_000


def _source_files(repo: Path, bundle: Path | None) -> list[str]:
    """The repo's files, without the bundle's own when it lives in the repo."""
    from .scan import list_files

    files = list_files(repo)
    try:
        inside = bundle.resolve().relative_to(repo.resolve()).as_posix() if bundle else ""
    except ValueError:
        inside = ""
    if inside == ".":
        return []
    return [f for f in files if not (inside and f.startswith(f"{inside}/"))]


def file_hashes(repo: Path | None, files: list[str] | None = None) -> dict[str, str]:
    """Content hash per repo-relative file, over the working tree.

    Deliberately not `git ls-files -s`: those are *index* object ids, so an
    uncommitted edit hashes identical to its committed version and every
    working-tree change would be invisible to `okf state dirty` — exactly the
    changes an update run exists to catch.
    """
    if repo is None:
        return {}
    repo = Path(repo)
    targets = files if files is not None else _source_files(repo, None)
    out: dict[str, str] = {}
    for rel in targets:
        p = repo / rel
        try:
            if not p.is_file() or p.stat().st_size > MAX_HASH_BYTES:
                continue
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        except OSError:
            continue
    return out


def head_commit(repo: Path | None) -> str:
    if repo is None:
        return ""
    try:
        r = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def concept_sources(bundle_root: Path, repo_root: Path | None) -> dict[str, list[str]]:
    """concept id → the repo paths it claims, from its `sources[]`."""
    bundle_root = Path(bundle_root)
    fallback = allows_v02_root_fallback(bundle_okf_version(bundle_root))
    docs = dict(iter_concepts(bundle_root))
    ids = set(docs)
    owned: dict[str, list[str]] = {}
    for cid, doc in docs.items():
        paths: list[str] = []
        for s in normalize_sources(doc.frontmatter):
            loc = locate(str(s.get("resource") or ""), doc_id=cid, bundle=bundle_root,
                         repo=repo_root, ids=ids, root_fallback=fallback)
            if loc.kind == "repo" and loc.rel:
                paths.append(loc.rel)
        if paths:
            owned[cid] = sorted(set(paths))
    return owned


def asset_sources(bundle_root: Path) -> dict[str, list[str]]:
    """concept id → the files inside the bundle that it cites, such as a saved PDF."""
    bundle_root = Path(bundle_root)
    fallback = allows_v02_root_fallback(bundle_okf_version(bundle_root))
    docs = dict(iter_concepts(bundle_root))
    out: dict[str, list[str]] = {}
    for cid, doc in docs.items():
        found = set()
        for s in normalize_sources(doc.frontmatter):
            loc = locate(str(s.get("resource") or ""), doc_id=cid, bundle=bundle_root,
                         repo=None, ids=set(docs), root_fallback=fallback)
            if loc.kind == "asset" and loc.path is not None and loc.path.is_file():
                found.add(loc.path.resolve().relative_to(bundle_root.resolve()).as_posix())
        if found:
            out[cid] = sorted(found)
    return out


def record(bundle_root: Path, repo_root: Path | None, *, scan: dict[str, Any] | None = None,
           note: str = "") -> dict[str, Any]:
    bundle_root = Path(bundle_root)
    prev = load(bundle_root)
    owned = concept_sources(bundle_root, repo_root)

    state = {
        "okf_version": bundle_okf_version(bundle_root) or OKF_VERSION,
        "tool": TOOL_ACTOR,
        "repo_root": str(Path(repo_root).resolve()) if repo_root else "",
        "created_at": prev.get("created_at") or utc_now(),
        "updated_at": utc_now(),
        "note": note or prev.get("note", ""),
        "last_scan": {
            "commit": head_commit(repo_root),
            "at": utc_now(),
            "file_count": (scan or {}).get("census", {}).get("file_count"),
        },
        "concepts": {cid: {"sources": paths} for cid, paths in sorted(owned.items())},
        # Hash the whole tree, not just claimed paths: `dirty` needs a baseline
        # for every file to tell a genuine addition from one that was simply
        # never tracked.
        "hashes": file_hashes(repo_root, _source_files(Path(repo_root), bundle_root)) if repo_root else {},
        "assets": file_hashes(bundle_root, sorted({p for ps in asset_sources(bundle_root).values()
                                                   for p in ps})),
    }
    save(bundle_root, state)
    return state


def _expand(claim: str, all_files: list[str]) -> list[str]:
    """A claim may name a file or a directory prefix."""
    if claim in all_files:
        return [claim]
    prefix = claim.rstrip("/") + "/"
    return [f for f in all_files if f.startswith(prefix)]


def dirty(bundle_root: Path, repo_root: Path | None) -> dict[str, Any]:
    """Which concepts are stale relative to the recorded scan."""
    bundle_root = Path(bundle_root)
    st = load(bundle_root)
    if not st:
        return {"initialized": False,
                "reason": "no .okf/state.json — run `okf finish` first"}

    assets = asset_sources(bundle_root)
    then = st.get("assets", {})
    current = file_hashes(bundle_root, sorted({p for ps in assets.values() for p in ps}))
    # A file cited since the last run has nothing to be compared with yet.
    affected: dict[str, list[str]] = {}
    for cid, paths in assets.items():
        hits = [p for p in paths if p in then and then[p] != current.get(p)]
        if hits:
            affected[cid] = hits
    if repo_root is None:
        return {"initialized": True, "repo": False, "last_commit": "", "head_commit": "",
                "changed_files": len({p for ps in affected.values() for p in ps}),
                "added_files": 0, "removed_files": 0, "affected_concepts": affected,
                "orphaned_concepts": {}, "unclaimed_new_files": [], "changed_sample": []}

    repo_root = Path(repo_root)
    all_files = _source_files(repo_root, bundle_root)
    now = file_hashes(repo_root, all_files)
    before = st.get("hashes", {})
    # Older releases hashed the bundle itself. Those files did not go away.
    now_set = set(all_files)
    before = {p: h for p, h in before.items() if p in now_set or not (repo_root / p).exists()}

    changed = sorted(p for p in set(before) | set(now) if before.get(p) != now.get(p))
    added = sorted(p for p in now if p not in before)
    removed = sorted(p for p in before if p not in now)

    owned = concept_sources(bundle_root, repo_root)
    changed_set = set(changed)
    for cid, claims in owned.items():
        hits: list[str] = list(affected.get(cid, []))
        for claim in claims:
            hits.extend(f for f in _expand(claim, all_files) if f in changed_set)
            if claim in changed_set:
                hits.append(claim)
        if hits:
            affected[cid] = sorted(set(hits))

    orphaned = {
        cid: [c for c in claims if not (repo_root / c).exists()]
        for cid, claims in owned.items()
        if any(not (repo_root / c).exists() for c in claims)
    }

    unclaimed = sorted(
        f for f in added
        if not any(f == c or f.startswith(c.rstrip("/") + "/")
                   for claims in owned.values() for c in claims)
    )

    return {
        "initialized": True,
        "repo": True,
        "last_commit": st.get("last_scan", {}).get("commit", ""),
        "head_commit": head_commit(repo_root),
        "changed_files": len(changed),
        "added_files": len(added),
        "removed_files": len(removed),
        "affected_concepts": affected,
        "orphaned_concepts": orphaned,
        "unclaimed_new_files": unclaimed[:200],
        "changed_sample": changed[:60],
    }
