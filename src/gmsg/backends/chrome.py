"""Google Chrome AppleScript backend."""
from __future__ import annotations

import base64
import json
import re
import subprocess
import time as _time

from ..config import CHROME_BUNDLE_ID, MESSAGES_ORIGIN, MESSAGES_URL, PROFILE_DIRECTORY
from ..routes import resolve_route
from ..utils import is_messages_url, js_string
from .common import aria_direction, aria_timestamp, has_new_exact_sent_message, run_app_backend


def run_osascript(script: str, timeout: int = 30) -> str:
    return subprocess.check_output(
        ["/usr/bin/osascript"],
        input=script,
        text=True,
        timeout=timeout,
    ).strip()


def chrome_running() -> bool:
    try:
        out = run_osascript(f'application id "{CHROME_BUNDLE_ID}" is running', timeout=5)
        return out.lower() == "true"
    except Exception:
        return False


def open_chrome_messages() -> None:
    subprocess.run(["/usr/bin/open", "-b", CHROME_BUNDLE_ID, MESSAGES_URL], check=False)


def chrome_js(js: str, timeout: int = 30) -> str:
    encoded = base64.b64encode(js.encode("utf-8")).decode("ascii")
    safe_js = (
        "(() => {"
        f"if (location.origin !== {js_string(MESSAGES_ORIGIN)}) "
        "throw new Error('Refusing JavaScript outside the exact Google Messages origin');"
        f"const b = atob('{encoded}');"
        "const bytes = Uint8Array.from(b, c => c.charCodeAt(0));"
        "return eval(new TextDecoder('utf-8').decode(bytes));"
        "})()"
    )
    script = (
        f'tell application id "{CHROME_BUNDLE_ID}" '
        "to tell active tab of front window to execute javascript "
        + json.dumps(safe_js)
    )
    return run_osascript(script, timeout=timeout)


def ensure_chrome_messages() -> None:
    if not chrome_running():
        open_chrome_messages()
    else:
        try:
            has_window = run_osascript(
                f'tell application id "{CHROME_BUNDLE_ID}" to count windows',
                timeout=5,
            )
            if int(has_window or "0") == 0:
                open_chrome_messages()
            else:
                url = run_osascript(
                    f'tell application id "{CHROME_BUNDLE_ID}" '
                    "to get URL of active tab of front window",
                    timeout=5,
                )
                if not is_messages_url(url):
                    open_chrome_messages()
        except Exception:
            open_chrome_messages()

    deadline = _time.time() + 30
    last = ""
    while _time.time() < deadline:
        try:
            last = chrome_js("location.href", timeout=5)
            if is_messages_url(last):
                return
        except Exception as exc:
            last = str(exc)
        _time.sleep(0.5)
    raise RuntimeError(f"Chrome did not open Google Messages: {last}")


def chrome_status_data() -> dict:
    ensure_chrome_messages()
    raw = chrome_js("""JSON.stringify({
      url: location.href,
      title: document.title,
      body: document.body.innerText.slice(0, 500),
      conversation_count: document.querySelectorAll('a[role="option"]').length,
      account: (document.querySelector('a[aria-label^="Google Account"]') || {}).getAttribute?.('aria-label') || ''
    })""", timeout=10)
    data = json.loads(raw)
    if not is_messages_url(data.get("url", "")):
        raise RuntimeError("Chrome active tab left the exact Google Messages origin")
    on_welcome = "/welcome" in data.get("url", "") or "Welcome to Google Messages" in data.get("body", "")
    paired = data.get("conversation_count", 0) > 0 and not on_welcome
    return {
        "ok": True,
        "paired": paired,
        "detail": "Google Messages automation is ready." if paired else "Chrome opened, but Google Messages is not signed in or paired.",
        "url": data.get("url", ""),
        "title": data.get("title", ""),
        "auth_mode": "chrome",
        "profile_directory": PROFILE_DIRECTORY,
        "conversation_count": data.get("conversation_count", 0),
        "account": data.get("account", ""),
    }


def chrome_require_paired() -> dict:
    status = chrome_status_data()
    if not status.get("paired"):
        raise RuntimeError(status.get("detail") or "Google Messages is not ready")
    return status


def chrome_list_chats(limit: int) -> list[dict]:
    chrome_require_paired()
    raw = chrome_js(f"""JSON.stringify(Array.from(document.querySelectorAll('a[role="option"]'))
      .filter(el => {{ const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; }})
      .slice(0, {int(limit)})
      .map((el, i) => {{
        const parts = (el.innerText || '').trim().split('\\n');
        return {{index: String(i + 1), title: parts[0] || '', preview: parts.slice(1).join(' '), url: el.href || ''}};
      }}))""", timeout=10)
    return json.loads(raw)


def chrome_click_chat(recipient: str) -> dict:
    chrome_require_paired()
    recipient = resolve_route(recipient)
    js = rf"""(() => {{
      const norm = s => (s || '').normalize('NFKC').toLowerCase().replace(/\s+/gu, ' ').trim();
      const composerTitle = label => ((label || '').match(/^Type .+? message to\s+(.+)$/u) || [,''])[1].trim();
      const target = norm({js_string(recipient)});
      if (!target) return JSON.stringify({{ok:false, error:'Recipient title cannot be empty'}});
      const currentBoxes = Array.from(document.querySelectorAll('textarea[aria-label]')).filter(box => {{
        const rect = box.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0 && !!composerTitle(box.getAttribute('aria-label'));
      }});
      const currentMatches = currentBoxes.filter(box => norm(composerTitle(box.getAttribute('aria-label'))) === target);
      if (currentMatches.length > 1) return JSON.stringify({{ok:false, error:'Current conversation title is ambiguous'}});
      if (currentMatches.length === 1) {{
        const currentTitle = composerTitle(currentMatches[0].getAttribute('aria-label'));
        return JSON.stringify({{ok:true, title:currentTitle, alreadyOpen:true}});
      }}
      const links = Array.from(document.querySelectorAll('a[role="option"]')).filter(link => {{
        const rect = link.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      }});
      const matches = links.filter(link => {{
        const title = (link.innerText || '').trim().split(/\n/)[0] || '';
        return norm(title) === target;
      }});
      if (matches.length !== 1) return JSON.stringify({{
        ok:false,
        error: matches.length ? 'Conversation title is ambiguous' : 'Conversation not found',
        seen:links.slice(0,20).map(a=>(a.innerText||'').trim().split(/\n/)[0])
      }});
      const found = matches[0];
      const title = (found.innerText || '').trim().split(/\n/)[0] || '';
      found.click();
      return JSON.stringify({{ok:true, title, alreadyOpen:false}});
    }})()"""
    result = json.loads(chrome_js(js, timeout=10))
    if not result.get("ok") or result.get("alreadyOpen"):
        return result

    expected = result.get("title", recipient)
    deadline = _time.time() + 5
    while _time.time() < deadline:
        ready_raw = chrome_js(f"""(() => {{
          const norm = s => (s || '').normalize('NFKC').toLowerCase().replace(/\\s+/gu, ' ').trim();
          const composerTitle = label => ((label || '').match(/^Type .+? message to\\s+(.+)$/u) || [,''])[1].trim();
          const wanted = norm({js_string(expected)});
          const boxes = Array.from(document.querySelectorAll('textarea[aria-label]')).filter(box => {{
            const rect = box.getBoundingClientRect();
            const actual = norm(composerTitle(box.getAttribute('aria-label')));
            return rect.width > 0 && rect.height > 0 && !!wanted && actual === wanted;
          }});
          return JSON.stringify({{ready: boxes.length === 1, count: boxes.length}});
        }})()""", timeout=5)
        ready = json.loads(ready_raw)
        if ready.get("ready"):
            return result
        _time.sleep(0.2)
    return {"ok": False, "error": "Selected conversation did not become exact and ready"}


def chrome_history(recipient: str, limit: int = 20) -> dict:
    clicked = chrome_click_chat(recipient)
    if not clicked.get("ok"):
        return clicked
    items = []
    for _ in range(25):
        raw = chrome_js(f"""JSON.stringify(Array.from(document.querySelectorAll('mws-text-message-part, mws-image-message-part'))
          .filter(el => {{ const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; }})
          .slice(-{int(limit)})
          .map(el => ({{text:(el.innerText || '').trim(), aria:(el.getAttribute('aria-label') || '').trim(), tag:el.tagName}})))""", timeout=10)
        items = json.loads(raw)
        if items:
            break
        _time.sleep(0.2)
    messages = []
    for item in items:
        aria = item.get("aria", "")
        text = item.get("text", "")
        direction = aria_direction(aria)
        body = text
        if "said:" in aria:
            body = re.sub(r"^.*?said:\s*", "", aria)
            body = re.sub(r"\. Received on.*$|\. Sent on.*$|\. Read\..*$|\. Delivered\..*$|\. Pending.*$", "", body)
        if "You said:" in aria or "You sent:" in aria:
            body = re.sub(r"^.*?said:\s*|^.*?sent:\s*", "", aria)
            body = re.sub(r"\. Sent on.*$|\. Read\..*$|\. Delivered\..*$|\. Pending.*$", "", body)
        messages.append({"direction": direction, "body": body, "timestamp": aria_timestamp(aria), "raw_aria": aria[:160]})
    return {"ok": True, "conversation": clicked.get("title"), "messages": messages, "count": len(messages)}


def chrome_send(recipient: str, message: str, draft: bool = False) -> dict:
    clicked = chrome_click_chat(recipient)
    if not clicked.get("ok"):
        return clicked
    js = rf"""(() => {{
      const norm = s => (s || '').normalize('NFKC').toLowerCase().replace(/\s+/gu, ' ').trim();
      const composerTitle = label => ((label || '').match(/^Type .+? message to\s+(.+)$/u) || [,''])[1].trim();
      const expected = norm({js_string(clicked.get('title') or recipient)});
      const boxes = Array.from(document.querySelectorAll('textarea[aria-label]'));
      const matches = boxes.filter(box => {{
        const rect = box.getBoundingClientRect();
        const actual = norm(composerTitle(box.getAttribute('aria-label')));
        return rect.width > 0 && rect.height > 0 && actual === expected;
      }});
      if (matches.length !== 1) return JSON.stringify({{ok:false,error:'Exact recipient composer not found'}});
      const box = matches[0];
      box.focus();
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
      setter.call(box, {js_string(message)});
      box.dispatchEvent(new InputEvent('input', {{bubbles:true, inputType:'insertText', data:{js_string(message)}}}));
      box.dispatchEvent(new Event('change', {{bubbles:true}}));
      return JSON.stringify({{ok:true, drafted:box.value}});
    }})()"""
    drafted = json.loads(chrome_js(js, timeout=10))
    if not drafted.get("ok"):
        return drafted
    if draft:
        return {"ok": True, "sent": False, "detail": "Message drafted.", "conversation": clicked.get("title")}

    def normalize_message_text(value: str) -> str:
        # Google Messages aria text can normalize NBSPs, narrow spaces, and emoji
        # variation selectors differently than the textarea value. Compare the
        # human-visible text, not byte-for-byte DOM trivia.
        return re.sub(r"\s+", " ", (value or "").replace("\u200b", "").replace("\ufe0f", "").strip())

    wanted = normalize_message_text(message)

    baseline = chrome_history(recipient, limit=20)
    if not baseline.get("ok"):
        return {"ok": False, "sent": False, "error": "Unable to capture send-verification baseline"}
    baseline_messages = baseline.get("messages", [])

    def verify_sent() -> bool:
        deadline = _time.time() + 20
        while _time.time() < deadline:
            verify = chrome_history(recipient, limit=20)
            if verify.get("ok") and has_new_exact_sent_message(
                baseline_messages,
                verify.get("messages", []),
                wanted,
                normalize_message_text,
            ):
                return True
            _time.sleep(1)
        return False

    # The exact composer was focused inside the verified origin above. Activate
    # the bundle-bound Chrome process, use its native send shortcut, and still
    # require a new exact outgoing message before claiming success.
    refocus_raw = chrome_js(rf"""(() => {{
      const norm = s => (s || '').normalize('NFKC').toLowerCase().replace(/\s+/gu, ' ').trim();
      const composerTitle = label => ((label || '').match(/^Type .+? message to\s+(.+)$/u) || [,''])[1].trim();
      const expected = norm({js_string(clicked.get('title') or recipient)});
      const matches = Array.from(document.querySelectorAll('textarea[aria-label]')).filter(box => {{
        const rect = box.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0 && norm(composerTitle(box.getAttribute('aria-label'))) === expected;
      }});
      if (matches.length !== 1) return JSON.stringify({{ok:false,error:'Exact recipient composer lost focus'}});
      matches[0].focus();
      return JSON.stringify({{ok:true}});
    }})()""", timeout=10)
    refocused = json.loads(refocus_raw)
    if not refocused.get("ok"):
        return {"ok": False, "sent": False, "error": refocused.get("error") or "Exact recipient composer lost focus"}
    run_osascript(
        f'tell application id "{CHROME_BUNDLE_ID}" to activate\n'
        'delay 0.2\n'
        'tell application "System Events" to key code 36 using command down',
        timeout=10,
    )
    if verify_sent():
        return {"ok": True, "sent": True, "detail": "Message sent.", "conversation": clicked.get("title")}

    # Some composer states ignore Cmd+Return. Keep the explicit button as a
    # verified fallback; neither action is reported as successful on its own.
    click_raw = chrome_js("""(() => {
      const buttons = Array.from(document.querySelectorAll('button[data-e2e-send-text-button], button[aria-label="Send RCS message"], button[aria-label="Send SMS"]'));
      const button = buttons.find(b => {
        const r = b.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && !b.disabled && b.getAttribute('aria-disabled') !== 'true';
      });
      if (!button) return JSON.stringify({ok:false,error:'Send button not found or disabled'});
      button.click();
      return JSON.stringify({ok:true, aria:button.getAttribute('aria-label') || ''});
    })()""", timeout=10)
    clicked_button = json.loads(click_raw)
    if clicked_button.get("ok") and verify_sent():
        return {"ok": True, "sent": True, "detail": "Message sent.", "conversation": clicked.get("title")}

    return {"ok": False, "sent": False, "error": clicked_button.get("error") or "Message was composed but not verified as sent", "conversation": clicked.get("title")}


def chrome_main(args) -> int:
    return run_app_backend(
        args,
        open_app=open_chrome_messages,
        pair_text="Chrome opened to Google Messages. Sign in or pair there, then rerun `gmsg status`.",
        status=chrome_status_data,
        ready_text="Google Messages automation is ready.",
        list_chats=chrome_list_chats,
        history=chrome_history,
        send=chrome_send,
    )
