# gmsg

`gmsg` is a small command line tool for Google Messages for Web. It can check readiness, list chats, read recent conversation history, compose drafts, send messages, and manage local route aliases.

This project is early and sharp-edged. It automates a browser session, so treat live sends with the same care you would treat any messaging automation.

## What works today

- `gmsg status` checks whether Messages for Web looks usable.
- `gmsg chats --limit 20` lists visible conversations in Chrome and automation modes. Lite lists only the currently open conversation, if there is one.
- `gmsg history --to "Example Chat" --limit 10` reads recent messages from a conversation.
- `gmsg send --to "Example Chat"` securely prompts for a message and sends it.
- `gmsg send --to "Example Chat" --draft` securely prompts and composes without sending.
- `gmsg route set example "Example Chat"` stores a local alias in the routes file.

## Requirements

- Python 3.14.10 or later in the 3.14 series
- Google Chrome, if using the `chrome` or `automation` backends. Install it from <https://www.google.com/chrome/>.
- macOS, for the `lite` and `chrome` backends
- A phone paired with Google Messages for Web: <https://messages.google.com/web>

Backend support:

| Backend | Platform | Install extras | Notes |
|---|---|---|---|
| `lite` | macOS | none | Requires the wrapper's exact bundle identifier and exposed current web URL. |
| `chrome` | macOS | none | Drives normal Google Chrome via AppleScript. |
| `automation` | macOS/Linux | `.[playwright]` | Uses Playwright with an isolated browser profile. |

The default is `GMSG_AUTH_MODE=chrome`. CDP attachment is intentionally unsupported because a loopback debugging port cannot authenticate the controlling process or browser profile.

## Install from source

Clone the repo, create a virtual environment, and install the CLI:

```bash
git clone https://github.com/UncleLYHME/gmsg.git
cd gmsg
python3.14 -m venv .venv
source .venv/bin/activate
pip install -e .
gmsg --help
```

For the `automation` backend, install the Playwright Python package. This backend launches your installation of Google Chrome.

```bash
pip install -e '.[playwright]'
```

For development tools:

```bash
pip install -e '.[dev]'
```

## First-time setup

### Option A: normal Chrome on macOS

This is the easiest setup if you already use Google Messages in Chrome.

1. Open Chrome and go to <https://messages.google.com/web>.
2. Pair your phone if Google asks.
3. In Chrome, enable **View → Developer → Allow JavaScript from Apple Events**.
4. Run:

```bash
export GMSG_AUTH_MODE=chrome
gmsg status
gmsg chats --limit 5
```

If macOS asks for permission, allow Terminal or your shell app to control Google Chrome.

### Option B: Playwright isolated browser profile

This keeps a separate browser profile under `~/.config/gmsg/chrome-profile` by default.

```bash
pip install -e '.[playwright]'
export GMSG_AUTH_MODE=automation
gmsg pair
```

A browser opens. Pair Google Messages there, then verify:

```bash
gmsg status --json
gmsg chats --limit 5
```

### Option C: Google Messages Lite wrapper

Lite mode targets the wrapper by its exact macOS bundle identifier, not its mutable app or process name. The wrapper must expose its current URL through the `AXURL` or `AXDocument` Accessibility attribute so `gmsg` can require the exact `https://messages.google.com` origin before every sensitive action.

Find the bundle identifier from the installed app's metadata, then configure it explicitly:

```bash
export GMSG_AUTH_MODE=lite
export GMSG_LITE_BUNDLE_ID="com.example.google-messages-wrapper"
gmsg status
```

## Usage

```bash
gmsg status
gmsg chats --limit 10 --json
gmsg history --to "Example Chat" --limit 10
gmsg send --to "Example Chat" --draft
gmsg route set example "Example Chat"
gmsg route resolve example
```

Use an exact displayed conversation title or a route alias with `--to`. At a terminal, `gmsg send` prompts without echo. For non-interactive use, provide the body on standard input:

```bash
printf '%s' "$MESSAGE" | gmsg send --to "Example Chat" --draft --json
```

## Safer test flow

Before sending anything live, use drafts:

```bash
gmsg chats --limit 10
gmsg history --to "Example Chat" --limit 5
gmsg send --to "Example Chat" --draft --json
```

Confirm the draft appears in the intended conversation before sending live.

## Route aliases

Aliases are local shortcuts. They are stored in `~/.config/gmsg/routes.json` unless `GMSG_ROUTES_PATH` is set.

```bash
gmsg route set example "Example Chat"
gmsg route resolve example
gmsg send --to example --draft
gmsg route list
gmsg route remove example
```

Aliases are not stable Google conversation IDs. If Google Messages changes the displayed conversation title, update the alias.

If the routes file cannot be parsed, lookups treat it as empty, and `route set` and `route remove` refuse to replace it until you fix or remove the file.

## Configuration

Environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `GMSG_AUTH_MODE` | `chrome` | Browser backend: `chrome`, `automation`, or `lite`. Unknown values fail closed. |
| `GMSG_ROUTES_PATH` | `~/.config/gmsg/routes.json` | Alias route file. A custom path requires an existing protected parent directory. |
| `GMSG_USER_DATA_DIR` | `~/.config/gmsg/chrome-profile` | Isolated browser profile for automation mode. |
| `GMSG_PROFILE_DIRECTORY` | `Default` | Profile subdirectory for the `automation` backend. The `chrome` backend reports this value in status and drives the active Chrome tab. |
| `GMSG_LITE_BUNDLE_ID` | none | Required exact macOS bundle identifier for Lite mode. |

## Troubleshooting

### `Not paired` or no chats show up

Open <https://messages.google.com/web> in the backend browser and pair your phone again.
Chrome and automation readiness checks look for at least one conversation in the page.

For Chrome mode:

```bash
export GMSG_AUTH_MODE=chrome
gmsg status --json
```

For Playwright automation mode:

```bash
export GMSG_AUTH_MODE=automation
gmsg pair
gmsg status --json
```

### macOS blocks automation

Open System Settings and check:

- Privacy & Security → Accessibility
- Privacy & Security → Automation

Allow your terminal app to control Google Chrome for `chrome` mode or System Events for `lite` mode. In `chrome` mode, also check **View → Developer → Allow JavaScript from Apple Events** in Chrome.

### Wrong conversation matched

Use the exact title from `gmsg chats`, then test with `--draft`:

```bash
gmsg chats --limit 20
gmsg send --to "Exact Chat Title" --draft --json
```

If you use route aliases, update the alias after verifying the correct title.

### Playwright is missing

Install the optional dependency:

```bash
pip install -e '.[playwright]'
```

## Safety notes

- Prefer `--draft` when testing routes.
- Message bodies come from a hidden prompt or standard input, never process arguments.
- Verify the target conversation with `history` before first live send.
- Conversation selection requires one exact normalized displayed title; ambiguous and partial matches fail closed.
- Route aliases and browser profiles are owner-only local state; symlinks and unsafe ownership fail closed.
- Chrome is targeted by its fixed bundle identifier, and every browser action rechecks the exact Messages origin.
- Browser DOM selectors can break when Google changes Messages for Web.
- Do not put phone numbers, private chat names, auth state, screenshots, or local browser profiles in git.

## Project layout

```text
src/gmsg/cli.py                 # argument parsing and backend dispatch
src/gmsg/config.py              # environment-backed runtime settings
src/gmsg/security.py            # owner-only local state and terminal-safe output
src/gmsg/routes.py              # local route alias storage
src/gmsg/utils.py               # shared normalization / JSON helpers
src/gmsg/backends/common.py     # helpers shared by backends (aria parsing, CLI output)
src/gmsg/backends/chrome.py     # macOS Chrome + AppleScript backend
src/gmsg/backends/lite.py       # Google Messages Lite accessibility behavior
src/gmsg/backends/lite_macos.py # Lite bundle identity and exact-origin checks
src/gmsg/backends/playwright.py # Playwright isolated-profile backend
```

## Development

```bash
python -m compileall src tests
pytest
python -m gmsg --help
```

If you installed the dev extras:

```bash
ruff check src tests
```

The test suite is offline. `tests/conftest.py` gives every test a throwaway `HOME`, a virtual clock, and backends that refuse to start a real process, browser, or prompt, so a new test has to fake the browser layer. `tests/fake_page.py` stands in for the Playwright page, and `tests/test_chrome_send.py` and `tests/test_lite_send.py` each carry a fake `osascript`. One Chrome test evaluates the generated page script with `node` and is skipped when Node.js is not installed.

## License

MIT. See [LICENSE](LICENSE).

Rebuild after a wiped drive: see [RESTORE.md](RESTORE.md).
