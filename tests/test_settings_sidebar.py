"""Settings > Sidebar: which sections and stats the sidebar shows to everyone.

Hiding a section is checked both in the admin's own sidebar, which follows at
once, and in a player's.
"""
from __future__ import annotations

from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = [pytest.mark.settings, pytest.mark.admin]

SECTIONS = (
    "library",
    "armory",
    "maps",
    "tokens",
    "audio",
    "models",
    "campaigns",
    "armies",
    "leagues",
)


@pytest.fixture
def sidebar(
    api: ApiClient, destructive: None, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> Iterator[SettingsPage]:
    before = {
        k: v
        for k, v in api.get("/settings").items()
        if k.startswith("hide_") or k == "sidebar_stats"
    }
    yield SettingsPage(driver, settings).open_area("sidebar")
    api.patch("/settings", json=before)


def test_hiding_and_showing_each_section(sidebar: SettingsPage) -> None:
    for name in SECTIONS:
        link = sidebar.nav_locator(f"/{name}")
        waits.visible(sidebar.driver, link)
        sidebar.set_toggle(f"hide_{name}", True)
        waits.gone(sidebar.driver, link)
        sidebar.set_toggle(f"hide_{name}", False)
        waits.visible(sidebar.driver, link)


def test_a_hidden_section_is_hidden_from_players(
    temp_user: dict, sidebar: SettingsPage, as_user
) -> None:
    sidebar.set_toggle("hide_maps", True)
    page = as_user(temp_user["username"], temp_user["password"])
    assert not page.has(page.nav_locator("/maps"))
    assert page.has(page.nav_locator("/tokens"))


def test_the_start_page_moves_when_the_library_is_hidden(
    temp_user: dict, sidebar: SettingsPage, as_user, settings: Settings
) -> None:
    page = as_user(temp_user["username"], temp_user["password"], landing="/")
    waits.url_contains(page.driver, "/library")

    as_user(settings.admin_username, settings.admin_password, "/settings/sidebar")
    sidebar.set_toggle("hide_library", True)
    page = as_user(temp_user["username"], temp_user["password"], landing="/")
    waits.wait_for(
        page.driver,
        lambda d: page.current_path not in ("/", "") and "/library" not in page.current_path,
        message="the hidden library is still the start page",
    )


def test_the_default_sidebar_stats(
    temp_user: dict, sidebar: SettingsPage, as_user, api: ApiClient
) -> None:
    label = t("stats.modelVariants")
    aside = sidebar.SIDEBAR
    choice = (
        By.XPATH,
        f"//section[@id='sidebar-stats']//label[normalize-space(.)={L.xpath_string(label)}]/input",
    )
    assert label not in sidebar.text_of(aside)
    sidebar.click(choice)
    sidebar.click_within("sidebar-stats", L.button("stats.save"))
    sidebar.wait_for_text("sidebar-stats", t("stats.saved"))
    waits.text_in(sidebar.driver, aside, label)

    page = as_user(temp_user["username"], temp_user["password"])
    waits.text_in(page.driver, aside, label)
