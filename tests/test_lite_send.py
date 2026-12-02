"""Draft composition and send guards in the Lite backend, against a fake osascript."""
import json
import re

import pytest

from gmsg import cli
from gmsg.backends import lite, lite_macos

MESSAGES_URL = "https://messages.google.com/web/conversations"
BODY = 'He wrote "hi" \\ back, ünïcode 💬'
RECEIVED = "Test Chat said: Earlier reply. Received on Monday at 9:00 AM."


def sent_label(body: str) -> str:
    return f"You said: {body}. Sent on Monday at 9:05 AM. Delivered."


def literal(script: str, name: str) -> str:
    """Decode the string literal an AppleScript assigns to ``name``."""
    return json.loads(re.search(rf"^set {name} to (.*)$", script, re.MULTILINE).group(1))


class FakeLite:
    """Stands in for osascript, `open`, and the Lite wrapper's accessibility tree.

    ``typed`` holds ``(text, composer title)`` for every composer fill,
    ``searched`` the titles looked up, and ``send_keys`` counts send keystrokes.
    """

    def __init__(self):
        self.url = MESSAGES_URL
        self.paired = True  # False: the window shows no conversation list or composer
        self.open_title = "Test Chat"  # the conversation whose composer is showing
        self.history = [RECEIVED]  # message labels in the open conversation
        self.search_opens = None  # the title a search result opens; default: the one searched
        self.switches_to = None  # a conversation that takes over once text is typed
        self.delivers = False  # True: the send keystroke posts the typed text
        self.typed = []
        self.searched = []
        self.tree_reads = 0
        self.send_keys = 0
        self.recovery_keystrokes = 0
        self.launched = []

    def tree(self) -> str:
        lines = ["AXWindow | n=Google Messages | d= | v="]
        if self.paired:
            lines.append("AXHeading | n=Conversations list | d= | v=")
            lines.extend(f"AXGroup | n={label} | d= | v=" for label in self.history)
            lines.append(f"AXTextArea | n=Type an RCS message to {self.open_title} | d= | v=")
        return "\n".join(lines) + "\n"

    def run(self, argv, **_options):
        self.launched.append(argv)

    def check_output(self, argv, *, input, text, timeout):
        assert argv == ["/usr/bin/osascript"]
        script = input
        if "exists (" in script:
            return "true\n"
        if script.rstrip().endswith("to count windows"):
            return "1\n"
        if "on findWebArea(e)" in script:
            return self.url + "\n"
        if "on collect(e)" in script:
            self.tree_reads += 1
            return self.tree()
        if "on pressStart(e)" in script:
            wanted = literal(script, "wanted")
            self.searched.append(wanted)
            self.open_title = wanted if self.search_opens is None else self.search_opens
            return f"AXHeading|{wanted}\n"
        if "set value of ta to msg" in script:
            self.typed.append((literal(script, "msg"), literal(script, "wanted")))
            if self.switches_to:
                self.open_title = self.switches_to
            return self.typed[-1][0] + "\n"
        if "key code 36" in script:
            self.send_keys += 1
            if self.delivers:
                self.history.append(sent_label(self.typed[-1][0]))
            return "sent-keyed\n"
        if "keystroke" in script:
            self.recovery_keystrokes += 1
            return "\n"
        raise AssertionError(f"unexpected AppleScript: {script[:80]}")


@pytest.fixture
def app(monkeypatch):
    fake = FakeLite()
    monkeypatch.setattr(lite_macos, "subprocess", fake)
    monkeypatch.setattr(cli, "AUTH_MODE", "lite")
    return fake


def test_draft_fills_the_exact_composer_and_never_presses_send(app):
    result = lite.lite_send("test  chat", BODY, draft=True)

    assert result == {
        "ok": True,
        "sent": False,
        "detail": "Message drafted in Google Messages Lite.",
        "conversation": "Test Chat",
    }
    assert app.typed == [(BODY, "Test Chat")]
    assert app.searched == []
    assert app.send_keys == 0


def test_draft_searches_for_an_alias_target_when_another_conversation_is_open(app, sandbox):
    sandbox.seed_routes({"aliases": {"example": "Test Chat"}})
    app.open_title = "Other Chat"

    result = lite.lite_send("Example", BODY, draft=True)

    assert result["ok"] is True
    assert app.searched == ["Test Chat"]
    assert app.typed == [(BODY, "Test Chat")]
    assert app.send_keys == 0


def test_refuses_to_type_when_search_opens_another_conversation(app):
    app.open_title = "Other Chat"
    app.search_opens = "Test Chat Group"

    result = lite.lite_send("Test Chat", BODY)

    assert result == {"ok": False, "error": "Selected result did not open the exact requested conversation"}
    assert app.typed == []
    assert app.send_keys == 0


def test_blank_recipient_is_refused_without_searching_or_typing(app):
    result = lite.lite_send("   ", BODY)

    assert result == {"ok": False, "error": "Recipient title cannot be empty"}
    assert app.searched == []
    assert app.typed == []


def test_wrapper_outside_messages_is_refused_without_any_keystroke(app):
    app.url = "https://messages.google.com.example.test/web/conversations"

    with pytest.raises(RuntimeError, match="outside the exact Google Messages origin"):
        lite.lite_send("Test Chat", BODY)

    assert app.typed == []
    assert (app.send_keys, app.recovery_keystrokes) == (0, 0)


@pytest.mark.parametrize(
    "action",
    [
        pytest.param(lambda: lite.lite_collect(), id="read"),
        pytest.param(lambda: lite.lite_search_and_open("Test Chat"), id="search"),
        pytest.param(lambda: lite.lite_set_textarea(BODY, "Test Chat"), id="type"),
        pytest.param(lambda: lite.lite_press_send("Test Chat"), id="press-send"),
    ],
)
def test_every_wrapper_action_rechecks_the_origin_itself(action, app):
    # A wrapper can navigate between two steps of one command, so no action
    # may rely on an earlier step's check.
    app.url = "https://example.test/"

    with pytest.raises(RuntimeError, match="outside the exact Google Messages origin"):
        action()

    assert (app.tree_reads, app.searched, app.typed, app.send_keys) == (0, [], [], 0)


def test_unpaired_wrapper_is_never_typed_into(app):
    app.paired = False

    with pytest.raises(RuntimeError, match="no paired conversation"):
        lite.lite_send("Test Chat", BODY, draft=True)

    assert app.typed == []
    assert app.send_keys == 0


def test_live_send_is_abandoned_when_the_conversation_changes_after_typing(app):
    app.switches_to = "Other Chat"
    app.search_opens = "Other Chat"

    result = lite.lite_send("Test Chat", BODY)

    assert result == {"ok": False, "sent": False, "error": "Unable to capture send-verification baseline"}
    assert app.typed == [(BODY, "Test Chat")]
    assert app.send_keys == 0


def test_live_send_presses_send_once_and_confirms_the_new_message(app):
    app.history = [RECEIVED, sent_label(BODY)]  # the same text sent earlier
    app.delivers = True

    result = lite.lite_send("Test Chat", BODY)

    assert result == {
        "ok": True,
        "sent": True,
        "detail": "Message sent via Google Messages Lite.",
        "conversation": "Test Chat",
    }
    assert app.typed == [(BODY, "Test Chat")]
    assert app.send_keys == 1


def test_live_send_is_not_confirmed_by_an_identical_earlier_message(app):
    app.history = [RECEIVED, sent_label(BODY)]

    result = lite.lite_send("Test Chat", BODY)

    assert result == {
        "ok": False,
        "sent": False,
        "error": "Message was composed/sent-clicked but not verified in Lite history",
        "conversation": "Test Chat",
    }
    # One keystroke only: an unverified send must not be retried into a duplicate.
    assert app.send_keys == 1


def test_draft_command_runs_end_to_end(app, run_gmsg):
    result = run_gmsg("send", "--to", "Test Chat", "--draft", stdin=BODY + "\n")

    assert (result.code, result.out, result.err) == (0, "Message prepared.\n", "")
    assert app.typed == [(BODY, "Test Chat")]
    assert app.send_keys == 0
