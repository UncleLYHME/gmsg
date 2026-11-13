"""Playwright isolated-profile backend."""
from __future__ import annotations

import json
import re
import sys

from ..config import (
    AUTH_MODE,
    AUTOMATION_USER_DATA_DIR,
    DEFAULT_STATE_DIR,
    MESSAGES_URL,
    PROFILE_DIRECTORY,
)
from ..routes import resolve_route
from ..security import harden_managed_tree, harden_private_tree, private_umask
from ..utils import exact_title_match, is_messages_url, norm
from .common import aria_direction, aria_timestamp, print_chats, print_history, print_json

try:
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright
except Exception:  # pragma: no cover - exercised in environments without Playwright
    sync_playwright = None
    PWTimeout = TimeoutError


def get_page(headless: bool = True):
    """Launch a browser on Messages with owner-only persistent state."""
    if sync_playwright is None:
        raise RuntimeError("Playwright is required for browser automation. Install with `pip install gmsg[playwright]`.")
    default_profile = DEFAULT_STATE_DIR / "chrome-profile"
    if AUTOMATION_USER_DATA_DIR.expanduser().absolute() == default_profile.absolute():
        profile_dir = harden_managed_tree(AUTOMATION_USER_DATA_DIR, DEFAULT_STATE_DIR)
    else:
        profile_dir = harden_private_tree(AUTOMATION_USER_DATA_DIR)
    p = sync_playwright().start()

    chrome_args = ["--disable-dev-shm-usage"]
    if PROFILE_DIRECTORY:
        chrome_args.append(f"--profile-directory={PROFILE_DIRECTORY}")

    try:
        with private_umask():
            context = p.chromium.launch_persistent_context(
                str(profile_dir),
                headless=headless,
                channel="chrome",
                viewport={"width": 1280, "height": 800},
                args=chrome_args,
            )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(MESSAGES_URL, wait_until="domcontentloaded", timeout=30000)
        _require_messages_origin(page)
    except Exception:
        p.stop()
        raise

    return p, None, context, page


def close_browser(p, browser, context) -> None:
    try:
        context.close()
    finally:
        if browser is not None:
            browser.close()
        p.stop()


def _require_messages_origin(page) -> None:
    if not is_messages_url(page.url):
        raise RuntimeError("Refusing browser automation outside the exact Google Messages origin")


def _composer_title(label: str) -> str:
    match = re.fullmatch(r"Type .+? message to\s+(.+)", label or "")
    return match.group(1).strip() if match else ""


def status_data(page) -> dict:
    try:
        url = page.url
        if not is_messages_url(url):
            return {"ok": False, "paired": False, "error": "Page is not the exact Google Messages origin"}
        has_conversations = False
        try:
            has_conversations = page.locator("a[role='option']").count() > 0
        except Exception:
            has_conversations = False
        on_welcome = "/welcome" in url or "Welcome to Google Messages" in (page.locator("body").inner_text(timeout=2000) or "")
        paired = ("/conversations" in url) and not on_welcome and has_conversations
        return {
            "ok": True,
            "paired": paired,
            "detail": "Google Messages automation is ready." if paired else "Not paired or Google session expired. Run 'gmsg pair'.",
            "url": url,
            "title": page.title(),
            "auth_mode": AUTH_MODE,
            "profile_directory": PROFILE_DIRECTORY,
            "conversation_count": page.locator("a[role='option']").count() if not on_welcome else 0,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _wait_for_convs(page, timeout=25000):
    _require_messages_origin(page)
    try:
        page.wait_for_selector("a[role='option']", timeout=timeout)
    except PWTimeout:
        return False
    page.wait_for_timeout(1000)
    return True


def _find_chat(page, recipient: str):
    """Click one exact conversation title and return its display title."""
    if not _wait_for_convs(page):
        return None

    recipient = resolve_route(recipient)
    target = norm(recipient)
    if not target:
        return None
    links = page.locator("a[role='option']")
    matches = []
    for i in range(links.count()):
        link = links.nth(i)
        if not link.is_visible():
            continue
        title = (link.inner_text() or "").strip().split("\n")[0]
        if exact_title_match(recipient, title):
            matches.append((link, title))
    if len(matches) != 1:
        return None
    link, title = matches[0]
    link.click()
    _require_messages_origin(page)
    boxes = page.locator("textarea[aria-label]")
    for _ in range(25):
        exact_boxes = []
        for index in range(boxes.count()):
            box = boxes.nth(index)
            if not box.is_visible():
                continue
            label = box.get_attribute("aria-label") or ""
            actual = _composer_title(label)
            if exact_title_match(title, actual):
                exact_boxes.append(box)
        if len(exact_boxes) == 1:
            return title
        page.wait_for_timeout(200)
    return None


def list_chats(page, limit: int) -> list[dict]:
    if not _wait_for_convs(page):
        return []

    raw = page.evaluate(f"""
        JSON.stringify(Array.from(document.querySelectorAll("a[role='option']"))
          .filter(el => {{ const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; }})
          .slice(0, {limit})
          .map((el, i) => ({{
            index: String(i + 1),
            title: (el.innerText || '').trim().split('\\n')[0] || '',
            preview: (el.innerText || '').trim().split('\\n').slice(1).join(' '),
            url: el.href || ''
          }})))
    """)
    return json.loads(raw)


def get_history(page, recipient: str, limit: int = 20) -> dict:
    """Fetch recent messages from a conversation."""
    selected = _find_chat(page, recipient)
    if not selected:
        return {"ok": False, "error": f"Conversation not found: {recipient}"}

    page.wait_for_timeout(2000)

    raw = page.evaluate(f"""
        JSON.stringify(Array.from(document.querySelectorAll("mws-text-message-part, mws-image-message-part, mws-reply-message-part"))
          .filter(el => {{ const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; }})
          .slice(-{limit})
          .map(el => ({{
            text: (el.innerText || '').trim(),
            aria: (el.getAttribute('aria-label') || '').trim(),
            tag: el.tagName,
          }})))
    """)
    items = json.loads(raw)
    messages = []
    for item in items:
        aria = item.get("aria", "")
        text = item.get("text", "")
        direction = aria_direction(aria)
        # Extract message text from aria or innerText
        body = text
        if "said:" in aria:
            body = re.sub(r"^.*?said:\s*", "", aria)
            body = re.sub(r"\. Received on.*$|\. Sent on.*$|\. Read\..*$|\. Pending.*$", "", body)
        if "You said:" in aria or "You sent:" in aria:
            body = re.sub(r"^.*?said:\s*|^.*?sent:\s*", "", aria)
            body = re.sub(r"\. Sent on.*$|\. Read\..*$|\. Delivered.*$", "", body)
        messages.append({
            "direction": direction,
            "body": body,
            "timestamp": aria_timestamp(aria),
            "raw_aria": aria[:120],
        })

    return {"ok": True, "messages": messages, "count": len(messages)}


def send_message(page, recipient: str, message: str, draft: bool = False) -> dict:
    """Click recipient conversation, compose message, optionally send."""
    selected = _find_chat(page, recipient)
    if not selected:
        return {"ok": False, "error": f"Conversation not found: {recipient}"}

    page.wait_for_timeout(2500)
    _require_messages_origin(page)

    boxes = page.locator("textarea[aria-label]")
    matching_boxes = []
    for index in range(boxes.count()):
        box = boxes.nth(index)
        if not box.is_visible():
            continue
        label = box.get_attribute("aria-label") or ""
        actual = _composer_title(label)
        if exact_title_match(selected, actual):
            matching_boxes.append(box)
    if len(matching_boxes) != 1:
        return {"ok": False, "error": "Message field not found"}
    msg_box = matching_boxes[0]

    msg_box.focus()
    msg_box.fill(message)
    page.wait_for_timeout(1500)

    if not draft:
        normalize = lambda value: re.sub(r"\s+", " ", (value or "").strip())
        wanted = normalize(message)

        def sent_texts() -> list[str]:
            _require_messages_origin(page)
            return page.evaluate("""() => Array.from(
                document.querySelectorAll('[role="row"] mws-conversation-message-item')
              ).filter(item => (item.getAttribute('aria-label') || '').includes('You said:'))
               .map(item => {
                 const sent = item.querySelector('[data-test-id="message-text"], mws-text-message-part');
                 return sent ? sent.innerText.trim() : '';
               })""")

        baseline = sum(1 for value in sent_texts() if normalize(value) == wanted)
        buttons = page.locator(
            'button[data-e2e-send-text-button], '
            'button[aria-label="Send RCS message"], '
            'button[aria-label="Send SMS"]'
        )
        available = []
        for index in range(buttons.count()):
            button = buttons.nth(index)
            if button.is_visible() and button.is_enabled():
                available.append(button)
        if len(available) != 1:
            return {"ok": False, "sent": False, "error": "Exact send button not found"}
        available[0].click(timeout=3000)
        for _ in range(20):
            page.wait_for_timeout(1000)
            if sum(1 for value in sent_texts() if normalize(value) == wanted) > baseline:
                return {"ok": True, "sent": True, "detail": "Message sent."}
        return {"ok": False, "sent": False, "error": "Send action was not verified"}

    return {"ok": True, "sent": False, "detail": "Message drafted."}


def cmd_status(page, args) -> int:
    data = status_data(page)
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    elif data.get("paired"):
        print("Google Messages automation is ready.")
    else:
        print("Not paired:", data.get("detail", "unknown"))
    return 0 if data.get("ok") else 1


def cmd_chats(page, args) -> int:
    chats = list_chats(page, args.limit)
    if args.json:
        print_json({"ok": True, "chats": chats})
    else:
        print_chats(chats)
    return 0


def cmd_history(page, args) -> int:
    return print_history(get_history(page, args.to, limit=args.limit), args)


def cmd_send(page, args) -> int:
    result = send_message(page, args.to, args.text, draft=args.draft)
    if result.get("ok"):
        verb = "prepared" if args.draft else "sent"
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(f"Message {verb}.")
    else:
        print(f"gmsg: {result.get('error', 'unknown error')}", file=sys.stderr)
        return 1
    return 0
