"""Shared fixtures for the Selenium suite."""
from __future__ import annotations

import os
import pathlib
import shutil
import tempfile
import warnings
from typing import Callable, Iterator, Optional

import pytest
import requests
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, admin_client, create_driver, leaks
from grimoire_e2e.config import Settings, ignored_in_env_file
from grimoire_e2e.mocks import MockServices
from grimoire_e2e.pages import LoginPage, SetupPage
from grimoire_e2e.server import (
    GrimoireServer,
    ServerError,
    app_repo,
    check_frontend,
    clone_template,
    prepare_template,
    snapshot_app,
)
from grimoire_e2e.session import authenticate, clear_session

#: Where the scanned template library and the servers' working directories live
#: for this run. Set by the controlling process and inherited by xdist workers.
RUN_DIR = "GRIMOIRE_E2E_RUN_DIR"

READ_ONLY = "this server's data may not be changed (see GRIMOIRE_ALLOW_DESTRUCTIVE)"


# --------------------------------------------------------------------------
# CLI options — env vars stay the primary interface; these are conveniences.
# --------------------------------------------------------------------------


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("grimoire-e2e")
    group.addoption(
        "--base-url",
        default=None,
        help="Test a server that is already running instead of starting one",
    )
    group.addoption(
        "--repo",
        default=None,
        help="Grimoire checkout to test, written --repo=PATH (default: ../grimoire)",
    )
    group.addoption(
        "--build", action="store_true", default=False, help="Build the frontend before testing"
    )
    group.addoption("--browser", default=None, help="chrome (default) or firefox")
    group.addoption(
        "--headed",
        action="store_true",
        default=False,
        help="Run with a visible browser window (default is headless)",
    )
    group.addoption(
        "--keep-servers",
        action="store_true",
        default=False,
        help="Keep each server's database, library and log after the run",
    )


def pytest_configure(config: pytest.Config) -> None:
    for option, variable in (
        ("--base-url", "GRIMOIRE_BASE_URL"),
        ("--repo", "GRIMOIRE_REPO"),
        ("--browser", "GRIMOIRE_BROWSER"),
    ):
        if config.getoption(option):
            os.environ[variable] = config.getoption(option)
    if config.getoption("--headed"):
        os.environ["GRIMOIRE_HEADLESS"] = "0"


def pytest_sessionstart(session: pytest.Session) -> None:
    """Write and scan the mock library once, before any worker needs a copy."""
    config = session.config
    if hasattr(config, "workerinput") or config.getoption("collectonly", default=False):
        return
    if ignored_in_env_file:
        print(f"\nignoring {', '.join(ignored_in_env_file)} in .env: set it for each run instead")
    given = Settings()
    if given.base_url:
        may = "MAY CHANGE ITS DATA" if given.allow_destructive else "reading only"
        print(f"\ntesting the server at {given.base_url} ({may})")
        return
    run_dir = pathlib.Path(tempfile.mkdtemp(prefix="grimoire-e2e-"))
    os.environ[RUN_DIR] = str(run_dir)
    try:
        repo = app_repo()
        stale = check_frontend(repo, build=config.getoption("--build"))
        print(f"\ntesting {repo}; preparing the mock library in {run_dir}")
        if stale:
            warnings.warn(stale, stacklevel=1)
            print(f"WARNING: {stale}")
        snapshot_app(repo, run_dir / "app")
        prepare_template(run_dir / "template")
    except ServerError as exc:
        pytest.exit(str(exc), returncode=3)


def pytest_unconfigure(config: pytest.Config) -> None:
    run_dir = os.environ.get(RUN_DIR)
    if not run_dir or hasattr(config, "workerinput"):
        return
    if config.getoption("--keep-servers"):
        print(f"servers kept in {run_dir}")
    else:
        shutil.rmtree(run_dir, ignore_errors=True)


# --------------------------------------------------------------------------
# The server under test
# --------------------------------------------------------------------------


@pytest.fixture(scope="session")
def mocks() -> Iterator[MockServices]:
    """The mock add-on catalogue, GrimoireCodexDB, OIDC provider and tabletop.

    Only a server the suite started is wired up to them, so depend on
    `managed_server` too in a test that needs Grimoire to talk to one.
    """
    services = MockServices().start()
    try:
        yield services
    finally:
        services.stop()


@pytest.fixture(scope="session")
def _worker_server(
    request: pytest.FixtureRequest, mocks: MockServices
) -> Iterator[Optional[GrimoireServer]]:
    """This worker's own server, or None when testing one given by URL."""
    if Settings().base_url:
        yield None
        return
    run_dir = pathlib.Path(os.environ[RUN_DIR])
    workdir = run_dir / os.environ.get("PYTEST_XDIST_WORKER", "main")
    workdir.mkdir()
    clone_template(run_dir / "template", workdir)
    server = GrimoireServer(workdir, mocks)
    try:
        server.start()
        api = server.admin()
        server.wait_for_first_scan()
        api.wait_for_scan(timeout=300)
        api.use_addon_catalogue(mocks.url("/addons/index.json"))
        yield server
    finally:
        server.stop()


@pytest.fixture(scope="session")
def settings(_worker_server: Optional[GrimoireServer]) -> Settings:
    """Run settings, aimed at the server under test."""
    if _worker_server is not None:
        return _worker_server.settings()
    return Settings()


@pytest.fixture
def managed_server(_worker_server: Optional[GrimoireServer]) -> GrimoireServer:
    """This worker's server, for a test that needs its files or its mocks."""
    if _worker_server is None:
        pytest.skip("needs a server the suite started itself")
    return _worker_server


@pytest.fixture
def launch(
    managed_server: GrimoireServer, mocks: MockServices, tmp_path: pathlib.Path
) -> Iterator[Callable[..., GrimoireServer]]:
    """Start an extra server, for tests that need one configured differently.

    `launch(env={"MCP_ENABLED": "true"})` gives a server with the scanned mock
    library and the usual admin account; `launch(empty=True)` one that has never
    been set up.
    """
    started: list[GrimoireServer] = []

    def _launch(env: Optional[dict[str, str]] = None, empty: bool = False) -> GrimoireServer:
        workdir = tmp_path / f"server{len(started)}"
        workdir.mkdir()
        if not empty:
            clone_template(pathlib.Path(os.environ[RUN_DIR]) / "template", workdir)
        server = GrimoireServer(workdir, mocks, env)
        started.append(server)
        server.start()
        server.wait_for_first_scan()
        return server

    try:
        yield _launch
    finally:
        for server in started:
            server.stop()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Skip a test that may not run on a server given by URL before any fixture does.

    Left to the fixtures, others can be set up ahead of `destructive`, and what
    they clean up afterwards belongs to somebody.
    """
    given = Settings()
    if not given.base_url:
        return
    needs = set(getattr(item, "fixturenames", ()))
    if "managed_server" in needs:
        pytest.skip("needs a server the suite started itself")
    if "destructive" in needs and not given.allow_destructive:
        pytest.skip(READ_ONLY)


@pytest.fixture(scope="session", autouse=True)
def require_server(settings: Settings) -> None:
    """Fail the whole run immediately if nothing is serving the base URL.

    Without this, an unreachable server produces one timeout per test and a
    wall of misleading element-not-found errors.
    """
    try:
        resp = requests.get(f"{settings.api_url}/health", timeout=10)
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - reported verbatim to the user
        pytest.exit(f"No Grimoire server at {settings.base_url} ({exc}).", returncode=3)


@pytest.fixture(autouse=True)
def leaves_no_trace(
    _worker_server: Optional[GrimoireServer], api: ApiClient
) -> Iterator[None]:
    """Fail a test that does not leave the suite's own server as it found it.

    Being automatic it is set up before a test's other fixtures, and so looks
    again after they have all cleaned up.
    """
    if _worker_server is None:
        yield
        return
    before = leaks.snapshot(_worker_server, api)
    yield
    left = leaks.left_behind(_worker_server, api, before)
    if left:
        shown = "\n  ".join(left[:20])
        pytest.fail(f"left {len(left)} change(s) behind:\n  {shown}", pytrace=False)


# --------------------------------------------------------------------------
# API-level fixtures (setup/teardown only — assertions belong in the browser)
# --------------------------------------------------------------------------


@pytest.fixture(scope="session")
def api(settings: Settings) -> ApiClient:
    """Admin-authenticated API client, bootstrapping the instance if needed."""
    return admin_client(settings)


@pytest.fixture(scope="session")
def admin_credentials(settings: Settings, api: ApiClient) -> tuple[str, str]:
    """Username/password of a known-good admin, guaranteed to exist."""
    return settings.admin_username, settings.admin_password


@pytest.fixture
def destructive(settings: Settings) -> None:
    """Marker fixture for tests that write or delete data.

    Depend on it from any test that mutates state. Against a server given by
    URL those tests are skipped unless GRIMOIRE_ALLOW_DESTRUCTIVE=1 says its data
    may be changed.
    """
    if not settings.allow_destructive:
        pytest.skip(READ_ONLY)


def _temp_account(api: ApiClient, role: str) -> Iterator[dict]:
    username = f"e2e_temp_{role}"
    password = "e2e-temp-password-123"
    user = api.ensure_user(username, password, role=role)
    user["password"] = password
    try:
        yield user
    finally:
        existing = api.find_user(username)
        if existing:
            api.delete_user(existing["id"])


@pytest.fixture
def temp_user(api: ApiClient, destructive: None) -> Iterator[dict]:
    """A throwaway player account, removed after the test."""
    yield from _temp_account(api, "player")


@pytest.fixture
def temp_gm(api: ApiClient, destructive: None) -> Iterator[dict]:
    """A throwaway GM account, removed after the test."""
    yield from _temp_account(api, "gm")


# --------------------------------------------------------------------------
# Browser fixtures
# --------------------------------------------------------------------------


@pytest.fixture
def driver(settings: Settings, request: pytest.FixtureRequest) -> Iterator[WebDriver]:
    """A fresh browser per test.

    Per-test rather than per-session: a shared browser leaks cookies, localStorage
    and scroll position between tests, which is the usual source of E2E flake
    that only reproduces in a full run.
    """
    drv = create_driver(settings)
    try:
        yield drv
    finally:
        _capture_artifacts_on_failure(drv, settings, request)
        drv.quit()


@pytest.fixture
def login_page(driver: WebDriver, settings: Settings) -> LoginPage:
    page = LoginPage(driver, settings)
    page.open()
    return page


@pytest.fixture
def setup_page(driver: WebDriver, settings: Settings) -> SetupPage:
    page = SetupPage(driver, settings)
    page.open()
    return page


@pytest.fixture
def as_admin(
    driver: WebDriver, settings: Settings, admin_credentials: tuple[str, str]
) -> LoginPage:
    """A browser already logged in as admin, sitting on the app shell.

    Signs in over the API rather than driving the login form, which is slower
    and only of interest to the tests about it (they use `login_page`).
    """
    page = LoginPage(driver, settings)
    authenticate(driver, settings, admin_credentials, landing="/library")
    # Slow budget: the first authenticated load against a cold server pays for
    # process warm-up on top of the usual render.
    page.wait_for_app_shell(timeout=settings.slow_timeout)
    return page


@pytest.fixture
def as_user(driver: WebDriver, settings: Settings) -> Callable[..., LoginPage]:
    """Factory: sign the browser in as an arbitrary user."""

    def _login(username: str, password: str, landing: str = "/library") -> LoginPage:
        page = LoginPage(driver, settings)
        authenticate(driver, settings, (username, password), landing=landing)
        page.wait_for_app_shell(timeout=settings.slow_timeout)
        return page

    return _login


@pytest.fixture
def logged_out(driver: WebDriver, settings: Settings) -> None:
    """Guarantee the browser starts with no stored credentials."""
    clear_session(driver, settings)


# --------------------------------------------------------------------------
# Failure artifacts
# --------------------------------------------------------------------------


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    """Record each phase's result so fixtures can see whether the test failed.

    A skip on a server the suite started is turned into a failure. There the
    library, accounts and mock services are all known, so "nothing to test with"
    means the mock library or the test is wrong, and a skip would hide it.
    """
    outcome = yield
    report = outcome.get_result()
    if report.skipped and not hasattr(report, "wasxfail") and not Settings().base_url:
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr
        report.outcome = "failed"
        report.longrepr = f"nothing may skip on the suite's own server, but this did: {reason}"
    setattr(item, f"report_{report.when}", report)


def _capture_artifacts_on_failure(
    driver: WebDriver, settings: Settings, request: pytest.FixtureRequest
) -> None:
    """On failure, save a screenshot, the DOM, and the browser console log."""
    report = getattr(request.node, "report_call", None) or getattr(
        request.node, "report_setup", None
    )
    if report is None or not report.failed:
        return

    out = pathlib.Path(settings.artifact_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = request.node.name.replace("/", "_").replace("::", "-")[:120]

    try:
        driver.save_screenshot(str(out / f"{stem}.png"))
    except Exception:  # noqa: BLE001 - artifact capture must never mask the failure
        pass
    try:
        (out / f"{stem}.html").write_text(driver.page_source, encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    try:
        entries = driver.get_log("browser")
        if entries:
            lines = [f"{e.get('level')}: {e.get('message')}" for e in entries]
            (out / f"{stem}.console.log").write_text("\n".join(lines), encoding="utf-8")
    except Exception:  # noqa: BLE001 - not all drivers expose logs (Firefox)
        pass
