import json
import os

import pytest

from gmsg import routes
from gmsg.security import UnsafePathError
from gmsg.utils import norm


def test_norm_normalizes_unicode_case_and_whitespace():
    assert norm("  Ｅxample  Chat  ") == "example chat"
    assert norm("Mom 💕") == "mom 💕"


def test_route_set_resolve_and_remove(tmp_path, monkeypatch):
    routes_path = tmp_path / "routes.json"
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    route_data = {"aliases": {"example": "Test Chat"}}
    routes.save_routes(route_data)

    assert json.loads(routes_path.read_text())["aliases"]["example"] == "Test Chat"
    assert routes.resolve_route("Example") == "Test Chat"
    assert routes.resolve_route("unknown") == "unknown"
    assert os.stat(routes_path).st_mode & 0o777 == 0o600
    assert os.stat(routes_path.parent).st_mode & 0o777 == 0o700


def test_load_routes_ignores_invalid_json(tmp_path, monkeypatch):
    routes_path = tmp_path / "routes.json"
    routes_path.write_text("not json")
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    assert routes.load_routes() == {}


def test_load_routes_repairs_owner_writable_legacy_mode(tmp_path, monkeypatch):
    state_root = tmp_path / "gmsg"
    state_root.mkdir()
    state_root.chmod(0o775)
    routes_path = state_root / "routes.json"
    routes_path.write_text('{"aliases": {"example": "Test Chat"}}')
    routes_path.chmod(0o664)
    monkeypatch.setattr(routes, "DEFAULT_STATE_DIR", state_root)
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    assert routes.resolve_route("example") == "Test Chat"
    assert os.stat(state_root).st_mode & 0o777 == 0o700
    assert os.stat(routes_path).st_mode & 0o777 == 0o600


def test_custom_routes_preserve_protected_parent_mode(tmp_path, monkeypatch):
    custom_parent = tmp_path / "shared-config"
    custom_parent.mkdir()
    custom_parent.chmod(0o755)
    routes_path = custom_parent / "routes.json"
    routes_path.write_text('{"aliases": {"example": "Test Chat"}}')
    routes_path.chmod(0o600)
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    assert routes.resolve_route("example") == "Test Chat"
    assert os.stat(custom_parent).st_mode & 0o777 == 0o755


def test_load_routes_rejects_symlink(tmp_path, monkeypatch):
    target = tmp_path / "other.json"
    target.write_text('{"aliases": {}}')
    routes_path = tmp_path / "routes.json"
    routes_path.symlink_to(target)
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    with pytest.raises(UnsafePathError):
        routes.load_routes()


def test_legacy_route_does_not_block_unrelated_resolution(tmp_path, monkeypatch):
    routes_path = tmp_path / "routes.json"
    routes_path.write_text(json.dumps({"aliases": {"legacy": "", "example": "Test Chat"}}))
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    assert routes.resolve_route("example") == "Test Chat"
    assert routes.resolve_route("legacy") == "legacy"


def test_only_requested_ambiguous_route_fails(tmp_path, monkeypatch):
    routes_path = tmp_path / "routes.json"
    routes_path.write_text(
        json.dumps(
            {
                "aliases": {
                    "Example": "First Chat",
                    "example": "Second Chat",
                    "other": "Other Chat",
                }
            }
        )
    )
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    assert routes.resolve_route("other") == "Other Chat"
    with pytest.raises(ValueError):
        routes.resolve_route("example")
