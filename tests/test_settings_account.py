"""Settings > Account (/settings/account), as an ordinary player.

Runs as the throwaway player account, so nothing here touches the admin the
rest of the suite logs in as. Covers the display name, switching the UI
language, the reader's default view mode carrying into the reader, the
recently-opened limit, changing the password (and logging in with the new
one), and the sessions list naming this device.
"""
from __future__ import annotations

import uuid

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, ApiError, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import BookReaderPage, LibraryPage, SettingsPage

pytestmark = pytest.mark.settings


@pytest.fixture
def account(driver: WebDriver, settings: Settings, temp_user: dict, as_user) -> SettingsPage:
    as_user(temp_user["username"], temp_user["password"], landing="/settings/account")
    page = SettingsPage(driver, settings)
    page.wait_for_app_shell()
    waits.url_contains(driver, "/settings/account")
    return page


def _a_pdf(api: ApiClient) -> dict:
    book = next(
        (b for b in api.list_books(limit=200) if b.get("mime_type") == "application/pdf"
         and (b.get("page_count") or 0) >= 4),
        None,
    )
    if book is None:
        pytest.skip("no PDF of four or more pages")
    return book


def test_setting_a_display_name(account: SettingsPage) -> None:
    account.expand_group("userSettings.groups.profile")
    name = f"E2E Player {uuid.uuid4().hex[:4]}"
    box = waits.visible(account.driver, (By.ID, "display-name"))
    box.clear()
    box.send_keys(name)
    account.click(L.button("userSettings.displayName.save"))
    # The button reads "Saving…" until the request lands.
    save = L.button("userSettings.displayName.save")
    waits.wait_for(account.driver, lambda d: d.find_element(*save))

    account.driver.refresh()
    account.expand_group("userSettings.groups.profile")
    waits.wait_for(
        account.driver,
        lambda d: d.find_element(By.ID, "display-name").get_attribute("value") == name,
        message="display name did not persist",
    )


def test_switching_the_language(account: SettingsPage) -> None:
    account.expand_group("userSettings.groups.appearance")
    english = waits.safe_text(account.nav_link("/library"))
    assert english == t("nav.library")

    Select(waits.visible(account.driver, (By.ID, "language-select"))).select_by_value("de-DE")
    waits.wait_for(
        account.driver,
        lambda d: waits.safe_text(account.nav_link("/library")) != english,
        message="the sidebar did not switch language",
    )
    Select(account.driver.find_element(By.ID, "language-select")).select_by_value("en-US")
    waits.wait_for(
        account.driver, lambda d: waits.safe_text(account.nav_link("/library")) == english
    )


def test_the_default_reader_mode_applies_in_the_reader(
    account: SettingsPage, api: ApiClient
) -> None:
    book = _a_pdf(api)
    account.expand_group("userSettings.groups.reading")
    account.click(L.aria("userSettings.reader.spread", tag="button"))

    reader = BookReaderPage(account.driver, account.settings)
    reader.open_book(book["id"])
    reader.wait_for_page_render()
    # In a spread the cover stands alone, so step to page 2 to see a pair.
    reader.go_to_page(2)
    waits.wait_for(
        account.driver,
        lambda d: reader.shown_pages() == [2, 3],
        timeout=account.settings.slow_timeout,
        message=f"the reader did not open in spread mode ({reader.shown_pages()})",
    )


def test_a_recent_limit_of_zero_hides_the_recent_strip(
    account: SettingsPage, api: ApiClient
) -> None:
    book = _a_pdf(api)
    account.expand_group("userSettings.groups.reading")
    box = waits.visible(account.driver, (By.ID, "recent-limit"))
    box.clear()
    box.send_keys("0")
    box.send_keys("\t")

    reader = BookReaderPage(account.driver, account.settings)
    reader.open_book(book["id"])
    reader.wait_for_page_render()
    library = LibraryPage(account.driver, account.settings)
    library.open()
    library.wait_loaded()
    assert not library.has_recent()


def test_changing_the_password(
    account: SettingsPage, temp_user: dict, settings: Settings
) -> None:
    account.expand_group("userSettings.groups.security")
    new_password = f"e2e-new-{uuid.uuid4().hex[:8]}"
    for field_id, value in (
        ("change-password-current", temp_user["password"]),
        ("change-password-new", new_password),
        ("change-password-confirm", new_password),
    ):
        waits.visible(account.driver, (By.ID, field_id)).send_keys(value)
    account.click(L.button("userSettings.changePassword.updatePassword"))
    updated = t("userSettings.changePassword.passwordUpdated")
    waits.wait_for(account.driver, lambda d: account.has_text(updated))

    # The new password works for a fresh login; the old one no longer does.
    client = ApiClient(settings)
    client.login(temp_user["username"], new_password)
    with pytest.raises(ApiError):
        ApiClient(settings).login(temp_user["username"], temp_user["password"])


def test_mismatched_passwords_are_refused(account: SettingsPage, temp_user: dict) -> None:
    account.expand_group("userSettings.groups.security")
    current = waits.visible(account.driver, (By.ID, "change-password-current"))
    current.send_keys(temp_user["password"])
    account.driver.find_element(By.ID, "change-password-new").send_keys("abcdefgh-1")
    account.driver.find_element(By.ID, "change-password-confirm").send_keys("abcdefgh-2")
    account.click(L.button("userSettings.changePassword.updatePassword"))
    mismatch = t("userSettings.changePassword.mismatch")
    waits.wait_for(account.driver, lambda d: account.has_text(mismatch))


def test_the_sessions_list_names_this_device(account: SettingsPage) -> None:
    account.expand_group("userSettings.groups.security")
    waits.wait_for(
        account.driver,
        lambda d: account.has_text(t("userSettings.sessions.thisDevice")),
        message="the current session was not marked as this device",
    )
