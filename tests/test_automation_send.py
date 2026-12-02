"""Draft composition and send guards in the automation backend, against a fake page."""
import json
import os
import stat
import types

import pytest
from fake_page import FakeMessagesPage

from gmsg.backends import playwright as automation

BODY = '  Line one\n"quoted" \\ backslash, ünïcode 💬  '
OPENED = ("open", "Test Chat")
COMPOSED = ("compose", "Test Chat", BODY)
PRESSED = ("press-send",)


@pytest.mark.parametrize(
    "composer_prefix",
    ["Type an RCS message to", "Type an SMS message to", "Type a text message to"],
)
def test_draft_types_the_exact_body_into_the_named_conversation_and_never_sends(composer_prefix):
    page = FakeMessagesPage(["Other Chat", "Test Chat", "Test Chat 2"], composer_prefix=composer_prefix)

    result = automation.send_message(page, "test  chat", BODY, draft=True)

    assert result == {"ok": True, "sent": False, "detail": "Message drafted."}
    assert page.actions == [OPENED, COMPOSED]
    assert page.outgoing == []


def test_draft_follows_a_route_alias_to_its_exact_target(sandbox):
    sandbox.seed_routes({"aliases": {"example": "Test Chat"}})
    page = FakeMessagesPage(["Other Chat", "Test Chat"])

    result = automation.send_message(page, "Example", BODY, draft=True)

    assert result["ok"] is True
    assert page.actions == [OPENED, COMPOSED]


@pytest.mark.parametrize("draft", [True, False])
@pytest.mark.parametrize(
    ("titles", "recipient"),
    [
        pytest.param(["Test Chat", "test  chat"], "Test Chat", id="ambiguous-title"),
        pytest.param(["Test Chat Group", "My Test Chat"], "Test Chat", id="partial-title"),
        pytest.param(["Test Chat"], "Test", id="title-prefix"),
        pytest.param(["Test Chat"], "   ", id="blank-recipient"),
        pytest.param([], "Test Chat", id="no-conversations"),
    ],
)
def test_nothing_is_opened_or_typed_without_exactly_one_matching_conversation(titles, recipient, draft):
    page = FakeMessagesPage(titles)

    result = automation.send_message(page, recipient, BODY, draft=draft)

    assert result == {"ok": False, "error": f"Conversation not found: {recipient}"}
    assert page.actions == []


def test_ambiguous_alias_stops_before_any_page_action(sandbox):
    sandbox.seed_routes({"aliases": {"Example": "Test Chat", "example": "Other Chat"}})
    page = FakeMessagesPage(["Test Chat", "Other Chat"])

    with pytest.raises(ValueError, match="ambiguous"):
        automation.send_message(page, "example", BODY, draft=True)

    assert page.actions == []


def test_refuses_to_type_when_the_page_opens_another_conversation():
    page = FakeMessagesPage(["Test Chat", "Other Chat"])
    page.on_open = lambda: page.show_composer("Other Chat")

    result = automation.send_message(page, "Test Chat", BODY)

    assert result["ok"] is False
    assert page.actions == [OPENED]


def test_refuses_to_type_when_the_composer_changes_before_typing():
    page = FakeMessagesPage(["Test Chat", "Other Chat"])

    def another_conversation_takes_over():
        if OPENED in page.actions:
            page.show_composer("Other Chat")

    page.on_wait = another_conversation_takes_over

    result = automation.send_message(page, "Test Chat", BODY)

    assert result == {"ok": False, "error": "Message field not found"}
    assert page.actions == [OPENED]


@pytest.mark.parametrize("leaves", ["on_open", "on_wait"])
@pytest.mark.parametrize(
    "elsewhere",
    ["https://accounts.google.com/signin", "https://messages.google.com.example.test/web/conversations"],
)
def test_refuses_to_type_once_the_tab_leaves_the_messages_origin(elsewhere, leaves):
    page = FakeMessagesPage()

    def navigate_away():
        if OPENED in page.actions:
            page.url = elsewhere

    # Either straight after the conversation is clicked, or while it settles.
    setattr(page, leaves, navigate_away)

    with pytest.raises(RuntimeError, match="outside the exact Google Messages origin"):
        automation.send_message(page, "Test Chat", BODY, draft=True)

    assert page.actions == [OPENED]


def test_history_is_refused_once_the_tab_leaves_the_messages_origin():
    page = FakeMessagesPage()
    page.on_open = lambda: setattr(page, "url", "https://accounts.google.com/signin")

    with pytest.raises(RuntimeError, match="outside the exact Google Messages origin"):
        automation.get_history(page, "Test Chat")


def test_history_is_refused_when_the_page_opens_another_conversation():
    page = FakeMessagesPage(["Test Chat", "Other Chat"])
    page.on_open = lambda: page.show_composer("Other Chat")

    # The fake page rejects any attempt to read messages, so a result proves none was made.
    result = automation.get_history(page, "Test Chat")

    assert result == {"ok": False, "error": "Conversation not found: Test Chat"}


def test_refuses_to_press_send_once_the_tab_leaves_the_messages_origin():
    page = FakeMessagesPage()

    def navigate_after_typing():
        if COMPOSED in page.actions:
            page.url = "https://example.test/"

    page.on_wait = navigate_after_typing

    with pytest.raises(RuntimeError, match="outside the exact Google Messages origin"):
        automation.send_message(page, "Test Chat", BODY)

    assert page.actions == [OPENED, COMPOSED]


@pytest.mark.parametrize(
    "buttons",
    [
        pytest.param([], id="no-button"),
        pytest.param([{"enabled": False}], id="disabled"),
        pytest.param([{"visible": False}], id="hidden"),
        pytest.param([{}, {}], id="two-candidates"),
    ],
)
def test_live_send_needs_exactly_one_usable_send_button(buttons):
    page = FakeMessagesPage()
    page.send_buttons = [page.send_button(**state) for state in buttons]

    result = automation.send_message(page, "Test Chat", BODY)

    assert result == {"ok": False, "sent": False, "error": "Exact send button not found"}
    assert page.actions == [OPENED, COMPOSED]
    assert page.outgoing == []


def test_live_send_presses_send_once_and_confirms_the_new_message():
    page = FakeMessagesPage()
    page.outgoing = [BODY]  # the same text sent earlier

    result = automation.send_message(page, "Test Chat", BODY)

    assert result == {"ok": True, "sent": True, "detail": "Message sent."}
    assert page.actions == [OPENED, COMPOSED, PRESSED]
    assert page.outgoing == [BODY, BODY]


def test_live_send_is_not_confirmed_by_an_identical_earlier_message():
    page = FakeMessagesPage()
    page.outgoing = [BODY]
    page.delivers = False

    result = automation.send_message(page, "Test Chat", BODY)

    assert result == {"ok": False, "sent": False, "error": "Send action was not verified"}
    # One press only: an unverified send must not be retried into a duplicate.
    assert page.actions == [OPENED, COMPOSED, PRESSED]


def command(**overrides):
    values = {"to": "Test Chat", "text": BODY, "draft": True, "json": False}
    values.update(overrides)
    return types.SimpleNamespace(**values)


def test_send_command_reports_a_draft_without_echoing_the_body(capsys):
    plain = automation.cmd_send(FakeMessagesPage(), command())
    as_json = automation.cmd_send(FakeMessagesPage(), command(json=True))

    out = capsys.readouterr().out.splitlines()
    assert (plain, as_json) == (0, 0)
    assert out[0] == "Message prepared."
    assert json.loads(out[1]) == {"ok": True, "sent": False, "detail": "Message drafted."}


def test_failed_send_command_exits_1_with_one_terminal_safe_line(capsys):
    recipient = "Missing\x1b]0;spoof\x07"

    code = automation.cmd_send(FakeMessagesPage(), command(to=recipient))

    captured = capsys.readouterr()
    assert (code, captured.out) == (1, "")
    assert captured.err == "gmsg: Conversation not found: Missing\\u001b]0;spoof\\u0007\n"


def test_failed_send_command_reports_json_when_asked(capsys):
    code = automation.cmd_send(FakeMessagesPage(), command(to="Missing Chat", json=True))

    captured = capsys.readouterr()
    assert (code, captured.err) == (1, "")
    assert json.loads(captured.out) == {"ok": False, "error": "Conversation not found: Missing Chat"}


class FakeDriver:
    """Stands in for the Playwright driver; the browser it launches lands on ``landing_url``."""

    def __init__(self, landing_url: str):
        self.landing_url = landing_url
        self.chromium = self
        self.launches = []
        self.stopped = 0
        self.page = types.SimpleNamespace(url="about:blank", goto=self._goto)

    def start(self):
        return self

    def launch_persistent_context(self, user_data_dir, **_options):
        umask = os.umask(0)
        os.umask(umask)
        self.launches.append({"profile": user_data_dir, "umask": umask})
        return types.SimpleNamespace(pages=[self.page], close=lambda: None)

    def _goto(self, _url, **_options):
        self.page.url = self.landing_url

    def stop(self):
        self.stopped += 1


def test_browser_launch_keeps_its_profile_owner_only(monkeypatch, sandbox):
    driver = FakeDriver("https://messages.google.com/web/conversations")
    monkeypatch.setattr(automation, "sync_playwright", lambda: driver)
    profile = sandbox.state_dir / "chrome-profile"
    umask_before = os.umask(0o022)

    try:
        _driver, _browser, _context, page = automation.get_page()
        umask_after = os.umask(umask_before)
    finally:
        os.umask(umask_before)

    assert page is driver.page
    assert driver.launches == [{"profile": str(profile), "umask": 0o077}]
    assert umask_after == 0o022
    assert stat.S_IMODE(os.lstat(profile).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(sandbox.state_dir).st_mode) == 0o700
    assert driver.stopped == 0


def test_browser_launch_stops_when_it_lands_outside_messages(monkeypatch):
    driver = FakeDriver("https://accounts.google.com/signin")
    monkeypatch.setattr(automation, "sync_playwright", lambda: driver)

    with pytest.raises(RuntimeError, match="outside the exact Google Messages origin"):
        automation.get_page()

    assert driver.stopped == 1
