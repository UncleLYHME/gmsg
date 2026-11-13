"""Helpers shared by the backends: aria-label parsing, send checks, CLI output."""
from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable

from ..security import terminal_safe

# Status text Google Messages appends to a message's aria-label.
MESSAGE_SUFFIX_RE = r"\. Received on.*$|\. Sent on.*$|\. Read\..*$|\. Delivered\..*$|\. Pending.*$"
_TIMESTAMP_RE = re.compile(r"(?:Sent|Received|Read|Delivered)\s+on\s+(.*?)(?:\.|$)")


def aria_direction(aria: str) -> str:
    """Return "received" for another person's message aria-label, else "sent"."""
    if "said:" in aria and "You said:" not in aria and "You sent:" not in aria:
        return "received"
    return "sent"


def aria_timestamp(aria: str) -> str:
    match = _TIMESTAMP_RE.search(aria)
    return match.group(1).strip() if match else ""


def has_new_exact_sent_message(
    before: list[dict],
    after: list[dict],
    wanted: str,
    normalize: Callable[[str], str],
) -> bool:
    """Require an exact sent item in the extension of the prior sequence."""
    if not after:
        return False

    def keys(messages: list[dict]) -> list[tuple[str, str, str]]:
        return [
            (
                str(message.get("direction") or ""),
                normalize(message.get("body") or ""),
                str(message.get("timestamp") or ""),
            )
            for message in messages
        ]

    before_keys = keys(before)
    after_keys = keys(after)
    if before_keys == after_keys:
        return False

    overlap = 0
    if before_keys:
        for size in range(min(len(before_keys), len(after_keys)), 0, -1):
            if before_keys[-size:] == after_keys[:size] and len(after_keys) > size:
                overlap = size
                break
        if overlap == 0:
            return False

    return any(
        message.get("direction") == "sent"
        and normalize(message.get("body") or "") == wanted
        for message in after[overlap:]
    )


def print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False))


def print_error(message: str) -> None:
    print(f"gmsg: {terminal_safe(message)}", file=sys.stderr)


def print_chats(chats: list[dict]) -> None:
    for c in chats:
        preview = terminal_safe(c.get("preview", ""))
        if len(preview) > 120:
            preview = preview[:117] + "..."
        extra = f" — {preview}" if preview else ""
        print(f"{terminal_safe(c['index'])}. {terminal_safe(c['title'])}{extra}")


def print_history(result: dict, args) -> int:
    if args.json:
        print_json(result)
        return 0
    if not result.get("ok"):
        print_error(result.get("error", "unknown error"))
        return 1
    print(f"Conversation: {terminal_safe(result.get('conversation') or args.to)}\n")
    for msg in reversed(result.get("messages", [])):
        prefix = "→" if msg["direction"] == "received" else "←"
        timestamp = terminal_safe(msg["timestamp"])
        ts = f" ({timestamp})" if timestamp else ""
        print(f"  {prefix} {terminal_safe(msg['body'][:200])}{ts}")
    return 0


def run_app_backend(
    args,
    *,
    open_app: Callable[[], None],
    pair_text: str,
    status: Callable[[], dict],
    ready_text: str,
    list_chats: Callable[[int], list[dict]],
    history: Callable[[str, int], dict],
    send: Callable[..., dict],
    chats_extra: dict | None = None,
) -> int:
    """Run one CLI command for an app-driving backend (chrome, lite).

    Each backend supplies its own callables; output format and exit codes are
    shared so both backends behave the same at the CLI.
    """
    try:
        if args.command == "pair":
            open_app()
            print(pair_text)
            return 0
        if args.command == "status":
            data = status()
            if args.json:
                print_json(data)
            elif data.get("paired"):
                print(ready_text)
            else:
                print(data.get("detail", "Not ready."))
            return 0 if data.get("ok") else 1
        if args.command == "chats":
            chats = list_chats(args.limit)
            if args.json:
                print_json({"ok": True, "chats": chats, **(chats_extra or {})})
            else:
                print_chats(chats)
            return 0
        if args.command == "history":
            return print_history(history(args.to, args.limit), args)
        if args.command == "send":
            result = send(args.to, args.text, draft=args.draft)
            if args.json:
                print_json(result)
            elif result.get("ok"):
                verb = "prepared" if args.draft else "sent"
                print(f"Message {verb}.")
            else:
                print_error(result.get("error", "unknown error"))
                return 1
            return 0 if result.get("ok") else 1
        return 2
    except Exception as exc:
        if getattr(args, "json", False):
            print_json({"ok": False, "error": str(exc)})
        else:
            print_error(str(exc))
        return 1
