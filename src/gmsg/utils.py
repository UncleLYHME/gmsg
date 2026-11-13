"""Small shared helpers."""
from __future__ import annotations

import json
import unicodedata
from urllib.parse import urlsplit


def js_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def norm(s: str) -> str:
    normalized = unicodedata.normalize("NFKC", s or "").lower()
    return " ".join(normalized.split())


def exact_title_match(expected: str, actual: str) -> bool:
    """Return true only for the same nonempty normalized conversation title."""
    wanted = norm(expected)
    return bool(wanted and wanted == norm(actual))


def is_messages_url(value: str) -> bool:
    """Return true only for HTTPS pages on the exact Google Messages host."""
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "messages.google.com"
            and parsed.port in {None, 443}
        )
    except ValueError:
        return False


def applescript_string(value: str) -> str:
    """Encode a value as an AppleScript string literal."""
    return json.dumps(value, ensure_ascii=False)
