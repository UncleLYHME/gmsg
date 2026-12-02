# Restore gmsg from public source

This document intentionally contains no operator hostnames, private paths, backup topology, contacts, credentials, or untracked deployment details. The reviewed repository is the only supported source for the `gmsg` executable.

## Restore

Use Python 3.14.10 or later in the 3.14 series.

```sh
git clone https://github.com/UncleLYHME/gmsg.git
cd gmsg
python3.14 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
```

For the `automation` backend, install Google Chrome and the optional Playwright dependency. Follow the [first-time setup](README.md#first-time-setup) for your backend.

```sh
pip install -e '.[playwright]'
```

Install or link only the console entry point created from this checkout. Do not recreate, preserve, or execute standalone copies whose source revision cannot be identified.

## Local state

Recreate or privately restore the owner-only state. These are the default paths:

- `~/.config/gmsg/routes.json` for route aliases. Set `GMSG_ROUTES_PATH` to use another file in an existing protected directory.
- `~/.config/gmsg/chrome-profile/` for the automation browser profile. Set `GMSG_USER_DATA_DIR` to use another directory.

Authentication is re-pairable. Never copy a real browser profile into a public repository or an audit fixture.

## Verify

```sh
python -m compileall src tests
pytest
python -m gmsg --help
gmsg --help
```

Browser validation requires an isolated disposable profile. Use draft mode with a dedicated safe test chat; never add a live-send test.
