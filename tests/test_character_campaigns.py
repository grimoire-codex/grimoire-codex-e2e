"""Characters at the table: placed in a campaign, read by the party, run by a GM.

Covers a player putting their character in a campaign and taking it out again,
and what the others there see: the party's characters grouped by campaign, read
only. Letting the GM edit and what stays the player's; a GM giving a character
to a player; seeing an edit someone else makes as it happens; a guest who can
read the party but has no account; edits kept when the connection drops; and
sending a character to a virtual tabletop.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import (
    installed_sheet,
    join,
    second_browser,
    temporary_campaign,
)
from grimoire_e2e.character_setup import SHEET, add_character, clear_characters, values
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.mocks.vtt import API_KEY
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaign_send import SendPageDialog
from grimoire_e2e.pages.campaigns import accept_confirm, dismiss_confirm
from grimoire_e2e.pages.characters import CharacterSheetPage, CharactersPage

pytestmark = pytest.mark.characters

SERVICE = "Lantern VTT"


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    """A campaign the admin runs."""
    with temporary_campaign(api, "party") as created:
        yield created


@pytest.fixture
def player(
    api: ApiClient, settings: Settings, campaign: dict, temp_user: dict
) -> Iterator[ApiClient]:
    """The player, at the campaign's table, with the diver sheet in their account."""
    client = join(api, settings, campaign, temp_user)
    with installed_sheet(client, "diver"):
        yield client


@pytest.fixture
def maren(player: ApiClient, campaign: dict) -> dict:
    """The player's character, in the campaign."""
    return add_character(
        player, "diver", name="Maren e2e", campaign_id=campaign["id"], data={"depth": 3}
    )


@pytest.fixture
def gm_sheet(api: ApiClient, destructive: None) -> Iterator[str]:
    """The diver sheet for the GM too: a sheet draws only for who has it."""
    with installed_sheet(api, "diver") as schema:
        yield schema
        clear_characters(api)


def _open(driver: WebDriver, settings: Settings, character: dict) -> CharacterSheetPage:
    return CharacterSheetPage(driver, settings).open_character(character["id"])


def _sign_in(as_user: Callable[..., LoginPage], user: dict) -> None:
    as_user(user["username"], user["password"], landing="/characters")


# --------------------------------------------------------------------------
# The party
# --------------------------------------------------------------------------


def test_placing_a_character_in_a_campaign_and_taking_it_out(
    player: ApiClient, campaign: dict, temp_user: dict, as_user: Callable[..., LoginPage],
    driver: WebDriver, settings: Settings, api: ApiClient,
) -> None:
    character = add_character(player, "diver")
    _sign_in(as_user, temp_user)
    sheet = _open(driver, settings, character)
    sheet.set_campaign(campaign["id"])
    waits.wait_for(
        driver,
        lambda d: character["id"] in [c["id"] for c in api.get("/characters")["characters"]],
        message="the GM was never shown the character",
    )
    page = CharactersPage(driver, settings).open_list()
    assert campaign["name"] in page.card_label(character)

    page.open_card(character)
    sheet.wait_loaded()
    sheet.set_campaign("")
    waits.wait_for(
        driver, lambda d: not api.get("/characters")["characters"],
        message="the GM could still read a character taken out of the campaign",
    )
    sheet.reload()
    assert sheet.find(sheet.CAMPAIGN).get_attribute("value") == ""


def test_the_gm_reads_the_party_by_campaign(
    maren: dict, campaign: dict, temp_user: dict, gm_sheet: str, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    page = CharactersPage(driver, settings).open_list()
    assert t("characters.playedBy", name=temp_user["username"]) in page.card_label(maren)
    # Not the GM's to delete.
    assert not page.has(page.delete_button(maren["name"]))

    page.party_group(campaign["name"]).click()
    waits.wait_for(driver, lambda d: maren["id"] not in page.card_ids())
    page.open_list()
    # Folded, and stays folded.
    assert page.party_group(campaign["name"]).get_attribute("aria-expanded") == "false"
    assert maren["id"] not in page.card_ids()
    page.party_group(campaign["name"]).click()
    page.open_card(maren)

    sheet = CharacterSheetPage(driver, settings)
    sheet.wait_loaded()
    assert sheet.text_of(sheet.TITLE) == maren["name"]
    assert sheet.has_text(t("characters.readOnlyParty"))
    assert sheet.value("Depth") == "3"
    assert sheet.box("Depth").tag_name == "div"
    assert not driver.find_elements(By.CSS_SELECTOR, "main input, main select, main textarea")


def test_letting_the_gm_edit(
    maren: dict, player: ApiClient, temp_user: dict, gm_sheet: str,
    as_user: Callable[..., LoginPage], driver: WebDriver, settings: Settings,
) -> None:
    _sign_in(as_user, temp_user)
    sheet = _open(driver, settings, maren)
    sheet.click(CharacterSheetPage.GM_CAN_EDIT)
    waits.wait_for(
        driver, lambda d: player.get(f"/characters/{maren['id']}")["gm_can_edit"],
        message="the GM was never let in",
    )

    as_user(settings.admin_username, settings.admin_password, landing="/characters")
    sheet = _open(driver, settings, maren)
    assert sheet.has_text(t("characters.gmEditing"))
    sheet.fill("Depth", "5")
    waits.wait_for(
        driver, lambda d: values(player, maren)["depth"] == 5,
        message="the GM's edit was never saved",
    )
    # Where it is played, and whether the GM may edit, stay the player's.
    assert not driver.find_elements(*CharacterSheetPage.CAMPAIGN)
    assert not driver.find_elements(*CharacterSheetPage.STATUS)
    assert not driver.find_elements(*CharacterSheetPage.GM_CAN_EDIT)

    player.put(f"/characters/{maren['id']}", json={"gm_can_edit": False})
    sheet.reload()
    assert sheet.has_text(t("characters.readOnlyParty"))
    assert sheet.value("Depth") == "5"


def test_another_player_only_reads(
    maren: dict, player: ApiClient, campaign: dict, api: ApiClient, temp_gm: dict,
    as_user: Callable[..., LoginPage], driver: WebDriver, settings: Settings,
) -> None:
    """At the table as a player, whatever their account may do elsewhere."""
    player.put(f"/characters/{maren['id']}", json={"gm_can_edit": True})
    with installed_sheet(join(api, settings, campaign, temp_gm), "diver"):
        _sign_in(as_user, temp_gm)
        sheet = _open(driver, settings, maren)
        assert sheet.has_text(t("characters.readOnlyParty"))
        assert sheet.box("Depth").tag_name == "div"


def test_a_gm_gives_a_character_to_a_player(
    api: ApiClient, campaign: dict, temp_user: dict, settings: Settings, gm_sheet: str,
    as_user: Callable[..., LoginPage], driver: WebDriver,
) -> None:
    join(api, settings, campaign, temp_user)
    pregen = add_character(
        api, gm_sheet, name="Pregen e2e", campaign_id=campaign["id"], data={"notes": "Yours."}
    )
    as_user(settings.admin_username, settings.admin_password, landing="/characters")
    sheet = _open(driver, settings, pregen)
    Select(sheet.find(sheet.GIVE)).select_by_visible_text(temp_user["username"])
    dismiss_confirm(driver)
    assert not sheet.has_text(t("characters.gmEditing"))
    Select(sheet.find(sheet.GIVE)).select_by_visible_text(temp_user["username"])
    accept_confirm(driver, contains=temp_user["username"])
    waits.wait_for(driver, lambda d: sheet.has_text(t("characters.gmEditing")))

    # It is the player's now, on a sheet they did not have.
    _sign_in(as_user, temp_user)
    page = CharactersPage(driver, settings)
    page.wait_loaded()
    assert SHEET in page.card_label(pregen)
    assert page.has(page.delete_button(pregen["name"]))
    page.open_card(pregen)
    sheet.wait_loaded()
    assert sheet.value("Notes") == "Yours."
    # Whoever made it can go on adjusting it, until the player says otherwise.
    assert sheet.find(sheet.GM_CAN_EDIT).is_selected()


def test_an_edit_shows_to_whoever_is_watching(
    maren: dict, temp_user: dict, gm_sheet: str, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    watching = _open(driver, settings, maren)
    assert watching.value("Depth") == "3"
    with second_browser(settings, temp_user, landing="/characters") as theirs:
        _open(theirs, settings, maren).fill("Depth", "9")
        waits.wait_for(
            driver, lambda d: watching.value("Depth") == "9",
            message="the GM's page never showed the player's edit",
        )


# --------------------------------------------------------------------------
# A dropped connection
# --------------------------------------------------------------------------


def _set_offline(driver: WebDriver, offline: bool) -> None:
    driver.execute_cdp_cmd("Network.enable", {})
    driver.execute_cdp_cmd(
        "Network.emulateNetworkConditions",
        {"offline": offline, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1},
    )


def test_an_edit_that_could_not_be_saved_is_offered_back(
    gm_sheet: str, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    character = add_character(api, gm_sheet)
    page = CharactersPage(driver, settings).open_list()
    page.open_card(character)
    sheet = CharacterSheetPage(driver, settings)
    sheet.wait_loaded()
    _set_offline(driver, True)
    try:
        sheet.fill("Notes", "Written underwater.")
        sheet.find(sheet.ALERT)
        # Left through the app: the page itself could not be loaded again.
        sheet.click(L.aria("characters.backToList", tag="button"))
        waits.wait_for(driver, lambda d: not d.find_elements(*sheet.NAME))
    finally:
        _set_offline(driver, False)

    sheet.open_character(character["id"])
    assert sheet.has_text(t("characters.draft.heading"))
    assert sheet.value("Notes") == ""
    sheet.click(L.button("characters.draft.restore"))
    waits.wait_for(driver, lambda d: sheet.value("Notes") == "Written underwater.")
    waits.wait_for(
        driver, lambda d: values(api, character).get("notes") == "Written underwater.",
        message="the restored edit was never saved",
    )
    sheet.reload()
    assert not sheet.has_text(t("characters.draft.heading"))
    assert sheet.value("Notes") == "Written underwater."


# --------------------------------------------------------------------------
# Sending
# --------------------------------------------------------------------------


@pytest.fixture
def connected(api: ApiClient, mocks: Any, destructive: None) -> Iterator[None]:
    """The virtual tabletop's connector installed, with the admin's key for it."""
    api.post("/addons/lantern-vtt/install", json={"approve_script": False})
    api.patch("/connectors/lantern-vtt/settings", json={"instance_address": mocks.url("/vtt")})
    mocks.vtt.reset()
    info = api.post("/connectors/lantern-vtt/connections", json={"key": API_KEY})
    yield
    for connection in info["connections"]:
        api.delete(f"/connectors/lantern-vtt/connections/{connection['id']}")
    api.patch("/connectors/lantern-vtt/settings", json={"instance_address": ""})
    api.delete("/addons/lantern-vtt")


def test_sending_a_character_and_then_its_new_values(
    connected: None, gm_sheet: str, mocks: Any, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    character = add_character(
        api, gm_sheet, data={"depth": 6, "salvage": [{"name": "Ship's bell", "weight": 12}]}
    )
    sheet = _open(driver, settings, character)
    dialog = SendPageDialog.open(driver, SERVICE)
    dialog.send(SERVICE)
    dialog.wait_for_text(t("connectors.send.sent", service=SERVICE))
    dialog.close()
    [first] = mocks.vtt.received
    assert first["path"] == "/api/items/character"
    sent = json.loads(first["body"])
    assert sent["name"] == character["name"]
    # Worked-out values go too: depth 6 is pressure 12.
    numbers = {
        f["name"]: f["value"]
        for section in sent["sections"] if section["type"] == "stats"
        for f in section["fields"]
    }
    assert (numbers["Depth"], numbers["Pressure"]) == (6, 12)
    assert "Ship's bell" in json.dumps(sent["sections"])

    sheet.fill("Depth", "7")
    waits.wait_for(driver, lambda d: values(api, character)["depth"] == 7)
    dialog = SendPageDialog.open(driver, SERVICE)
    waits.visible(driver, SendPageDialog.BEFORE)
    dialog.send(SERVICE)
    dialog.wait_for_text(t("connectors.send.updated", service=SERVICE))
    second = mocks.vtt.received[-1]
    assert second["path"].startswith("/api/items/character/")
    assert second["path"] != first["path"]


# --------------------------------------------------------------------------
# Guests
# --------------------------------------------------------------------------


@pytest.fixture
def guest(api: ApiClient, campaign: dict) -> Iterator[dict]:
    """A guest of the campaign, with their invite code."""
    before = bool(api.get("/settings").get("guest_access_enabled"))
    api.patch("/settings", json={"guest_access_enabled": True})
    made = api.post(f"/campaigns/{campaign['id']}/guests", json={"nickname": "E2E Guest"})
    yield made
    api.delete(f"/campaigns/{campaign['id']}/guests/{made['id']}")
    api.patch("/settings", json={"guest_access_enabled": before})


def test_a_guest_reads_the_party_and_keeps_their_own(
    maren: dict, guest: dict, campaign: dict, logged_out: None, driver: WebDriver,
    settings: Settings,
) -> None:
    driver.get(settings.url(f"/guest?code={guest['guest_code']}"))
    waits.clickable(driver, L.button("login.enterAsGuest")).click()
    page = CharactersPage(driver, settings)
    page.wait_for_app_shell(settings.slow_timeout)
    page.open_list()
    assert page.card_ids() == [maren["id"]]
    assert not page.has(page.delete_button(maren["name"]))

    # They may still play a character of their own there.
    manager = page.manage_sheets()
    catalogue = manager.browse()
    catalogue.press(catalogue.install_button(SHEET))
    catalogue.wait_for_text(t("characters.installed"))
    page.open_list()
    dialog = page.new_character()
    dialog.set_name("Guest diver e2e")
    dialog.pick_campaign(campaign)
    dialog.create()
    waits.url_contains(driver, "/characters/")
    sheet = CharacterSheetPage(driver, settings)
    sheet.wait_loaded()
    assert sheet.name() == "Guest diver e2e"
