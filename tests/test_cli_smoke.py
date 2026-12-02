import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

from gmsg.cli import build_parser, read_message


def test_module_help_works_without_playwright(tmp_path):
    # A package that fails to import stands in for a missing Playwright, even
    # on machines where the optional dependency is installed.
    package = tmp_path / "shim" / "playwright"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("raise ImportError('playwright is not installed')\n")
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(package.parent), str(Path(__file__).resolve().parents[1] / "src")]
    )
    result = subprocess.run(
        [sys.executable, "-m", "gmsg", "--help"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    assert result.returncode == 0
    assert "Google Messages CLI" in result.stdout
    assert "gmsg send" in result.stdout


def test_send_reads_message_from_stdin_not_process_arguments():
    parsed = build_parser().parse_args(["send", "--to", "Test Chat", "--draft"])
    assert parsed.text is None
    assert read_message(StringIO("private body\n")) == "private body"


def test_send_rejects_message_process_arguments():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    result = subprocess.run(
        [sys.executable, "-m", "gmsg", "send", "--to", "Test Chat", "--text", "dummy body", "--draft"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    assert result.returncode != 0
    assert "message bodies must be provided by hidden prompt or standard input" in result.stderr


def test_removed_cdp_mode_fails_closed():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    env["GMSG_AUTH_MODE"] = "cdp"
    result = subprocess.run(
        [sys.executable, "-m", "gmsg", "--help"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    assert result.returncode != 0
    assert "Unsupported GMSG_AUTH_MODE" in result.stderr
