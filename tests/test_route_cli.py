"""Route alias storage as the `gmsg route` commands leave it on disk."""
import errno
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from gmsg import routes, security
from gmsg.security import UnsafePathError

SAFETY_ERROR = "gmsg: local route storage failed safety checks\n"
SRC = str(Path(__file__).resolve().parents[1] / "src")


def stored(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def mode(path) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)


def gmsg_process(*argv: str, **env: str) -> subprocess.CompletedProcess:
    """Run a route command in a real process; route commands never reach a browser."""
    assert argv[0] == "route"
    return subprocess.run(
        [sys.executable, "-m", "gmsg", *argv],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": SRC, **env},
    )


def test_gmsg_process_stores_aliases_under_home_or_the_configured_path(sandbox, tmp_path):
    custom = tmp_path / "custom"
    custom.mkdir(mode=0o700)

    default = gmsg_process("route", "set", "example", "Test Chat")
    configured = gmsg_process(
        "route", "set", "other", "Other Chat", GMSG_ROUTES_PATH=str(custom / "aliases.json")
    )
    resolved = gmsg_process("route", "resolve", "Example")

    assert (default.returncode, default.stdout, default.stderr) == (0, "example -> Test Chat\n", "")
    assert (configured.returncode, configured.stderr) == (0, "")
    assert resolved.stdout == "Test Chat\n"
    assert stored(sandbox.home / ".config" / "gmsg" / "routes.json") == {"aliases": {"example": "Test Chat"}}
    assert stored(custom / "aliases.json") == {"aliases": {"other": "Other Chat"}}
    assert mode(custom / "aliases.json") == 0o600


def test_route_set_creates_owner_only_state_from_nothing(run_gmsg, sandbox):
    previous = os.umask(0)  # a permissive umask must not widen the result
    try:
        result = run_gmsg("route", "set", "example", "Test Chat")
    finally:
        os.umask(previous)

    assert (result.code, result.out, result.err) == (0, "example -> Test Chat\n", "")
    assert stored(sandbox.routes_path) == {"aliases": {"example": "Test Chat"}}
    assert mode(sandbox.routes_path) == 0o600
    assert mode(sandbox.state_dir) == 0o700
    assert os.listdir(sandbox.state_dir) == ["routes.json"]


def test_route_set_updates_one_alias_and_keeps_everything_else(run_gmsg, sandbox):
    sandbox.seed_routes({"version": 1, "aliases": {"example": "Test Chat", "other": "Other Chat"}})

    result = run_gmsg("route", "set", "example", "Renamed Chat", "--json")

    assert result.code == 0
    assert json.loads(result.out) == {"ok": True, "alias": "example", "target": "Renamed Chat"}
    assert stored(sandbox.routes_path) == {
        "version": 1,
        "aliases": {"example": "Renamed Chat", "other": "Other Chat"},
    }


def test_route_set_refuses_an_alias_that_collides_after_normalization(run_gmsg, sandbox):
    sandbox.seed_routes({"aliases": {"Example": "Test Chat"}})
    before = sandbox.routes_path.read_bytes()

    result = run_gmsg("route", "set", " ｅxample", "Other Chat")

    assert (result.code, result.out) == (1, "")
    assert result.err == "gmsg: Route alias conflicts with existing alias: Example\n"
    assert sandbox.routes_path.read_bytes() == before


@pytest.mark.parametrize(
    ("alias", "target", "complaint"),
    [
        (" \t", "Test Chat", "Route alias cannot be empty"),
        ("example", "  ", "Route target cannot be empty"),
    ],
)
def test_route_set_refuses_a_blank_alias_or_target_without_writing(
    alias, target, complaint, run_gmsg, sandbox
):
    result = run_gmsg("route", "set", alias, target)

    assert (result.code, result.out, result.err) == (1, "", f"gmsg: {complaint}\n")
    assert not sandbox.state_dir.exists()


def test_route_remove_drops_only_the_named_alias(run_gmsg, sandbox):
    sandbox.seed_routes({"aliases": {"example": "Test Chat", "other": "Other Chat"}})

    removed = run_gmsg("route", "remove", "example")
    again = run_gmsg("route", "remove", "example", "--json")

    assert (removed.code, removed.out) == (0, "removed\n")
    assert again.code == 0
    assert json.loads(again.out) == {"ok": True, "alias": "example", "removed": False}
    assert stored(sandbox.routes_path) == {"aliases": {"other": "Other Chat"}}
    assert mode(sandbox.routes_path) == 0o600


def test_bare_route_lists_aliases_in_case_insensitive_order(run_gmsg, sandbox):
    sandbox.seed_routes({"aliases": {"Beta": "Second Chat", "alpha": "First Chat"}})

    result = run_gmsg("route")

    assert (result.code, result.out) == (0, "alpha -> First Chat\nBeta -> Second Chat\n")


def test_route_list_neutralizes_terminal_controls_in_stored_names(run_gmsg, sandbox):
    sandbox.seed_routes({"aliases": {"spoof\x1b]0;title\x07": "Test\nChat"}})

    result = run_gmsg("route", "list")

    assert result.out == "spoof\\u001b]0;title\\u0007 -> Test\\u000aChat\n"


def test_route_write_replaces_the_file_instead_of_editing_it_in_place(run_gmsg, sandbox, tmp_path):
    sandbox.seed_routes({"aliases": {"example": "Test Chat"}})
    old_file = tmp_path / "old-routes.json"
    os.link(sandbox.routes_path, old_file)  # keeps the pre-write file reachable

    result = run_gmsg("route", "set", "other", "Other Chat")

    assert result.code == 0
    assert stored(old_file) == {"aliases": {"example": "Test Chat"}}
    assert stored(sandbox.routes_path) == {"aliases": {"example": "Test Chat", "other": "Other Chat"}}
    assert os.listdir(sandbox.state_dir) == ["routes.json"]


def test_new_alias_file_is_owner_only_before_it_is_moved_into_place(monkeypatch, run_gmsg, sandbox):
    sandbox.seed_routes({"aliases": {"example": "Test Chat"}})
    moved = []
    real_replace = os.replace

    def recording_replace(source, target):
        moved.append(mode(source))
        real_replace(source, target)

    previous = os.umask(0)  # a permissive umask must not expose the new content, even briefly
    try:
        with monkeypatch.context() as patch:
            patch.setattr(security.os, "replace", recording_replace)
            result = run_gmsg("route", "set", "other", "Other Chat")
    finally:
        os.umask(previous)

    assert result.code == 0
    assert moved == [0o600]


@pytest.mark.parametrize("failing_step", ["fsync", "replace"])
def test_failed_route_write_keeps_the_previous_file_and_no_temp_files(
    failing_step, monkeypatch, run_gmsg, sandbox
):
    sandbox.seed_routes({"aliases": {"example": "Test Chat"}})
    before = sandbox.routes_path.read_bytes()

    def disk_full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(security.os, failing_step, disk_full)
        result = run_gmsg("route", "set", "other", "Other Chat")

    assert (result.code, result.out) == (1, "")
    assert "No space left on device" in result.err
    assert sandbox.routes_path.read_bytes() == before
    assert os.listdir(sandbox.state_dir) == ["routes.json"]


def test_route_commands_refuse_a_symlinked_alias_file_without_naming_it(run_gmsg, sandbox, tmp_path):
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text('{"aliases": {"example": "Test Chat"}}')
    sandbox.seed_routes({})
    sandbox.routes_path.unlink()
    sandbox.routes_path.symlink_to(elsewhere)

    listed = run_gmsg("route", "list")
    written = run_gmsg("route", "set", "other", "Other Chat")

    assert (listed.code, listed.out, listed.err) == (1, "", SAFETY_ERROR)
    assert (written.code, written.out, written.err) == (1, "", SAFETY_ERROR)
    assert stored(elsewhere) == {"aliases": {"example": "Test Chat"}}
    assert sandbox.routes_path.is_symlink()


@pytest.mark.parametrize("dangling", [False, True])
def test_save_refuses_a_symlink_planted_at_the_alias_path(dangling, sandbox, tmp_path):
    elsewhere = tmp_path / "elsewhere.json"
    if not dangling:
        elsewhere.write_text("untouched")
    sandbox.seed_routes({})
    sandbox.routes_path.unlink()
    sandbox.routes_path.symlink_to(elsewhere)

    with pytest.raises(UnsafePathError):
        routes.save_routes({"aliases": {"example": "Test Chat"}})

    assert sandbox.routes_path.is_symlink()
    assert elsewhere.exists() is not dangling
    assert dangling or elsewhere.read_text() == "untouched"
    assert os.listdir(sandbox.state_dir) == ["routes.json"]


def test_custom_route_path_requires_an_existing_parent(monkeypatch, run_gmsg, tmp_path):
    monkeypatch.setattr(routes, "ROUTES_PATH", tmp_path / "missing" / "routes.json")

    result = run_gmsg("route", "set", "example", "Test Chat")

    assert (result.code, result.out) == (1, "")
    assert "No such file or directory" in result.err
    assert not (tmp_path / "missing").exists()


def test_custom_route_path_refuses_a_group_writable_parent(monkeypatch, run_gmsg, tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o770)
    monkeypatch.setattr(routes, "ROUTES_PATH", shared / "routes.json")

    result = run_gmsg("route", "set", "example", "Test Chat")

    assert (result.code, result.out, result.err) == (1, "", SAFETY_ERROR)
    assert os.listdir(shared) == []
    assert mode(shared) == 0o770


UNREADABLE_ALIAS_FILES = [
    pytest.param(b"{not json", id="invalid-json"),
    pytest.param(b'{"aliases": {"example": "Test Chat"},}', id="trailing-comma"),
    pytest.param(b'{"aliases": {"example": "Test Chat"', id="truncated"),
    pytest.param(b"\xff\xfe\x00{}", id="not-utf8"),
    pytest.param(b'["example", "Test Chat"]', id="not-an-object"),
    pytest.param(b'{"aliases": ["example", "Test Chat"]}', id="aliases-not-an-object"),
    pytest.param(b'{"aliases": []}', id="aliases-empty-list"),
]


@pytest.mark.parametrize("content", UNREADABLE_ALIAS_FILES)
def test_unreadable_alias_file_reads_as_no_aliases_and_is_left_alone(content, run_gmsg, sandbox):
    sandbox.seed_routes(content)

    listed = run_gmsg("route", "list", "--json")
    resolved = run_gmsg("route", "resolve", "example", "--json")

    assert (listed.code, json.loads(listed.out)) == (0, {"ok": True, "aliases": []})
    assert resolved.code == 0
    assert json.loads(resolved.out) == {"ok": True, "alias": "example", "target": "example", "matched": False}
    assert sandbox.routes_path.read_bytes() == content


@pytest.mark.parametrize("command", [("set", "other", "Other Chat"), ("remove", "example")])
@pytest.mark.parametrize("content", UNREADABLE_ALIAS_FILES)
def test_alias_writes_refuse_to_replace_a_file_they_cannot_read(content, command, run_gmsg, sandbox):
    sandbox.seed_routes(content)

    result = run_gmsg("route", *command)

    assert (result.code, result.out) == (1, "")
    assert "fix or remove it before changing aliases" in result.err
    assert sandbox.routes_path.read_bytes() == content
    assert os.listdir(sandbox.state_dir) == ["routes.json"]


@pytest.mark.parametrize("content", [b"", b" \n", b"null", b"{}", b'{"aliases": null}'])
def test_alias_file_with_nothing_to_lose_is_filled_in(content, run_gmsg, sandbox):
    sandbox.seed_routes(content)

    result = run_gmsg("route", "set", "example", "Test Chat")

    assert result.code == 0
    assert stored(sandbox.routes_path) == {"aliases": {"example": "Test Chat"}}
