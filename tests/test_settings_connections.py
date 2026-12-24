"""Settings > Connections: the e-reader feed, API keys, and the share links you made.

Each of these is a way in without signing in, so each is used from outside the
browser too: it works while it should, and stops the moment it is taken away.
Connectors to other services are in test_addons.py, beside the add-on they need.
"""
from __future__ import annotations

from typing import Iterator
from urllib.parse import urlsplit

import pytest
import requests
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import SettingsPage

pytestmark = pytest.mark.settings


@pytest.fixture
def connections(
    temp_user: dict, api: ApiClient, as_user, driver: WebDriver, settings: Settings
) -> SettingsPage:
    """The page as a player who may make keys and share links."""
    api.patch(
        f"/users/{temp_user['id']}",
        json={"api_keys_enabled": True, "share_links": "allow"},
    )
    as_user(temp_user["username"], temp_user["password"], "/settings/connections")
    page = SettingsPage(driver, settings)
    page.wait_for_area("connections")
    return page


# --------------------------------------------------------------------------
# OPDS
# --------------------------------------------------------------------------


def _status(settings: Settings, url: str) -> int:
    """Fetch a feed by its path, on whatever address this server is really at."""
    return requests.get(settings.url(urlsplit(url).path), timeout=30).status_code


def test_the_e_reader_feed(connections: SettingsPage, settings: Settings) -> None:
    connections.click_within("opds", L.button("userSettings.opds.enable"))
    url = connections.value_of("opds-feed-url")
    feed = requests.get(settings.url(urlsplit(url).path), timeout=30)
    assert feed.status_code == 200
    assert "<feed" in feed.text

    # The older feed, for apps that were connected to it, is another address.
    connections.choose("opds-feed-version", "v1")
    older = connections.value_of("opds-feed-url")
    assert older != url
    assert _status(settings, older) == 200
    connections.choose("opds-feed-version", "v2")

    connections.click_within("opds", L.button("userSettings.opds.regenerate"))
    waits.wait_for(
        connections.driver,
        lambda d: connections.value_of("opds-feed-url") not in (url, older),
        message="the feed address did not change",
    )
    replaced = connections.value_of("opds-feed-url")
    assert _status(settings, url) in (401, 403, 404)
    assert _status(settings, replaced) == 200

    connections.click_within("opds", L.button("userSettings.opds.disable"))
    connections.click_within("opds", L.button("userSettings.opds.confirmDisable"))
    connections.within("opds", L.button("userSettings.opds.enable"))
    assert _status(settings, replaced) in (401, 403, 404)


def test_disabling_the_feed_can_be_thought_better_of(connections: SettingsPage) -> None:
    connections.click_within("opds", L.button("userSettings.opds.enable"))
    url = connections.value_of("opds-feed-url")
    connections.click_within("opds", L.button("userSettings.opds.disable"))
    connections.click_within("opds", L.button("common.cancel"))
    connections.driver.refresh()
    assert connections.value_of("opds-feed-url") == url


# --------------------------------------------------------------------------
# API keys
# --------------------------------------------------------------------------

KEY_DIALOG = (By.CSS_SELECTOR, "[role=dialog][aria-labelledby='api-key-dialog-title']")
SECRET = (By.CSS_SELECTOR, "[data-testid='api-key-secret']")


def _with_key(settings: Settings, secret: str, method: str, path: str, **kwargs) -> int:
    return requests.request(
        method,
        settings.url(f"/api{path}"),
        headers={"X-API-Key": secret},
        timeout=30,
        **kwargs,
    ).status_code


def _new_secret(page: SettingsPage) -> str:
    """The key just made, which is shown this once."""
    secret = page.text_of(SECRET)
    page.click(L.button("appSettings.apiKeys.reveal.done"))
    waits.gone(page.driver, SECRET)
    return secret


def _permission(name: str) -> waits.Locator:
    return L.aria(f"appSettings.apiKeys.permissions.{name}.label", tag="select")


def _create_key(page: SettingsPage, name: str, permission: str, level: str) -> str:
    page.click_within("api-keys", L.button("appSettings.apiKeys.create"))
    dialog = waits.visible(page.driver, KEY_DIALOG)
    dialog.find_element(By.CSS_SELECTOR, "input[type=text]").send_keys(name)
    # Narrowing the list by name is also what opens the group it is in.
    dialog.find_element(
        *L.aria("appSettings.apiKeys.dialog.filter", tag="input")
    ).send_keys(t(f"appSettings.apiKeys.permissions.{permission}.label"))
    Select(waits.visible(page.driver, _permission(permission))).select_by_value(level)
    dialog.find_element(*L.button("appSettings.apiKeys.dialog.create")).click()
    return _new_secret(page)


def test_an_api_key_reaches_only_what_it_was_granted(
    connections: SettingsPage, settings: Settings
) -> None:
    secret = _create_key(connections, "Harbour board", "tags", "read")
    connections.wait_for_text("api-keys", "Harbour board")
    assert secret not in connections.driver.page_source

    assert _with_key(settings, secret, "GET", "/tags") == 200
    assert _with_key(settings, secret, "GET", "/maps") == 403
    # Reading is not writing.
    assert _with_key(settings, secret, "POST", "/tags", json={"name": "nope"}) == 403


def test_a_key_needs_a_name(connections: SettingsPage, api: ApiClient) -> None:
    connections.click_within("api-keys", L.button("appSettings.apiKeys.create"))
    dialog = waits.visible(connections.driver, KEY_DIALOG)
    dialog.find_element(*L.button("appSettings.apiKeys.dialog.create")).click()
    waits.wait_for(
        connections.driver,
        lambda d: t("appSettings.apiKeys.dialog.nameRequired") in waits.safe_text(dialog),
    )
    dialog.find_element(*L.button("common.cancel")).click()
    waits.gone(connections.driver, KEY_DIALOG)
    connections.wait_for_text("api-keys", t("appSettings.apiKeys.empty"))


def test_editing_regenerating_and_revoking_a_key(
    connections: SettingsPage, settings: Settings
) -> None:
    first = _create_key(connections, "Ferry", "tags", "read")
    connections.click_within(
        "api-keys", L.aria("a11y.settings.editNamed", tag="button", name="Ferry")
    )
    dialog = waits.visible(connections.driver, KEY_DIALOG)
    dialog.find_element(
        *L.aria("appSettings.apiKeys.dialog.filter", tag="input")
    ).send_keys(t("appSettings.apiKeys.permissions.maps.label"))
    Select(waits.visible(connections.driver, _permission("maps"))).select_by_value("read")
    dialog.find_element(*L.button("appSettings.apiKeys.dialog.save")).click()
    waits.gone(connections.driver, KEY_DIALOG)
    # The same key, which can now do more.
    assert _with_key(settings, first, "GET", "/maps") == 200

    connections.click_within(
        "api-keys", L.aria("a11y.settings.regenerateNamed", tag="button", name="Ferry")
    )
    waits.visible(connections.driver, connections.DIALOG).find_element(
        *L.button("common.confirm")
    ).click()
    second = _new_secret(connections)
    assert _with_key(settings, first, "GET", "/tags") == 401
    assert _with_key(settings, second, "GET", "/tags") == 200

    connections.click_within(
        "api-keys", L.aria("a11y.settings.revokeNamed", tag="button", name="Ferry")
    )
    connections.confirm()
    connections.wait_for_text("api-keys", t("appSettings.apiKeys.empty"))
    assert _with_key(settings, second, "GET", "/tags") == 401


# --------------------------------------------------------------------------
# Share links
# --------------------------------------------------------------------------


@pytest.fixture
def share_link(connections: SettingsPage, temp_user: dict, settings: Settings) -> Iterator[dict]:
    """A link the signed-in player made to a book, with the page showing it."""
    connections.wait_for_text("share-links", t("userSettings.shareLinks.none"))
    player = ApiClient(settings)
    player.login(temp_user["username"], temp_user["password"])
    book = next(b for b in player.list_books(limit=500) if b["title"] == "Tidewrack Core Rules")
    link = player.post("/share-links", json={"resource_type": "book", "resource_id": book["id"]})
    connections.driver.refresh()
    connections.wait_for_text("share-links", "Tidewrack Core Rules")
    yield link


def test_revoking_a_share_link(
    share_link: dict, connections: SettingsPage, settings: Settings
) -> None:
    public = settings.url(urlsplit(share_link["file_url"]).path)
    shared = requests.get(public, timeout=30)
    assert shared.status_code == 200 and shared.content.startswith(b"%PDF")
    connections.wait_for_text("share-links", t("share.state.active"))

    connections.click_within("share-links", L.button("share.row.revoke"))
    connections.wait_for_text("share-links", t("share.state.revoked"))
    assert requests.get(public, timeout=30).status_code in (404, 410)

    connections.click_within("share-links", L.button("share.row.delete"))
    connections.click_within("share-links", L.button("share.row.confirmDelete"))
    connections.wait_for_text("share-links", t("userSettings.shareLinks.none"))


def test_losing_permission_pauses_links_without_deleting_them(
    share_link: dict, connections: SettingsPage, api: ApiClient, temp_user: dict
) -> None:
    api.patch(f"/users/{temp_user['id']}", json={"share_links": "deny"})
    connections.driver.refresh()
    connections.wait_for_text("share-links", t("share.state.suspended"))
    connections.wait_for_text("share-links", t("userSettings.shareLinks.noPermission"))
    api.patch(f"/users/{temp_user['id']}", json={"share_links": "allow"})
    connections.driver.refresh()
    connections.wait_for_text("share-links", t("share.state.active"))
