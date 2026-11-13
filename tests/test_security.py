import os

import pytest

from gmsg.security import UnsafePathError, harden_managed_tree, harden_private_tree, terminal_safe
from gmsg.utils import exact_title_match, is_messages_url


@pytest.mark.parametrize(
    ("expected", "actual", "matches"),
    [
        ("Test Chat", "test chat", True),
        ("Test", "Test Chat", False),
        ("Zoé", "Zo", False),
        ("王伟 Work", "李娜 Work", False),
        ("Mom 💕", "Mom", False),
        ("李娜", "李娜", True),
        ("Ｌｉｓａ", "lisa", True),
        ("---", "Test Chat", False),
        ("", "", False),
    ],
)
def test_exact_title_match_rejects_partial_and_empty(expected, actual, matches):
    assert exact_title_match(expected, actual) is matches


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://messages.google.com/web/conversations", True),
        ("https://messages.google.com:443/web", True),
        ("http://messages.google.com/web", False),
        ("https://messages.google.com.example.test/web", False),
        ("https://example.test/?messages.google.com", False),
    ],
)
def test_messages_url_requires_exact_https_origin(url, allowed):
    assert is_messages_url(url) is allowed


def test_terminal_safe_escapes_control_and_format_characters():
    assert terminal_safe("ok\x1b[31m\u202e") == "ok\\u001b[31m\\u202e"


def test_harden_private_tree_rejects_symlink(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    target = tmp_path / "target"
    target.write_text("dummy")
    (profile / "link").symlink_to(target)

    with pytest.raises(UnsafePathError):
        harden_private_tree(profile)

    assert os.stat(profile).st_mode & 0o777 == 0o700


def test_harden_private_tree_repairs_owner_writable_legacy_modes(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    profile.chmod(0o775)
    state = profile / "state.json"
    state.write_text("state")
    state.chmod(0o664)

    harden_private_tree(profile)

    assert os.stat(profile).st_mode & 0o777 == 0o700
    assert os.stat(state).st_mode & 0o777 == 0o600


def test_harden_managed_tree_repairs_legacy_state_root(tmp_path):
    state_root = tmp_path / "gmsg"
    state_root.mkdir()
    state_root.chmod(0o775)
    profile = state_root / "chrome-profile"
    profile.mkdir()
    profile.chmod(0o775)

    assert harden_managed_tree(profile, state_root) == profile
    assert os.stat(state_root).st_mode & 0o777 == 0o700
    assert os.stat(profile).st_mode & 0o777 == 0o700


def test_harden_managed_tree_rejects_path_outside_state_root(tmp_path):
    state_root = tmp_path / "gmsg"
    state_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(UnsafePathError):
        harden_managed_tree(outside, state_root)


def test_harden_private_tree_rejects_writable_ancestor(tmp_path):
    writable_parent = tmp_path / "writable-parent"
    writable_parent.mkdir()
    writable_parent.chmod(0o777)
    profile = writable_parent / "profile"
    profile.mkdir()

    with pytest.raises(UnsafePathError):
        harden_private_tree(profile)


def test_harden_private_tree_allows_owned_chrome_runtime_symlinks(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    target = tmp_path / "runtime-target"
    target.write_text("runtime")
    for name in ("SingletonCookie", "SingletonLock", "SingletonSocket"):
        (profile / name).symlink_to(target)
    (profile / "RunningChromeVersion").symlink_to("134.0.6998.89")

    assert harden_private_tree(profile) == profile
    assert target.read_text() == "runtime"


def test_harden_private_tree_rejects_running_version_path_redirect(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "RunningChromeVersion").symlink_to("../outside")

    with pytest.raises(UnsafePathError):
        harden_private_tree(profile)
