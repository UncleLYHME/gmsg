import json
import os

import pytest

from gmsg import routes
from gmsg.security import UnsafePathError
from gmsg.utils import norm


def test_norm_strips_case_and_punctuation():
    assert norm(" Example!! ") == "example"
    assert norm("⚓️Team Chat⚓") == "team chat"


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


def test_load_routes_rejects_symlink(tmp_path, monkeypatch):
    target = tmp_path / "other.json"
    target.write_text('{"aliases": {}}')
    routes_path = tmp_path / "routes.json"
    routes_path.symlink_to(target)
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    with pytest.raises(UnsafePathError):
        routes.load_routes()


@pytest.mark.parametrize(
    "aliases",
    [
        {"---": "Test Chat"},
        {"example": "---"},
        {"Example": "First Chat", "example!": "Second Chat"},
    ],
)
def test_load_routes_rejects_empty_or_ambiguous_aliases(tmp_path, monkeypatch, aliases):
    routes_path = tmp_path / "routes.json"
    routes_path.write_text(json.dumps({"aliases": aliases}))
    monkeypatch.setattr(routes, "ROUTES_PATH", routes_path)

    with pytest.raises(ValueError):
        routes.load_routes()
