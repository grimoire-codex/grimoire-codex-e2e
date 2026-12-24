"""What is around every page: the sidebar, its dialogs, focus, and getting lost.

The phone-sized version is test_mobile.py.
"""
from __future__ import annotations

import re
import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = pytest.mark.shell

STATS = (By.CSS_SELECTOR, "[role=dialog][aria-labelledby='stats-modal-title']")
ABOUT = (By.CSS_SELECTOR, "[role=dialog][aria-labelledby='about-modal-title']")
MAIN = (By.ID, "main-content")
ANNOUNCED = (By.CSS_SELECTOR, ".app-shell > .sr-only[role=status]")


def _main_has_focus(driver: WebDriver) -> bool:
    return driver.switch_to.active_element.get_attribute("id") == "main-content"


# --------------------------------------------------------------------------
# The sidebar
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "route",
    [
        "/library",
        "/armory",
        "/maps",
        "/tokens",
        "/audio",
        "/models",
        "/search",
        "/tags",
        "/favorites",
        "/campaigns",
        "/characters",
        "/leagues",
        "/armies",
    ],
)
def test_every_link_opens_its_page(as_admin: LoginPage, driver: WebDriver, route: str) -> None:
    link = as_admin.nav_link(route)
    name = link.text
    link.click()
    waits.url_contains(driver, route)
    waits.wait_for(
        driver,
        lambda d: as_admin.nav_link(route).get_attribute("aria-current") == "page",
        message=f"the {name} link was not marked as the current page",
    )
    # The page itself came up, and the tab is named after it.
    waits.wait_for(
        driver,
        lambda d: waits.safe_text(d.find_element(*MAIN)) and name in d.title,
        message=f"{route} never rendered, or the tab is still called {driver.title!r}",
    )


def test_collapsing_the_sidebar(as_admin: LoginPage, driver: WebDriver) -> None:
    link = as_admin.nav_link("/maps")
    assert link.text == t("nav.maps")
    as_admin.click(L.aria("nav.collapseSidebar", tag="button"))
    waits.wait_for(driver, lambda d: as_admin.nav_link("/maps").text == "")
    # Icons alone, so each still has to say what it is.
    assert as_admin.nav_link("/maps").get_attribute("aria-label") == t("nav.maps")

    driver.refresh()
    expand = L.aria("nav.expandSidebar", tag="button")
    as_admin.click(expand)
    waits.wait_for(driver, lambda d: as_admin.nav_link("/maps").text == t("nav.maps"))


def test_the_statistics(as_admin: LoginPage, driver: WebDriver, api: ApiClient) -> None:
    stats = api.get("/stats")
    as_admin.click(L.button("stats.showAll"))
    dialog = waits.visible(driver, STATS)
    # The totals in it are the server's own.
    total = next(
        row.text
        for row in dialog.find_elements(By.CSS_SELECTOR, "tfoot tr")
        if row.text.startswith(t("stats.total"))
    )
    assert [int(n.replace(",", "")) for n in re.findall(r"[\d,]+", total)] == [
        stats["game_systems"],
        stats["books"],
        stats["total_pages"],
    ]
    ActionChains(driver).send_keys(Keys.ESCAPE).perform()
    waits.gone(driver, STATS)


def test_about_grimoire(as_admin: LoginPage, driver: WebDriver, api: ApiClient) -> None:
    opener = L.title("about.openAbout", tag="button")
    as_admin.click(opener)
    dialog = waits.visible(driver, ABOUT)
    waits.wait_for(
        driver, lambda d: f"v{api.get('/about')['version']}" in waits.safe_text(dialog)
    )
    waits.wait_for(
        driver,
        lambda d: any(
            heading.is_displayed()
            for heading in dialog.find_elements(*L.text("about.changelog"))
        ),
        message="what has changed was not listed",
    )
    dialog.find_element(*as_admin.CLOSE).click()
    waits.gone(driver, ABOUT)
    # Focus goes back to what opened it.
    waits.wait_for(
        driver, lambda d: d.switch_to.active_element == d.find_element(*opener)
    )


# --------------------------------------------------------------------------
# Without a mouse
# --------------------------------------------------------------------------


def test_skipping_past_the_sidebar(as_admin: LoginPage, driver: WebDriver) -> None:
    driver.execute_script("document.activeElement.blur()")
    ActionChains(driver).send_keys(Keys.TAB).perform()
    skip = driver.switch_to.active_element
    assert skip.text == t("a11y.skipToContent")
    skip.send_keys(Keys.ENTER)
    waits.wait_for(driver, _main_has_focus)


def test_a_new_page_is_announced(as_admin: LoginPage, driver: WebDriver) -> None:
    as_admin.goto_via_nav("/maps")
    waits.wait_for(
        driver,
        lambda d: t("nav.maps") in d.find_element(*ANNOUNCED).get_attribute("textContent"),
        message="the new page was not announced",
    )
    # And reading starts from it, rather than from the link just used.
    assert _main_has_focus(driver)


# --------------------------------------------------------------------------
# Where you land, and getting lost
# --------------------------------------------------------------------------


@pytest.fixture
def library_hidden(api: ApiClient, destructive: None) -> Iterator[None]:
    api.patch("/settings", json={"hide_library": True})
    yield
    api.patch("/settings", json={"hide_library": False})


def test_home_is_the_library(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> None:
    driver.get(settings.url("/campaigns"))
    as_admin.wait_for_app_shell()
    driver.get(settings.url("/"))
    waits.wait_for(driver, lambda d: as_admin.current_path == "/library")


def test_home_is_somewhere_else_when_the_library_is_hidden(
    library_hidden: None, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    driver.get(settings.url("/"))
    waits.wait_for(driver, lambda d: as_admin.current_path not in ("/", "/library"))
    link = as_admin.nav_link(as_admin.current_path)
    assert link.get_attribute("aria-current") == "page"
    assert not as_admin.has(as_admin.nav_locator("/library"))


@pytest.mark.parametrize(
    "path",
    [
        "/library/system/{}",
        "/library/book/{}",
        "/maps/{}",
        "/tokens/{}",
        "/audio/{}",
        "/models/{}",
        "/campaigns/{}/overview",
        "/characters/{}",
    ],
)
def test_something_that_does_not_exist(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, path: str
) -> None:
    driver.get(settings.url(path.format(uuid.uuid4())))
    alert = waits.visible(driver, (By.CSS_SELECTOR, "main [role=alert]"))
    assert alert.text.strip()
    # The way out is still there.
    assert as_admin.has(as_admin.NAV)


@pytest.mark.parametrize("path", ["/armies/{}", "/leagues/{}"])
def test_an_army_or_league_that_does_not_exist(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, path: str
) -> None:
    # These two say so in plain text, not in an alert like the rest.
    driver.get(settings.url(path.format(uuid.uuid4())))
    waits.wait_for(driver, lambda d: as_admin.has_text("not found"))


@pytest.mark.xfail(
    strict=True,
    reason="AppShell.tsx's routes for a signed-in user have no '*' route (the two guest "
    "blocks do), so an address the app does not know shows an empty page",
)
def test_an_address_the_app_does_not_know(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    driver.get(settings.url("/no-such-page"))
    as_admin.wait_for_app_shell()
    waits.wait_for(
        driver,
        lambda d: waits.safe_text(d.find_element(*MAIN)).strip()
        or as_admin.current_path != "/no-such-page",
        message="nothing was shown",
    )


def test_a_player_has_no_server_settings(
    temp_user: dict, as_user, driver: WebDriver, settings: Settings
) -> None:
    as_user(temp_user["username"], temp_user["password"], landing="/settings")
    page = SettingsPage(driver, settings)
    page.wait_for_area("account")
    assert tuple(page.areas()) == SettingsPage.YOUR_AREAS
