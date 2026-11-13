"""Local filesystem and terminal safety helpers."""
from __future__ import annotations

import json
import os
import stat
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path


class UnsafePathError(RuntimeError):
    """Raised when local state is not owned and protected as expected."""


_CHROME_RUNTIME_SYMLINKS = {"SingletonCookie", "SingletonLock", "SingletonSocket"}


def terminal_safe(value: object) -> str:
    """Escape control and format characters before plain terminal output."""
    out: list[str] = []
    for char in "" if value is None else str(value):
        if unicodedata.category(char) in {"Cc", "Cf"}:
            codepoint = ord(char)
            out.append(f"\\u{codepoint:04x}" if codepoint <= 0xFFFF else f"\\U{codepoint:08x}")
        else:
            out.append(char)
    return "".join(out)


def _path_components(path: Path) -> list[Path]:
    absolute = path.expanduser().absolute()
    parts = list(reversed(absolute.parents))
    return [*parts, absolute]


def _verify_component(path: Path, *, final: bool, want_directory: bool) -> os.stat_result:
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise UnsafePathError(f"Refusing symlinked local state path: {path}")
    if want_directory and not stat.S_ISDIR(info.st_mode):
        raise UnsafePathError(f"Expected a directory: {path}")
    if final and not want_directory and not stat.S_ISREG(info.st_mode):
        raise UnsafePathError(f"Expected a regular file: {path}")
    if info.st_uid not in {0, os.getuid()}:
        raise UnsafePathError(f"Local state path is owned by another user: {path}")
    writable = stat.S_IMODE(info.st_mode) & 0o022
    sticky_ancestor = not final and stat.S_ISDIR(info.st_mode) and bool(info.st_mode & stat.S_ISVTX)
    repairable_endpoint = final and info.st_uid == os.getuid()
    if writable and not sticky_ancestor and not repairable_endpoint:
        raise UnsafePathError(f"Local state path is group/world-writable: {path}")
    return info


def ensure_private_dir(path: Path) -> Path:
    """Create an owner-only directory after rejecting unsafe path components."""
    target = path.expanduser().absolute()
    components = _path_components(target)
    for component in components:
        if component == Path(component.anchor):
            continue
        if not component.exists() and not component.is_symlink():
            os.mkdir(component, 0o700)
        _verify_component(component, final=component == target, want_directory=True)
    info = os.lstat(target)
    if info.st_uid != os.getuid():
        raise UnsafePathError(f"Private directory is not owned by this user: {target}")
    os.chmod(target, 0o700, follow_symlinks=False)
    return target


def verify_protected_dir(path: Path) -> Path:
    """Verify an existing directory path without changing its permissions."""
    target = path.expanduser().absolute()
    for component in _path_components(target):
        if component == Path(component.anchor):
            continue
        _verify_component(component, final=False, want_directory=True)
    return target


def _state_parent(path: Path, managed_root: Path | None) -> Path:
    target = path.expanduser().absolute()
    if managed_root is None:
        return verify_protected_dir(target.parent)

    state_root = managed_root.expanduser().absolute()
    if target == state_root or state_root not in target.parents:
        raise UnsafePathError(f"Managed local state path is outside its state root: {target}")
    ensure_private_dir(state_root)
    return ensure_private_dir(target.parent)


def read_private_json(path: Path, *, managed_root: Path | None = None) -> dict | None:
    """Read an owner-only regular JSON file without following its final symlink."""
    target = path.expanduser().absolute()
    if not target.exists() and not target.is_symlink():
        return None
    _state_parent(target, managed_root)
    info = _verify_component(target, final=True, want_directory=False)
    if stat.S_IMODE(info.st_mode) & 0o077:
        os.chmod(target, 0o600, follow_symlinks=False)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise UnsafePathError(f"Unsafe local state file: {target}")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise UnsafePathError(f"Local state file permissions changed while opening: {target}")
        with os.fdopen(fd, encoding="utf-8", closefd=False) as handle:
            return json.load(handle)
    finally:
        os.close(fd)


def atomic_write_private(path: Path, text: str, *, managed_root: Path | None = None) -> None:
    """Atomically replace an owner-only regular file in a protected directory."""
    target = path.expanduser().absolute()
    parent = _state_parent(target, managed_root)
    if target.exists() or target.is_symlink():
        _verify_component(target, final=True, want_directory=False)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=parent, text=True)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", closefd=False) as handle:
            handle.write(text)
            handle.flush()
            os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(temporary, target)
        os.chmod(target, 0o600, follow_symlinks=False)
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def harden_private_tree(path: Path) -> Path:
    """Verify ownership and make an existing local-state tree owner-only."""
    root = ensure_private_dir(path)
    for directory, directories, files in os.walk(root, followlinks=False):
        directory_path = Path(directory)
        directory_info = os.lstat(directory_path)
        if stat.S_ISLNK(directory_info.st_mode) or directory_info.st_uid != os.getuid():
            raise UnsafePathError(f"Unsafe directory in local state tree: {directory_path}")
        os.chmod(directory_path, 0o700, follow_symlinks=False)
        for name in [*directories, *files]:
            child = directory_path / name
            info = os.lstat(child)
            is_chrome_runtime_link = (
                directory_path == root
                and name in _CHROME_RUNTIME_SYMLINKS
                and stat.S_ISLNK(info.st_mode)
                and info.st_uid == os.getuid()
            )
            if (
                directory_path == root
                and name == "RunningChromeVersion"
                and stat.S_ISLNK(info.st_mode)
                and info.st_uid == os.getuid()
            ):
                link_target = os.readlink(child)
                is_chrome_runtime_link = bool(
                    link_target
                    and link_target not in {".", ".."}
                    and "/" not in link_target
                    and "\\" not in link_target
                )
            if is_chrome_runtime_link:
                continue
            if stat.S_ISLNK(info.st_mode) or info.st_uid != os.getuid():
                raise UnsafePathError(f"Unsafe entry in local state tree: {child}")
            if stat.S_ISDIR(info.st_mode):
                os.chmod(child, 0o700, follow_symlinks=False)
            elif stat.S_ISREG(info.st_mode):
                os.chmod(child, 0o600, follow_symlinks=False)
            else:
                raise UnsafePathError(f"Unsupported entry in local state tree: {child}")
    return root


def harden_managed_tree(path: Path, managed_root: Path) -> Path:
    """Repair an owner-managed state root, then harden a tree contained by it."""
    target = path.expanduser().absolute()
    state_root = managed_root.expanduser().absolute()
    if target == state_root or state_root not in target.parents:
        raise UnsafePathError(f"Managed local state path is outside its state root: {target}")
    ensure_private_dir(state_root)
    return harden_private_tree(target)


@contextmanager
def private_umask():
    """Ensure child-created browser state is owner-only."""
    previous = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(previous)
