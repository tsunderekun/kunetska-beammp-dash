# Contributing

Thanks for considering a contribution to Kunetska BeamMP Dashboard & KunetskaEvents. Bug reports, documentation fixes, tests and focused pull requests are welcome.

## Ground rules

- The project is distributed under the MIT license. Do not add GPL or otherwise incompatible third-party code.
- The core stack is BeamMP Server, our Lua mods, Flask and the Python standard library. Other BeamMP mods (BeamJoy, BeamComp, CobaltEssentials, Nickel, ChronosMP, spencerpedia/BeamMP-Server-Manager, Pelican/Pterodactyl) are not core dependencies. Optional integrations come last and the core must keep working without them.
- Do not add anti-cheat features. BeamMP does not simulate vehicle physics on the server; client events are used for race rules, incidents and review only.
- Never commit passwords, SSH keys, BeamMP AuthKeys, real server IPs, tokens, `.dashboard_secret`, the contents of `dashboard/data/`, runtime files or generated `KunetskaWinter*.zip` / music archives.
- Do not deploy to a live server from a pull request or agent session. Deployment is a separate operator action.

## Development setup

Requirements: Python 3.10+, Node.js 20+ for the syntax checks, and `lupa`/`luaparser` for the Lua tests and LuaJIT limits check.

```bash
python -m pip install -r dashboard/requirements.txt lupa luaparser
```

LuaJIT limits are strict: `main.lua`, `kunetskaEvents.lua` and `modScript.lua` must stay under 200 top-level `local` declarations and 60 upvalues per function. Store new state in table fields (`M`, `racePath`, `raceMusic`) instead of adding `local` variables. Check with:

```bash
python scripts/check_lua_limits.py
```

## Checks before a pull request

Run the relevant checks locally; CI runs the same core set on Linux.

```bash
python scripts/check_lua_limits.py
python -m unittest discover -s scripts/tests -p "test_*.py"
python -m py_compile dashboard/*.py scripts/build_winter_packs.py
python -m unittest scripts.tests.test_docs_links scripts.tests.test_docs_sync -v
node --check dashboard/static/js/p0.js
node --check dashboard/static/js/i18n.js
git diff --check
```

For JavaScript changes, also check the other `dashboard/static/js/*.js` files and the HUD modules with `node --check`. Validate changed JSON dictionaries and manifests.

## Documentation

- English documentation in `docs/en/` is canonical; `docs/*.md` is the Russian source. Update both sides of a changed user document together.
- `test_docs_links.py` checks relative links in root `README*.md` and `docs/**/*.md`. `test_docs_sync.py` checks paired RU/EN markers, matching level-2 heading counts and code-fence counts, and diagram references. Run both after editing documentation.
- Architecture notes and protocol contracts in `docs/architecture/` and `docs/contracts/` are Russian-only and are the source of truth for protocol details. Update the relevant contract when changing a wire format, command or runtime file.
- Project history lives in `CHANGELOG.md` and the latest release notes under `docs/releases/` and `docs/en/releases/`. Older release notes are summarized in `CHANGELOG.md`.
- Do not put secrets, private IPs, internal hostnames or deployment logs into documentation, release notes or screenshots.

## Pull requests

- Keep a pull request focused on one change and describe what changed and how it was tested.
- Use short English commit messages.
- Update tests and documentation together with behavior changes.
- Report security issues privately as described in `SECURITY.md` instead of opening a public issue.
