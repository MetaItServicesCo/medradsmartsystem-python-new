"""Agent configuration.

Sampling constants live here rather than in a config file: they are part of what
the monitoring notice promises employees, so changing one is a code change that
someone reviews, not a field an admin can quietly edit.
"""

from __future__ import annotations

import os
from pathlib import Path

# --- server ---------------------------------------------------------------
# MedRad's address (the site people open, e.g. https://medrad.example.com).
# Normally entered once when the laptop is connected (MedRad shows it beside the
# pairing code, and the one-click link carries it) and then saved. Before that:
# the MEDRAD_SERVER_URL env var, then an address build-agent.ps1 baked in, if any.
try:
    from ._build import DEFAULT_SERVER_URL as _BAKED_SERVER_URL
except ImportError:
    _BAKED_SERVER_URL = ""

SERVER_URL = os.environ.get("MEDRAD_SERVER_URL", _BAKED_SERVER_URL).rstrip("/")
API_PREFIX = "/api/v1"
HTTP_TIMEOUT_SEC = 20.0

# --- sampling -------------------------------------------------------------
SAMPLE_INTERVAL_SEC = 15  # how often the foreground window is checked
IDLE_THRESHOLD_SEC = 300  # 5 min without input counts as idle
MIN_BLOCK_SEC = 120  # shorter runs are absorbed as interruptions
GAP_TOLERANCE_SEC = 45  # missing samples beyond this mean the agent wasn't running
UPLOAD_INTERVAL_SEC = 60  # how often the outbox is flushed (MedRad may say otherwise)
STATE_POLL_SEC = 60  # how often MedRad is asked whether the person is checked in

# How long finished samples are kept locally after they have been uploaded.
LOCAL_RETENTION_DAYS = 7

_default_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MedRad Agent"
DB_DIR = Path(os.environ.get("MEDRAD_AGENT_DIR", _default_dir))
TOKEN_FILE = DB_DIR / "device.token"
SERVER_FILE = DB_DIR / "server.txt"
INSTANCE_FILE = DB_DIR / "instance.json"


def db_path_for(employee_id: int) -> Path:
    """One store per person, not one per machine, so two people on a shared
    laptop never have their activity mixed. MEDRAD_AGENT_DB forces a path (tests)."""
    override = os.environ.get("MEDRAD_AGENT_DB")
    if override:
        return Path(override)
    return DB_DIR / f"employee-{employee_id}.db"


# --- privacy --------------------------------------------------------------
# Window titles are kept only for these apps; everything else is recorded as an
# app name with no title. Start narrow and widen deliberately.
TITLE_ALLOWLIST = {
    "code", "code - insiders", "devenv", "idea64", "pycharm64", "sublime_text",
    "windowsterminal", "wt", "terminal", "iterm2", "cmd", "powershell",
    "claude", "slack", "teams", "outlook", "postman", "docker desktop",
}

# Browsers are where personal life leaks in. Titles are kept but scrubbed; set
# this to False to record browsers as app-name-only.
KEEP_BROWSER_TITLES = True
BROWSERS = {"chrome", "firefox", "msedge", "safari", "brave", "opera", "arc"}
