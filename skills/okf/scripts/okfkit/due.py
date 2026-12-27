"""What needs attention: late, due soon, waiting on somebody, or due for a second look."""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from .document import is_current_status, iter_concepts, parse_timestamp, stale_state, unparseable
from .profiles import is_closed, shown, types_of

GROUPS = ("overdue", "soon", "waiting", "recheck", "unreadable", "later", "undated")


def _day(raw: Any) -> _dt.date | None:
    """The calendar date as written. A due date is a day, not a moment."""
    return _dt.date.fromisoformat(str(raw)[:10]) if parse_timestamp(raw) else None


def same_person(want: str, value: Any) -> bool:
    def bare(x: Any) -> str:
        return str(x).casefold().replace("human:", "", 1)
    return any(bare(want) == bare(v) for v in (value if isinstance(value, list) else [value]))


def collect(bundle: Path, *, today: _dt.date | None = None, days: int = 7, owner: str = "",
            only: set[str] | None = None) -> dict[str, Any]:
    today = today or _dt.date.today()
    types = types_of(bundle)
    out: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
    for cid, doc in iter_concepts(bundle):
        fm = doc.frontmatter
        kind = types.get(str(fm.get("type")))
        if not is_current_status(fm) or is_closed(kind, fm) or (only is not None and cid not in only):
            continue
        if owner and not same_person(owner, fm.get("x-okf-owner")):
            continue
        raw, state = fm.get("x-okf-due"), fm.get("x-okf-state")
        due = _day(raw)
        fresh = stale_state(fm, today)
        if raw not in (None, "") and due is None:
            group = "unreadable"
        elif due and due < today:
            group = "overdue"
        elif due and due <= today + _dt.timedelta(days=days):
            group = "soon"
        elif state in ("waiting", "blocked"):
            group = "waiting"
        elif fresh == "stale":
            group = "recheck"
        elif fresh == "malformed":
            group = "unreadable"
        elif due:
            group = "later"
        elif kind and "x-okf-due" in kind.fields and "x-okf-state" in kind.fields:
            group = "undated"
        else:
            continue
        out[group].append({
            "id": cid, "type": fm.get("type"), "title": fm.get("title") or cid,
            "state": state, "owner": fm.get("x-okf-owner"), "waiting_on": fm.get("x-okf-waiting-on"),
            "due": str(raw) if raw not in (None, "") else None,
            "recheck": str(fm.get("stale_after") or "") or None,
            "labels": shown(kind, fm)})
    for rows in out.values():
        rows.sort(key=lambda r: (r["due"] or r["recheck"] or "9999", r["id"]))
    return {"today": today.isoformat(), "days": days, **out, "broken_files": unparseable(bundle)}
