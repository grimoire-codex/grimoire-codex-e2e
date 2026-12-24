"""The compendium of a game system: rules content from the packs linked to it.

Covers linking a content pack and a character sheet from the system's editor
and taking them away again, the Compendium tab, browsing, searching and
filtering a content type, an entry and its credit, addresses that lead straight
to one, searching across every type, compendium entries in the global search,
the shortcut to a new character, and what a player sees. Tidewrack has nothing
linked in the mock library, so the fixtures install the Tidewrack Core pack and
the diver sheet from the mock add-on catalogue, and take them away.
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
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.compendium import CompendiumPage
from grimoire_e2e.pages.search import SearchPage
from grimoire_e2e.pages.system_editor import SystemEditor

pytestmark = [pytest.mark.system, pytest.mark.compendium]

PACK, SHEET = "Tidewrack Core", "Tidewrack Diver"
CALLINGS = ["Bellwright", "Eel Singer", "Lamp Warden"]
#: The credit the pack asks for, word for word.
NOTICE = "Written for the Grimoire e2e suite."


@pytest.fixture
def system(api: ApiClient) -> dict:
    return next(s for s in api.list_systems() if s["name"] == "Tidewrack")


@pytest.fixture
def installed(api: ApiClient, system: dict, destructive: None) -> Iterator[str]:
    """The pack and the sheet, installed and linked to nothing. Yields the sheet's id."""
    with installed_sheet(api) as sheet_id:
        api.post("/rulesets/packs/install/tidewrack-core")
        try:
            yield sheet_id
        finally:
            _link(api, system, [], [])
            api.delete("/rulesets/packs/tidewrack-core")


def _link(api: ApiClient, system: dict, packs: list[str], sheets: list[str]) -> None:
    api.put(
        f"/systems/{system['id']}/compendium/links",
        json={"pack_ids": packs, "sheet_ids": sheets},
    )


@pytest.fixture
def linked(api: ApiClient, system: dict, installed: str) -> str:
    """The same, linked to Tidewrack."""
    _link(api, system, ["tidewrack-core"], [installed])
    return installed


@pytest.fixture
def compendium(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, system: dict, linked: str
) -> CompendiumPage:
    return CompendiumPage(driver, settings).open_compendium(system)


# --------------------------------------------------------------------------
# Setting one up
# --------------------------------------------------------------------------


def test_linking_a_pack_gives_the_system_a_compendium(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, system: dict, installed: str
) -> None:
    page = CompendiumPage(driver, settings).open_system(system["id"])
    page.wait_loaded(system["name"])
    assert not page.has(CompendiumPage.TABS)

    editor = SystemEditor(driver, settings).open_editor(system)
    editor.set_compendium_link(system["id"], PACK, True)
    editor.set_compendium_link(system["id"], SHEET, True)
    # Each tick saves itself: the form is left without its Save.
    page.open_compendium(system)
    assert page.current_tab() == t("compendium.tab")
    assert page.types() == {"Callings": 3, "Knacks": 2}
    page.open_books()
    waits.wait_for(driver, lambda d: page.current_tab() == t("compendium.booksTab"))
    assert waits.wait_for(driver, lambda d: page.book_ids(), message="the shelf never came back")

    editor.open_editor(system)
    editor.set_compendium_link(system["id"], PACK, False)
    editor.set_compendium_link(system["id"], SHEET, False)
    page.open_system(system["id"])
    page.wait_loaded(system["name"])
    assert not page.has(CompendiumPage.TABS)


def test_a_compendium_with_nothing_in_it(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, system: dict
) -> None:
    page = CompendiumPage(driver, settings).open_compendium(system)
    waits.visible(driver, L.text("compendium.emptyEditor", tag="p"))
    assert not page.has(CompendiumPage.TYPES)
    assert not page.has(CompendiumPage.SEARCH_ALL)


# --------------------------------------------------------------------------
# Reading it
# --------------------------------------------------------------------------


def test_browsing_searching_and_filtering_a_type(compendium: CompendiumPage) -> None:
    waits.visible(compendium.driver, L.text("compendium.pickType", tag="p"))
    compendium.open_type("Callings")
    compendium.wait_for_entries(CALLINGS)
    assert compendium.has_text(t("compendium.entryCount", count=3))
    # Each says what its pack chose to show beside the name.
    assert "berth Aft" in compendium.entry("Eel Singer").text

    # The pack makes descriptions searchable too, not only names.
    compendium.search_type("Callings", "last light")
    compendium.wait_for_entries(["Lamp Warden"])
    compendium.search_type("Callings", "zzqxv")
    waits.visible(compendium.driver, L.text("compendium.noEntries", tag="p"))
    compendium.search_type("Callings", " ")
    compendium.wait_for_entries(CALLINGS)

    offered = [o.text for o in compendium.facet("berth").options]
    assert offered == [t("compendium.filterAny"), "Aft (1)", "Fore (2)"]
    compendium.filter_by("berth", "Fore")
    compendium.wait_for_entries(["Bellwright", "Lamp Warden"])


def test_an_entry_keeps_its_place_in_the_list_and_credits_its_pack(
    compendium: CompendiumPage,
) -> None:
    compendium.open_type("Callings")
    # The list of packs says who to credit; the notice itself is on each entry.
    credits = compendium.text_of(CompendiumPage.CREDITS)
    assert PACK in credits and "CC0" in credits and NOTICE not in credits

    compendium.filter_by("berth", "Fore")
    compendium.wait_for_entries(["Bellwright", "Lamp Warden"])
    compendium.open_entry("Lamp Warden")
    assert compendium.has_text("Carries the last light down.")
    # Field labels come from the sheet, and are capitals on screen.
    assert "breath bonus" in compendium.page_text().lower()
    credit = compendium.text_of(CompendiumPage.ENTRY_CREDITS)
    assert t("compendium.creditFrom", name=PACK) in credit and NOTICE in credit

    # An entry has an address of its own.
    compendium.driver.refresh()
    waits.visible(compendium.driver, CompendiumPage.ENTRY_NAME)
    assert compendium.has_text("Carries the last light down.")

    # And the way back leads to the list as it was left.
    back = t("compendium.backTo", label="Callings")
    compendium.click((By.XPATH, f"//main//a[normalize-space(.)='{back}']"))
    compendium.wait_for_entries(["Bellwright", "Lamp Warden"])


def test_an_address_to_an_entry_that_is_not_there(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, system: dict, linked: str
) -> None:
    page = CompendiumPage(driver, settings).open_compendium(system, "/calling/nobody")
    waits.visible(driver, (By.CSS_SELECTOR, 'main article [role="alert"]'))
    assert not page.has(CompendiumPage.ENTRY_NAME)


def test_searching_every_type_at_once(compendium: CompendiumPage) -> None:
    # A calling, then a knack, with neither kind open.
    compendium.type_into(CompendiumPage.SEARCH_ALL, "lamp")
    waits.visible(compendium.driver, CompendiumPage.SEARCH_RESULTS)
    compendium.wait_for_entries(["Lamp Warden"])
    assert compendium.has_text(t("compendium.resultCount", count=1))
    compendium.type_into(CompendiumPage.SEARCH_ALL, "heart")
    compendium.wait_for_entries(["Slow Heart"])
    # With kinds mixed, each result says which it is.
    assert "Knack" in compendium.entry("Slow Heart").text
    compendium.open_entry("Slow Heart")
    assert compendium.has_text("Spend half as much breath.")


# --------------------------------------------------------------------------
# From elsewhere in the app
# --------------------------------------------------------------------------


def test_entries_turn_up_in_the_global_search(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, system: dict, linked: str
) -> None:
    search = SearchPage(driver, settings)
    search.open()
    search.search_for("Bellwright")
    waits.wait_for(driver, lambda d: search.section_header("compendium"))
    assert search.section_count("compendium") == 1

    page = CompendiumPage(driver, settings)
    result = page.entry("Bellwright")
    assert "Calling" in result.text and "Tidewrack" in result.text
    page.open_entry("Bellwright")
    assert f"/library/system/{system['id']}/compendium/calling/bellwright" in driver.current_url


def test_the_sheet_shortcut_starts_a_character(
    compendium: CompendiumPage, system: dict, linked: str
) -> None:
    shortcut = L.title("compendium.newCharacterOn", tag="a", name=SHEET)
    compendium.click(shortcut)
    waits.url_contains(compendium.driver, "/characters")
    waits.wait_for(
        compendium.driver,
        lambda d: SHEET in (compendium.dialog().text if compendium.dialog() else ""),
        message="no new character on the diver sheet was offered",
    )


def test_a_player_reads_the_compendium_but_cannot_change_it(
    driver: WebDriver, settings: Settings, as_user, temp_user: dict, system: dict, linked: str
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = CompendiumPage(driver, settings).open_compendium(system)
    # The sheet, whose labels name the types, is the admin's own copy. A player
    # reads the same entries under the types' plain names ...
    assert page.types() == {"Calling": 3, "Knack": 2}
    page.open_type("Calling")
    page.wait_for_entries(CALLINGS)
    assert not page.has(CompendiumPage.EDIT)
    # ... and is told which sheet is missing, without a link to use it.
    assert page.text_of(L.title("compendium.sheetNotInstalled", tag="span")) == linked
    assert not page.has(L.title("compendium.newCharacterOn", tag="a", name=SHEET))
