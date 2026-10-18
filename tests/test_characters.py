"""Characters (/characters and /characters/:id).

A character needs a sheet (schema) to be built on. The test server starts with
none, so the fixture installs one from the sheet catalogue through the API and
uninstalls it afterwards. Covers the no-sheet empty state, installing a sheet
from the catalogue in the sheet manager, creating a character, renaming it
with autosave across a reload, the all-values dialog, deleting from the list,
and rejecting an import that isn't JSON.
"""
from __future__ import annotations

import pathlib
import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import BasePage, LoginPage
from grimoire_e2e.pages.campaigns import accept_confirm
from grimoire_e2e.pages.library import SPINNER

pytestmark = pytest.mark.characters

PREFIX = "e2e character"
SHEET_QUERY = "Basic Fantasy"


class CharactersPage(BasePage):
    path = "/characters"
    NEW = (
        By.XPATH,
        f"//main//button[contains(., {L.xpath_string(t('characters.newCharacter'))})]",
    )
    MANAGE = (
        By.XPATH,
        f"//main//button[contains(., {L.xpath_string(t('characters.manageSheets'))})]",
    )
    # Importing opens a dialog (file, or a link through an importer add-on).
    IMPORT = (
        By.XPATH,
        f"//main//button[contains(., {L.xpath_string(t('characters.importCharacter'))})]",
    )
    IMPORT_FILE = L.aria("characters.importChooseFile", tag="input")
    NAME = (By.ID, "new-character-name")

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: self.has_text(t("characters.title")) and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
        )

    def import_file(self, path: pathlib.Path) -> None:
        waits.clickable(self.driver, self.IMPORT).click()
        # The dialog decides how to read a file from its list of importers. A
        # file chosen before that list lands is sent to the importers rather
        # than read as Grimoire's own, so wait for the list first.
        heading = L.xpath_string(t("characters.importersHeading"))
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(
                By.XPATH, f'//*[@role="dialog"]//*[contains(normalize-space(.), {heading})]'
            ),
            message="the import dialog never listed its importers",
        )
        waits.present(self.driver, self.IMPORT_FILE).send_keys(str(path))

    def card_ids(self) -> list[str]:
        return [
            (a.get_attribute("href") or "").rstrip("/").rsplit("/", 1)[-1]
            for a in self.driver.find_elements(By.CSS_SELECTOR, 'main a[href^="/characters/"]')
        ]


class CharacterSheetPage(BasePage):
    NAME = L.aria("characters.name", tag="input")

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.visible(self.driver, self.NAME, self.settings.slow_timeout)

    def name(self) -> str:
        return self.driver.find_element(*self.NAME).get_attribute("value") or ""


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _catalogue_sheet(api: ApiClient) -> dict:
    sheets = api.get("/characters/schemas/browse").get("sheets") or []
    sheet = next((s for s in sheets if SHEET_QUERY.casefold() in s["name"].casefold()), None)
    if sheet is None:
        pytest.skip(f"the sheet catalogue has no {SHEET_QUERY!r} sheet (or is unreachable)")
    return sheet


def _uninstall_all(api: ApiClient) -> None:
    for schema in api.get("/characters/schemas").get("schemas") or []:
        api.delete(f"/characters/schemas/{schema['schema_id']}")


def _delete_e2e_characters(api: ApiClient) -> None:
    for c in api.get("/characters").get("characters") or []:
        if (c.get("name") or "").startswith(PREFIX):
            api.delete(f"/characters/{c['id']}")


@pytest.fixture
def no_sheets(api: ApiClient, destructive: None) -> Iterator[None]:
    if api.get("/characters/schemas").get("schemas"):
        pytest.skip("sheets are already installed on this server")
    yield
    _delete_e2e_characters(api)
    _uninstall_all(api)


@pytest.fixture
def sheet(api: ApiClient, destructive: None) -> Iterator[dict]:
    """A sheet installed from the catalogue, removed afterwards with its characters."""
    preinstalled = {s["schema_id"] for s in api.get("/characters/schemas").get("schemas") or []}
    entry = _catalogue_sheet(api)
    api.post(f"/characters/schemas/install/{entry['id']}")
    schemas = api.get("/characters/schemas")["schemas"]
    fresh = [s for s in schemas if s["schema_id"] not in preinstalled]
    installed = fresh[0] if fresh else schemas[0]
    yield installed
    _delete_e2e_characters(api)
    if installed["schema_id"] not in preinstalled:
        api.delete(f"/characters/schemas/{installed['schema_id']}")


@pytest.fixture
def character(api: ApiClient, sheet: dict) -> dict:
    return api.post(
        "/characters",
        json={"name": f"{PREFIX} {uuid.uuid4().hex[:6]}", "schema_ref": sheet["schema_id"]},
    )


def _list(driver: WebDriver, settings: Settings) -> CharactersPage:
    page = CharactersPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------


def test_without_a_sheet_the_page_points_to_the_catalogue(
    no_sheets: None, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _list(driver, settings)
    assert page.has_text(t("characters.emptyBrowseFirst"))
    assert not driver.find_element(*CharactersPage.NEW).is_enabled()


def test_installing_a_sheet_from_the_catalogue(
    no_sheets: None, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    entry = _catalogue_sheet(api)
    page = _list(driver, settings)
    page.click(CharactersPage.MANAGE)
    page.click(L.button("characters.browseSheets"))
    search = waits.visible(driver, L.aria("characters.searchSheets", tag="input"))
    search.send_keys(entry["name"])
    row = waits.visible(
        driver,
        (
            By.XPATH,
            f"//strong[normalize-space(.)={L.xpath_string(entry['name'])}]"
            "/ancestor::*[.//button][1]",
        ),
    )
    row.find_element(*L.button("characters.install")).click()
    waits.wait_for(
        driver,
        lambda d: t("characters.installed") in waits.safe_text(row),
        timeout=settings.slow_timeout,
        message="the sheet never reported installed",
    )
    assert api.get("/characters/schemas")["schemas"]


def test_creating_a_character(
    sheet: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _list(driver, settings)
    page.click(CharactersPage.NEW)
    name = f"{PREFIX} {uuid.uuid4().hex[:6]}"
    box = waits.visible(driver, CharactersPage.NAME)
    box.send_keys(name)
    radio = driver.find_element(
        By.CSS_SELECTOR, f'input[type="radio"][value="{sheet["schema_id"]}"]'
    )
    if not radio.is_selected():
        radio.find_element(By.XPATH, "ancestor::label[1]").click()
    page.click(L.button("characters.create"))

    detail = CharacterSheetPage(driver, settings)
    waits.url_contains(driver, "/characters/")
    detail.wait_loaded()
    assert detail.name() == name


def test_renaming_saves_on_blur(
    character: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    """The name is saved when the field loses focus (sheet fields autosave on a
    debounce instead)."""
    detail = CharacterSheetPage(driver, settings)
    driver.get(settings.url(f"/characters/{character['id']}"))
    detail.wait_loaded()
    box = driver.find_element(*CharacterSheetPage.NAME)
    renamed = character["name"] + " renamed"
    box.send_keys(" renamed", Keys.TAB)
    # The API only tells the test when the save has landed; the assertion is
    # the page showing the new name after a reload.
    waits.wait_for(
        driver,
        lambda d: api.get(f"/characters/{character['id']}").get("name") == renamed,
        timeout=settings.slow_timeout,
        message="the rename was never saved",
    )
    driver.refresh()
    detail.wait_loaded()
    assert detail.name() == renamed


def test_all_values_dialog(
    character: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    detail = CharacterSheetPage(driver, settings)
    driver.get(settings.url(f"/characters/{character['id']}"))
    detail.wait_loaded()
    detail.click(L.aria("characters.allValues", tag="button"))
    dialog = waits.wait_for(
        driver, lambda d: [x for x in d.find_elements(*BasePage.DIALOG) if x.is_displayed()]
    )[0]
    dialog.find_element(*BasePage.CLOSE).click()


def test_a_character_card_opens_and_deletes(
    character: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _list(driver, settings)
    assert character["id"] in page.card_ids()
    page.click(L.aria("characters.deleteNamed", tag="button", name=character["name"]))
    accept_confirm(driver)
    waits.wait_for(driver, lambda d: character["id"] not in page.card_ids())


def test_importing_a_non_json_file_is_rejected(
    sheet: dict,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    bad = tmp_path / "not-a-character.json"
    bad.write_text("this is not json")
    page = _list(driver, settings)
    page.import_file(bad)
    waits.wait_for(driver, lambda d: page.has_text(t("characters.importInvalidJson")))
