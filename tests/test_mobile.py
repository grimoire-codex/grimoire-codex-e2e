"""The app at the size of a phone: the bar along the bottom and its More menu."""
from __future__ import annotations

import pytest
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = pytest.mark.mobile

MORE = L.button("nav.more")
MENU = (By.ID, "mobile-more-menu")


@pytest.fixture
def phone(driver: WebDriver) -> WebDriver:
    # Under 768 the app is a phone. Chrome's window goes no narrower than 500.
    driver.set_window_size(500, 900)
    return driver


@pytest.fixture
def page(phone: WebDriver, as_admin: LoginPage) -> LoginPage:
    return as_admin


def _open_more(page: LoginPage) -> None:
    page.click(MORE)
    waits.visible(page.driver, MENU)
    assert page.find(MORE).get_attribute("aria-expanded") == "true"


def _no_sideways_scroll(driver: WebDriver) -> bool:
    return driver.execute_script(
        "return document.documentElement.scrollWidth <= window.innerWidth"
    )


def test_the_bottom_bar(page: LoginPage, phone: WebDriver) -> None:
    bar = page.find(page.NAV)
    assert not page.has(SettingsPage.SIDEBAR)
    # Along the bottom edge, all of it on screen.
    assert bar.rect["y"] + bar.rect["height"] == phone.execute_script(
        "return window.innerHeight"
    )
    for route in ("/search", "/favorites", "/campaigns", "/library"):
        page.nav_link(route).click()
        waits.url_contains(phone, route)
        waits.wait_for(phone, lambda d: d.find_element(By.ID, "main-content").text)
        assert _no_sideways_scroll(phone), f"{route} is wider than the screen"


@pytest.mark.parametrize(
    "route", ["/maps", "/tokens", "/audio", "/models", "/characters", "/tags", "/settings"]
)
def test_the_rest_is_under_more(page: LoginPage, phone: WebDriver, route: str) -> None:
    _open_more(page)
    page.click((By.CSS_SELECTOR, f"#mobile-more-menu a[href='{route}']"))
    waits.url_contains(phone, route)
    # Choosing something puts the menu away.
    waits.gone(phone, MENU)
    waits.wait_for(phone, lambda d: d.find_element(By.ID, "main-content").text)
    assert _no_sideways_scroll(phone), f"{route} is wider than the screen"


def test_escape_closes_the_menu(page: LoginPage, phone: WebDriver) -> None:
    _open_more(page)
    ActionChains(phone).send_keys(Keys.ESCAPE).perform()
    waits.gone(phone, MENU)
    assert phone.switch_to.active_element == page.find(MORE)
    assert page.find(MORE).get_attribute("aria-expanded") == "false"


def test_logging_out_from_the_menu(page: LoginPage, phone: WebDriver) -> None:
    _open_more(page)
    phone.find_element(*MENU).find_element(*L.button("nav.logOut")).click()
    page.wait_for_form()


def test_settings_are_chosen_from_a_list(
    page: LoginPage, phone: WebDriver, settings: Settings
) -> None:
    settings_page = SettingsPage(phone, settings).open_area("account")
    picker = (By.CSS_SELECTOR, ".settings-nav-select select")
    Select(waits.visible(phone, picker)).select_by_visible_text(
        t("settings.areas.preferences.title")
    )
    settings_page.wait_for_area("preferences")


def test_turning_the_phone_into_a_desktop(page: LoginPage, phone: WebDriver) -> None:
    phone.set_window_size(1200, 900)
    waits.visible(phone, SettingsPage.SIDEBAR)
    waits.gone(phone, MORE)
