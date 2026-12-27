"""Regenerate `index.md` at every level of a bundle (OKF v0.3 §8).

Subdirectory index files carry no frontmatter. The bundle-root `index.md` MAY
carry bundle metadata (`okf_version`, `title`, `description`, `license`, and
extension keys, §8.1). Per §8.1, regenerating `index.md` MUST preserve all
existing frontmatter on the bundle-root `index.md`.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .document import (
    Document,
    OKF_VERSION,
    OKFError,
    RESERVED,
    atomic_write,
    edit_text,
    is_within_root,
    iter_markdown_files,
    split_frontmatter,
    stale_state,
    status_of,
    trust_tier,
)

INDEX = "index.md"

# Ordering for the grouped sections, so a reader meets the map before the
# details. Unlisted types follow, alphabetically.
TYPE_ORDER = [
    "Codebase", "Architecture", "Subsystem", "Module", "Workflow",
    "Domain Entity", "Business Rule", "Constraint", "Interface",
    "API Endpoint", "Data Store", "Attested Computation", "Integration",
    "Decision", "Convention", "Runbook", "Reference",
]


def _type_rank(t: str) -> tuple[int, str]:
    return (TYPE_ORDER.index(t), "") if t in TYPE_ORDER else (len(TYPE_ORDER), t)


def _root_text(path: Path, bundle_root: Path, okf_version: str, force: bool) -> str:
    """The root `index.md` to build on, with its metadata intact (§8.1).

    Raises `OKFError` if the metadata cannot be read. Regenerating the file
    would otherwise delete it.
    """
    old = ""
    if path.exists() and is_within_root(path, bundle_root):
        old = path.read_text(encoding="utf-8")
    try:
        doc = Document.parse(old, path=path)
        fm = dict(doc.frontmatter)
        if force or not fm.get("okf_version"):
            fm = {"okf_version": str(okf_version),
                  **{k: v for k, v in fm.items() if k != "okf_version"}}
        else:
            fm["okf_version"] = str(fm["okf_version"])
        return edit_text(old, fm)
    except OKFError as exc:
        raise OKFError(f"index.md: {exc}") from exc


def _dirs_with_docs(root: Path) -> list[Path]:
    dirs: set[Path] = {root}
    for md in iter_markdown_files(root):
        cur = md.parent
        while True:
            dirs.add(cur)
            if cur == root:
                break
            cur = cur.parent
    return sorted(dirs)


def _annotate(fm: dict[str, Any]) -> str:
    """Trailing signal markers so a reader can triage without opening the file."""
    marks = []
    st = status_of(fm)
    if st != "stable":
        marks.append(st)
    tier = trust_tier(fm)
    if tier == "human-reviewed":
        marks.append("✓ human-reviewed")
    elif tier == "unverified":
        marks.append("unverified")
    ss = stale_state(fm)
    if ss == "stale":
        marks.append("stale")
    elif ss == "malformed":
        marks.append("malformed stale_after")
    return f"  _({', '.join(marks)})_" if marks else ""


def _dir_has_concepts(directory: Path, bundle_root: Path) -> bool:
    for md in iter_markdown_files(directory):
        if md.name in RESERVED:
            continue
        try:
            if Document.load(md).is_concept():
                return True
        except Exception:
            continue
    return False


def regenerate(
    bundle_root: Path,
    *,
    okf_version: str = OKF_VERSION,
    force_version: bool = False,
) -> list[str]:
    bundle_root = Path(bundle_root)
    # First, so that unreadable metadata stops the run before anything is written.
    raw_fm, _ = split_frontmatter(
        _root_text(bundle_root / INDEX, bundle_root, okf_version, force_version))
    root_head = f"---\n{raw_fm}\n---"
    written: list[str] = []
    # deepest first, so a parent can describe a child it has already indexed
    directories = sorted(
        _dirs_with_docs(bundle_root),
        key=lambda p: (-len(p.relative_to(bundle_root).parts), str(p)),
    )
    dir_desc: dict[Path, str] = {}

    for directory in directories:
        groups: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        subdirs: list[tuple[str, str, str]] = []

        for child in sorted(directory.iterdir()):
            if child.name.startswith("."):
                continue
            if not is_within_root(child, bundle_root):
                continue
            if child.is_dir():
                if (child / INDEX).exists() or _dir_has_concepts(child, bundle_root):
                    subdirs.append((child.name, f"{child.name}/{INDEX}",
                                    dir_desc.get(child, "")))
            elif child.suffix == ".md" and child.name not in RESERVED:
                try:
                    doc = Document.load(child)
                except Exception:
                    continue
                if not doc.is_concept():
                    continue
                fm = doc.frontmatter
                groups[str(fm.get("type") or "Other")].append((
                    str(fm.get("title") or child.stem),
                    child.name,
                    str(fm.get("description") or "") + _annotate(fm),
                ))

        is_root = directory == bundle_root
        if not groups and not subdirs and not is_root:
            continue

        lines: list[str] = []
        if is_root:
            lines += [root_head, ""]

        if subdirs:
            lines += ["# Subdirectories", ""]
            for name, link, desc in sorted(subdirs):
                lines.append(f"* [{name}]({link})" + (f" - {desc}" if desc else ""))
            lines.append("")

        for typ in sorted(groups, key=_type_rank):
            lines += [f"# {typ}", ""]
            for title, link, desc in sorted(groups[typ], key=lambda e: e[0].lower()):
                lines.append(f"* [{title}]({link})" + (f" - {desc}" if desc else ""))
            lines.append("")

        atomic_write(directory / INDEX, "\n".join(lines).rstrip() + "\n")
        written.append(str((directory / INDEX).relative_to(bundle_root)))

        if not is_root:
            descs = [d for _, _, d in
                     [e for g in groups.values() for e in g]] or [d for _, _, d in subdirs]
            n = sum(len(g) for g in groups.values())
            dir_desc[directory] = (
                descs[0].split(".")[0] if n == 1 and descs and descs[0]
                else f"{n} concept{'s' if n != 1 else ''}"
            )

    return written
