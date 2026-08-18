"""Regenerate `index.md` at every level of a bundle (OKF v0.2 §8).

Index files carry no frontmatter, with one exception: the bundle-root index
MAY declare `okf_version` (§12). That declaration is preserved across
regeneration; everything else in an index is derived.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .document import Document, RESERVED, status_of, trust_tier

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


def _root_version(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        doc = Document.load(path)
    except Exception:
        return None
    v = doc.frontmatter.get("okf_version")
    return str(v) if v else None


def _dirs_with_docs(root: Path) -> list[Path]:
    dirs: set[Path] = {root}
    for md in root.rglob("*.md"):
        if any(p.startswith(".") for p in md.relative_to(root).parts):
            continue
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
    return f"  _({', '.join(marks)})_" if marks else ""


def regenerate(bundle_root: Path, *, okf_version: str = "0.2") -> list[str]:
    bundle_root = Path(bundle_root)
    written: list[str] = []
    # deepest first, so a parent can describe a child it has already indexed
    directories = sorted(_dirs_with_docs(bundle_root),
                         key=lambda p: (-len(p.relative_to(bundle_root).parts), str(p)))
    dir_desc: dict[Path, str] = {}

    for directory in directories:
        groups: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        subdirs: list[tuple[str, str, str]] = []

        for child in sorted(directory.iterdir()):
            if child.name.startswith("."):
                continue
            if child.is_dir():
                if (child / INDEX).exists() or any(child.rglob("*.md")):
                    subdirs.append((child.name, f"{child.name}/{INDEX}",
                                    dir_desc.get(child, "")))
            elif child.suffix == ".md" and child.name not in RESERVED:
                try:
                    doc = Document.load(child)
                except Exception:
                    continue
                fm = doc.frontmatter
                groups[str(fm.get("type") or "Other")].append((
                    str(fm.get("title") or child.stem),
                    child.name,
                    str(fm.get("description") or "") + _annotate(fm),
                ))

        if not groups and not subdirs:
            continue

        lines: list[str] = []
        is_root = directory == bundle_root
        if is_root:
            version = _root_version(directory / INDEX) or okf_version
            lines += ["---", f'okf_version: "{version}"', "---", ""]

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

        (directory / INDEX).write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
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
