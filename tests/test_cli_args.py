"""Argument handling and the guards `gmsg` applies before any backend runs."""
import io

import pytest
from fake_page import FakeMessagesPage

from gmsg import cli
from gmsg.backends import playwright as automation
from gmsg.security import UnsafePathError

MODES = ("chrome", "lite", "automation")
SECRET = "s3cret-body"


@pytest.fixture
def dispatched(monkeypatch):
    """Replace every backend entry point with a recorder and return its calls."""
    calls = []

    def recorder(name):
        def entry(args, *_rest):
            calls.append((name, args))
            return 0

        return entry

    monkeypatch.setattr(cli, "chrome_main", recorder("chrome"))
    monkeypatch.setattr(cli, "lite_main", recorder("lite"))
    monkeypatch.setattr(cli, "playwright_main", recorder("automation"))
    return calls


@pytest.fixture
def browser(monkeypatch):
    """Hand the automation backend a fake page instead of launching a browser."""
    session = {"closed": 0}

    def install(page):
        def close(_driver, _browser, _context):
            session["closed"] += 1

        monkeypatch.setattr(cli, "AUTH_MODE", "automation")
        monkeypatch.setattr(cli, "get_page", lambda headless=True: ("driver", None, "context", page))
        monkeypatch.setattr(cli, "close_browser", close)
        return session

    return install


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(("flags", "draft"), [(["--draft"], True), ([], False)])
def test_send_hands_the_stdin_body_and_draft_choice_to_the_selected_backend(
    mode, flags, draft, monkeypatch, run_gmsg, dispatched
):
    monkeypatch.setattr(cli, "AUTH_MODE", mode)

    result = run_gmsg("send", "--to", "Test Chat", *flags, stdin="  first line\nsecond line\n\n")

    assert result.code == 0
    [(backend, args)] = dispatched
    assert backend == mode
    # Only the final newline a shell pipeline adds is dropped.
    assert (args.to, args.text, args.draft) == ("Test Chat", "  first line\nsecond line\n", draft)


@pytest.mark.parametrize(
    "option",
    [
        ["--text", SECRET],
        ["--message", SECRET],
        ["--message=" + SECRET],
        ["-m", SECRET],
        ["-m" + SECRET],
        ["--mes", SECRET],
        ["--text", ""],
    ],
)
def test_send_refuses_message_bodies_in_process_arguments(option, run_gmsg, dispatched):
    result = run_gmsg("send", "--to", "Test Chat", "--draft", *option, stdin="piped body\n")

    assert result.code == 2
    assert "message bodies must be provided by hidden prompt or standard input" in result.err
    assert SECRET not in result.out + result.err
    assert dispatched == []


@pytest.mark.parametrize("body", ["", "\n", " \t \n"])
def test_send_refuses_an_empty_message_body(body, run_gmsg, dispatched):
    result = run_gmsg("send", "--to", "Test Chat", stdin=body)

    assert result.code == 2
    assert "Message body cannot be empty" in result.err
    assert dispatched == []


def test_send_prompts_without_echo_at_a_terminal(monkeypatch, run_gmsg, dispatched):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

        def read(self, *_args):
            raise AssertionError("a terminal body must come from the hidden prompt")

    prompts = []

    def hidden_prompt(prompt):
        prompts.append(prompt)
        return "typed body"

    monkeypatch.setattr(cli.getpass, "getpass", hidden_prompt)

    result = run_gmsg("send", "--to", "Test Chat", "--draft", stdin=Terminal())

    assert result.code == 0
    assert len(prompts) == 1
    assert dispatched[0][1].text == "typed body"


def test_send_treats_a_closed_terminal_prompt_as_an_empty_body(monkeypatch, run_gmsg, dispatched):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    def closed_prompt(_prompt):
        raise EOFError

    monkeypatch.setattr(cli.getpass, "getpass", closed_prompt)

    result = run_gmsg("send", "--to", "Test Chat", stdin=Terminal())

    assert result.code == 2
    assert "Message body cannot be empty" in result.err
    assert dispatched == []


@pytest.mark.parametrize(
    ("argv", "complaint"),
    [
        (["send"], "--to"),
        (["send", "--to"], "--to"),
        (["send", "--to", "Test Chat", "--drafts"], "--drafts"),
        (["send", "--to", "Test Chat", "stray"], "stray"),
        (["sned", "--to", "Test Chat"], "sned"),
        (["history"], "--to"),
        (["history", "--to", "Test Chat", "--limit", "many"], "--limit"),
        (["chats", "--limit", "1.5"], "--limit"),
        (["chats", "--limit", "0"], "must be a positive integer"),
        (["chats", "--limit", "-3"], "must be a positive integer"),
        (["history", "--to", "Test Chat", "--limit", "0"], "must be a positive integer"),
        (["status", "--verbose"], "--verbose"),
        (["pair", "now"], "now"),
        (["route", "set", "example"], "target"),
        (["route", "resolve"], "alias"),
        (["route", "rename", "example", "other"], "rename"),
    ],
)
def test_argument_errors_exit_2_before_any_backend_or_local_write(
    argv, complaint, run_gmsg, dispatched, sandbox
):
    result = run_gmsg(*argv, stdin="piped body\n")

    assert result.code == 2
    assert result.out == ""
    assert "usage: gmsg" in result.err
    assert complaint in result.err
    assert dispatched == []
    assert not sandbox.state_dir.exists()


@pytest.mark.parametrize("mode", MODES)
def test_bare_gmsg_prints_help_and_exits_2_without_reaching_a_backend(
    mode, monkeypatch, run_gmsg, dispatched
):
    monkeypatch.setattr(cli, "AUTH_MODE", mode)

    result = run_gmsg()

    assert result.code == 2
    assert "usage: gmsg" in result.out
    assert dispatched == []


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            UnsafePathError("Refusing symlinked local state path: /private/place"),
            "gmsg: local browser state failed safety checks\n",
        ),
        (RuntimeError("tab title \x1b]0;spoof\x07"), "gmsg: tab title \\u001b]0;spoof\\u0007\n"),
        (OSError("disk said no"), "gmsg: disk said no\n"),
        (ValueError("Route alias is ambiguous after normalization"), "gmsg: Route alias is ambiguous after normalization\n"),
    ],
)
def test_backend_failures_become_one_terminal_safe_line_and_exit_1(
    error, expected, monkeypatch, run_gmsg
):
    def failing_backend(_args):
        raise error

    monkeypatch.setattr(cli, "chrome_main", failing_backend)

    result = run_gmsg("send", "--to", "Test Chat", "--draft", stdin="piped body\n")

    assert (result.code, result.out, result.err) == (1, "", expected)


def test_automation_send_is_refused_until_the_browser_is_paired(run_gmsg, browser):
    # The conversation is on the page, so only the pairing guard stands between
    # this command and a composed message.
    page = FakeMessagesPage(url="https://messages.google.com/web/welcome")
    session = browser(page)

    result = run_gmsg("send", "--to", "Test Chat", "--draft", stdin="piped body\n")

    assert result.code == 1
    assert "Not paired or Google session expired" in result.err
    assert page.actions == []
    assert session["closed"] == 1


def test_automation_draft_composes_in_the_named_conversation_and_closes_the_browser(run_gmsg, browser):
    page = FakeMessagesPage(["Other Chat", "Test Chat"])
    session = browser(page)

    result = run_gmsg("send", "--to", "Test Chat", "--draft", stdin="piped body\n")

    assert (result.code, result.out, result.err) == (0, "Message prepared.\n", "")
    assert page.actions == [("open", "Test Chat"), ("compose", "Test Chat", "piped body")]
    assert session["closed"] == 1


def test_automation_closes_the_browser_when_a_command_fails(run_gmsg, browser):
    page = FakeMessagesPage()
    page.on_open = lambda: setattr(page, "url", "https://accounts.google.com/signin")
    session = browser(page)

    result = run_gmsg("send", "--to", "Test Chat", stdin="piped body\n")

    assert result.code == 1
    assert result.err == "gmsg: Refusing browser automation outside the exact Google Messages origin\n"
    assert session["closed"] == 1


def test_automation_without_playwright_fails_with_install_guidance(monkeypatch, run_gmsg, sandbox):
    monkeypatch.setattr(cli, "AUTH_MODE", "automation")
    monkeypatch.setattr(automation, "sync_playwright", None)

    result = run_gmsg("status")

    assert result.code == 1
    assert result.out == ""
    assert "Playwright is required for browser automation" in result.err
    assert not sandbox.state_dir.exists()
