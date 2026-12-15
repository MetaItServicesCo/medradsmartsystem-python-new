"""Endpoint privacy filter.

This runs *before* anything is written to the local database, so a sensitive
window title never reaches disk, a backup, the network, or the API. Filtering
server-side would be too late — the data would already exist in three places.

Do not weaken any of this without a deliberate, recorded decision.
"""

from __future__ import annotations

import re

from .config import BROWSERS, KEEP_BROWSER_TITLES, TITLE_ALLOWLIST

MAX_TITLE_LENGTH = 160

SCRUB_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[\w\.\-+]+@[\w\.\-]+\.\w+"), "[email]"),
    (re.compile(r"\b(?:\d[ \-]?){13,19}\b"), "[card]"),
    (re.compile(r"\b\d{9,}\b"), "[number]"),
]

# A title containing any of these is dropped in full — not scrubbed, dropped.
SENSITIVE_WORDS = frozenset(
    {
        "bank", "password", "salary", "payroll", "medical", "health", "clinic",
        "insurance", "whatsapp", "hospital", "prescription", "login", "sign in",
    }
)


def filter_title(app: str | None, title: str | None) -> str | None:
    """Return the title that may be stored, or None to record app-name-only."""
    if not title:
        return None

    key = (app or "").lower()
    allowed = key in TITLE_ALLOWLIST or (KEEP_BROWSER_TITLES and key in BROWSERS)
    if not allowed:
        return None

    lowered = title.lower()
    if any(word in lowered for word in SENSITIVE_WORDS):
        return None

    for pattern, replacement in SCRUB_PATTERNS:
        title = pattern.sub(replacement, title)

    return title[:MAX_TITLE_LENGTH]
