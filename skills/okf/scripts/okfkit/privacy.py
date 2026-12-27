"""Spot text that should not be kept in a bundle.

Git keeps what is committed, even after it is deleted, so the time to notice a
password is before the file is written. This finds well-known shapes. It cannot
promise that text is safe.
"""

from __future__ import annotations

import re
from typing import Any

# Formats that are a credential and nothing else.
_CREDENTIALS = [
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")),
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})")),
    ("a Slack token", re.compile(r"\bxox[abeprs]-[A-Za-z0-9-]{10,}")),
    ("a Slack webhook", re.compile(r"hooks\.slack\.com/services/T\w+/B\w+/\w{10,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("a Stripe key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{16,}")),
    ("an API key", re.compile(r"\bsk-(?=[\w-]*\d)(?=[\w-]*[A-Z])[A-Za-z0-9_-]{20,}")),
    ("a signed token (JWT)", re.compile(r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}")),
]
_ASSIGNED = re.compile(
    r"\b(password|passwd|passcode|passphrase|pwd|secret|api[ _-]?key|access[ _-]?token|pin)\b"
    r"[\"'`*]*\s*(?:is\b|:|=)\s*[\"'`*]*([^\s\"'`,;<>(){}\[\]$]{4,})", re.I)
_URL_LOGIN = re.compile(r"://[^/\s:@]+:([^@\s/]{3,})@")
_CARD = re.compile(r"(?<![\w.-])[3-6]\d{3}(?:[ -]?\d{4}){2}[ -]?\d{3,4}(?![\w-])")
_HEADER = re.compile(r"^[>*\s]*(From|Sent|To|Cc|Subject|Date)\*{0,2}:", re.M | re.I)
_WROTE = re.compile(r"^[>\s]*On .{6,120} wrote:\s*$", re.M)
_PLACEHOLDER = re.compile(r"example|changeme|placeholder|redacted|password|xxx|\*\*\*|^\.+$", re.I)


def _mask(text: str) -> str:
    return f"{text[:4]}…" if len(text) > 8 else "…"


def _luhn(text: str) -> bool:
    digits = [int(c) for c in text if c.isdigit()][::-1]
    return sum(sum(divmod(d * 2, 10)) if i % 2 else d for i, d in enumerate(digits)) % 10 == 0


def credentials(text: str, known: str = "") -> list[str]:
    """Things that are certainly a credential format, masked. `known` text is not news."""
    return [f"contains what looks like {what} ({_mask(m.group())})"
            for what, rx in _CREDENTIALS for m in rx.finditer(text)
            if not m.group().endswith("EXAMPLE") and m.group() not in known]


def suspicious(text: str, known: str = "") -> list[str]:
    """Things a person should look at: they are often, but not always, private."""
    out = []
    for m in _ASSIGNED.finditer(text):
        value = m.group(2).rstrip(".")
        if re.search(r"\d", value) and re.search(r"[^\W\d]", value) and "/" not in value \
                and not _PLACEHOLDER.search(value) and value not in known:
            out.append(f"seems to give a {m.group(1).lower()} ({_mask(value)})")
    out += [f"has a login inside a URL ({_mask(m.group(1))})" for m in _URL_LOGIN.finditer(text)
            if not _PLACEHOLDER.search(m.group(1)) and m.group(1) not in ("pass", "pwd", "secret")
            and m.group(1) not in known]
    out += ["contains what looks like a card number" for m in _CARD.finditer(text) if _luhn(m.group()) and m.group() not in known]
    def whole(t: str) -> bool:
        return len({h.lower() for h in _HEADER.findall(t)}) >= 3 or bool(_WROTE.search(t))
    if whole(text) and not whole(known):
        out.append("looks like a whole message; keep a short summary and cite the message instead")
    return out


def text_of(fm: dict[str, Any], body: str) -> str:
    """Everything a concept says, without its sources' addresses."""
    def flat(value: Any, key: str = "") -> list[str]:
        if isinstance(value, dict):
            return [t for k, v in value.items() for t in flat(v, str(k))]
        if isinstance(value, list):
            return [t for v in value for t in flat(v, key)]
        return [] if key in ("anchor_sha", "resource") else [f"{key}: {value}"]
    links = [str(s.get("resource")) for s in fm.get("sources") or [] if isinstance(s, dict)] \
        if isinstance(fm.get("sources"), list) else []
    # A login in a link matters. A long number in one is only an id.
    logins = [u for u in links if credentials(u) or _URL_LOGIN.search(u)]
    return "\n".join([*flat(fm), *logins, "", body])
