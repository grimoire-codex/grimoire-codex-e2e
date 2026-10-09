# grimoire-codex-e2e

Selenium integration tests that drive a real [Grimoire](https://github.com/grimoire-codex/grimoire)
instance through a real browser.

The suite talks to Grimoire only over HTTP, so it runs against a throwaway local
server or a deployed environment with nothing but a base URL and credentials.

## Quick start

```bash
pip3 install -r requirements.txt
cp .env.example .env        # points the suite at the standing test server

python3 -m pytest           # run against it
python3 -m pytest -m smoke  # or a subset
```

The standing test server (`https://grimoire.unicorn-velociraptor.ts.net`) is
the realistic environment: a real deployment holding a multi-gigabyte library
mirrored from a production instance. See [Test data](#test-data) for how it is
filled.

For fast local iteration there is also a throwaway server:

```bash
# Starts a backend from ../grimoire on its own port with a temporary
# DATA_PATH/LIBRARY_PATH, seeds a sample book, runs the suite, cleans up.
./scripts/run_local.sh

# Anything after the script name goes to pytest:
./scripts/run_local.sh -m smoke
./scripts/run_local.sh -k login -vv
```

`run_local.sh` runs the app from a Grimoire checkout beside this repo
(`../grimoire`, or `GRIMOIRE_REPO`), and needs its frontend built first
(`cd ../grimoire/frontend && npm run build`) — the backend serves the SPA from
`frontend/dist/`.

No driver install is needed: Selenium Manager downloads and caches a matching
chromedriver/geckodriver automatically.

## Configuration

Every setting is an environment variable, so the same suite runs against the
test server, a throwaway local one, or anything else. Variables can also go in a
gitignored `.env` at the repo root (see `.env.example`); the real environment
always wins over the file.

| Variable                     | Default                  | Meaning                                                                              |
| ---------------------------- | ------------------------ | ------------------------------------------------------------------------------------ |
| `GRIMOIRE_BASE_URL`          | `http://localhost:9481`  | Instance under test                                                                  |
| `GRIMOIRE_BROWSER`           | `chrome`                 | `chrome` or `firefox`                                                                |
| `GRIMOIRE_HEADLESS`          | `1`                      | `0` to watch the browser work                                                        |
| `GRIMOIRE_REMOTE_URL`        | –                        | Selenium Grid endpoint; empty runs locally                                           |
| `GRIMOIRE_TIMEOUT`           | `15`                     | Seconds for ordinary explicit waits                                                  |
| `GRIMOIRE_SLOW_TIMEOUT`      | `60`                     | Budget for slow work (cold PDF page render)                                          |
| `GRIMOIRE_ADMIN_USER`        | `e2e_admin`              | Admin account the suite uses                                                         |
| `GRIMOIRE_ADMIN_PASSWORD`    | `e2e-password-123`       | …and its password                                                                    |
| `GRIMOIRE_ARTIFACT_DIR`      | `artifacts`              | Where failure screenshots land                                                       |
| `GRIMOIRE_ALLOW_DESTRUCTIVE` | `1`                      | `0` skips tests that create/delete data, and stops seeding                           |
| `GRIMOIRE_FIXTURE_CACHE`     | `.fixture-cache`         | Where `fetch_fixtures.py` mirrors the source library                                 |
| `GRIMOIRE_CLI`               | `grimoire-cli` on `PATH` | The `grimoire-cli` binary the fetcher drives                                         |
| `GRIMOIRE_REPO`              | `../grimoire`            | App checkout `run_local.sh` serves, and whose `en-US.json` selectors resolve against |
| `GRIMOIRE_LOCALE_FILE`       | –                        | Explicit path to the app's `en-US.json`, overriding `GRIMOIRE_REPO`                  |
| `GRIMOIRE_SEED`              | `1`                      | `0` makes `run_local.sh` skip seeding                                                |
| `GRIMOIRE_SEED_SOURCE`       | `sample`                 | What `run_local.sh` seeds: `sample` or `cache`                                       |

A few flags are also available as pytest options: `--base-url`, `--browser`,
`--headed`.

## Layout

```
grimoire-codex-e2e/
├── conftest.py            fixtures, failure artifacts, server readiness check
├── pytest.ini             markers + rootdir
├── .env.example           target server + credentials template
├── fixtures/
│   └── manifest.toml      library folders mirrored onto the test server
├── grimoire_e2e/
│   ├── config.py          environment-driven settings
│   ├── driver.py          WebDriver construction
│   ├── api.py             HTTP client — fixture setup/teardown only
│   ├── session.py         authenticating a browser without the login form
│   ├── waits.py           explicit-wait helpers
│   ├── i18n.py            UI strings by i18n key (en-US.json from the app)
│   ├── locators.py        selectors built from i18n keys, quoting handled
│   └── pages/             page objects, one per screen
│       └── components.py  controls shared across pages (sort/filter bar, …)
├── scripts/
│   ├── run_local.sh       throwaway server + seed + run
│   ├── fetch_fixtures.py  mirror the manifest's folders into .fixture-cache/
│   └── seed_library.py    upload a library over the API and index it
└── tests/                 the tests themselves
```

## Conventions

**Page objects hold locators and interactions, never assertions.** Tests assert.
A markup change is then a one-line fix in `pages/` rather than an edit spread
across every test that touched the screen.

**The API client is for setup and teardown only.** If a test verifies behaviour
through `ApiClient` it is not testing the browser any more. Use it to create the
users and fixtures a test needs, then assert on what the UI shows.

**Always wait for a condition, never sleep.** Helpers live in `waits.py`. There
is deliberately no implicit wait configured — it slows every explicit wait and
makes "this element is absent" assertions take the full timeout.

**Prefer stable selectors,** in this order: `data-testid` (a handful of
components have one, e.g. `sort-filter-bar`), then `id` (the auth forms have
`login-username`, `setup-password`, and friends), then a route-based selector
such as `a[href^="/library/book/"]`, then **an i18n key** via
`grimoire_e2e.locators` — `L.aria("sortFilter.filters")`,
`L.button("common.save")`. Most controls have no test id, only a translated
`aria-label`, `title` or button text, so that last tier carries most of the
suite.

Never write English UI copy into a selector. The suite pins the app to `en-US`
(the driver's `--lang` and the app's `grimoire:language` key) and resolves keys
against the app's own `frontend/src/locales/en-US.json`, read from the Grimoire
checkout beside this repo (`GRIMOIRE_REPO`, or `GRIMOIRE_LOCALE_FILE`). A
reworded label still matches; a renamed key fails naming the key. Matching on
_data_ — a system's name, a book's title — is fine; it isn't translated.

**Shared controls live in `pages/components.py`:** the sort/filter bar, the
filter modal, saved filters, the view-mode toggle and the bulk-selection bar
appear on most list pages. Compose them into a page object rather than
re-deriving their locators.

**Tests that change server state clean up after themselves** — favorites,
saved filters, tags, metadata edits. A fixture creates the state with a unique
`e2e…` name, yields, and removes it in `finally`, so the standing test server
stays as seeded. Take the `destructive` fixture in anything that writes.

**Content-dependent tests skip rather than fail** when the target library is
empty, so the suite stays meaningful against both a seeded box and a bare one.
Run `scripts/seed_library.py` to give them something to work with.

## Test data

The test server should look like a real library, not a demo: rulebooks
hundreds of pages long, deep container trees, map packs with animated and VTT
variants, token frame folders, whole soundtracks, hundreds of STLs. That content
is commercial, so **only the list of what to copy lives in git**:

1. `fixtures/manifest.toml` names library folders on a source server, each with
   a comment saying what it covers (parent containers, the system-agnostic and
   one-page shelves, archives indexed as books, OCR-only PDFs, `.webm` maps,
   `.uvtt` variants, frame folders, …). About 8 GB / 2,500 files today.
2. `scripts/fetch_fixtures.py` mirrors those folders into the gitignored
   `.fixture-cache/` using [`grimoire-cli`](https://github.com/thomaslazar/grimoire-cli),
   against whatever server the CLI is configured for (`grimoire-cli config get`).
   It records each folder's markers (container kind, NSFW, frames) in
   `.fixture-cache/folders.json`. The source is **read-only** to this script: it
   refuses any CLI subcommand outside a short list of browse/download commands.
   Re-runs only download what is missing or changed.
3. `scripts/seed_library.py` uploads the cache to `GRIMOIRE_BASE_URL` through
   the files API: folders first (with their markers), then the files, streamed
   and four at a time, then a rescan. Files already on the server at the same
   size are skipped and nothing is ever overwritten, so re-running it after a
   manifest change only sends the difference.

```bash
python3 scripts/fetch_fixtures.py --dry-run   # what the manifest resolves to, and its size
python3 scripts/fetch_fixtures.py             # fill .fixture-cache/
python3 scripts/seed_library.py               # push it to GRIMOIRE_BASE_URL and index it
```

Without a cache (a fresh clone, CI), `seed_library.py` falls back to uploading
one generated PDF, which is enough for the content tests not to skip.

Seeding a **brand-new** server needs one manual step: the collection folders
(`books/`, `maps/`, `tokens/`, `audio/`, `models/`) must already exist in its
`LIBRARY_PATH`, because the files API cannot create folders at the library
root. The seeder says so and stops if any are missing.

## Things worth knowing

These were found the hard way while building the suite; they will bite again.

- **Auth endpoints are rate-limited** to `10/minute` by default
  (`AUTH_RATE_LIMIT`). Tests that log in through the real form trip this
  part-way through a full run and fail with 429s that look like app bugs.
  Only the auth tests use the form; everything else takes a session token from
  the API and injects it. `run_local.sh` also raises the limit on its server.
  Tests that sign in as a fresh throwaway player still spend one login each, so
  `ApiClient` waits out a 429 from the auth endpoints (honouring `Retry-After`)
  rather than failing. Against the standing test server, setting
  `AUTH_RATE_LIMIT` higher (e.g. `1000/minute`) removes those pauses.
- **The token must be injected before the SPA ever boots.** `AuthContext` runs
  on mount and calls `localStorage.removeItem` when it finds no valid token. Any
  sequence that loads the app first and writes the token second races that
  cleanup — and loses maybe one run in three, presenting as a login screen where
  the app shell was expected. `session.authenticate` therefore navigates to
  `/favicon.ico` first (same origin, not an HTML document, so no bundle runs),
  writes the token there, and also registers it as a document-start script.
- **The catch-all serves `index.html` for unknown paths, including unknown
  `/api/*` ones.** So there is no convenient "404 that isn't the app" — reaching
  for one is what made the first attempt at the fix above still flaky. Use a
  real static asset.
- **A background library scan starts on boot** (see the `lifespan` handler).
  Triggering a second scan while it runs puts both in contention for SQLite's
  single writer. `seed_library.py` waits for the startup scan before rescanning,
  and `run_local.sh` waits for quiescence before starting pytest.
- **Auth resolution is asynchronous.** `status` starts at `'loading'` while the
  app fetches `/api/auth/status` and `/api/auth/me`, so checking the DOM
  immediately after `driver.get` finds neither the login form nor the app shell.
  Wait for whichever you expect.
- **Nothing can be created at the library root over the API.** `POST
/api/files/folder` and uploads both reject the root, so an empty library
  cannot be bootstrapped through the app — the collection folders have to be
  made on disk. `run_local.sh` creates them in its temp library.
- **Upload with `on_conflict=skip`, not the server default.** The default,
  `rename`, never fails on a re-run — it quietly lands `Book (2).pdf` beside the
  original, and the scanner indexes both.
- **The library layout needs a collection directory.** The scanner expects
  `<collection>/<GameSystem>/<Category>/<Book>.pdf` where the top level is one
  of `books`, `maps`, `tokens`, `audio`, `models`. A PDF one level up is silently ignored.
- **`GET /api/books` returns `{total, books}`,** not a bare list — and the
  wrapper is truthy when empty, so check `books`, not the response.

## Failure artifacts

When a test fails the browser is captured before it closes: a screenshot, the
page source, and the browser console log, written to `artifacts/` and named
after the test. The console log is usually the fastest route to the cause — the
rate-limit and token-wipe issues above were both diagnosed straight from it.

## Scope

One test module per page (or per family of pages that share a component):

| Module                                                | Covers                                                                                                                       |
| ----------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `test_smoke.py`, `test_auth.py`, `test_admin.py`      | app boot, login/logout, role boundaries                                                                                      |
| `test_guest_access.py`                                | guest invite codes: the GM making one, a guest entering with it, refused/regenerated/removed codes                           |
| `test_library.py`                                     | the library home: special collections, grid, grouping, sort/filter, saved filters, view modes, bulk actions, recently opened |
| `test_system_detail.py`                               | a system's page: shelves, paging, search within, editing, download/rescan dialogs, book actions, bulk                        |
| `test_reader.py`                                      | the reader: navigation, zoom, page/spread/PDF modes, contents, search, bookmarks, details, shortcuts                         |
| `test_galleries.py`                                   | maps / tokens / audio / models galleries (each test runs per gallery)                                                        |
| `test_media_detail.py`                                | a map / token / audio / model item's page (per kind), plus each kind's own pane                                              |
| `test_search.py`, `test_favorites.py`, `test_tags.py` | global search, favorites, tags                                                                                               |
| `test_campaigns.py`, `test_campaign_notes.py`         | campaigns, invitations, resources, and the campaign wiki (incl. GM secrets)                                                  |
| `test_characters.py`                                  | characters and character sheets                                                                                              |
| `test_settings_*.py`                                  | the settings tabs (account as a player; users, application, metadata, logs as admin)                                         |
| `test_file_manager.py`, `test_duplicates.py`          | the file manager and duplicate detection                                                                                     |
| `test_vtt_editor.py`, `test_token_editor.py`          | the map (Universal VTT) and token editors                                                                                    |

Not covered: OIDC login, first-run setup against the standing server (it is
already initialised — `run_local.sh` covers it), add-on and
content-pack installation, backups, campaign scheduling and availability,
wiki templates/import/export, and character-sheet field editing in depth.

### App bugs the suite records

Each is a strict `xfail`, so it reports the day it's fixed:

- **Gallery filters close their dialog.** Changing a filter in a media
  gallery refetches through the full-page spinner, unmounting the Filters
  dialog (only one filter per opening; the save-preset field is lost).
  Clearing a search does the same. (`test_galleries.py`)
- **Item tag editor closes after one tag.** Each media detail page's tag save
  handler closes the editor. (`test_media_detail.py`)
- **Search undercounts model hits.** The results count omits models, so a
  models-only query says "No results" above the models. (`test_search.py`)

Smaller findings, not encoded as tests: the book actions menu doesn't close
on Escape; model folder toggles are all labelled "Collapse folder"; the wiki
tree's search box has no accessible name; settings' user rows and segmented
controls expose no expanded/pressed state; and `MemberRow` ("Remove …") and
`LogRow` ("Time: …") hardcode English labels.
