"""Bringing a character in from a file.

Grimoire's own export goes back in with its sheet, even where that sheet is not
installed. Another tool's file goes through an importer, here the mock
catalogue's Tide Export, which reads `.tide` files: a player installs it for
themselves, an admin for everyone. Also what happens to files nothing
recognises, broken ones, and a fillable PDF, which belongs on a campaign's
roster instead (see test_character_sheet_pdfs.py).
"""
from __future__ import annotations

import json
import pathlib
from typing import Callable, Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import client_for, installed_sheet
from grimoire_e2e.character_setup import (
    SHEET,
    add_character,
    clear_characters,
    clear_sheets,
    installed_schemas,
)
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.mockdata import documents
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.characters import CharacterSheetPage, CharactersPage

pytestmark = pytest.mark.characters

IMPORTER = "Tide Export"
IMPORTER_ID = "tide-export"
TIDE = {"diver": {"name": "Osk of the Weir", "depth": 7, "breath": 21, "notes": "Hums."}}


@pytest.fixture
def clean(api: ApiClient, destructive: None) -> Iterator[None]:
    """Takes away whatever characters and sheets an import leaves the admin with."""
    yield
    clear_characters(api)
    clear_sheets(api)


@pytest.fixture
def importer(api: ApiClient, clean: None) -> Iterator[None]:
    """Tide Export installed for everyone."""
    api.post(f"/addons/{IMPORTER_ID}/install", json={"approve_script": False})
    yield
    api.delete(f"/addons/{IMPORTER_ID}")


@pytest.fixture
def page(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> CharactersPage:
    return CharactersPage(driver, settings)


@pytest.fixture
def tide(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "osk.tide"
    path.write_text(json.dumps(TIDE), encoding="utf-8")
    return path


def _imported(driver: WebDriver, settings: Settings) -> CharacterSheetPage:
    """The character an import made, which opens by itself."""
    waits.url_contains(driver, "/characters/")
    sheet = CharacterSheetPage(driver, settings)
    sheet.wait_loaded()
    return sheet


def test_an_exported_character_comes_back_with_its_sheet(
    clean: None, page: CharactersPage, driver: WebDriver, settings: Settings, api: ApiClient,
    tmp_path: pathlib.Path,
) -> None:
    with installed_sheet(api, "diver") as schema:
        character = add_character(
            api, schema, data={"depth": 8, "salvage": [{"name": "Ship's bell", "weight": 12}]}
        )
        sheet = CharacterSheetPage(driver, settings).open_character(character["id"])
        allow_downloads(driver, tmp_path / "out")
        sheet.click(CharacterSheetPage.EXPORT)
        exported = downloaded(driver, tmp_path / "out", "*.json")
        api.delete(f"/characters/{character['id']}")
    assert installed_schemas(api) == []

    page.open_list().import_character().choose(exported)
    sheet = _imported(driver, settings)
    assert sheet.character_id() != character["id"]
    assert sheet.name() == character["name"]
    assert sheet.value("Depth") == "8"
    assert sheet.rows() == [["Ship's bell", "12"]]
    # The sheet came with the file.
    assert [s["name"] for s in installed_schemas(api)] == [SHEET]


def test_a_player_installs_an_importer_and_uses_it(
    temp_user: dict, as_user: Callable[..., LoginPage], driver: WebDriver, settings: Settings,
    tide: pathlib.Path,
) -> None:
    client = client_for(settings, temp_user)
    as_user(temp_user["username"], temp_user["password"], landing="/characters")
    page = CharactersPage(driver, settings)
    page.wait_loaded()
    dialog = page.import_character()
    assert t("characters.importersNone") in dialog.text()
    dialog.press(L.aria("a11y.characters.installNamed", tag="button", name=IMPORTER))
    dialog.wait_importers(1)
    dialog.wait_for_text(t("characters.importerYours"))
    # Theirs alone, not one of the server's add-ons.
    assert client.get("/characters/importers")["importers"][0]["scope"] == "user"

    dialog.choose(tide)
    sheet = _imported(driver, settings)
    assert sheet.name() == "Osk of the Weir"
    assert (sheet.value("Depth"), sheet.value("Breath")) == ("7", "21")
    assert sheet.value("Notes") == "Hums."

    dialog = page.open_list().import_character()
    dialog.wait_importers(1)
    dialog.press(L.aria("characters.importerRemove", tag="button", name=IMPORTER))
    dialog.wait_for_text(t("characters.importersNone"))
    assert client.get("/characters/importers")["importers"] == []


def test_an_importer_installed_for_everyone(
    clean: None, page: CharactersPage, driver: WebDriver, settings: Settings, api: ApiClient,
    temp_user: dict, as_user: Callable[..., LoginPage],
) -> None:
    dialog = page.open_list().import_character()
    dialog.press(L.aria("a11y.characters.installForEveryoneNamed", tag="button", name=IMPORTER))
    try:
        dialog.wait_importers(1)
        as_user(temp_user["username"], temp_user["password"], landing="/characters")
        page.wait_loaded()
        dialog = page.import_character()
        dialog.wait_importers(1)
        # The server's copy, so not the player's to remove.
        assert IMPORTER in dialog.text()
        assert t("characters.importerYours") not in dialog.text()
        assert not dialog.has(
            L.aria("characters.importerRemove", tag="button", name=IMPORTER)
        )
        options = Select(dialog.find(dialog.READ_AS)).options
        assert IMPORTER in [o.text for o in options]
    finally:
        api.delete(f"/addons/{IMPORTER_ID}")


def test_a_renamed_file_can_be_read_by_naming_its_importer(
    importer: None, page: CharactersPage, driver: WebDriver, settings: Settings,
    tide: pathlib.Path,
) -> None:
    renamed = tide.with_suffix(".bak")
    tide.rename(renamed)
    dialog = page.open_list().import_character()
    dialog.choose(renamed)
    assert dialog.error() == "No installed importer recognises this file"
    Select(dialog.find(dialog.READ_AS)).select_by_visible_text(IMPORTER)
    dialog.choose(renamed)
    assert _imported(driver, settings).name() == "Osk of the Weir"


def test_a_broken_file_is_refused(
    importer: None, page: CharactersPage, api: ApiClient, tmp_path: pathlib.Path
) -> None:
    broken = tmp_path / "osk.tide"
    broken.write_text('{"diver": {"name": "Osk', encoding="utf-8")
    dialog = page.open_list().import_character()
    dialog.choose(broken)
    assert dialog.error()
    assert api.get("/characters")["characters"] == []
    # Nor is a sheet left behind for a character that was never made.
    assert installed_schemas(api) == []


@pytest.mark.parametrize("name", ["not-a-character.json", "sheet.pdf"])
def test_a_file_that_holds_no_character_is_refused(
    name: str, clean: None, page: CharactersPage, api: ApiClient, tmp_path: pathlib.Path
) -> None:
    bad = tmp_path / name
    if bad.suffix == ".pdf":
        documents.pdf(bad, "Diver Sheet", form_fields=("Name", "Breath"))
    else:
        bad.write_text("this is not json", encoding="utf-8")
    dialog = page.open_list().import_character()
    dialog.choose(bad)
    assert dialog.error() == t("characters.importInvalidJson")
    assert api.get("/characters")["characters"] == []


def test_json_that_is_no_character_is_refused(
    clean: None, page: CharactersPage, tmp_path: pathlib.Path
) -> None:
    other = tmp_path / "shopping.json"
    other.write_text(json.dumps({"rope": 2}), encoding="utf-8")
    dialog = page.open_list().import_character()
    dialog.choose(other)
    assert dialog.error() == "That file names no schema"
