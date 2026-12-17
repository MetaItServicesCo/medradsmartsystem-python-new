"""Contact details the model may save, checked against what the visitor actually said.

The model never decides a value on its own: a name, email, phone or company is
kept only if the visitor's own words contain it. Spoken input arrives as words
("john at gmail dot com"), so those are read as an address before comparing.
"""
from __future__ import annotations

import re

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SPOKEN = [(re.compile(r"\s+at\s+", re.I), "@"), (re.compile(r"\s+dot\s+", re.I), "."),
           (re.compile(r"\s*@\s*"), "@"), (re.compile(r"\s*\.\s*"), ".")]


def _as_written(text: str) -> str:
    """Visitor text with spoken addresses joined up, lower case, for matching emails."""
    out = text.casefold()
    for pattern, repl in _SPOKEN:
        out = pattern.sub(repl, out)
    return out


def _words(text: str) -> str:
    return " ".join(re.findall(r"[\w'&]+", text.casefold()))


def check(field: str, value: object, visitor_text: str) -> str | None:
    """The cleaned value if it is valid and the visitor said it, else None."""
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    if not value:
        return None
    if field == "email":
        value = value.casefold()
        if len(value) > 320 or not _EMAIL.match(value):
            return None
        return value if value in _as_written(visitor_text) else None
    if field == "phone":
        digits = re.sub(r"\D", "", value)
        if not 7 <= len(digits) <= 15 or len(value) > 40:
            return None
        return value if digits in re.sub(r"\D", "", visitor_text) else None
    if field in ("name", "company"):
        limit = 100 if field == "name" else 200
        if len(value) > limit or not re.search(r"[^\W\d_]", value):
            return None
        said = _words(visitor_text)
        return value if all(re.search(rf"(^| ){re.escape(w)}( |$)", said) for w in _words(value).split()) else None
    return None
