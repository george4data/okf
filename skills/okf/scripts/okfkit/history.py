"""The bundle over time: `log.md` files (§9), and what changed since a date."""

from __future__ import annotations

import datetime as _dt
import re
import subprocess
from pathlib import Path
from typing import Any

from .document import (
    Document,
    OKFError,
    RESERVED,
    atomic_write,
    is_valid_timestamp,
    is_within_root,
    iter_concepts,
    iter_markdown_files,
    parse_timestamp,
    utc_now,
)
from .write import clean_id
from .yamlsrc import same

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def log_path(bundle: Path, scope: str = "") -> Path:
    """`log.md` for the bundle, a folder, or one concept such as `projects/launch`."""
    bundle = Path(bundle)
    if not scope:
        return bundle / "log.md"
    place = clean_id(scope.rstrip("/"))
    target = bundle / place
    if not is_within_root(target, bundle):
        raise OKFError(f"`{scope}` is outside the bundle")
    if not target.is_dir() and not (bundle / f"{place}.md").is_file():
        raise OKFError(f"`{scope}` is not a folder or concept in this bundle")
    return target / "log.md"


def log(bundle: Path, kind: str, message: str, scope: str = "") -> tuple[Path, str]:
    path = log_path(bundle, scope)
    today = utc_now()[:10]
    entry = f"- **{' '.join(kind.split())}**: {' '.join(message.split())}"
    heading = f"## {today}"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        title = f"History of {scope.strip('/')}" if scope else "Bundle history"
        atomic_write(path, f"# {title}\n\n{heading}\n\n{entry}\n")
        return path, entry
    lines = path.read_text(encoding="utf-8").splitlines()
    if heading in lines:
        i = lines.index(heading)
        j = i + 1
        while j < len(lines) and not lines[j].startswith("## "):
            j += 1
        while j > i + 1 and not lines[j - 1].strip():
            j -= 1
        lines.insert(j, entry)
    else:
        # newest first: insert above the first existing date heading
        i = next((k for k, ln in enumerate(lines) if ln.startswith("## ")), len(lines))
        lines[i:i] = [heading, "", entry, ""]
    atomic_write(path, "\n".join(lines).rstrip() + "\n")
    return path, entry


def _entries(bundle: Path, since: str) -> list[dict[str, str]]:
    out = []
    for path in iter_markdown_files(bundle):
        if path.name != "log.md":
            continue
        scope = path.parent.relative_to(bundle).as_posix()
        day = ""
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("## "):
                day = line[3:].strip()
            elif re.match(r"[-*] ", line) and _DATE.fullmatch(day) and day >= since:
                out.append({"date": day, "scope": "" if scope == "." else scope, "entry": line[2:].strip()})
    return sorted(out, key=lambda e: e["date"], reverse=True)


def _git(bundle: Path, *args: str, stdin: bytes | None = None) -> bytes | None:
    try:
        done = subprocess.run(["git", "-C", str(bundle), *args], input=stdin, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _old_versions(bundle: Path, since: str) -> tuple[dict[str, str | None], str] | None:
    """`{path in bundle: old text, or None if new}` and the date compared with.

    None when git does not track this bundle.
    """
    if not _git(bundle, "ls-files", "-z", "--", "."):
        return None
    if _DATE.fullmatch(since):
        found = _git(bundle, "rev-list", "-1", f"--before={since}T00:00:00", "HEAD")
        base, day = (found or b"").decode().strip(), since
    else:
        found = _git(bundle, "rev-parse", "--verify", "--quiet", f"{since}^{{commit}}")
        if not found:
            raise OKFError(f"`{since}` is not YYYY-MM-DD, or a commit in this bundle's git history")
        base = found.decode().strip()
        day = (_git(bundle, "show", "-s", "--format=%cs", base) or b"").decode().strip()

    def names(*args: str) -> list[str]:
        return [n for n in (_git(bundle, *args, "-z", "--", ".") or b"").decode("utf-8", "replace").split("\0")
                if n.endswith(".md") and n.rsplit("/", 1)[-1] not in RESERVED]

    new = names("ls-files", "--others", "--exclude-standard")
    if not base:
        return dict.fromkeys(names("ls-files") + new), day
    changed = names("diff", "--relative", "--no-renames", "--name-only", base)
    raw = _git(bundle, "cat-file", "--batch",
               stdin="".join(f"{base}:./{n}\n" for n in changed).encode("utf-8")) or b""
    old: dict[str, str | None] = dict.fromkeys(new)
    at = 0
    for name in changed:
        end = raw.index(b"\n", at)
        head, at = raw[at:end], end + 1
        if head.endswith(b" missing"):
            old[name] = None
        else:
            size = int(head.rsplit(b" ", 1)[1])
            old[name] = raw[at:at + size].decode("utf-8", "replace")
            at += size + 1
    return old, day


def _text(value: Any) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else "none" if value in (None, "") else str(value)


def _differences(old: Document, new: Document) -> list[str]:
    """What a reader would call a change. A new verification is not one."""
    a, b = old.frontmatter, new.frontmatter
    out = []
    for key in dict.fromkeys([*a, *b]):
        if key in ("generated", "verified") or same(a.get(key), b.get(key)):
            continue
        if key == "status" or str(key).startswith("x-okf-"):
            out.append(f"{str(key).replace('x-okf-', '', 1)}: {_text(a.get(key))} → {_text(b.get(key))}")
        elif key == "sources":
            def cited(fm: dict[str, Any]) -> list[str]:
                return [str(s.get("resource")) for s in fm.get("sources") or [] if isinstance(s, dict)]
            more = len(set(cited(b)) - set(cited(a)))
            out.append(f"{more} new source{'s' * (more != 1)}" if more else "sources")
        else:
            out.append(str(key))
    if old.body.strip() != new.body.strip():
        out.append("text")
    return out


def since(bundle: Path, when: str, *, only: set[str] | None = None) -> dict[str, Any]:
    """Concepts added, changed and retired since a date or commit, and log entries."""
    bundle = Path(bundle)
    if not bundle.is_dir():
        raise OKFError(f"no bundle at {bundle}")
    if _DATE.fullmatch(when) and not is_valid_timestamp(when):
        raise OKFError(f"`{when}` is not a real date")
    now = dict(iter_concepts(bundle))
    out: dict[str, Any] = {"since": when, "added": [], "changed": [], "removed": []}

    def row(cid: str, doc: Document, **more: Any) -> dict[str, Any]:
        return {"id": cid, "type": doc.frontmatter.get("type"), "title": doc.frontmatter.get("title") or cid, **more}

    versions = _old_versions(bundle, when)
    if versions is None:
        if not _DATE.fullmatch(when):
            raise OKFError("this bundle is not in git, so give a date: YYYY-MM-DD")
        day = when
        out["basis"] = "generated.at; the bundle is not in git, so additions and changes look alike"
        start = parse_timestamp(when)
        for cid, doc in now.items():
            gen = doc.frontmatter.get("generated")
            at = parse_timestamp(gen.get("at")) if isinstance(gen, dict) else None
            if at and at >= start:
                out["changed"].append(row(cid, doc, what=[]))
    else:
        old, day = versions
        out["basis"] = "git"
        for name, text in sorted(old.items()):
            cid = name[:-3]
            try:
                was = Document.parse(text) if text is not None else None
            except OKFError:
                was = None
            was = was if was is not None and was.is_concept() else None
            if cid not in now:
                if was is not None:
                    out["removed"].append(row(cid, was))
            elif was is None:
                out["added"].append(row(cid, now[cid]))
            else:
                what = _differences(was, now[cid])
                if what:
                    out["changed"].append(row(cid, now[cid], what=what))
    if only is not None:
        for key in ("added", "changed"):
            out[key] = [r for r in out[key] if r["id"] in only]
        out["removed"] = []
    out["log"] = [e for e in _entries(bundle, day) if only is None or e["scope"] in only]
    return out


def around(bundle: Path, cid: str) -> set[str]:
    """A concept and everything directly linked with it."""
    from .graph import build

    cid = clean_id(cid)
    graph = build(bundle)
    if not any(n["id"] == cid for n in graph["nodes"]):
        raise OKFError(f"no concept `{cid}` in {bundle}")
    near = {cid}
    for e in graph["edges"]:
        if cid in (e["source"], e["target"]):
            near |= {e["source"], e["target"]}
    return near
