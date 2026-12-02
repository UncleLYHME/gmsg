# Changelog

## 2026-12-02

- Python 3.14.10 (CVE-2026-115557, Debian security updates).
- Running `gmsg` without a command now prints help and exits 2 in every backend mode. It used to exit silently in `chrome` and `lite` modes and launch the browser first in `automation` mode.
- `chats --limit` and `history --limit` now require a positive integer. Zero and negative values used to reach the page script, where they returned the wrong rows or failed as a script error.

## 2026-12-01

- Corrected source restore, browser setup and configuration instructions.
- Removed unused backend code.

## 2026-11-13

- Removed unauthenticated CDP attachment and fail closed on unknown backend modes.
- Changed `send` to read message bodies from a hidden prompt or standard input instead of process arguments.
- Bound Chrome and Lite automation to exact application identity and exact Google Messages origins.
- Require exact, unambiguous recipient titles before reading, drafting, or sending.
- Protect routes and browser profiles with owner-only permissions, symlink checks, and atomic writes.
- Neutralize terminal control characters in plain-text output and omit outgoing message previews.
- Replaced private recovery notes with public, source-based restore guidance.
