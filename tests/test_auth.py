"""Login, logout, and session behaviour."""
from __future__ import annotations

import pytest
import requests
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = pytest.mark.auth


def test_admin_can_log_in(login_page: LoginPage, admin_credentials: tuple[str, str]) -> None:
    login_page.wait_for_form()
    login_page.login_and_wait(*admin_credentials)
    assert login_page.has(LoginPage.NAV)


def test_wrong_password_is_rejected(
    login_page: LoginPage, admin_credentials: tuple[str, str]
) -> None:
    username, _ = admin_credentials
    login_page.wait_for_form()
    login_page.login(username, "definitely-not-the-password")

    # The app shell must never appear, and an error must be shown.
    waits.wait_for(
        login_page.driver,
        lambda d: bool(d.find_elements(*LoginPage.ERROR)),
        message="no error shown for a bad password",
    )
    assert not login_page.has(LoginPage.NAV)

    # Someone who does not exist is refused in the same words, so the form does
    # not say which names are taken.
    refusal = login_page.error_text()
    login_page.driver.refresh()
    login_page.wait_for_form()
    login_page.login("nobody-by-that-name", "definitely-not-the-password")
    assert login_page.error_text() == refusal


def test_showing_what_was_typed(login_page: LoginPage) -> None:
    login_page.type_into(LoginPage.PASSWORD, "lamp-oil")
    field = login_page.find(LoginPage.PASSWORD)
    assert field.get_attribute("type") == "password"
    login_page.click(LoginPage.REVEAL)
    assert field.get_attribute("type") == "text"
    login_page.click(LoginPage.HIDE)
    assert field.get_attribute("type") == "password"


def test_a_link_opened_while_signed_out_still_opens(
    logged_out: None,
    driver: WebDriver,
    settings: Settings,
    admin_credentials: tuple[str, str],
) -> None:
    driver.get(settings.url("/search?q=lantern"))
    page = LoginPage(driver, settings)
    page.wait_for_form()
    page.login_and_wait(*admin_credentials)
    waits.url_contains(driver, "/search?q=lantern")


def test_session_survives_a_reload(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    driver.get(settings.url("/library"))
    as_admin.wait_for_app_shell()
    driver.refresh()
    # Still authenticated after a full page load — the token was persisted.
    as_admin.wait_for_app_shell()


def test_logout_returns_to_login(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    # A picture in the page is fetched with this cookie, so it is a way in too.
    cookies = {c["name"]: c["value"] for c in driver.get_cookies()}
    picture = settings.url(f"/api/tokens/{api.get('/tokens')['tokens'][0]['id']}/file")
    assert requests.get(picture, cookies=cookies, timeout=30).status_code == 200

    SettingsPage(driver, settings).logout()
    waits.wait_for(driver, lambda d: not d.get_cookies(), message="the cookies were kept")
    # It is the session that ended, not only this browser's memory of it.
    assert requests.get(picture, cookies=cookies, timeout=30).status_code == 401
    driver.refresh()
    as_admin.wait_for_form()


def test_temp_user_can_log_in(login_page: LoginPage, temp_user: dict) -> None:
    login_page.wait_for_form()
    login_page.login_and_wait(temp_user["username"], temp_user["password"])
    assert login_page.has(LoginPage.NAV)
