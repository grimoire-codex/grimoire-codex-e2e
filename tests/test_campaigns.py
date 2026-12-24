"""Campaigns: the list and a campaign's page.

Covers the empty list and an account kept from starting campaigns, creating
one through the two-step editor (its name, a system and the books to start
with, a system that is not in the library, labels, a banner, what the GM is
called), the list grouping GM and personal campaigns and filtering by label,
opening one, editing it, its banner, turning a personal campaign into a group
one, archiving it out of the list and back, inviting a player who then accepts
from their own list, what a player is not offered, characters brought to a
campaign, adding a library item to it from the item's page, and deleting it.
Members, resources, scheduling, sessions and notes have modules of their own.

Campaigns made here carry a unique `e2e campaign …` name and are deleted
afterwards, including ones a test created through the UI.
"""
from __future__ import annotations

import pathlib
import uuid
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import installed_sheet, join
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaign_panels import ResourcePicker, ResourcesPanel
from grimoire_e2e.pages.campaigns import (
    CampaignDetailPage,
    CampaignEditor,
    CampaignsPage,
    accept_confirm,
    headed_dialog,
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


def test_an_account_can_be_kept_from_starting_campaigns(
    temp_user: dict, api: ApiClient, as_user, driver: WebDriver, settings: Settings
) -> None:
    api.patch(f"/users/{temp_user['id']}", json={"campaign_access": False})
    as_user(temp_user["username"], temp_user["password"], landing="/campaigns")
    page = CampaignsPage(driver, settings)
    page.wait_loaded()
    assert page.has_text(t("campaigns.accessDisabled"))
    assert not page.has(L.button("campaigns.newCampaign"))


def test_a_group_campaign_with_everything_filled_in(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, cleanup: None,
    tmp_path: pathlib.Path,
) -> None:
    picture = tmp_path / "banner.jpg"
    media.cover(picture)
    editor = _list(driver, settings).new_campaign()
    name = _name()
    editor.set_name(name)
    editor.set_system("Tidewrack")
    editor.toggle_label("online")
    editor.set_gm_campaign(True)
    editor.set_gm_title("Harbour Master")
    waits.present(driver, CampaignEditor.BANNER).send_keys(str(picture))
    editor.press("campaignEditor.next")
    picker = ResourcePicker(driver)
    picker.search("Handbook")
    picker.tick("Diver's Handbook")
    editor.press("campaignEditor.createCampaign")

    page = CampaignDetailPage(driver, settings)
    page.wait_loaded(name)
    text = page.main_text()
    assert "Tidewrack" in text and "Harbour Master" in text
    assert t("campaignLabels.online") in text
    waits.visible(driver, BANNER)
    panel = ResourcesPanel(driver)
    waits.wait_for(driver, lambda d: panel.lists("Diver's Handbook"))


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="the wizard offers a system's core books only from a folder spelled exactly "
    "`core`: ResourcePicker.tsx compares the last part of the folder's path instead of the "
    "book's category, so `Core`, `Rulebooks` and any folder inside `core` are missed",
)
def test_a_systems_core_books_are_picked_to_start_with(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, cleanup: None, api: ApiClient
) -> None:
    editor = _list(driver, settings).new_campaign()
    name = _name()
    editor.set_name(name)
    editor.set_system("Tidewrack")
    editor.press("campaignEditor.next")
    waits.visible(driver, ResourcePicker(driver).folder("Tidewrack"))
    editor.press("campaignEditor.createCampaign")
    page = CampaignDetailPage(driver, settings)
    page.wait_loaded(name)
    campaign_id = page.current_path.split("/")[2]
    names = {r["name"] for r in api.get(f"/campaigns/{campaign_id}/resources")}
    assert {"Tidewrack Core Rules", "Diver's Handbook"} <= names


def test_a_system_that_is_not_in_the_library(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    campaign = make_campaign()
    page = _detail(driver, settings, campaign)
    page.action("campaignDetail.edit")
    editor = CampaignEditor(driver)
    editor.set_custom_system("Salt & Sorrow")
    editor.press("campaignEditor.saveChanges")
    waits.wait_for(driver, lambda d: "Salt & Sorrow" in page.main_text())
    driver.refresh()
    page.wait_loaded(campaign["name"])
    assert "Salt & Sorrow" in page.main_text()


def test_a_players_own_campaign_is_a_personal_one(
    temp_user: dict, cleanup: None, as_user, driver: WebDriver, settings: Settings
) -> None:
    as_user(temp_user["username"], temp_user["password"], landing="/campaigns")
    listing = CampaignsPage(driver, settings)
    listing.wait_loaded()
    editor = listing.new_campaign()
    # Running a game for others is for accounts that may.
    assert not driver.find_elements(*CampaignEditor.IS_GM)
    name = _name()
    editor.set_name(name)
    editor.press("campaignEditor.next")
    editor.press("campaignEditor.createCampaign")
    page = CampaignDetailPage(driver, settings)
    page.wait_loaded(name)
    assert not page.has(L.button("campaignDetail.overview.invite"))


def test_filtering_the_list_by_label(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    marches = make_campaign(labels=["west_marches", "online"])
    table = make_campaign(labels=["in_person"])
    plain = make_campaign()
    page = _list(driver, settings)
    # Only labels some campaign carries are worth filtering by.
    assert t("campaignLabels.west_marches") in page.label_filters()
    assert t("campaignLabels.solo") not in page.label_filters()

    page.filter_by_label("west_marches")
    waits.wait_for(driver, lambda d: marches["id"] in page.card_ids())
    assert not {table["id"], plain["id"]} & set(page.card_ids())
    # Two labels ask for campaigns that have both, and none has.
    page.filter_by_label("in_person")
    waits.visible(driver, L.text("campaignLabels.noMatch"))
    assert page.card_ids() == []
    page.filter_by_label("west_marches")
    page.filter_by_label("in_person")
    assert {marches["id"], table["id"], plain["id"]} <= set(page.card_ids())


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


BANNER = (By.CSS_SELECTOR, 'main img[src*="/banner"]')
PICTURE_DIALOG = headed_dialog("image-picker-title")


def test_giving_a_campaign_a_banner_and_taking_it_away(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    picture = tmp_path / "banner.jpg"
    media.cover(picture)
    campaign = make_campaign()
    page = _detail(driver, settings, campaign)
    page.click(L.button("campaignDetail.banner.empty"))
    waits.visible(driver, PICTURE_DIALOG)
    waits.present(driver, (By.CSS_SELECTOR, '[data-testid="image-picker-input"]')).send_keys(
        str(picture)
    )
    waits.clickable(driver, L.button("imagePicker.save")).click()
    waits.gone(driver, PICTURE_DIALOG)
    waits.visible(driver, BANNER)
    driver.refresh()
    page.wait_loaded(campaign["name"])
    drawn = waits.visible(driver, BANNER)
    waits.wait_for(
        driver, lambda d: d.execute_script("return arguments[0].naturalWidth > 0", drawn)
    )

    # Its button only shows on hover or focus.
    edit = waits.present(driver, L.button("campaignDetail.banner.edit"))
    driver.execute_script("arguments[0].focus(); arguments[0].click()", edit)
    waits.visible(driver, PICTURE_DIALOG)
    waits.clickable(driver, L.button("imagePicker.remove")).click()
    waits.gone(driver, BANNER)
    driver.refresh()
    page.wait_loaded(campaign["name"])
    assert page.has(L.button("campaignDetail.banner.empty"))


def test_turning_a_personal_campaign_into_a_group_one(
    make_campaign, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    campaign = make_campaign(gm=False)
    page = _detail(driver, settings, campaign)
    assert not page.has(L.button("campaignDetail.overview.invite"))
    page.action("campaignDetail.convertToGroup")
    accept_confirm(driver)
    waits.visible(driver, L.button("campaignDetail.overview.invite"))
    listing = _list(driver, settings)
    assert campaign["name"] in listing.section_text("campaigns.gmCampaigns")


def test_what_a_player_is_not_offered(
    make_campaign, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    campaign = make_campaign(gm=True, description="Bring a **rope**.")
    join(api, settings, campaign, temp_user)
    as_user(temp_user["username"], temp_user["password"],
            landing=f"/campaigns/{campaign['id']}/overview")
    page = CampaignDetailPage(driver, settings)
    page.wait_loaded(campaign["name"])
    assert "Bring a rope." in page.main_text()
    for control in (
        CampaignDetailPage.ACTIONS,
        L.button("campaignDetail.overview.invite"),
        L.button("campaignDetail.banner.empty"),
        L.button("guests.guests"),
    ):
        assert not page.has(control), control


# --------------------------------------------------------------------------
# Characters
# --------------------------------------------------------------------------


ADD_CHARACTER = L.button("campaignCharacters.add")


def _open_link(name: str) -> waits.Locator:
    return L.aria("characters.open", tag="a", name=name)


def test_bringing_a_character_to_a_campaign(
    make_campaign, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    campaign = make_campaign(gm=True)
    player = join(api, settings, campaign, temp_user)
    with installed_sheet(player) as schema:
        maren = player.post("/characters", json={"schema_ref": schema, "name": "Maren Holt"})
        try:
            as_user(temp_user["username"], temp_user["password"],
                    landing=f"/campaigns/{campaign['id']}/overview")
            page = CampaignDetailPage(driver, settings)
            page.wait_loaded(campaign["name"])
            waits.visible(driver, L.text("campaignCharacters.empty"))
            page.click(ADD_CHARACTER)
            offered = waits.visible(driver, L.aria("campaignCharacters.addTitle", tag="ul"))
            offered.find_element(By.XPATH, ".//button[contains(., 'Maren Holt')]").click()
            waits.visible(driver, _open_link("Maren Holt"))
            # Now that they are here, there is nobody left to bring.
            page.click(ADD_CHARACTER)
            nobody = t("campaignCharacters.noneToAdd")
            waits.wait_for(driver, lambda d: page.has_text_anywhere(nobody))

            # The GM finds them on the campaign.
            as_user(settings.admin_username, settings.admin_password,
                    landing=f"/campaigns/{campaign['id']}/overview")
            page.wait_loaded(campaign["name"])
            waits.clickable(driver, _open_link("Maren Holt")).click()
            waits.url_contains(driver, f"/characters/{maren['id']}")
        finally:
            player.delete(f"/characters/{maren['id']}")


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
    # The campaigns to choose from are fetched once the dialog is open.
    choice = waits.visible(driver, (By.CSS_SELECTOR, '[role="dialog"] select'))
    Select(choice).select_by_value(campaign["id"])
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
