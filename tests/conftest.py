"""Hermetic environment for the gmsg test suite.

No test may read or write the invoking user's real gmsg state, start a real
process or browser, wait on a real clock, or change behaviour with the
developer's shell environment.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import types

import pytest


class _SessionEnvironment:
    """A throwaway HOME and a neutral environment for the whole run.

    gmsg.config derives its state paths and backend mode from HOME and GMSG_*
    when it is first imported, so this has to be in place before any test
    module imports gmsg. Subprocess tests inherit the same environment.
    """

    def __init__(self) -> None:
        self._patch = pytest.MonkeyPatch()
        self._home: tempfile.TemporaryDirectory | None = None

    def enter(self) -> None:
        self._home = tempfile.TemporaryDirectory(prefix="gmsg-tests-home-")
        for name in [name for name in os.environ if name.startswith("GMSG_")]:
            self._patch.delenv(name)
        for name in ("FORCE_COLOR", "PYTHON_COLORS"):
            self._patch.delenv(name, raising=False)
        self._patch.setenv("HOME", self._home.name)
        self._patch.setenv("XDG_CONFIG_HOME", os.path.join(self._home.name, ".config"))
        self._patch.setenv("NO_COLOR", "1")

    def exit(self) -> None:
        self._patch.undo()
        if self._home is not None:
            self._home.cleanup()
            self._home = None


_SESSION = _SessionEnvironment()


def pytest_configure(config):
    _SESSION.enter()


def pytest_unconfigure(config):
    _SESSION.exit()


class RealBrowserAccess(BaseException):
    """Raised instead of starting a real process, browser, or terminal prompt.

    Derives from BaseException so the backends' broad ``except Exception``
    retry loops cannot swallow it and keep going.
    """


class FakeClock:
    """Virtual clock: sleeping advances time instantly."""

    def __init__(self) -> None:
        self.now = 1_000_000.0
        self.slept = 0.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.slept += seconds


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Give every test its own HOME and state root, a virtual clock, and no real browser."""
    from gmsg import cli, config, routes
    from gmsg.backends import chrome, lite, lite_macos, playwright

    home = tmp_path / "home"
    home.mkdir()
    home.chmod(0o700)
    state_dir = home / ".config" / "gmsg"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    for module in (config, routes, playwright):
        monkeypatch.setattr(module, "DEFAULT_STATE_DIR", state_dir)
    for module in (config, routes):
        monkeypatch.setattr(module, "ROUTES_PATH", state_dir / "routes.json")
    for module in (config, playwright, cli):
        monkeypatch.setattr(module, "AUTOMATION_USER_DATA_DIR", state_dir / "chrome-profile")

    def refuse(*args, **kwargs):
        raise RealBrowserAccess("tests must fake the browser layer")

    blocked = types.SimpleNamespace(
        check_output=refuse,
        run=refuse,
        Popen=refuse,
        DEVNULL=subprocess.DEVNULL,
    )
    monkeypatch.setattr(chrome, "subprocess", blocked)
    monkeypatch.setattr(lite_macos, "subprocess", blocked)
    monkeypatch.setattr(playwright, "sync_playwright", refuse)
    monkeypatch.setattr(cli.getpass, "getpass", refuse)

    clock = FakeClock()
    for module in (cli, chrome, lite):
        monkeypatch.setattr(module, "_time", clock)

    routes_path = state_dir / "routes.json"

    def seed_routes(content, mode: int = 0o600):
        """Write the default alias file (JSON-encoding non-bytes content) the way gmsg leaves it."""
        for directory in (state_dir.parent, state_dir):
            if not directory.exists():
                directory.mkdir()
                directory.chmod(0o700)
        data = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
        routes_path.write_bytes(data)
        routes_path.chmod(mode)
        return routes_path

    return types.SimpleNamespace(
        home=home,
        state_dir=state_dir,
        routes_path=routes_path,
        seed_routes=seed_routes,
        clock=clock,
    )


@pytest.fixture
def run_gmsg(monkeypatch, capsys):
    """Run the CLI entry point in-process with the given arguments and standard input."""
    from gmsg import cli

    def run(*argv: str, stdin=""):
        monkeypatch.setattr(sys, "argv", ["gmsg", *argv])
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin) if isinstance(stdin, str) else stdin)
        try:
            code = cli.main()
        except SystemExit as exc:
            code = exc.code
        captured = capsys.readouterr()
        return types.SimpleNamespace(code=code, out=captured.out, err=captured.err)

    return run
