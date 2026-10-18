"""Campaigns: the list and a campaign's page.

Covers the empty list, creating a campaign through the two-step editor (and
its name validation), the list grouping GM and personal campaigns, opening
one, editing it, archiving it out of the list and back, inviting a player who
then accepts from their own list, adding a library item to a campaign from
the item's page, and deleting a campaign.

Campaigns made here carry a unique `e2e campaign …` name and are deleted
afterwards, including ones a test created through the UI.
"""
from __future__ import annotations

import uuid
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import (
    CampaignDetailPage,
    CampaignEditor,
    CampaignsPage,
    accept_confirm,
)
from grimoire_e2e.pages.media_detail import MediaDetailPage

pytestmark = pytest.mark.campaigns

PREFIX = "e2e campaign"


def _name() -> str:
    return f"{PREFIX} {uuid.uuid4().hex[:6]}"


def _delete_e2e_campaigns(api: ApiClient) -> None:
    for c in api.get("/campaigns", params={"include_archived": "true"}):
        if c.get("name", "").startswith(PREFIX):
            api.delete(f"/campaigns/{c['id']}")


@pytest.fixture
def cleanup(api: ApiClient, destructive: None) -> Iterator[None]:
    """Delete every e2e campaign afterwards — including ones made in the UI."""
    yield
    _delete_e2e_campaigns(api)


@pytest.fixture
def make_campaign(api: ApiClient, cleanup: None) -> Callable[..., dict]:
    def _make(gm: bool = False, **fields) -> dict:
        payload = {"name": _name(), "description": "", "is_gm_campaign": gm, **fields}
        return api.post("/campaigns", json=payload)

    return _make


def _list(driver: WebDriver, settings: Settings) -> CampaignsPage:
    page = CampaignsPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


def _detail(driver: WebDriver, settings: Settings, campaign: dict) -> CampaignDetailPage:
    page = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    page.wait_loaded(campaign["name"])
    return page


# --------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------


def test_a_new_account_has_no_campaigns(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user
) -> None:
    as_user(temp_user["username"], temp_user["password"], landing="/campaigns")
    page = CampaignsPage(driver, settings)
    page.wait_loaded()
    assert page.has_text(t("campaigns.noCampaigns"))


def test_creating_a_campaign_through_the_editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, cleanup: None
) -> None:
    page = _list(driver, settings)
    editor = page.new_campaign()
    name = _name()
    editor.set_name(name)
    editor.set_description("Made by the **e2e** suite.")
    editor.press("campaignEditor.next")
    editor.press("campaignEditor.createCampaign")

    detail = CampaignDetailPage(driver, settings)
    detail.wait_loaded(name)
    assert "/campaigns/" in detail.current_path
    # The description is rendered as markdown, not shown raw.
    assert "Made by the e2e suite." in detail.main_text()


def test_the_editor_requires_a_name(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    editor = _list(driver, settings).new_campaign()
    editor.press("campaignEditor.next")
    waits.wait_for(driver, lambda d: editor.error_shown("campaignEditor.nameRequired"))
    editor.press("campaignEditor.cancel")


def test_the_list_groups_gm_and_personal_campaigns(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    gm, personal = make_campaign(gm=True), make_campaign(gm=False)
    page = _list(driver, settings)
    assert gm["name"] in page.section_text("campaigns.gmCampaigns")
    assert personal["name"] in page.section_text("campaigns.personalCampaigns")

    page.open_card(personal["id"])
    CampaignDetailPage(driver, settings).wait_loaded(personal["name"])


# --------------------------------------------------------------------------
# A campaign's page
# --------------------------------------------------------------------------


def test_editing_a_campaign(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    campaign = make_campaign()
    page = _detail(driver, settings, campaign)
    page.action("campaignDetail.edit")
    editor = CampaignEditor(driver)
    renamed = campaign["name"] + " renamed"
    editor.set_name(renamed)
    editor.press("campaignEditor.saveChanges")
    page.wait_loaded(renamed)


def test_archiving_hides_a_campaign_until_asked_for(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    campaign = make_campaign()
    page = _detail(driver, settings, campaign)
    page.action("campaignDetail.archive")
    accept_confirm(driver)
    # Archiving is acknowledged by the menu offering the opposite action.
    waits.wait_for(driver, lambda d: page.menu_offers("campaignDetail.unarchive"))

    listing = _list(driver, settings)
    assert campaign["id"] not in listing.card_ids()
    listing.toggle_archived()
    waits.wait_for(driver, lambda d: campaign["id"] in listing.card_ids())
    assert campaign["name"] in listing.section_text("campaigns.archivedCampaigns")

    listing.open_card(campaign["id"])
    page.wait_loaded(campaign["name"])
    page.action("campaignDetail.unarchive")
    listing = _list(driver, settings)
    waits.wait_for(driver, lambda d: campaign["id"] in listing.card_ids())


def test_inviting_a_player_who_accepts(
    make_campaign,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    temp_user: dict,
    as_user,
) -> None:
    campaign = make_campaign(gm=True)
    page = _detail(driver, settings, campaign)
    page.invite(temp_user["username"])
    waits.wait_for(driver, lambda d: temp_user["username"] in page.main_text())

    as_user(temp_user["username"], temp_user["password"], landing="/campaigns")
    listing = CampaignsPage(driver, settings)
    listing.wait_loaded()
    assert campaign["name"] in listing.section_text("campaigns.invitations")
    listing.respond_to_invite(campaign["name"], accept=True)
    waits.wait_for(
        driver,
        lambda d: campaign["name"] in listing.section_text("campaigns.joinedCampaigns"),
        message="accepted campaign never moved to Joined",
    )


def test_adding_a_map_to_a_campaign_from_its_page(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    campaign = make_campaign()
    item = api.get("/maps", params={"limit": 1})["maps"][0]
    map_page = MediaDetailPage(driver, settings, "maps").open_item(item["id"])
    map_page.wait_loaded(item["filename"])

    map_page.add_to_campaign()
    dialog = waits.visible(driver, (By.CSS_SELECTOR, '[role="dialog"]'))
    Select(dialog.find_element(By.TAG_NAME, "select")).select_by_value(campaign["id"])
    dialog.find_element(*L.button("addToCampaign.add")).click()
    waits.gone(driver, (By.CSS_SELECTOR, '[role="dialog"]'))

    page = _detail(driver, settings, campaign)
    waits.wait_for(
        driver,
        lambda d: item["id"] in page.resource_links("/maps/"),
        message="the map never showed among the campaign's resources",
    )


def test_deleting_a_campaign(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    campaign = make_campaign()
    page = _detail(driver, settings, campaign)
    page.action("campaignDetail.edit")
    CampaignEditor(driver).press("campaignEditor.delete")
    accept_confirm(driver)
    waits.url_contains(driver, "/campaigns")
    listing = _list(driver, settings)
    assert campaign["id"] not in listing.card_ids()
