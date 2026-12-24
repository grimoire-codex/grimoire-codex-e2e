"""Sending a campaign, or one of its pages, to a virtual tabletop.

The tabletop is the mock behind the `lantern-vtt` connector, which keeps what
arrives. Covers sending a page and sending it again, which updates the copy
there; the warning on a page only some may read; what a player's copy of a page
leaves out; sending a campaign's maps, audio and shared pages together, with
some left out; things that need a place to go to; and an account that has not
been connected yet.
"""
from __future__ import annotations

import json
from typing import Any, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.campaign_setup import add_page, link, media_named, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.mocks.vtt import API_KEY
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaign_send import SendCampaignDialog, SendPageDialog
from grimoire_e2e.pages.campaigns import CampaignDetailPage
from grimoire_e2e.pages.wiki import WikiPage

pytestmark = [pytest.mark.campaigns, pytest.mark.connectors]

SERVICE = "Lantern VTT"
CRYPT = "Flooded Crypt (16x12).jpg"


@pytest.fixture
def connector(api: ApiClient, mocks, destructive: None) -> Iterator[None]:
    """The connector installed and pointed at the mock tabletop, with no keys yet."""
    api.post("/addons/lantern-vtt/install", json={"approve_script": False})
    api.patch(
        "/connectors/lantern-vtt/settings", json={"instance_address": mocks.url("/vtt")}
    )
    mocks.vtt.reset()
    yield
    api.patch("/connectors/lantern-vtt/settings", json={"instance_address": ""})
    api.delete("/addons/lantern-vtt")


@pytest.fixture
def connected(api: ApiClient, connector: None) -> Iterator[None]:
    """The admin's key for the tabletop saved."""
    info = api.post("/connectors/lantern-vtt/connections", json={"key": API_KEY})
    yield
    for connection in info["connections"]:
        api.delete(f"/connectors/lantern-vtt/connections/{connection['id']}")


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "send") as created:
        yield created


def _notes(driver: WebDriver, settings: Settings, campaign: dict, page: dict) -> WikiPage:
    notes = WikiPage(driver, settings).open_notes(campaign["id"], page["id"])
    notes.wait_loaded()
    return notes


def _open_bulk(driver: WebDriver, settings: Settings, campaign: dict) -> SendCampaignDialog:
    page = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    page.wait_loaded(campaign["name"])
    page.action("connectors.bulk.menu")
    return SendCampaignDialog(driver)


def _json(arrival: dict) -> dict[str, Any]:
    return json.loads(arrival["body"])


def test_sending_a_page_and_then_its_new_wording(
    connected: None, campaign: dict, mocks, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    page = add_page(
        api, campaign, "The Letter", "Meet me at the quay. ||It is a trap.||"
    )
    _notes(driver, settings, campaign, page)
    dialog = SendPageDialog.open(driver, SERVICE)
    # Only the games this account runs over there can be sent to.
    waits.wait_for(driver, lambda d: dialog.places() == ["Harbour Watch"])
    assert not driver.find_elements(*SendPageDialog.NOTICE)
    dialog.send(SERVICE)
    dialog.wait_for_text(t("connectors.send.sent", service=SERVICE))

    [first] = mocks.vtt.received
    assert first["path"] == "/api/items/handout/vtt-harbour"
    assert _json(first)["name"] == "The Letter"
    assert "Meet me at the quay." in _json(first)["content"]
    # A handout is for the players, whoever sent it.
    assert "trap" not in _json(first)["content"]

    api.patch(
        f"/campaigns/{campaign['id']}/wiki/{page['id']}", json={"body": "Meet me at the bell."}
    )
    driver.refresh()
    dialog = SendPageDialog.open(driver, SERVICE)
    waits.visible(driver, SendPageDialog.BEFORE)
    dialog.send(SERVICE)
    dialog.wait_for_text(t("connectors.send.updated", service=SERVICE))
    second = mocks.vtt.received[-1]
    assert second["path"] == "/api/items/handout/handout-1"
    assert "the bell" in _json(second)["content"]


def test_a_private_page_warns_before_it_is_sent(
    connected: None, campaign: dict, mocks, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    page = add_page(api, campaign, "Ambush", "Three eels.", visibility="gm")
    _notes(driver, settings, campaign, page)
    SendPageDialog.open(driver, SERVICE)
    assert waits.visible(driver, SendPageDialog.NOTICE).text == t("connectors.send.privatePage")
    assert mocks.vtt.received == []


def test_sending_a_whole_campaign(
    connected: None, campaign: dict, mocks, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    link(api, campaign, "map", media_named(api, "maps", CRYPT)["id"])
    track = api.get("/audio")["audio"][0]
    link(api, campaign, "audio", track["id"])
    add_page(api, campaign, "Rumours", "The bell rings.")
    add_page(api, campaign, "House Rules", "No swimming.")
    add_page(api, campaign, "Ambush", "Three eels.", visibility="gm")

    dialog = _open_bulk(driver, settings, campaign)
    waits.wait_for(driver, lambda d: "Rumours" in dialog.items())
    # The GM's own page is not offered at all.
    assert "Ambush" not in dialog.items() and len(dialog.items()) == 4
    dialog.leave_out("House Rules")
    dialog.send_to("Harbour Watch")
    dialog.submit(3, SERVICE)
    dialog.wait_summary(sent=3, failed=0)
    assert t("connectors.bulk.sent") in dialog.outcome("Rumours")
    assert dialog.outcome("House Rules") == ""
    assert sorted(r["kind"] for r in mocks.vtt.received) == ["audio", "handout", "map"]
    arrived = next(r for r in mocks.vtt.received if r["kind"] == "map")
    assert arrived["path"].endswith("/vtt-harbour") and len(arrived["body"]) > 1000


def test_what_needs_a_place_is_not_sent_without_one(
    connected: None, campaign: dict, mocks, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    track = api.get("/audio")["audio"][0]
    link(api, campaign, "audio", track["id"])
    add_page(api, campaign, "Rumours", "The bell rings.")
    dialog = _open_bulk(driver, settings, campaign)
    waits.visible(driver, (By.ID, "bulk-target-campaign"))
    dialog.submit(2, SERVICE)
    # Audio can go to one's own library there; a page has to be in a campaign.
    dialog.wait_summary(sent=1, failed=1)
    assert t("connectors.bulk.cannotGo", label="Campaign") in dialog.outcome("Rumours")
    assert [r["kind"] for r in mocks.vtt.received] == ["audio"]


def test_an_account_that_is_not_connected_is_sent_to_settings(
    connector: None, campaign: dict, mocks, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    page = add_page(api, campaign, "Rumours", "The bell rings.")
    dialog = _open_bulk(driver, settings, campaign)
    dialog.wait_for_text(t("connectors.bulk.noConnection"))
    dialog.close()

    _notes(driver, settings, campaign, page)
    one = SendPageDialog.open(driver, SERVICE)
    one.wait_for_text(t("connectors.problems.notConnected", service=SERVICE))
    waits.clickable(
        driver, (By.CSS_SELECTOR, '[role="dialog"] a[href^="/settings/connections"]')
    ).click()
    waits.url_contains(driver, "/settings/connections")
