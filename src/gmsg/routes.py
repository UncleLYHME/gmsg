"""Local route alias storage."""
from __future__ import annotations

import json

from .config import ROUTES_PATH
from .security import atomic_write_private, read_private_json, terminal_safe
from .utils import exact_title_match, norm


def _validate_routes(data: object) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Route storage must contain a JSON object")
    aliases = data.get("aliases", {})
    if not isinstance(aliases, dict):
        raise ValueError("Route aliases must be a JSON object")
    normalized: set[str] = set()
    for alias, target in aliases.items():
        if not isinstance(alias, str) or not norm(alias):
            raise ValueError("Every route alias must contain a letter or number")
        if not isinstance(target, str) or not norm(target):
            raise ValueError("Every route target must contain a letter or number")
        key = norm(alias)
        if key in normalized:
            raise ValueError("Route aliases must be unique after normalization")
        normalized.add(key)
    return data


def load_routes() -> dict:
    try:
        data = read_private_json(ROUTES_PATH)
        return _validate_routes(data) if data is not None else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


def save_routes(routes: dict) -> None:
    _validate_routes(routes)
    atomic_write_private(
        ROUTES_PATH,
        json.dumps(routes, ensure_ascii=False, indent=2) + "\n",
    )


def resolve_route(recipient: str) -> str:
    routes = load_routes()
    aliases = routes.get("aliases", {}) if isinstance(routes.get("aliases", {}), dict) else {}
    key = norm(recipient)
    if not key:
        return recipient
    for alias, target in aliases.items():
        if exact_title_match(alias, key) and isinstance(target, str) and norm(target):
            return target.strip()
    return recipient


def route_main(args) -> int:
    routes = load_routes()
    aliases = routes.get("aliases") if isinstance(routes.get("aliases"), dict) else {}
    routes["aliases"] = aliases
    action = getattr(args, "route_action", "list")
    if action == "list":
        items = [{"alias": k, "target": v} for k, v in sorted(aliases.items(), key=lambda kv: kv[0].lower())]
        if args.json:
            print(json.dumps({"ok": True, "aliases": items}, ensure_ascii=False))
        else:
            for item in items:
                print(f"{terminal_safe(item['alias'])} -> {terminal_safe(item['target'])}")
        return 0
    if action == "resolve":
        target = resolve_route(args.alias)
        data = {"ok": True, "alias": args.alias, "target": target, "matched": target != args.alias}
        if args.json:
            print(json.dumps(data, ensure_ascii=False))
        else:
            print(terminal_safe(target))
        return 0
    if action == "set":
        if not norm(args.alias):
            raise ValueError("Route alias must contain a letter or number")
        if not norm(args.target):
            raise ValueError("Route target must contain a letter or number")
        duplicate = next(
            (alias for alias in aliases if exact_title_match(alias, args.alias) and alias != args.alias),
            None,
        )
        if duplicate is not None:
            raise ValueError(f"Route alias conflicts with existing alias: {duplicate}")
        aliases[args.alias] = args.target
        save_routes(routes)
        data = {"ok": True, "alias": args.alias, "target": args.target}
        plain = f"{terminal_safe(args.alias)} -> {terminal_safe(args.target)}"
        print(json.dumps(data, ensure_ascii=False) if args.json else plain)
        return 0
    if action == "remove":
        existed = args.alias in aliases
        aliases.pop(args.alias, None)
        save_routes(routes)
        data = {"ok": True, "alias": args.alias, "removed": existed}
        print(json.dumps(data, ensure_ascii=False) if args.json else ("removed" if existed else "not found"))
        return 0
    return 2
