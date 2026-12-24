"""The Characters page (/characters): the list, its sheets, and making characters.

The test server starts with no character sheet, so fixtures install the mock
catalogue's Tidewrack Diver. Covers the page before there is a sheet; installing
a sheet from the catalogue, for one account and for everyone; pasting a sheet by
hand, and one that is refused; uninstalling a sheet and what it leaves behind;
updating a sheet that has a newer version; making a character from the button and
from a link naming the sheet; sorting, statuses and deleting; and what a player
sees of a sheet installed for everyone.
"""
from __future__ import annotations

import shutil
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import client_for, installed_sheet, temporary_campaign
from grimoire_e2e.character_setup import (
    SHEET,
    add_character,
    clear_characters,
    clear_sheets,
    installed_schemas,
    new_name,
)
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import accept_confirm, dismiss_confirm
from grimoire_e2e.pages.characters import (
    CharacterSheetPage,
    CharactersPage,
    NewCharacterDialog,
)

pytestmark = pytest.mark.characters

PASTED = """\
id: e2e-slate
name: Slate
version: 0.1.0
system: Tidewrack
fields:
  handle: {type: text, label: Handle}
  grit: {type: number, label: Grit, default: 3}
layout:
  - title: Bones
    fields: [handle, grit]
"""


@pytest.fixture
def no_sheets(api: ApiClient, destructive: None) -> Iterator[None]:
    """A server with no sheets, cleared of whatever a test installs."""
    assert installed_schemas(api) == []
    yield
    clear_characters(api)
    clear_sheets(api, everyone=True)


@pytest.fixture
def sheet(api: ApiClient, destructive: None) -> Iterator[str]:
    """The diver sheet in the admin's account, removed afterwards with its characters."""
    with installed_sheet(api, "diver") as schema:
        yield schema
        clear_characters(api)


@pytest.fixture
def character(api: ApiClient, sheet: str) -> dict:
    return add_character(api, sheet)


@pytest.fixture
def page(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> CharactersPage:
    """The Characters page for the admin, not opened yet."""
    return CharactersPage(driver, settings)


# --------------------------------------------------------------------------
# Sheets
# --------------------------------------------------------------------------


def test_without_a_sheet_the_page_points_to_the_catalogue(
    no_sheets: None, page: CharactersPage, driver: WebDriver
) -> None:
    page.open_list()
    assert page.has_text(t("characters.emptyBrowseFirst"))
    # Left focusable, so its reason can be read, but it does nothing.
    button = page.find(CharactersPage.NEW)
    assert button.get_attribute("aria-disabled") == "true"
    button.click()
    assert not driver.find_elements(*CharactersPage.DIALOG)


def test_installing_a_sheet_from_the_catalogue(
    no_sheets: None, page: CharactersPage, driver: WebDriver, api: ApiClient
) -> None:
    catalogue = page.open_list().manage_sheets().browse()
    catalogue.search("no such sheet")
    catalogue.wait_for_text(t("characters.noSheetsFound"))
    waits.replace_text(waits.visible(driver, catalogue.SEARCH), "")
    catalogue.search("diver")
    catalogue.press(catalogue.install_button(SHEET))
    catalogue.wait_for_text(t("characters.installed"))
    assert not catalogue.has(catalogue.install_button(SHEET))
    assert [(s["name"], s["server_wide"]) for s in installed_schemas(api)] == [(SHEET, False)]

    page.open_list()
    assert page.has_text(t("characters.emptyNoCharacters"))
    assert page.find(CharactersPage.NEW).get_attribute("aria-disabled") is None


def test_a_sheet_installed_for_everyone_is_there_for_players(
    no_sheets: None,
    temp_user: dict,
    as_user: Callable[..., LoginPage],
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
) -> None:
    entry = next(
        s for s in api.get("/characters/schemas/browse")["sheets"] if s["name"] == SHEET
    )
    api.post(f"/characters/schemas/install/{entry['id']}", params={"server_wide": "true"})
    as_user(temp_user["username"], temp_user["password"], landing="/characters")
    page = CharactersPage(driver, settings)
    page.wait_loaded()
    assert page.find(CharactersPage.NEW).get_attribute("aria-disabled") is None

    manager = page.manage_sheets()
    assert t("characters.forEveryone") in manager.sheet_row(SHEET).text
    # It is the admin's to take away.
    assert not manager.has(manager.uninstall_button(SHEET))
    assert not manager.has(manager.uninstall_button(SHEET, for_everyone=True))
    catalogue = manager.browse()
    catalogue.wait_for_text(t("characters.availableToEveryone"))
    # Nor is installing for everyone offered to a player.
    assert not catalogue.has(L.button("characters.installForEveryone"))


def test_an_admin_installs_a_sheet_for_everyone_and_removes_it(
    no_sheets: None, page: CharactersPage, driver: WebDriver, api: ApiClient
) -> None:
    manager = page.open_list().manage_sheets()
    catalogue = manager.browse()
    catalogue.press(catalogue.install_button(SHEET, for_everyone=True))
    catalogue.wait_for_text(t("characters.installedForEveryone"))
    assert [s["server_wide"] for s in installed_schemas(api)] == [True]
    catalogue.close()

    manager.press(manager.uninstall_button(SHEET, for_everyone=True))
    accept_confirm(driver, contains=SHEET)
    manager.wait_for_text(t("characters.noSheetsInstalled"))
    assert installed_schemas(api) == []


def test_pasting_a_sheet(
    no_sheets: None, page: CharactersPage, driver: WebDriver, settings: Settings
) -> None:
    manager = page.open_list().manage_sheets()
    manager.fill_paste(PASTED)
    manager.install_pasted()
    manager.wait_for_text(t("characters.sheetInstalled", name="Slate"))
    assert t("characters.pastedSheet") in manager.sheet_row("Slate").text
    manager.close()

    dialog = page.new_character()
    name = new_name("pasted")
    dialog.set_name(name)
    dialog.create()
    waits.url_contains(driver, "/characters/")
    detail = CharacterSheetPage(driver, settings)
    detail.wait_loaded()
    assert detail.value("Grit") == "3"


@pytest.mark.parametrize(
    "document, reason",
    [
        ("id: [unclosed", "not valid JSON or YAML"),
        ("id: slate\nname: Slate\nfields:\n  grit: {type: gibberish}\n", "gibberish"),
    ],
    ids=["not-yaml", "unknown-field-type"],
)
def test_a_sheet_that_makes_no_sense_is_refused(
    document: str, reason: str, no_sheets: None, page: CharactersPage, api: ApiClient
) -> None:
    manager = page.open_list().manage_sheets()
    manager.fill_paste(document)
    manager.install_pasted()
    assert reason in manager.error()
    assert installed_schemas(api) == []
    # What was pasted is still there to correct.
    assert manager.find((By.ID, "sheet-document")).get_attribute("value") == document


def test_uninstalling_a_sheet_keeps_its_characters(
    no_sheets: None, page: CharactersPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    with installed_sheet(api, "diver") as schema:
        kept = add_character(api, schema, data={"notes": "Owes the bellwright."})
        manager = page.open_list().manage_sheets()
        assert t("characters.usedByCount", count=1) in manager.sheet_row(SHEET).text

        manager.press(manager.uninstall_button(SHEET))
        dismiss_confirm(driver)
        assert manager.has(manager.uninstall_button(SHEET))
        manager.press(manager.uninstall_button(SHEET))
        accept_confirm(driver, contains=SHEET)
        manager.wait_for_text(t("characters.noSheetsInstalled"))
        manager.close()
        missing = t("characters.schemaMissing", schema=schema)
        waits.wait_for(
            driver, lambda d: missing in page.card(kept).text,
            message="the card never said its sheet is gone",
        )

        detail = CharacterSheetPage(driver, settings).open_character(kept["id"])
        assert detail.has_text(t("characters.schemaMissingHelp", schema=schema))
        assert detail.has_text("Owes the bellwright.")

        # Put back, so the block can take away what it installed.
        entry = next(
            s for s in api.get("/characters/schemas/browse")["sheets"] if s["raw_id"] == "diver"
        )
        api.post(f"/characters/schemas/install/{entry['id']}")
        detail.reload()
        assert detail.value("Notes") == "Owes the bellwright."


@pytest.fixture
def newer_sheet(sheet: str, mocks, managed_server) -> Iterator[str]:
    """Version 1.1.0 of the diver sheet, out since this account installed 1.0.0."""
    # Catalogues are kept on disk for an hour, so a new release is not noticed
    # until that copy is gone.
    cache = managed_server.workdir / "data" / "add-ons" / ".cache"

    def forget() -> None:
        shutil.rmtree(cache, ignore_errors=True)

    mocks.addons.publish("character-sheets/diver/diver.json", "1.1.0")
    forget()
    yield sheet
    mocks.addons.withdraw()
    forget()


def test_updating_a_sheet_from_the_list(
    newer_sheet: str, character: dict, page: CharactersPage, driver: WebDriver, api: ApiClient
) -> None:
    page.open_list()
    waits.wait_for(
        driver,
        lambda d: page.has_text(
            t("characters.sheetUpdateLine", name=SHEET, to="1.1.0", **{"from": "1.0.0"})
        ),
        message="the update was never offered",
    )
    page.click(CharactersPage.UPDATE_SHEETS)
    # The button says something else while it works, so its going proves nothing yet.
    waits.wait_for(
        driver,
        lambda d: [s["version"] for s in installed_schemas(api)] == ["1.1.0"],
        message="the sheet was never updated",
    )
    waits.gone(driver, CharactersPage.UPDATE_SHEETS)
    assert character["id"] in page.card_ids()


# --------------------------------------------------------------------------
# Characters
# --------------------------------------------------------------------------


def test_creating_a_character(
    sheet: str, page: CharactersPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    with temporary_campaign(api, "crew") as campaign:
        dialog = page.open_list().new_character()
        name = new_name("new")
        dialog.set_name(name)
        # The only sheet there is needs no picking.
        assert dialog.picked(sheet)
        dialog.pick_campaign(campaign)
        dialog.create()

        waits.url_contains(driver, "/characters/")
        detail = CharacterSheetPage(driver, settings)
        detail.wait_loaded()
        assert detail.name() == name
        # The sheet names a field of its own for the character's name.
        assert detail.value("Name") == name
        waits.wait_for(
            driver,
            lambda d: detail.find(detail.CAMPAIGN).get_attribute("value") == campaign["id"],
        )


def test_a_link_naming_a_sheet_opens_a_new_character_on_it(
    sheet: str, page: CharactersPage, driver: WebDriver, api: ApiClient
) -> None:
    # A second sheet, so neither is picked just for being the only one.
    api.post("/characters/schemas", json={"text": PASTED})
    try:
        dialog = page.open_list().new_character()
        assert not dialog.picked(sheet)
        page.open_list(f"?new={sheet}")
        assert NewCharacterDialog(driver).picked(sheet)
    finally:
        api.delete("/characters/schemas/e2e-slate")


def test_a_status_marks_the_card_and_sorts_it_last(
    sheet: str, page: CharactersPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    older, newer = add_character(api, sheet, "older"), add_character(api, sheet, "newer")
    page.open_list()
    assert page.card_ids() == [newer["id"], older["id"]]

    detail = CharacterSheetPage(driver, settings).open_character(newer["id"])
    detail.set_status("dead")
    waits.wait_for(
        driver, lambda d: api.get(f"/characters/{newer['id']}")["status"] == "dead",
        message="the status was never saved",
    )
    page.open_list()
    # It was edited last, but whoever is still being played comes first.
    assert page.card_ids() == [older["id"], newer["id"]]
    assert t("characters.statusDead") in page.card_label(newer)
    assert t("characters.statusDead") not in page.card_label(older)


def test_sorting_is_remembered(
    sheet: str, page: CharactersPage, driver: WebDriver, api: ApiClient
) -> None:
    first = add_character(api, sheet, name="Abel e2e")
    second = add_character(api, sheet, name="Zora e2e")
    with temporary_campaign(api, "sorted") as campaign:
        api.put(f"/characters/{first['id']}", json={"campaign_id": campaign["id"]})
        api.put(f"/characters/{second['id']}", json={"name": "Zora e2e"})
        page.open_list()
        page.sort_by("name")
        assert page.card_ids() == [first["id"], second["id"]]
        page.sort_by("name-desc")
        assert page.card_ids() == [second["id"], first["id"]]
        page.open_list()
        assert page.find(page.SORT).get_attribute("value") == "name-desc"
        assert page.card_ids() == [second["id"], first["id"]]

        page.sort_by("campaign")
        # Headings are drawn in capitals, so compare without case.
        headings = [h.casefold() for h in page.group_headings()]
        assert campaign["name"].casefold() in headings
        assert page.card_ids() == [first["id"], second["id"]]


def test_a_character_card_opens(
    character: dict, page: CharactersPage, driver: WebDriver, settings: Settings
) -> None:
    page.open_list()
    assert SHEET in page.card_label(character)
    page.open_card(character)
    waits.url_contains(driver, f"/characters/{character['id']}")
    detail = CharacterSheetPage(driver, settings)
    detail.wait_loaded()
    detail.click(L.aria("characters.backToList", tag="button"))
    page.wait_loaded()
    assert character["id"] in page.card_ids()


def test_deleting_a_character(
    character: dict, page: CharactersPage, driver: WebDriver, api: ApiClient
) -> None:
    page.open_list()
    page.click(page.delete_button(character["name"]))
    dismiss_confirm(driver)
    assert character["id"] in page.card_ids()

    page.click(page.delete_button(character["name"]))
    accept_confirm(driver, contains=character["name"])
    waits.wait_for(driver, lambda d: character["id"] not in page.card_ids())
    assert api.get("/characters")["characters"] == []


def test_someone_elses_character_is_not_found(
    character: dict,
    temp_user: dict,
    as_user: Callable[..., LoginPage],
    driver: WebDriver,
    settings: Settings,
) -> None:
    assert client_for(settings, temp_user).get("/characters")["characters"] == []
    as_user(temp_user["username"], temp_user["password"], landing="/characters")
    driver.get(settings.url(f"/characters/{character['id']}"))
    page = CharactersPage(driver, settings)
    # The server's words, which are the same as for a character that never was.
    assert page.text_of(CharactersPage.ALERT) == "Character not found"
    assert not page.has_text(character["name"])
