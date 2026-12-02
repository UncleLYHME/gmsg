"""Local route alias storage."""
from __future__ import annotations

import json
from pathlib import Path

from .config import DEFAULT_STATE_DIR, ROUTES_PATH
from .security import atomic_write_private, read_private_json, terminal_safe
from .utils import exact_title_match, norm


def _route_managed_root() -> Path | None:
    default_path = (DEFAULT_STATE_DIR / "routes.json").absolute()
    return DEFAULT_STATE_DIR if ROUTES_PATH.expanduser().absolute() == default_path else None


def load_routes() -> dict:
    try:
        data = read_private_json(ROUTES_PATH, managed_root=_route_managed_root())
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _load_routes_for_update() -> dict:
    """Load the routes a write is about to replace.

    Lookups treat an unreadable file as empty, but replacing one would silently
    discard every alias in it, so writes refuse instead.
    """
    keep = "fix or remove it before changing aliases"
    try:
        data = read_private_json(ROUTES_PATH, managed_root=_route_managed_root())
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        if isinstance(exc, json.JSONDecodeError) and not exc.doc.strip():
            return {}
        raise ValueError(f"Route file is not valid JSON; {keep}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("aliases"), dict | None):
        raise ValueError(f"Route file does not hold an alias map; {keep}")
    return data


def save_routes(routes: dict) -> None:
    atomic_write_private(
        ROUTES_PATH,
        json.dumps(routes, ensure_ascii=False, indent=2) + "\n",
        managed_root=_route_managed_root(),
    )


def resolve_route(recipient: str) -> str:
    routes = load_routes()
    aliases = routes.get("aliases", {}) if isinstance(routes.get("aliases", {}), dict) else {}
    key = norm(recipient)
    if not key:
        return recipient
    matches = [
        target.strip()
        for alias, target in aliases.items()
        if isinstance(alias, str)
        and isinstance(target, str)
        and exact_title_match(alias, recipient)
        and norm(target)
    ]
    if len(matches) > 1:
        raise ValueError("Route alias is ambiguous after normalization")
    if matches:
        return matches[0]
    return recipient


def route_main(args) -> int:
    action = getattr(args, "route_action", "list")
    routes = _load_routes_for_update() if action in {"set", "remove"} else load_routes()
    aliases = routes.get("aliases") if isinstance(routes.get("aliases"), dict) else {}
    routes["aliases"] = aliases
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
            raise ValueError("Route alias cannot be empty")
        if not norm(args.target):
            raise ValueError("Route target cannot be empty")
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
