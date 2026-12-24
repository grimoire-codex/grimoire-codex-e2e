"""Settings > Add-ons: the community catalogue, its sources, connectors, content packs.

The catalogue is the mock one in grimoire_e2e/mocks/addons. Community themes are
installed from Preferences (test_settings_preferences.py) and character sheets
from the characters pages.
"""
from __future__ import annotations

from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import installed_sheet
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.mocks.vtt import API_KEY
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = [pytest.mark.settings, pytest.mark.admin, pytest.mark.addons]

SECTION = "community-addons"

#: One of each kind the catalogue lists: id, name, and where its file is.
KINDS = [
    pytest.param("wreck-registry", "Wreck Registry", "scrapers", id="scraper"),
    pytest.param("tide-export", "Tide Export", "importers", id="importer"),
    pytest.param("lantern-vtt", "Lantern VTT", "connectors", id="connector"),
]


#: Not in the app's locale files yet, so always these English words.
SOURCES = L.literal_text("Add-on Sources", tag="button")
ADD_SOURCE = L.literal_text("Add", tag="button")


def _button(action: str, name: str) -> waits.Locator:
    return L.aria(
        "a11y.settingsAdmin.actionOn", tag="button", action=t(f"addons.{action}"), name=name
    )


def _installed(api: ApiClient) -> dict[str, dict]:
    return {a["id"]: a for a in api.get("/addons")["installed"]}


@pytest.fixture
def addons(
    managed_server,
    api: ApiClient,
    mocks,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
) -> Iterator[SettingsPage]:
    before = api.get("/addons")["index_urls"]
    yield SettingsPage(driver, settings).open_area("addons")
    mocks.addons.withdraw()
    for addon_id in _installed(api):
        api.delete(f"/addons/{addon_id}")
    api.patch("/addons/settings", json={"index_urls": before})
    api.post("/addons/refresh")


@pytest.mark.parametrize("addon_id, name, folder", KINDS)
def test_installing_updating_and_removing(
    addon_id: str, name: str, folder: str, addons: SettingsPage, api: ApiClient, mocks
) -> None:
    addons.click_within(SECTION, _button("install", name))
    addons.wait_for_text(SECTION, t("addons.installed", name=name))
    addons.within(SECTION, _button("remove", name))
    assert not addons.has_within(SECTION, _button("install", name))
    assert _installed(api)[addon_id]["version"] == "1.0.0"
    # Nothing newer yet, so nothing to update.
    assert not addons.has_within(SECTION, _button("update", name))

    mocks.addons.publish(f"{folder}/{addon_id}/{addon_id}.yml", "1.1.0")
    addons.click_within(SECTION, L.button("addons.refresh"))
    addons.click_within(SECTION, _button("update", name))
    addons.wait_for_text(SECTION, t("addons.updated", name=name))
    addons.gone_within(SECTION, _button("update", name))
    assert _installed(api)[addon_id]["version"] == "1.1.0"

    addons.click_within(SECTION, _button("remove", name))
    addons.wait_for_text(SECTION, t("addons.removed", name=name))
    addons.within(SECTION, _button("install", name))
    assert _installed(api) == {}


@pytest.fixture
def two_updates(addons: SettingsPage, api: ApiClient, mocks) -> waits.Locator:
    """Two add-ons with a newer version out. Gives the button to update both."""
    for addon_id in ("wreck-books", "wreck-registry"):
        api.post(f"/addons/{addon_id}/install", json={"approve_script": False})
        mocks.addons.publish(f"scrapers/{addon_id}/{addon_id}.yml", "2.0.0")
    addons.click_within(SECTION, L.button("addons.refresh"))
    return L.button("addons.updateAll", count=2)


def test_updating_everything_at_once(
    two_updates: waits.Locator, addons: SettingsPage, api: ApiClient
) -> None:
    addons.click_within(SECTION, two_updates)
    addons.gone_within(SECTION, two_updates)
    assert {a["version"] for a in _installed(api).values()} == {"2.0.0"}
    assert len(_installed(api)) == 2


@pytest.mark.xfail(
    strict=True,
    reason="POST /addons/update-all answers with lists (backend/routers/addons/core.py:195) "
    "and AddonsSection.tsx's updateAll uses `updated` as a number, so it says 'Updated "
    "[object Object],[object Object] add-ons.'",
)
def test_updating_everything_says_how_many(
    two_updates: waits.Locator, addons: SettingsPage
) -> None:
    addons.click_within(SECTION, two_updates)
    addons.gone_within(SECTION, two_updates)
    addons.wait_for_text(SECTION, t("addons.updatedCount", count=2), timeout=5)


def test_an_add_on_can_be_switched_off(addons: SettingsPage, api: ApiClient) -> None:
    addons.click_within(SECTION, _button("install", "Wreck Registry"))
    enabled = L.aria("a11y.settingsAdmin.addonEnabled", tag="input", name="Wreck Registry")
    assert addons.within(SECTION, enabled).is_selected()
    addons.click_within(SECTION, enabled)
    waits.wait_for(
        addons.driver, lambda d: _installed(api)["wreck-registry"]["enabled"] is False
    )
    # Off is still installed, and still off after a reload.
    addons.driver.refresh()
    assert not addons.within(SECTION, enabled).is_selected()


def test_a_source_that_cannot_be_reached(addons: SettingsPage, api: ApiClient, mocks) -> None:
    good = api.get("/addons")["index_urls"]
    missing = mocks.url("/no-such-place/index.json")
    addons.click_within(SECTION, SOURCES)
    field = L.aria("a11y.settingsAdmin.indexUrl", tag="input")
    addons.within(SECTION, field).send_keys(missing)
    addons.click_within(SECTION, ADD_SOURCE)
    addons.within(SECTION, (By.CSS_SELECTOR, f"a[href={L.css_string(missing)}]"))
    assert api.get("/addons")["index_urls"] == [*good, missing]

    addons.click_within(SECTION, L.button("addons.refresh"))
    alert = addons.within(SECTION, (By.CSS_SELECTOR, "[role=alert]"))
    assert missing in waits.safe_text(alert)
    # One bad source does not take the others down.
    addons.within(SECTION, _button("install", "Wreck Registry"))


def test_an_address_that_is_not_one_is_refused(addons: SettingsPage, api: ApiClient) -> None:
    before = api.get("/addons")["index_urls"]
    addons.click_within(SECTION, SOURCES)
    field = L.aria("a11y.settingsAdmin.indexUrl", tag="input")
    addons.within(SECTION, field).send_keys("ftp://nowhere/index.json")
    addons.click_within(SECTION, ADD_SOURCE)
    addons.within(SECTION, (By.CSS_SELECTOR, "[role=alert]"))
    assert api.get("/addons")["index_urls"] == before


def test_content_packs(addons: SettingsPage, api: ApiClient) -> None:
    addons.wait_for_text("content-packs", t("contentPacks.empty"))
    with installed_sheet(api):
        api.post("/rulesets/packs/install/tidewrack-core")
        addons.click_within("content-packs", L.button("contentPacks.reload"))
        addons.wait_for_text("content-packs", "Tidewrack Core")
        addons.click_within(
            "content-packs",
            L.aria("contentPacks.uninstall", tag="button", name="Tidewrack Core"),
        )
        addons.confirm("contentPacks.uninstallConfirm")
        addons.wait_for_text("content-packs", t("contentPacks.empty"))
        assert api.get("/content/packs")["packs"] == []


# --------------------------------------------------------------------------
# Connectors: where the service is, and each person's key for it
# --------------------------------------------------------------------------

CARD = "connector-server-lantern-vtt"
SERVICE = "Lantern VTT"


@pytest.fixture
def connector(addons: SettingsPage, api: ApiClient, mocks) -> Iterator[SettingsPage]:
    """The connector installed. Yields the add-ons area, showing its address form."""
    api.post("/addons/lantern-vtt/install", json={"approve_script": False})
    addons.driver.refresh()
    addons.section("connector-servers")
    yield addons
    # These outlive the add-on, and another test expects them as they come.
    api.patch(
        "/connectors/lantern-vtt/settings",
        json={
            "instance_address": "",
            "instance_public_address": "",
            "allow_user_addresses": True,
        },
    )


@pytest.mark.connectors
def test_setting_up_a_connector(
    connector: SettingsPage, api: ApiClient, mocks, temp_user: dict, as_user
) -> None:
    connector.replace_text((By.ID, f"{CARD}-address"), mocks.url("/vtt"))
    connector.click_within("connector-servers", L.button("connectors.admin.save"))
    connector.wait_for_text("connector-servers", t("connectors.admin.saved"))
    connector.driver.refresh()
    assert connector.value_of(f"{CARD}-address") == mocks.url("/vtt")

    # Anyone may now add a key of their own, which is tried before it is kept.
    as_user(temp_user["username"], temp_user["password"], "/settings/connections")
    connector.replace_text((By.ID, f"{CARD}-key"), "not-the-key")
    connector.click_within("connectors", L.button("connectors.settings.save"))
    refusal = connector.within("connectors", (By.CSS_SELECTOR, "[role=alert]"))
    assert waits.safe_text(refusal)

    connector.replace_text((By.ID, f"{CARD}-key"), API_KEY)
    connector.click_within("connectors", L.button("connectors.settings.save"))
    connector.wait_for_text("connectors", t("connectors.settings.keyEnding", hint=API_KEY[-4:]))
    assert API_KEY not in connector.driver.page_source

    connector.driver.refresh()
    connector.click_within("connectors", L.button("connectors.settings.test"))
    connector.wait_for_text("connectors", t("connectors.settings.works", service=SERVICE))
    connector.click_within("connectors", L.button("connectors.settings.remove"))
    connector.within("connectors", (By.ID, f"{CARD}-key"))


@pytest.mark.connectors
def test_adding_a_server_of_your_own(connector: SettingsPage) -> None:
    own = "connector-own-lantern-vtt"
    add = L.button("connectors.settings.add", service=SERVICE)
    connector.open_area("connections")
    connector.click_within("connectors", add)
    connector.replace_text((By.ID, f"{own}-name"), "Friday group")
    # Somewhere inside this network is refused, or anyone here could have the
    # server knock on doors that are closed to them.
    connector.replace_text((By.ID, f"{own}-address"), "https://127.0.0.1:1/vtt")
    connector.replace_text((By.ID, f"{own}-key"), API_KEY)
    connector.click_within("connectors", L.button("connectors.settings.save"))
    refusal = connector.within("connectors", (By.CSS_SELECTOR, "[role=alert]"))
    assert "private network" in waits.safe_text(refusal)

    # And the admin can say there is to be only the one server.
    connector.open_area("addons")
    label = t("connectors.admin.allowOthers", service=SERVICE)
    connector.click_within(
        "connector-servers",
        (By.XPATH, f".//label[normalize-space(.)={L.xpath_string(label)}]/input"),
    )
    connector.click_within("connector-servers", L.button("connectors.admin.save"))
    connector.wait_for_text("connector-servers", t("connectors.admin.saved"))
    connector.open_area("connections")
    connector.wait_for_text(
        "connectors", t("connectors.settings.noServerAdmin", service=SERVICE)
    )
    assert not connector.has_within("connectors", add)
    assert "Friday group" not in connector.section_text("connectors")
