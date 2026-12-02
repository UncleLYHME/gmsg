"""Draft composition and send guards in the Chrome backend, against a fake osascript."""
import base64
import json
import re
import shutil
import subprocess

import pytest

from gmsg import cli
from gmsg.backends import chrome

MESSAGES_URL = "https://messages.google.com/web/conversations"
BODY = 'Line one\n"quoted" \\ backslash </script> 💬'
SELECTED = {"ok": True, "title": "Test Chat", "alreadyOpen": True}
RECEIVED = "Test Chat said: Earlier reply. Received on Monday at 9:00 AM."
NOT_SENT = (0, 0)
NODE = shutil.which("node")
# Evaluates a generated page script the way a tab on ``origin`` would.
WRAPPER_HARNESS = """
const [wrapper, origin] = process.argv.slice(1);
globalThis.location = {origin};
globalThis.ran = false;
let outcome;
try { outcome = {value: eval(wrapper)}; } catch (error) { outcome = {error: String(error.message)}; }
console.log(JSON.stringify({...outcome, ran: globalThis.ran}));
"""
PROBE = """globalThis.ran = true; 'ünïcode 💬 "quoted"'"""


def sent_label(body: str) -> str:
    return f"You said: {body}. Sent on Monday at 9:05 AM. Delivered."


class FakeChrome:
    """Stands in for osascript, `open`, and a Chrome tab on Messages for Web.

    Page scripts are answered from the attributes below; the page-side matching
    they implement is not modelled. ``composed`` holds every compose script that
    ran, ``send_keys`` and ``button_presses`` count the two live-send actions.
    """

    def __init__(self):
        self.url = MESSAGES_URL  # what the active tab is showing
        self.status_url = None  # set to simulate a tab that navigates mid-command
        self.reaches_messages = True  # False: `open` never brings Messages to the front
        self.conversation_count = 3
        self.page_text = "Conversations"
        self.selections = [SELECTED]  # answers to "select this recipient"; the last one repeats
        self.composer_ready = True
        self.composition = {"ok": True, "drafted": BODY}
        self.refocus = {"ok": True}
        self.history = [RECEIVED]  # aria labels of the open conversation's messages
        self.delivered_by = None  # "keys" or "button": the send action this page honours
        self.scripted = {}  # exact page script -> canned result
        self.wrappers = []
        self.selected = []
        self.composed = []
        self.opened = []
        self.send_keys = 0
        self.button_presses = 0

    # --- subprocess seam ---

    def run(self, argv, **_options):
        self.opened.append(argv)
        if self.reaches_messages:
            self.url = MESSAGES_URL

    def check_output(self, argv, *, input, text, timeout):
        assert argv == ["/usr/bin/osascript"]
        script = input
        if "execute javascript " in script:
            return self._page_script(script)
        if "is running" in script:
            return "true\n"
        if "count windows" in script:
            return "1\n"
        if "URL of active tab" in script:
            return self.url + "\n"
        if "key code 36 using command down" in script:
            assert 'tell application id "com.google.Chrome" to activate' in script
            self.send_keys += 1
            self._deliver("keys")
            return "\n"
        raise AssertionError(f"unexpected AppleScript: {script[:80]}")

    # --- the tab ---

    def _deliver(self, action: str) -> None:
        if self.delivered_by == action:
            self.history.append(sent_label(BODY))

    def _page_script(self, script: str) -> str:
        target, source = script.split("execute javascript ", 1)
        assert target == 'tell application id "com.google.Chrome" to tell active tab of front window to '
        wrapper = json.loads(source)  # the whole remainder must be one string literal
        self.wrappers.append(wrapper)
        encoded = re.search(r"atob\('([A-Za-z0-9+/=]+)'\)", wrapper).group(1)
        payload = base64.b64decode(encoded).decode("utf-8")
        if payload in self.scripted:
            return self.scripted[payload]
        if payload == "location.href":
            return self.url
        if "conversation_count" in payload:
            return json.dumps(
                {
                    "url": self.status_url or self.url,
                    "title": "Google Messages for web",
                    "body": self.page_text,
                    "conversation_count": self.conversation_count,
                    "account": "",
                }
            )
        if "alreadyOpen" in payload:
            self.selected.append(payload)
            answer = self.selections[0] if len(self.selections) == 1 else self.selections.pop(0)
            return json.dumps(answer)
        if "ready:" in payload:
            return json.dumps({"ready": self.composer_ready, "count": int(self.composer_ready)})
        if "mws-text-message-part" in payload:
            return json.dumps([{"text": "", "aria": label, "tag": "MWS-TEXT-MESSAGE-PART"} for label in self.history])
        if "drafted:" in payload:
            self.composed.append(payload)
            return json.dumps(self.composition)
        if "lost focus" in payload:
            return json.dumps(self.refocus)
        if "data-e2e-send-text-button" in payload:
            self.button_presses += 1
            self._deliver("button")
            return json.dumps({"ok": True, "aria": "Send RCS message"})
        raise AssertionError(f"unexpected page script: {payload[:80]}")

    @property
    def send_actions(self):
        return (self.send_keys, self.button_presses)


@pytest.fixture
def app(monkeypatch):
    fake = FakeChrome()
    monkeypatch.setattr(chrome, "subprocess", fake)
    monkeypatch.setattr(cli, "AUTH_MODE", "chrome")
    return fake


def test_draft_composes_for_the_exact_conversation_and_never_sends(app):
    result = chrome.chrome_send("Test Chat", BODY, draft=True)

    assert result == {"ok": True, "sent": False, "detail": "Message drafted.", "conversation": "Test Chat"}
    [composed] = app.composed
    # The body and title reach the page only as JSON string literals, never unescaped.
    assert json.dumps(BODY, ensure_ascii=False) in composed
    assert json.dumps("Test Chat") in composed
    assert '"quoted"' not in composed
    # Message text travels base64-encoded, so it cannot break out of the script osascript runs.
    assert all("quoted" not in wrapper for wrapper in app.wrappers)
    assert app.send_actions == NOT_SENT
    assert app.opened == []


@pytest.mark.skipif(NODE is None, reason="needs node to evaluate the generated page script")
@pytest.mark.parametrize(
    ("origin", "outcome"),
    [
        ("https://messages.google.com", {"value": 'ünïcode 💬 "quoted"', "ran": True}),
        ("https://messages.google.com.example.test", None),
        ("http://messages.google.com", None),
        ("https://example.test", None),
        ("null", None),
    ],
)
def test_page_scripts_only_run_on_the_exact_messages_origin(origin, outcome, app):
    app.scripted[PROBE] = "unused"
    chrome.chrome_js(PROBE)

    evaluated = subprocess.run(
        [NODE, "-e", WRAPPER_HARNESS, app.wrappers[-1], origin],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )

    refused = {"error": "Refusing JavaScript outside the exact Google Messages origin", "ran": False}
    assert json.loads(evaluated.stdout) == (outcome or refused)


def test_recipient_alias_is_resolved_before_the_conversation_is_selected(app, sandbox):
    sandbox.seed_routes({"aliases": {"example": "Test Chat"}})

    chrome.chrome_send("Example", BODY, draft=True)

    assert json.dumps("Test Chat") in app.selected[0]
    assert json.dumps("Example") not in app.selected[0]


def test_tab_that_never_reaches_messages_is_not_scripted(app):
    app.url = "https://example.test/inbox"
    app.reaches_messages = False

    with pytest.raises(RuntimeError, match="Chrome did not open Google Messages"):
        chrome.chrome_send("Test Chat", BODY)

    assert app.opened == [["/usr/bin/open", "-b", "com.google.Chrome", MESSAGES_URL]]
    assert app.composed == []
    assert app.send_actions == NOT_SENT


def test_tab_that_leaves_messages_mid_command_is_refused(app):
    app.status_url = "https://messages.google.com.example.test/web/conversations"

    with pytest.raises(RuntimeError, match="left the exact Google Messages origin"):
        chrome.chrome_send("Test Chat", BODY)

    assert app.composed == []
    assert app.send_actions == NOT_SENT


@pytest.mark.parametrize(
    "unpaired",
    [
        pytest.param({"conversation_count": 0}, id="no-conversations"),
        pytest.param({"page_text": "Welcome to Google Messages"}, id="welcome-page"),
    ],
)
def test_unpaired_session_refuses_before_composing(unpaired, app):
    vars(app).update(unpaired)

    with pytest.raises(RuntimeError, match="not signed in or paired"):
        chrome.chrome_send("Test Chat", BODY, draft=True)

    assert app.selected == []
    assert app.composed == []


def test_unresolved_recipient_is_reported_and_nothing_is_composed(app):
    app.selections = [{"ok": False, "error": "Conversation title is ambiguous"}]

    result = chrome.chrome_send("Test Chat", BODY)

    assert result == {"ok": False, "error": "Conversation title is ambiguous"}
    assert app.composed == []
    assert app.send_actions == NOT_SENT


def test_conversation_that_never_shows_its_composer_is_not_typed_into(app):
    app.selections = [{"ok": True, "title": "Test Chat", "alreadyOpen": False}]
    app.composer_ready = False

    result = chrome.chrome_send("Test Chat", BODY)

    assert result == {"ok": False, "error": "Selected conversation did not become exact and ready"}
    assert app.composed == []
    assert app.send_actions == NOT_SENT


def test_missing_exact_composer_stops_a_live_send(app):
    app.composition = {"ok": False, "error": "Exact recipient composer not found"}

    result = chrome.chrome_send("Test Chat", BODY)

    assert result == {"ok": False, "error": "Exact recipient composer not found"}
    assert app.send_actions == NOT_SENT


def test_live_send_is_abandoned_when_the_baseline_cannot_be_read(app):
    app.selections = [SELECTED, {"ok": False, "error": "Conversation not found"}]

    result = chrome.chrome_send("Test Chat", BODY)

    assert result == {"ok": False, "sent": False, "error": "Unable to capture send-verification baseline"}
    assert len(app.composed) == 1
    assert app.send_actions == NOT_SENT


def test_live_send_is_abandoned_when_the_composer_loses_focus(app):
    app.refocus = {"ok": False, "error": "Exact recipient composer lost focus"}

    result = chrome.chrome_send("Test Chat", BODY)

    assert result == {"ok": False, "sent": False, "error": "Exact recipient composer lost focus"}
    assert app.send_actions == NOT_SENT


@pytest.mark.parametrize(
    ("delivered_by", "send_actions"),
    [("keys", (1, 0)), ("button", (1, 1))],
)
def test_live_send_is_confirmed_by_a_new_outgoing_message(delivered_by, send_actions, app):
    app.history = [RECEIVED, sent_label(BODY)]  # the same text sent earlier
    app.delivered_by = delivered_by

    result = chrome.chrome_send("Test Chat", BODY)

    assert result == {"ok": True, "sent": True, "detail": "Message sent.", "conversation": "Test Chat"}
    assert app.send_actions == send_actions


def test_live_send_is_not_confirmed_by_an_identical_earlier_message(app):
    app.history = [RECEIVED, sent_label(BODY)]

    result = chrome.chrome_send("Test Chat", BODY)

    assert result == {
        "ok": False,
        "sent": False,
        "error": "Message was composed but not verified as sent",
        "conversation": "Test Chat",
    }
    # Each send action is tried once; neither is repeated into a duplicate.
    assert app.send_actions == (1, 1)


def test_draft_command_runs_end_to_end_through_an_alias(app, sandbox, run_gmsg):
    sandbox.seed_routes({"aliases": {"example": "Test Chat"}})

    result = run_gmsg("send", "--to", "example", "--draft", "--json", stdin=BODY + "\n")

    assert (result.code, result.err) == (0, "")
    assert json.loads(result.out) == {
        "ok": True,
        "sent": False,
        "detail": "Message drafted.",
        "conversation": "Test Chat",
    }
    assert json.dumps(BODY, ensure_ascii=False) in app.composed[0]
    assert app.send_actions == NOT_SENT


def test_failed_send_command_exits_1_with_a_json_result_when_asked(app, run_gmsg):
    app.selections = [{"ok": False, "error": "Conversation not found"}]

    result = run_gmsg("send", "--to", "Test Chat", "--json", stdin=BODY + "\n")

    assert (result.code, result.err) == (1, "")
    assert json.loads(result.out) == {"ok": False, "error": "Conversation not found"}
    assert app.send_actions == NOT_SENT


def test_send_command_reports_an_unpaired_session_and_exits_1(app, run_gmsg):
    app.conversation_count = 0

    result = run_gmsg("send", "--to", "Test Chat", stdin=BODY + "\n")

    assert (result.code, result.out) == (1, "")
    assert result.err == "gmsg: Chrome opened, but Google Messages is not signed in or paired.\n"
    assert app.composed == []
    assert app.send_actions == NOT_SENT
