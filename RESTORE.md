# Restore gmsg from public source

This document intentionally contains no operator hostnames, private paths, backup topology, contacts, credentials, or untracked deployment details. The reviewed repository is the only supported source for the `gmsg` executable.

## Restore

```sh
git clone https://github.com/OWNER/gmsg.git
cd gmsg
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
```

Install the optional Playwright dependency only for isolated-profile automation:

```sh
pip install -e '.[playwright]'
playwright install chromium
```

Install or link only the console entry point created from this checkout. Do not recreate, preserve, or execute standalone copies whose source revision cannot be identified.

## Local state

The following owner-only state is intentionally excluded from version control and should be recreated or backed up through an approved private process:

- `~/.config/gmsg/routes.json`
- `~/.config/gmsg/chrome-profile/`

Authentication is re-pairable. Never copy a real browser profile into a public repository or an audit fixture.

## Verify

```sh
python -m compileall src tests
pytest
PYTHONPATH=src python -m gmsg --help
```

Browser validation requires an isolated disposable profile. Use draft mode with a dedicated safe test chat; never add a live-send test.
