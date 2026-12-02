import types

from gmsg.backends import common


def args(**kw):
    base = {"json": False, "to": "Test Chat", "limit": 5, "draft": True, "text": "hi"}
    base.update(kw)
    return types.SimpleNamespace(**base)


def test_aria_direction_and_timestamp():
    assert common.aria_direction("Sender said: hi. Received on Monday 9:00 AM.") == "received"
    assert common.aria_direction("You said: hi. Sent on Monday.") == "sent"
    assert common.aria_direction("") == "sent"
    assert common.aria_timestamp("You said: hi. Sent on Monday 9:05 AM. Delivered.") == "Monday 9:05 AM"
    assert common.aria_timestamp("no stamp") == ""


def test_new_exact_sent_message_requires_sequence_extension():
    before = [
        {"direction": "sent", "body": "Earlier", "timestamp": "9:00 AM"},
        {"direction": "received", "body": "Reply", "timestamp": "9:01 AM"},
    ]
    after = [
        *before,
        {"direction": "sent", "body": "Exact body", "timestamp": "9:02 AM"},
    ]
    assert common.has_new_exact_sent_message(before, after, "exact body", str.lower)
    assert not common.has_new_exact_sent_message(before, before, "earlier", str.lower)
    assert not common.has_new_exact_sent_message(before, after, "exact", str.lower)


def test_unchanged_history_of_repeated_messages_is_not_a_new_send():
    # Identical texts sent in the same minute are indistinguishable, so an
    # unchanged history also lines up with itself shifted by one message.
    history = [{"direction": "sent", "body": "Same text", "timestamp": "9:00 AM"} for _ in range(3)]

    assert not common.has_new_exact_sent_message(history, list(history), "same text", str.lower)
    assert common.has_new_exact_sent_message(history, [*history, dict(history[0])], "same text", str.lower)


def test_new_exact_sent_message_accepts_a_sliding_history_window():
    before = [
        {"direction": "sent", "body": f"message {index}", "timestamp": str(index)}
        for index in range(20)
    ]
    after = [
        *before[2:],
        {"direction": "received", "body": "new reply", "timestamp": "20"},
        {"direction": "sent", "body": "wanted", "timestamp": "21"},
    ]
    assert common.has_new_exact_sent_message(before, after, "wanted", str.lower)


def test_new_exact_sent_message_allows_a_later_reply():
    before = [
        {"direction": "received", "body": "Earlier", "timestamp": "9:00 AM"},
    ]
    after = [
        *before,
        {"direction": "sent", "body": "Wanted", "timestamp": "9:01 AM"},
        {"direction": "received", "body": "Quick reply", "timestamp": "9:02 AM"},
    ]
    assert common.has_new_exact_sent_message(before, after, "wanted", str.lower)


def backend(**overrides):
    calls = {"open": 0, "send": []}
    def open_app():
        calls["open"] += 1
    def send(to, text, draft=False):
        calls["send"].append((to, text, draft))
        return {"ok": True, "sent": not draft, "preview": text}
    kw = dict(
        open_app=open_app,
        pair_text="paired?",
        status=lambda: {"ok": True, "paired": True},
        ready_text="ready",
        list_chats=lambda limit: [{"index": "1", "title": "Test Chat", "preview": "x" * 130}],
        history=lambda to, limit: {"ok": False, "error": "Conversation not found"},
        send=send,
    )
    kw.update(overrides)
    return kw, calls


def test_run_app_backend_dispatch(capsys):
    kw, calls = backend()
    assert common.run_app_backend(args(command="pair"), **kw) == 0
    assert calls["open"] == 1
    assert common.run_app_backend(args(command="status"), **kw) == 0
    assert common.run_app_backend(args(command="chats"), **kw) == 0
    assert common.run_app_backend(args(command="send"), **kw) == 0
    assert calls["send"] == [("Test Chat", "hi", True)]
    assert common.run_app_backend(args(command="history"), **kw) == 1
    assert common.run_app_backend(args(command="nope"), **kw) == 2
    out, err = capsys.readouterr()
    assert out.splitlines() == ["paired?", "ready", "1. Test Chat — " + "x" * 117 + "...", "Message prepared."]
    assert err == "gmsg: Conversation not found\n"


def test_run_app_backend_json_error(capsys):
    def boom():
        raise RuntimeError("not ready")
    kw, _ = backend(status=boom)
    assert common.run_app_backend(args(command="status", json=True), **kw) == 1
    assert capsys.readouterr().out == '{"ok": false, "error": "not ready"}\n'


def test_plain_output_escapes_terminal_controls(capsys):
    common.print_chats([{"index": "1", "title": "Bad\x1b]0;title\x07", "preview": "line\nnext"}])
    assert capsys.readouterr().out == "1. Bad\\u001b]0;title\\u0007 — line\\u000anext\n"
