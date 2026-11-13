"""Runtime configuration for gmsg."""
from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULT_STATE_DIR = Path.home() / ".config/gmsg"
ROUTES_PATH = Path(os.environ.get("GMSG_ROUTES_PATH", str(DEFAULT_STATE_DIR / "routes.json"))).expanduser()
AUTOMATION_USER_DATA_DIR = Path(os.environ.get("GMSG_USER_DATA_DIR", str(DEFAULT_STATE_DIR / "chrome-profile"))).expanduser()
PROFILE_DIRECTORY = os.environ.get("GMSG_PROFILE_DIRECTORY", "Default")
AUTH_MODE = os.environ.get("GMSG_AUTH_MODE", "chrome").lower()
MESSAGES_URL = "https://messages.google.com/web/conversations"
MESSAGES_ORIGIN = "https://messages.google.com"
CHROME_BUNDLE_ID = "com.google.Chrome"
LITE_BUNDLE_ID = os.environ.get("GMSG_LITE_BUNDLE_ID", "").strip()

_AUTH_MODES = {"chrome", "lite", "automation"}
_BUNDLE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")

if AUTH_MODE not in _AUTH_MODES:
    supported = ", ".join(sorted(_AUTH_MODES))
    raise RuntimeError(f"Unsupported GMSG_AUTH_MODE {AUTH_MODE!r}; choose one of: {supported}")
if AUTH_MODE == "lite" and not _BUNDLE_ID_RE.fullmatch(LITE_BUNDLE_ID):
    raise RuntimeError(
        "Lite mode requires a trusted GMSG_LITE_BUNDLE_ID, for example the bundle identifier "
        "reported by macOS for the installed wrapper."
    )
