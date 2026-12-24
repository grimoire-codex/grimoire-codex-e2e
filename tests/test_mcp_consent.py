"""Letting an app such as an AI assistant into your library: `/oauth/consent`.

The app's side is played here with plain requests, as docs/mcp.md describes it:
it registers itself, sends the browser to `/authorize`, waits on a loopback
address for the answer, and trades the code it gets for a token.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Iterator
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage
from grimoire_e2e.session import authenticate

pytestmark = pytest.mark.auth

APP = "Tide Clerk"
HOST = (By.CSS_SELECTOR, "[data-testid='consent-host']")


class App:
    """An MCP client, listening on this machine for the browser to come back."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.answers: list[dict[str, str]] = []
        app = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                url = urlsplit(self.path)
                if url.path == "/done":
                    app.answers.append({k: v[0] for k, v in parse_qs(url.query).items()})
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"<h1>Back at the app</h1>")

            def log_message(self, *args: object) -> None:
                """Quietly."""

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.redirect = f"http://127.0.0.1:{self._server.server_address[1]}/done"
        self.verifier = secrets.token_urlsafe(48)
        self.client_id = requests.post(
            settings.url("/register"),
            json={
                "client_name": APP,
                "redirect_uris": [self.redirect],
                "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
            timeout=30,
        ).json()["client_id"]

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def authorize_url(self) -> str:
        digest = hashlib.sha256(self.verifier.encode()).digest()
        query = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            "state": "low-tide",
        }
        return self.settings.url(f"/authorize?{urlencode(query)}")

    def token(self, code: str) -> str:
        reply = requests.post(
            self.settings.url("/token"),
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect,
                "client_id": self.client_id,
                "code_verifier": self.verifier,
            },
            timeout=30,
        )
        reply.raise_for_status()
        return reply.json()["access_token"]

    def call(self, token: str) -> requests.Response:
        """Ask the MCP endpoint what tools there are."""
        return requests.post(
            self.settings.url("/mcp"),
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            timeout=30,
        )


@pytest.fixture
def mcp(launch) -> Settings:
    """A server that lets apps sign people in."""
    return launch(env={"MCP_ENABLED": "true", "MCP_OAUTH_ENABLED": "true"}).settings()


@pytest.fixture
def app(mcp: Settings) -> Iterator[App]:
    client = App(mcp)
    yield client
    client.close()


def _asked(driver: WebDriver, app: App) -> LoginPage:
    """The consent page, as the app's link opens it for the signed-in admin."""
    settings = app.settings
    authenticate(driver, settings, (settings.admin_username, settings.admin_password))
    driver.get(app.authorize_url())
    waits.visible(driver, HOST, timeout=settings.slow_timeout)
    return LoginPage(driver, settings)


def test_allowing_an_app_and_disconnecting_it(app: App, driver: WebDriver) -> None:
    page = _asked(driver, app)
    assert page.has_text(t("mcpConsent.title", app=APP))
    # The one thing an app cannot make up: where the browser goes next.
    assert "127.0.0.1" in page.text_of(HOST)
    assert page.has_text(t("mcpConsent.readOnly"))
    page.click(L.button("mcpConsent.approve"))
    waits.wait_for(driver, lambda d: app.answers, message="the app never heard back")
    answer = app.answers[0]
    assert answer["state"] == "low-tide"
    token = app.token(answer["code"])
    listed = app.call(token)
    assert listed.status_code == 200 and "tools" in listed.text

    # It is among the connected apps, where it can be cut off.
    settings_page = SettingsPage(driver, app.settings).open_area("connections")
    settings_page.wait_for_text("api-keys", t("appSettings.apiKeys.apps.title"))
    revoke = L.aria("a11y.settings.revokeNamed", tag="button", name=APP)
    settings_page.click_within("api-keys", revoke)
    settings_page.confirm()
    settings_page.gone_within("api-keys", revoke)
    assert app.call(token).status_code == 401


def test_denying_an_app(app: App, driver: WebDriver) -> None:
    page = _asked(driver, app)
    request = driver.current_url
    page.click(L.button("mcpConsent.deny"))
    waits.wait_for(driver, lambda d: app.answers, message="the app never heard back")
    assert app.answers[0]["error"] == "access_denied"
    assert "code" not in app.answers[0]
    # A request is answered once.
    driver.get(request)
    waits.wait_for(driver, lambda d: page.has_text(t("mcpConsent.goneTitle")))


def test_choosing_what_an_app_may_do(app: App, driver: WebDriver) -> None:
    page = _asked(driver, app)
    page.click(L.button("mcpConsent.customise"))
    everything = L.aria("appSettings.apiKeys.permissions.all.label", tag="select")
    waits.visible(driver, everything)
    Select(page.find(everything)).select_by_value("write")
    page.click(L.button("mcpConsent.approve"))
    waits.wait_for(driver, lambda d: app.answers)
    app.token(app.answers[0]["code"])
    api = ApiClient(app.settings)
    api.login(app.settings.admin_username, app.settings.admin_password)
    granted = next(k for k in api.get("/api-keys") if k["name"] == APP)
    assert "write" in granted["permissions"].values()


def test_someone_who_may_not_hold_keys_can_only_say_no(app: App, driver: WebDriver) -> None:
    api = ApiClient(app.settings)
    api.login(app.settings.admin_username, app.settings.admin_password)
    api.create_user("deckhand", "e2e-password-456")
    # Signed out, the login form comes first and the request waits behind it.
    driver.get(app.authorize_url())
    page = LoginPage(driver, app.settings)
    page.type_into(LoginPage.USERNAME, "deckhand")
    page.type_into(LoginPage.PASSWORD, "e2e-password-456")
    page.click(LoginPage.SUBMIT)
    waits.visible(driver, HOST)
    assert page.has_text(t("mcpConsent.cannotApprove"))
    assert not page.has(L.button("mcpConsent.approve"))
    page.click(L.button("mcpConsent.deny"))
    waits.wait_for(driver, lambda d: app.answers)
    assert app.answers[0]["error"] == "access_denied"


def test_a_request_that_does_not_exist(mcp: Settings, driver: WebDriver) -> None:
    authenticate(driver, mcp, (mcp.admin_username, mcp.admin_password))
    driver.get(mcp.url("/oauth/consent?request=made-up"))
    page = LoginPage(driver, mcp)
    waits.wait_for(driver, lambda d: page.has_text(t("mcpConsent.goneTitle")))
    assert not page.has(L.button("mcpConsent.approve"))
