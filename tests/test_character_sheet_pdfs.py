"""PDF character sheets on a campaign's roster.

A member can keep their sheet as a PDF rather than a character built in
Grimoire. Covers starting from a blank form in the library's Character Sheets,
filling it in on the page and finding it filled in again; the GM reading and
filling it in too; uploading one and replacing it, which asks first; a file
that is no sheet and a damaged PDF; and removing it.
"""
from __future__ import annotations

import pathlib
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import book_named, join, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.mockdata import documents
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import CampaignDetailPage, accept_confirm, dismiss_confirm
from grimoire_e2e.pages.characters import (
    PdfSheetEditor,
    SheetTemplateDialog,
    accept_alert,
    titled_dialog,
)

pytestmark = [pytest.mark.characters, pytest.mark.campaigns]

BLANK = "Diver Sheet"
SHEET_LINK = (By.CSS_SELECTOR, 'main a[href*="/sheet"]')
FILE = (By.CSS_SELECTOR, 'main input[type="file"][accept*="application/pdf"]')


@pytest.fixture
def campaign(api: ApiClient, settings: Settings, temp_user: dict) -> Iterator[dict]:
    """A Tidewrack campaign the player has joined."""
    system = book_named(api, BLANK)["game_system_id"]
    with temporary_campaign(api, "pdf sheets", game_system_id=system) as created:
        join(api, settings, created, temp_user)
        yield created


@pytest.fixture
def roster(
    campaign: dict, temp_user: dict, as_user: Callable[..., LoginPage], driver: WebDriver,
    settings: Settings,
) -> CampaignDetailPage:
    """The campaign's page, as the player."""
    return _open(as_user, temp_user["username"], temp_user["password"], campaign, driver, settings)


def _open(
    as_user, username: str, password: str, campaign: dict, driver: WebDriver, settings: Settings
) -> CampaignDetailPage:
    as_user(username, password, landing=f"/campaigns/{campaign['id']}/overview")
    page = CampaignDetailPage(driver, settings)
    page.wait_loaded(campaign["name"])
    return page


def _start_from_blank(page: CampaignDetailPage) -> PdfSheetEditor:
    page.click(L.button("members.createFromTemplate"))
    SheetTemplateDialog(page.driver).pick(BLANK)
    return PdfSheetEditor(page.driver)


def test_a_player_fills_in_a_blank_from_the_library(
    roster: CampaignDetailPage, campaign: dict, as_user: Callable[..., LoginPage],
    driver: WebDriver, settings: Settings,
) -> None:
    editor = _start_from_blank(roster)
    editor.field("Name").send_keys("Maren Kettle")
    editor.field("Breath").send_keys("14")
    editor.save()

    driver.refresh()
    roster.click(L.button("members.editSheetInApp"))
    editor = PdfSheetEditor(driver)
    assert editor.field("Name").get_attribute("value") == "Maren Kettle"
    assert editor.field("Breath").get_attribute("value") == "14"
    assert editor.field("Calling").get_attribute("value") == ""

    # The GM has the same sheet, and may write on it.
    page = _open(
        as_user, settings.admin_username, settings.admin_password, campaign, driver, settings
    )
    page.click(L.button("members.editSheetInApp"))
    editor = PdfSheetEditor(driver)
    assert editor.field("Name").get_attribute("value") == "Maren Kettle"


def test_an_uploaded_sheet_is_replaced_only_when_told_to(
    roster: CampaignDetailPage, temp_user: dict, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    first, second = tmp_path / "maren.pdf", tmp_path / "maren-level-2.pdf"
    documents.pdf(first, "Maren", form_fields=("Name",))
    documents.pdf(second, "Maren", form_fields=("Name",))
    waits.present(driver, FILE).send_keys(str(first))
    waits.wait_for(driver, lambda d: "maren.pdf" in roster.text_of(SHEET_LINK))

    name = temp_user["username"]
    roster.click(roster.member_control("a11y.campaign.replaceSheetFor", name))
    warning = titled_dialog("members.replaceSheet")
    box = waits.visible(driver, warning)
    assert t("members.replaceSheetWarning") in box.text
    box.find_element(*L.button("members.cancel")).click()
    waits.gone(driver, warning)
    assert "maren.pdf" in roster.text_of(SHEET_LINK)

    # The page asks before it opens the file picker, which a test cannot drive,
    # so the file goes straight to the box the picker fills.
    waits.present(driver, FILE).send_keys(str(second))
    waits.wait_for(driver, lambda d: "maren-level-2.pdf" in roster.text_of(SHEET_LINK))
    driver.refresh()
    waits.wait_for(driver, lambda d: "maren-level-2.pdf" in roster.text_of(SHEET_LINK))


def test_a_kind_of_file_no_sheet_comes_in_is_refused(
    roster: CampaignDetailPage, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    notes = tmp_path / "sheet.txt"
    notes.write_text("Maren, breath 14", encoding="utf-8")
    waits.present(driver, FILE).send_keys(str(notes))
    assert "Unsupported file type" in accept_alert(driver)
    assert not driver.find_elements(*SHEET_LINK)


def test_a_damaged_pdf_says_it_cannot_be_opened(
    roster: CampaignDetailPage, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    fake = tmp_path / "sheet.pdf"
    fake.write_text("not a pdf", encoding="utf-8")
    waits.present(driver, FILE).send_keys(str(fake))
    waits.visible(driver, SHEET_LINK)
    roster.click(L.button("members.editSheetInApp"))
    PdfSheetEditor(driver).wait_for_text(t("members.sheetEditError"))


def test_removing_a_sheet(
    roster: CampaignDetailPage, temp_user: dict, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    sheet = tmp_path / "maren.pdf"
    documents.pdf(sheet, "Maren", form_fields=("Name",))
    waits.present(driver, FILE).send_keys(str(sheet))
    waits.visible(driver, SHEET_LINK)

    remove = roster.member_control("a11y.campaign.removeSheetFor", temp_user["username"])
    roster.click(remove)
    dismiss_confirm(driver)
    assert driver.find_elements(*SHEET_LINK)
    roster.click(remove)
    accept_confirm(driver)
    waits.gone(driver, SHEET_LINK)
    waits.visible(driver, L.button("members.createFromTemplate"))
