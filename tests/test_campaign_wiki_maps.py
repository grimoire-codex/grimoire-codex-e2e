"""Map pages: a map in the notes with pins on it, and fog the GM lifts.

Covers making a map page from a library map, adding a pin that opens a page (and
one that creates its page), following a pin and the way back, coming back to a
map already drawn, a pin for the GM alone, changing and deleting a pin,
replacing the map with the pins kept, and fog: what a player is sent before and
after the GM reveals part of the map, the pins under it, hiding everything again,
and the warning that the plain map is still among the campaign's resources.
"""
from __future__ import annotations

from typing import Iterator

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import (
    add_page,
    join,
    link,
    media_named,
    second_browser,
    temporary_campaign,
)
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import accept_confirm
from grimoire_e2e.pages.wiki_map import MapPage

pytestmark = [pytest.mark.campaigns, pytest.mark.campaign_notes]

CRYPT = "Flooded Crypt (16x12).jpg"


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "maps") as created:
        yield created


@pytest.fixture
def crypt(api: ApiClient, campaign: dict) -> dict:
    """A map page everyone can open, on a map linked to the campaign."""
    item = media_named(api, "maps", CRYPT)
    link(api, campaign, "map", item["id"], "public")
    return add_page(api, campaign, "The Crypt", page_type="map", map_id=item["id"])


def _pin(api: ApiClient, campaign: dict, page: dict, label: str, x: float, y: float, **fields):
    return api.post(
        f"/campaigns/{campaign['id']}/wiki/{page['id']}/pins",
        json={"label": label, "x": x, "y": y, **fields},
    )


def _open(driver: WebDriver, settings: Settings, campaign: dict, page: dict) -> MapPage:
    notes = MapPage(driver, settings)
    notes.open_notes(campaign["id"], page["id"])
    notes.wait_loaded()
    notes.wait_picture()
    return notes


def _open_as(
    as_user, user: dict, driver: WebDriver, settings: Settings, campaign: dict, page: dict
) -> MapPage:
    as_user(user["username"], user["password"],
            landing=f"/campaigns/{campaign['id']}/notes?note={page['id']}")
    notes = MapPage(driver, settings)
    notes.wait_loaded()
    notes.wait_picture()
    return notes


# --------------------------------------------------------------------------
# Pins
# --------------------------------------------------------------------------


def test_making_a_map_page_and_pinning_a_page_on_it(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    add_page(api, campaign, "The Drowned Altar", "Cold to the touch.")
    notes = MapPage(driver, settings)
    notes.open_notes(campaign["id"])
    notes.wait_loaded()
    notes.new_map_page()
    notes.fill(title="The Crypt")
    notes.press_map("chooseMap")
    notes.choose_from_library(CRYPT)
    notes.save()
    waits.visible(driver, L.button("wikiMap.editPins"))
    # The editor has just drawn the same picture, so the page may not draw it again
    # until it is loaded afresh: see test_a_map_is_drawn_again_on_the_way_back.
    driver.refresh()
    notes.wait_loaded()
    notes.wait_picture()

    notes.press_map("editPins")
    notes.click_map(0.3, 0.4)
    notes.fill_pin(label="Altar", target="The Drowned Altar")
    notes.save_pin()
    waits.wait_for(driver, lambda d: len(notes.pins()) == 1)
    # A pin put on one place stays on it.
    saved = api.get(f"/campaigns/{campaign['id']}/wiki/{notes.selected_note()}")["pins"][0]
    assert abs(saved["x"] - 0.3) < 0.02 and abs(saved["y"] - 0.4) < 0.02

    driver.refresh()
    notes.wait_loaded()
    notes.wait_picture()
    waits.clickable(driver, notes.pin("Altar")).click()
    waits.wait_for(driver, lambda d: "Cold to the touch." in notes.rendered_text())
    # The page says where it is on the map, and leads back there.
    assert notes.backlinks() == [t("wikiMap.pinnedOn", title="The Crypt")]
    notes.click(L.aria("wikiMap.pinnedOn", tag="a", title="The Crypt"))
    waits.visible(driver, MapPage.CANVAS)


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason="a map drawn once stays a spinner when its page is opened again without a reload: "
    "WikiMapCanvas.tsx sets `loaded` back to false in an effect on mount, which runs after "
    "the load event of a picture the browser already has",
)
def test_a_map_is_drawn_again_on_the_way_back(
    campaign: dict, crypt: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    add_page(api, campaign, "Tides", "High at noon.")
    notes = _open(driver, settings, campaign, crypt)
    waits.visible(driver, MapPage.PICTURE)
    notes.click(notes.row_link("Tides"))
    assert waits.wait_for(driver, lambda d: "High at noon." in notes.rendered_text())
    notes.click(notes.row_link("The Crypt"))
    waits.visible(driver, MapPage.PICTURE)


def test_a_pin_to_a_page_that_is_not_there_creates_it(
    campaign: dict, crypt: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    notes = _open(driver, settings, campaign, crypt)
    notes.press_map("editPins")
    notes.click_map(0.6, 0.6)
    notes.fill_pin(target="The Sluice Gate")
    assert notes.has_text(t("wikiMap.pinTargetCreates", title="The Sluice Gate"))
    notes.save_pin()
    waits.wait_for(driver, lambda d: notes.lists("The Sluice Gate"))
    # Without a label of its own, the pin goes by the page's title.
    assert notes.pins()[0].startswith("The Sluice Gate")


def test_changing_and_deleting_a_pin(
    campaign: dict, crypt: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    _pin(api, campaign, crypt, "Stairs", 0.2, 0.2)
    _pin(api, campaign, crypt, "Trapdoor", 0.8, 0.8)
    notes = _open(driver, settings, campaign, crypt)
    notes.press_map("editPins")
    notes.click(L.aria("wikiMap.editPinNamed", tag="button", name="Stairs"))
    notes.fill_pin(label="Broken stairs")
    notes.save_pin()
    waits.visible(driver, notes.pin("Broken stairs"))
    notes.click(L.aria("wikiMap.editPinNamed", tag="button", name="Trapdoor"))
    notes.press_map("deletePin")
    waits.wait_for(driver, lambda d: len(notes.pins()) == 1)
    driver.refresh()
    notes.wait_loaded()
    notes.wait_picture()
    assert [p.split(" - ")[0] for p in notes.pins()] == ["Broken stairs"]


def test_a_gm_pin_is_not_on_the_players_map(
    campaign: dict, crypt: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    _pin(api, campaign, crypt, "Stairs", 0.2, 0.2)
    notes = _open(driver, settings, campaign, crypt)
    notes.press_map("editPins")
    notes.click_map(0.7, 0.3)
    notes.fill_pin(label="Hidden door", gm_only=True)
    notes.save_pin()
    waits.wait_for(driver, lambda d: len(notes.pins()) == 2)
    assert t("wikiMap.gmOnly") in notes.region_text()

    notes = _open_as(as_user, temp_user, driver, settings, campaign, crypt)
    waits.visible(driver, notes.pin("Stairs"))
    assert len(notes.pins()) == 1
    assert "Hidden door" not in driver.page_source
    # Anyone may pin a page they can write in; the fog is the GM's.
    assert not notes.has(L.button("wikiMap.fog.button"))


def test_replacing_the_map_keeps_its_pins(
    campaign: dict, crypt: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    _pin(api, campaign, crypt, "Stairs", 0.2, 0.2)
    notes = _open(driver, settings, campaign, crypt)
    before = driver.find_element(*MapPage.PICTURE).get_attribute("src")
    notes.press_map("replaceMap")
    notes.choose_from_library("Bell Tower.jpg")
    waits.wait_for(
        driver, lambda d: d.find_element(*MapPage.PICTURE).get_attribute("src") != before
    )
    notes.wait_picture()
    assert [p.split(" - ")[0] for p in notes.pins()] == ["Stairs"]


# --------------------------------------------------------------------------
# Fog
# --------------------------------------------------------------------------


def test_players_see_only_what_the_gm_reveals(
    campaign: dict, crypt: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    """The GM lifts the fog while the player has the map open beside them."""
    join(api, settings, campaign, temp_user)
    _pin(api, campaign, crypt, "Altar", 0.5, 0.5)
    _pin(api, campaign, crypt, "Trapdoor", 0.05, 0.05)
    landing = f"/campaigns/{campaign['id']}/notes?note={crypt['id']}"
    with second_browser(settings, temp_user, landing=landing) as players:
        theirs = MapPage(players, settings)
        theirs.wait_loaded()
        theirs.wait_picture()
        waits.wait_for(players, lambda d: len(theirs.pins()) == 2)
        plain = theirs.pixel(0.5, 0.5)

        notes = _open(driver, settings, campaign, crypt)
        notes.press_map("fog.button")
        notes.switch_fog()
        unexplored = t("wikiMap.fog.forPlayers")
        waits.wait_for(
            players, lambda d: unexplored in theirs.region_text(),
            message="the player's map never changed when the fog came down",
        )
        theirs.wait_picture()
        waits.wait_for(players, lambda d: theirs.pixel(0.5, 0.5) != plain)
        fogged = theirs.pixel(0.5, 0.5)
        assert theirs.pixel(0.05, 0.05) == fogged
        # What is under the fog is not sent at all, pins included.
        assert theirs.pins() == []
        assert "Trapdoor" not in players.page_source

        notes.brush("large")
        notes.paint_centre()
        waits.wait_for(
            players, lambda d: [p.split(" - ")[0] for p in theirs.pins()] == ["Altar"],
            message="the pin in the revealed part never appeared for the player",
        )
        waits.wait_for(players, lambda d: theirs.pixel(0.5, 0.5) != fogged)
        assert theirs.pixel(0.05, 0.05) == fogged

        notes.press_map("fog.hideAll")
        accept_confirm(driver, contains=t("wikiMap.fog.hideAllConfirm"))
        waits.wait_for(players, lambda d: theirs.pins() == [])


def test_fog_is_kept_and_can_be_lifted_altogether(
    campaign: dict, crypt: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    _pin(api, campaign, crypt, "Altar", 0.5, 0.5)
    notes = _open(driver, settings, campaign, crypt)
    notes.press_map("fog.button")
    notes.switch_fog()
    notes.press_map("fog.revealAll")
    waits.wait_for(
        driver,
        lambda d: api.get(f"/campaigns/{campaign['id']}/wiki/{crypt['id']}")["fog"]["revealed"],
        message="what was revealed was never saved",
    )
    driver.refresh()
    notes.wait_loaded()
    notes.wait_picture()
    notes.press_map("fog.button")
    waits.wait_for(
        driver, lambda d: d.find_element(*L.button("wikiMap.fog.hideAll")).is_enabled()
    )
    notes = _open_as(as_user, temp_user, driver, settings, campaign, crypt)
    waits.visible(driver, notes.pin("Altar"))


def test_the_plain_map_is_taken_out_of_the_players_reach(
    campaign: dict, crypt: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    notes = _open(driver, settings, campaign, crypt)
    notes.press_map("fog.button")
    notes.switch_fog()
    # Fog is no use while the same map is on the campaign's shelf for everyone.
    waits.wait_for(driver, lambda d: t("wikiMap.fog.stillOpen") in notes.region_text())
    notes.press_map("fog.makeGmOnly")
    waits.wait_for(driver, lambda d: t("wikiMap.fog.stillOpen") not in notes.region_text())

    as_user(temp_user["username"], temp_user["password"],
            landing=f"/campaigns/{campaign['id']}/overview")
    waits.wait_for(driver, lambda d: notes.has_text(t("resources.noResources")))
    assert not notes.has((By.CSS_SELECTOR, 'main a[href^="/maps/"]'))
