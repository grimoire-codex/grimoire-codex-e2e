# grimoire-codex-e2e

End-to-end tests that drive a real [Grimoire](https://github.com/grimoire-codex/grimoire)
through a real browser. Point them at your own checkout of the app: they start
it, fill it with a made-up library, test every page, and clean up after
themselves. No test server, account or internet connection is needed.

## Quick start

You need Python 3.11+, Chrome, and a Grimoire checkout with its backend
dependencies installed and its frontend built.

```bash
git clone https://github.com/grimoire-codex/grimoire-codex-e2e
cd grimoire-codex-e2e
pip install -r requirements.txt

python3 -m pytest                              # tests ../grimoire
python3 -m pytest --repo=$HOME/code/grimoire   # or a checkout somewhere else
python3 -m pytest --build                      # build its frontend first
```

Keep the `=` in `--repo=`. After a space, pytest takes the path for the tests to run
and stops with "unrecognized arguments". `GRIMOIRE_REPO` in `.env` does the same job.

Some ways to run less, or faster:

```bash
python3 -m pytest -m smoke                 # is the app alive at all?
python3 -m pytest tests/test_reader.py     # one page
python3 -m pytest -n 4                     # four browsers at once
python3 -m pytest --headed -k bookmark     # watch it happen
```

Each worker needs about one core and has a browser and a server of its own, so
keep `-n` at or below half your cores. On an overloaded machine tests time out.
The whole suite, close to a thousand tests, takes about 15 minutes with `-n 4`.

No driver install is needed: Selenium fetches one that matches your browser.

## How it works

- **The app runs from your checkout**, on a free port, with its own temporary
  database and library. Your real data is never touched. The backend runs in the
  checkout's `.venv` or `venv` if it has one, or in `GRIMOIRE_PYTHON`.
- **The library is generated** by `grimoire_e2e/mockdata/`: about 200 small
  files covering every format and folder layout the scanner knows. All of it is
  invented, and none of it is stored in this repo.
- **Outside services are mocked** by `grimoire_e2e/mocks/`: a community add-on
  repository (scrapers, themes, sheets, content packs, note templates, GM
  screens, a connector), GrimoireCodexDB, an OpenID Connect provider and a virtual
  tabletop. Anything else the server tries to reach is refused.
- **Every pytest worker gets a server to itself**, so a test can change a
  server-wide setting without upsetting one running beside it.
- **Nothing may skip.** On its own servers the suite knows exactly what is
  there, so a skipped test counts as a failure rather than as quiet lost coverage.

To look around in the same setup by hand:

```bash
python3 -m grimoire_e2e.serve
```

## Testing a server that is already running

```bash
python3 -m pytest --base-url http://localhost:9481
```

The suite signs in with `GRIMOIRE_ADMIN_USER` and `GRIMOIRE_ADMIN_PASSWORD`,
creating that account if the server has never been set up. Only tests that read
are run; the rest skip. On a server whose data you do not mind losing, set
`GRIMOIRE_ALLOW_DESTRUCTIVE=1` to run those too, and put the mock library on it
with `scripts/seed_library.py`. Tests that need a mock service always skip.

Signing in is rate-limited to 10 a minute by default. Start the server with
`RATE_LIMIT_ENABLED=false`, or the suite will spend most of its time waiting.

This is also how to test a Docker image:

```bash
docker run --rm -d -p 9481:9481 -e RATE_LIMIT_ENABLED=false -v "$(mktemp -d):/library" my-grimoire
```

(The seeder needs the folders `books`, `armory`, `maps`, `tokens`, `audio` and
`models` to exist in that library already.)

## Configuration

Every setting is an environment variable, and can go in a gitignored `.env` at
the repo root. The real environment wins over the file. The exceptions are
`GRIMOIRE_BASE_URL` and `GRIMOIRE_ALLOW_DESTRUCTIVE`, which are ignored there: a
run should only reach a server you named for it.

| Variable                     | Default             | Meaning                                                       |
| ---------------------------- | ------------------- | ------------------------------------------------------------- |
| `GRIMOIRE_REPO`              | `../grimoire`       | The checkout to test (`--repo`). UI strings are read from it  |
| `GRIMOIRE_PYTHON`            | the checkout's venv | Interpreter with the backend's dependencies                   |
| `GRIMOIRE_BASE_URL`          | –                   | Test this running server instead (`--base-url`)               |
| `GRIMOIRE_ALLOW_DESTRUCTIVE` | `0`                 | Let tests change that server's data                           |
| `GRIMOIRE_ADMIN_USER`        | `e2e_admin`         | Admin account the suite signs in as, or creates               |
| `GRIMOIRE_ADMIN_PASSWORD`    | `e2e-password-123`  | …and its password                                             |
| `GRIMOIRE_BROWSER`           | `chrome`            | `chrome` or `firefox` (`--browser`)                           |
| `GRIMOIRE_HEADLESS`          | `1`                 | `0` to watch the browser work (`--headed`)                    |
| `GRIMOIRE_REMOTE_URL`        | –                   | Selenium Grid endpoint; empty runs locally                    |
| `GRIMOIRE_TIMEOUT`           | `15`                | Seconds a wait polls before failing                           |
| `GRIMOIRE_SLOW_TIMEOUT`      | `60`                | …for first page renders and scans                             |
| `GRIMOIRE_ARTIFACT_DIR`      | `artifacts`         | Where failure screenshots land                                |
| `GRIMOIRE_LOCALE_FILE`       | from the checkout   | Explicit path to the app's `en-US.json`                       |

## What is covered

`pytest -m <marker>` runs one area.

| Area                          | Markers                                                           | Modules (`tests/test_…`)                                    |
| ----------------------------- | ----------------------------------------------------------------- | ----------------------------------------------------------- |
| First run, sign-in, OIDC, MCP | `auth`                                                            | `setup`, `auth`, `oidc`, `mcp_consent`, `guest_access`      |
| Sidebar, routing, phone       | `shell`, `mobile`, `smoke`                                        | `app_shell`, `mobile`, `smoke`                              |
| Library and armory            | `library`, `armory`, `system`, `compendium`                       | `library`, `armory`, `system_*`, `compendium`               |
| Finding things                | `search`, `tags`, `favorites`                                     | `search`, `tags`, `favorites`                               |
| Books                         | `reader`, `metadata`                                              | `reader*`, `book_metadata`, `book_variants`                 |
| Maps, tokens, audio, models   | `gallery`, `media_detail`, `vtt`, `token_editor`, `audio_player`  | `galleries`, `media_detail`, `*_editor`, `audio_player`     |
| Campaigns                     | `campaigns`, `campaign_notes`, `sessions`, `gm_screen`            | `campaign*`, `game_sessions`, `gm_screen`                   |
| Characters                    | `characters`                                                      | `character*`, `rulesets`                                    |
| Wargames                      | `armies`, `leagues`                                               | `armies`, `leagues`                                         |
| Files and sharing             | `files`, `duplicates`, `share`, `connectors`                      | `file_manager`, `duplicates`, `share_links`, `campaign_send` |
| Settings                      | `settings`, `admin`, `addons`                                     | `settings_*`, `addons`                                      |

A test marked `xfail` describes a bug in the app, with its cause; `pytest -rx`
lists them.

Not covered: OCR (it is off, and the mock library has no scans), schedules firing
at their time, printing, drag and drop, and uploading a whole folder. Tests that
check a downloaded file need Chrome.

## When a test fails

The browser is captured before it closes: a screenshot, the page source and the
console log are written to `artifacts/`, named after the test. `--keep-servers`
also keeps each server's database, library and `server.log`.

## Layout

```
├── conftest.py            fixtures: servers, sign-in, accounts, failure artifacts
├── grimoire_e2e/
│   ├── server.py          starts Grimoire from a checkout
│   ├── serve.py           the same, for looking around by hand
│   ├── mockdata/          the generated library
│   ├── mocks/             the services Grimoire talks to
│   │   └── addons/        a community add-on repository, laid out like the real one
│   ├── api.py             HTTP client, for setup and teardown only
│   ├── session.py         signing a browser in without the login form
│   ├── leaks.py           what a test left behind
│   ├── waits.py           explicit waits
│   ├── i18n.py            UI strings by i18n key
│   ├── locators.py        selectors built from i18n keys
│   └── pages/             page objects, one per screen
├── scripts/seed_library.py   put the mock library on a server you started
└── tests/                 one module per page, or family of pages
```

## Writing a test

**Tests assert; page objects do not.** Locators and interactions belong in
`pages/`, so a markup change is a one-line fix.

**The API client is for setup and teardown.** Create what a test needs with it,
then do and check the thing itself in the browser. Reading the API afterwards to
confirm a change was *saved* is fine, as long as the UI made the change.

**Name controls by i18n key, never by English text.** Most controls have no test
id; their handle is an `aria-label`, `title` or button text. Use
`L.aria("sortFilter.filters")` or `L.button("common.save")`, which look the key up
in the checkout's own `en-US.json`. A reworded label still matches, and a renamed
key fails with its name. Prefer, in order: `data-testid`, `id`, a route
(`a[href="/maps"]`), then a key. Matching on *data*, such as a book's title, is
fine.

**Wait for a condition; never sleep.** Helpers are in `waits.py`. Wait for the
exact state you are about to assert on.

**Leave the server as you found it.** The server outlives the test, and the next
one may run in any order. Create things with a unique `e2e…` name and remove them in
a fixture's `finally`; put changed settings back. This is checked: the database
and library are compared before and after every test, and one that leaves
something behind fails (`leaks.py`). Note that the API ignores `null`, so a field
is usually emptied with `""`. Depend on the `destructive` fixture in anything that
writes.

**Missing content is a gap in the mock library.** Add the file in
`mockdata/library.py` rather than uploading it from a test.

**An app bug is a strict `xfail`** with a reason that explains it, so the suite
reports the day it is fixed. Do not work around one silently.

Useful fixtures:

| Fixture                         | Gives                                                                   |
| ------------------------------- | ----------------------------------------------------------------------- |
| `driver`, `settings`            | a fresh browser; the server's address and the suite's timeouts          |
| `as_admin`, `as_user(name, pw)` | that browser, signed in                                                 |
| `api`                           | an admin API client                                                     |
| `temp_user`, `temp_gm`          | a throwaway account, removed afterwards                                 |
| `mocks`                         | the mock services, and every request they received                      |
| `managed_server`                | this worker's server: its library folder and log                        |
| `launch(env=…, empty=…)`        | an extra server, for a setting only an environment variable can change  |

## Things worth knowing

- **A page load uses up a refresh token.** The app exchanges it for a new one each
  time, and presenting an old one ends the session, so two browsers cannot share
  a sign-in. `session.authenticate` signs in afresh for each.
- **Unknown paths serve the app, not a 404**, unknown `/api/` ones included.
- **Signing in is asynchronous.** Straight after a page load neither the login
  form nor the app is there. Wait for the one you expect.
- **The API cannot create folders at the library's root.** `books/`, `maps/` and
  the rest have to exist on disk.
- **`GET /api/books` returns `{total, books}`**, which is truthy when empty.
