"""First run: the page a server with nobody on it shows, and the admin it makes."""
from __future__ import annotations

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage, SetupPage

pytestmark = pytest.mark.auth

NAME = "keeper"
PASSWORD = "lamp-oil-and-rope"


@pytest.fixture
def fresh(launch) -> Settings:
    """A server that has never been set up."""
    return launch(empty=True).settings()


def _open(driver: WebDriver, settings: Settings) -> SetupPage:
    page = SetupPage(driver, settings)
    page.open()
    waits.visible(driver, SetupPage.USERNAME, timeout=settings.slow_timeout)
    return page


def _fill(page: SetupPage, password: str, confirm: str) -> None:
    page.type_into(SetupPage.USERNAME, NAME)
    page.type_into(SetupPage.PASSWORD, password)
    page.type_into(SetupPage.CONFIRM, confirm)
    page.click(SetupPage.SUBMIT)


def test_creating_the_first_account(fresh: Settings, driver: WebDriver) -> None:
    api = ApiClient(fresh)
    page = _open(driver, fresh)

    _fill(page, PASSWORD, PASSWORD + "!")
    waits.wait_for(driver, lambda d: page.has_text_anywhere(t("setup.passwordMismatch")))
    _fill(page, "short", "short")
    waits.wait_for(driver, lambda d: page.has_text_anywhere(t("setup.passwordTooShort", min=12)))
    assert not api.is_initialized()

    page.create_admin(NAME, PASSWORD)
    # They are signed in, and they are the admin.
    settings_page = SettingsPage(driver, fresh).open_area("overview")
    assert "people" in settings_page.areas()
    api.login(NAME, PASSWORD)
    assert [(u["username"], u["role"]) for u in api.list_users()] == [(NAME, "admin")]

    # Setting up happens once: from here on it is a login page.
    settings_page.logout()
    assert not page.is_showing()
    LoginPage(driver, fresh).login_and_wait(NAME, PASSWORD)


def test_an_empty_library_says_so(fresh: Settings, driver: WebDriver) -> None:
    page = _open(driver, fresh)
    page.create_admin(NAME, PASSWORD)
    waits.url_contains(driver, "/library")
    waits.wait_for(driver, lambda d: page.has_text(t("library.subtitle", count=0)))
