"""Turn a batch of extracted facts into concepts, without making duplicates.

The agent reads the messages and decides what they mean. This module does what
must not depend on judgment: it recognizes messages and tasks already recorded,
and asks when it is not sure.

One item is what `okf add` takes, plus:

    id          update this concept instead
    note        what this message adds; goes under `# History` with its date
    note_date   the date of the message (default: today)
    supersedes  the concept this one replaces
    new         true: it is not one of the similar concepts that were shown
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from . import citations, write
from .document import (
    Document,
    OKFError,
    REPO_SCHEME,
    TOOL_ACTOR,
    atomic_write,
    is_current_status,
    is_valid_timestamp,
    iter_concepts,
    normalize_sources,
)
from .profiles import types_of
from .write import Refused, slug

STORE = Path(".okf") / "messages.json"
_ITEM_KEYS = {"id", "body", "note", "note_date", "supersedes", "new"}
_NOISE = set("a an and as at be by for from in is it of on or our re fw fwd that the this to up we with".split())
HISTORY = "# History"


def identity(resource: Any) -> str:
    """One form for the many ways to write the same message id or link."""
    raw = " ".join(str(resource or "").split())
    if not raw or raw.startswith(REPO_SCHEME):
        return ""
    bare = unquote(raw[4:]) if raw[:4].lower() == "mid:" else raw
    if re.fullmatch(r"<?[^\s<>@]+@[^\s<>@]+>?", bare) and "://" not in bare:
        return f"mid:{bare.strip('<>')}"
    url = urlsplit(raw) if re.match(r"https?://", raw, re.I) else None
    if url:
        host = url.netloc.lower()
        # The rest of a Teams or Slack link says who copied it, not which message.
        query = "" if host.endswith(("teams.microsoft.com", "slack.com")) or not url.query else f"?{url.query}"
        frag = f"#{url.fragment}" if url.fragment else ""
        return f"https://{host}{unquote(url.path).rstrip('/')}{query}{frag}"
    return raw.split("#", 1)[0] if raw.startswith("/") else raw.casefold()


def _identities(fm: dict[str, Any]) -> set[str]:
    return {i for i in (identity(s.get("resource")) for s in normalize_sources(fm)) if i}


def _hash(ident: str) -> str:
    return hashlib.sha256(ident.encode("utf-8")).hexdigest()[:20]


def _load_store(bundle: Path) -> dict[str, str]:
    path = Path(bundle) / STORE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))["messages"]
        return {str(k): str(v) for k, v in data.items()}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise OKFError(f"{path} cannot be read ({exc}); fix or remove it") from exc


def _remember(bundle: Path, idents: set[str]) -> None:
    store = _load_store(bundle)
    fresh = {_hash(i) for i in idents} - set(store)
    if not fresh:
        return
    store.update({h: _dt.date.today().isoformat() for h in fresh})
    atomic_write(Path(bundle) / STORE, json.dumps(
        {"note": "Hashes of messages already read, so that they are not captured twice.",
         "messages": dict(sorted(store.items()))}, indent=1) + "\n")


def check(bundle: Path, messages: list[str]) -> list[dict[str, Any]]:
    """For each message id: is it new, and if not, which concepts cite it?"""
    where: dict[str, list[str]] = {}
    for cid, doc in iter_concepts(bundle):
        for ident in _identities(doc.frontmatter):
            where.setdefault(ident, []).append(cid)
    store = _load_store(bundle)
    out = []
    for raw in messages:
        ident = identity(raw)
        if ident:
            cited = sorted(where.get(ident, []))
            out.append({"message": raw, "new": not cited and _hash(ident) not in store, "concepts": cited})
    return out


def _words(title: Any) -> set[str]:
    return {w for w in slug(str(title or "")).split("-") if w and w not in _NOISE}


def _alike(a: Any, b: Any) -> bool:
    x, y = _words(a), _words(b)
    return bool(x and y) and len(x & y) / len(x | y) >= 0.5


def _candidates(item: dict[str, Any], docs: dict[str, Document], types: dict[str, Any]) -> list[dict[str, Any]]:
    """Recorded concepts that `item` may be about."""
    kind = types.get(str(item.get("type")))
    mine = _identities(item)
    out = []
    for cid, doc in docs.items():
        fm = doc.frontmatter
        if fm.get("type") != item.get("type") or not is_current_status(fm) or cid == item.get("supersedes"):
            continue
        shared = bool(mine & _identities(fm))
        # Meetings repeat their titles. The date tells them apart.
        other_day = bool(kind and kind.dated) and \
            str(fm.get(kind.dated))[:10] != str(item.get(kind.dated))[:10]
        alike = _alike(fm.get("title") or cid.rsplit("/", 1)[-1], item.get("title")) and not other_day
        if shared or alike:
            same_title = slug(str(fm.get("title") or "")) == slug(str(item.get("title") or ""))
            out.append({"id": cid, "title": fm.get("title"), "state": fm.get("x-okf-state"),
                        "why": "cites the same message" if shared else "has a similar title",
                        "exact": shared and same_title and not other_day})
    return sorted(out, key=lambda c: (not c["exact"], c["why"] != "cites the same message", c["id"]))


def _with_note(body: str, line: str) -> str:
    """Add `line` at the end of `# History`, and before any footnote definitions."""
    lines = body.rstrip().split("\n") if body.strip() else []
    if HISTORY in lines:
        start = lines.index(HISTORY)
        end = next((i for i in range(start + 1, len(lines)) if re.match(r"# |\[\^[^\]]+\]:", lines[i])), len(lines))
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1
        new = [line] if end > start + 1 else ["", line]
        tail = lines[end:]
        return "\n".join(lines[:end] + new + (tail if not tail or not tail[0].strip() else ["", *tail])) + "\n"
    end = len(lines)
    while end and (not lines[end - 1].strip() or re.match(r"\[\^[^\]]+\]:", lines[end - 1])):
        end -= 1
    head = [*lines[:end], ""] if end else []
    tail = [x for x in lines[end:] if x.strip()]
    return "\n".join([*head, HISTORY, "", line, *([""] if tail else []), *tail]) + "\n"


def _note_line(item: dict[str, Any], sources: list[dict[str, Any]]) -> str:
    text = " ".join(str(item["note"]).split())
    day = str(item.get("note_date") or _dt.date.today().isoformat())
    if not is_valid_timestamp(day):
        raise Refused([f"`note_date: {day}` must be YYYY-MM-DD"])
    if "[^" not in text:
        text += "".join(f"[^{s['id']}]" for s in sources if s.get("id"))
    return f"- **{day[:10]}** {text}"


def _update(bundle: Path, item: dict[str, Any], doc: Document, **how: Any) -> dict[str, Any]:
    cid = item["id"]
    fm = doc.frontmatter
    have = {str(s.get("id")): identity(s.get("resource")) for s in normalize_sources(fm)}
    incoming = [dict(s) for s in normalize_sources(item)]
    known = _identities(fm)
    fresh = [s for s in incoming if identity(s.get("resource")) not in known]
    if incoming and not fresh:
        return {"id": cid, "outcome": "seen", "detail": "already has this message; use `okf set` to correct it"}

    note = item.get("note")
    for src in fresh:
        old = str(src.get("id") or "")
        if old in have:
            if item.get("body") is not None:
                raise Refused([f"source id `{old}` is already used in `{cid}` for another source; choose another"])
            n = next(n for n in range(2, 10_000) if f"{old}-{n}" not in have)
            src["id"] = f"{old}-{n}"
            note = str(note).replace(f"[^{old}]", f"[^{src['id']}]") if note else note
        have[str(src.get("id"))] = identity(src.get("resource"))

    changes: list[tuple[str, str, Any]] = [("append", "sources", s) for s in fresh]
    for key, value in item.items():
        if key in _ITEM_KEYS or key == "sources" or (key == "type" and value == fm.get("type")):
            continue
        if key == "tags":
            changes += [("append", "tags", t) for t in (value if isinstance(value, list) else [value])]
        else:
            changes.append(("set", key, value))
    body = item.get("body")
    if note:
        body = _with_note(doc.body if body is None else body, _note_line({**item, "note": note}, fresh))
    got = write.update(bundle, cid, changes=changes, body=body, **how)
    return {"id": cid, "outcome": "updated" if got["changed"] else "seen",
            "changed": [k for k in got["changed"] if k != "generated"], "warnings": got["warnings"]}


def _one(bundle: Path, item: dict[str, Any], docs: dict[str, Document], types: dict[str, Any],
         **how: Any) -> dict[str, Any]:
    if item.get("id"):
        item = {**item, "id": write.clean_id(str(item["id"]))}
        if item["id"] in docs:
            if item.get("supersedes"):
                raise Refused(["`supersedes` is for a new concept; leave out the `id` of an existing one"])
            return _update(bundle, item, docs[item["id"]], **how)
    old = write.clean_id(str(item["supersedes"])) if item.get("supersedes") else ""
    if old and old not in docs:
        raise Refused([f"supersedes `{old}`, which is not in this bundle"])
    near = _candidates({**item, "supersedes": old}, docs, types)
    if near and near[0]["exact"]:
        return {"id": near[0]["id"], "outcome": "seen", "detail": "already captured from this message"}
    if near and item.get("new") is not True:
        return {"id": "", "outcome": "unsure", "candidates": [{k: v for k, v in c.items() if k != "exact"}
                                                             for c in near[:5]]}

    fields = {k: v for k, v in item.items() if k not in _ITEM_KEYS}
    body = item.get("body") or ""
    if item.get("note"):
        body = _with_note(body, _note_line(item, normalize_sources(item)))
    if old:    # find out now if the old page cannot be changed
        write.update(bundle, old, changes=[("set", "status", "deprecated")], **{**how, "dry_run": True})
    got = write.add(bundle, fields, body, cid=item.get("id"), **how)
    if old and not how["dry_run"]:
        write.update(bundle, old, changes=[("set", "status", "deprecated"),
                                           ("set", "superseded_by", f"/{got['id']}.md")], **how)
    return {"id": got["id"], "outcome": "added", "warnings": got["warnings"], **({"replaces": old} if old else {})}


def _shape(item: Any) -> None:
    if not isinstance(item, dict):
        raise Refused(["each item must be a JSON object"])
    for key in ("body", "note", "note_date", "supersedes", "id"):
        if item.get(key) is not None and not isinstance(item[key], str):
            raise Refused([f"`{key}` must be text"])
    if not normalize_sources(item):
        raise Refused(["say where this came from: add `sources` with the message id or link"])


def capture(bundle: Path, data: Any, *, by: str = TOOL_ACTOR, repo: Path | None = None,
            dry_run: bool = False, allow_sensitive: bool = False) -> dict[str, Any]:
    """Write every item that is clear, and report the ones that need a decision."""
    bundle = write._require_bundle(bundle)
    if isinstance(data, dict) and ("items" in data or "messages" in data):
        items, messages = data.get("items") or [], data.get("messages") or []
        extra = set(data) - {"items", "messages"}
        if extra:
            raise Refused([f"next to `items` and `messages`, `{sorted(extra)[0]}` has no meaning"])
    else:
        items, messages = data if isinstance(data, list) else [data], []
    if not isinstance(items, list) or not isinstance(messages, list):
        raise Refused(["`items` and `messages` must be lists"])
    _load_store(bundle)

    # Items are compared with what was there before the batch: one message can
    # hold two tasks.
    docs = dict(iter_concepts(bundle))
    types = types_of(bundle)
    how = {"by": by, "repo": repo, "dry_run": dry_run,
           "sensitive": "allow" if allow_sensitive else "refuse"}
    results = []
    pending: set[str] = set()
    for n, item in enumerate(items, 1):
        label = str(item.get("title") or item.get("id") or "") if isinstance(item, dict) else ""
        try:
            _shape(item)
            if item.get("id") and write.clean_id(item["id"]) in docs:
                # An earlier item may have changed it.
                cid = write.clean_id(item["id"])
                docs[cid] = Document.load(docs[cid].path) if not dry_run else docs[cid]
            res = _one(bundle, item, docs, types, **how)
        except OKFError as exc:
            res = {"id": "", "outcome": "refused",
                   "problems": exc.problems if isinstance(exc, Refused) else [str(exc)]}
        if res["outcome"] in ("unsure", "refused") and isinstance(item, dict):
            pending |= _identities(item)
        results.append({"item": n, "title": label, **res})
    done = {identity(m) for m in messages} - {""} - pending
    if done and not dry_run:
        _remember(bundle, done)
    return {"written": not dry_run, "items": results, "messages_done": len(done),
            "needs_decision": sum(r["outcome"] in ("unsure", "refused") for r in results)}
