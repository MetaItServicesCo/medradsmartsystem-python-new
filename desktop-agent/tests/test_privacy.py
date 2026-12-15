"""The privacy filter is a promise made to employees, not an implementation
detail. These are the cases the README states as verified behaviour."""

from __future__ import annotations

import pytest

from medrad_agent.privacy import MAX_TITLE_LENGTH, filter_title


def test_allowlisted_app_keeps_its_title():
    assert filter_title("code", "tracker.py - Tracker") == "tracker.py - Tracker"


def test_unlisted_app_is_recorded_app_name_only():
    assert filter_title("notepad", "family budget 2026.txt") is None


def test_browser_titles_kept_when_enabled():
    assert filter_title("chrome", "FastAPI docs") == "FastAPI docs"


@pytest.mark.parametrize(
    "title",
    [
        "HBL bank login",
        "Payroll — March salary",
        "WhatsApp Web",
        "Reset your password",
        "Medical report",
    ],
)
def test_sensitive_titles_are_dropped_entirely(title):
    # Dropped, not scrubbed: a partially-redacted medical title is still a
    # medical title.
    assert filter_title("chrome", title) is None


def test_email_is_scrubbed():
    assert filter_title("code", "fix bug for ali@metait.pk") == "fix bug for [email]"


def test_long_number_sequence_is_scrubbed():
    assert filter_title("code", "invoice 123456789012") == "invoice [number]"


def test_card_number_is_scrubbed():
    assert "[card]" in filter_title("code", "test 4111 1111 1111 1111")


def test_title_is_truncated():
    assert len(filter_title("code", "x" * 500)) == MAX_TITLE_LENGTH


def test_empty_title_is_none():
    assert filter_title("code", "") is None
    assert filter_title("code", None) is None


def test_unknown_app_name_is_tolerated():
    assert filter_title(None, "anything") is None
