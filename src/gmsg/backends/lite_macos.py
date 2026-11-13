"""Stable macOS application targeting and origin checks for the Lite backend."""
from __future__ import annotations

import subprocess

from ..config import LITE_BUNDLE_ID, MESSAGES_ORIGIN
from ..utils import applescript_string, is_messages_url

APP_TELL = f'application id {applescript_string(LITE_BUNDLE_ID)}'
PROCESS_TELL = f'first process whose bundle identifier is {applescript_string(LITE_BUNDLE_ID)}'
ORIGIN_GUARD = f'''
on findMessagesWebArea(e)
  tell application "System Events"
    try
      if role of e is "AXWebArea" then return e
    end try
    try
      repeat with child in UI elements of e
        set found to my findMessagesWebArea(child)
        if found is not missing value then return found
      end repeat
    end try
  end tell
  return missing value
end findMessagesWebArea

on requireMessagesOrigin(rootElement)
  set webArea to my findMessagesWebArea(rootElement)
  if webArea is missing value then error "Web area not found"
  tell application "System Events"
    try
      set currentURL to value of attribute "AXURL" of webArea as text
    on error
      set currentURL to value of attribute "AXDocument" of webArea as text
    end try
  end tell
  set expectedOrigin to {applescript_string(MESSAGES_ORIGIN)}
  if currentURL is not expectedOrigin and currentURL does not start with expectedOrigin & "/" then
    error "Refusing Lite automation outside the exact Google Messages origin"
  end if
end requireMessagesOrigin
'''
TEXTAREA_HANDLERS = '''
on countTextAreas(e, wanted)
  set total to 0
  tell application "System Events"
    try
      set n to name of e as text
      if role of e is "AXTextArea" and (n is "Type an RCS message to " & wanted or n is "Type an SMS message to " & wanted) then set total to total + 1
    end try
    try
      repeat with child in UI elements of e
        set total to total + my countTextAreas(child, wanted)
      end repeat
    end try
  end tell
  return total
end countTextAreas

on findTextArea(e, wanted)
  tell application "System Events"
    try
      set n to name of e as text
      if role of e is "AXTextArea" and (n is "Type an RCS message to " & wanted or n is "Type an SMS message to " & wanted) then return e
    end try
    try
      repeat with child in UI elements of e
        set found to my findTextArea(child, wanted)
        if found is not missing value then return found
      end repeat
    end try
  end tell
  return missing value
end findTextArea
'''


def run_osascript(script: str, timeout: int = 30) -> str:
    return subprocess.check_output(
        ["/usr/bin/osascript"],
        input=script,
        text=True,
        timeout=timeout,
    ).strip()


def running() -> bool:
    try:
        out = run_osascript(
            f'tell application "System Events" to exists ({PROCESS_TELL})',
            timeout=5,
        )
        return out.lower() == "true"
    except Exception:
        return False


def open_app() -> None:
    subprocess.run(
        ["/usr/bin/open", "-b", LITE_BUNDLE_ID],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def window_count() -> int:
    try:
        out = run_osascript(
            f'tell application "System Events" to tell {PROCESS_TELL} to count windows',
            timeout=5,
        )
        return int(out or "0")
    except Exception:
        return 0


def page_url() -> str:
    """Read the wrapper's current web-area URL from Accessibility."""
    script = f'''
on findWebArea(e)
  tell application "System Events"
    try
      if role of e is "AXWebArea" then return e
    end try
    try
      repeat with child in UI elements of e
        set found to my findWebArea(child)
        if found is not missing value then return found
      end repeat
    end try
  end tell
  return missing value
end findWebArea

tell application "System Events"
  tell {PROCESS_TELL}
    set webArea to my findWebArea(window 1)
    if webArea is missing value then error "Web area not found"
    try
      return value of attribute "AXURL" of webArea as text
    on error
      try
        return value of attribute "AXDocument" of webArea as text
      on error
        error "Wrapper does not expose its current page URL"
      end try
    end try
  end tell
end tell
'''
    return run_osascript(script, timeout=10)


def require_origin() -> str:
    url = page_url()
    if not is_messages_url(url):
        raise RuntimeError("Refusing Lite automation outside the exact Google Messages origin")
    return url
