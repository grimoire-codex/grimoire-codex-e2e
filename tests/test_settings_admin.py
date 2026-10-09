"""The remaining admin settings tabs: Application, Metadata, Logs, and the
Authentication / Add-ons / Maintenance tabs rendering their sections.

Server-wide settings changed here (sidebar visibility, the genre list) are put
back through the API afterwards, whether or not the test passed.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = pytest.mark.settings


def _tab(driver: WebDriver, settings: Settings, tab: str) -> SettingsPage:
    page = SettingsPage(driver, settings)
    page.open_tab(tab)
    return page


# --------------------------------------------------------------------------
# Application
# --------------------------------------------------------------------------


@pytest.fixture
def restore_sidebar(api: ApiClient, destructive: None) -> Iterator[None]:
    before = {k: v for k, v in api.get("/settings").items() if k.startswith("hide_")}
    yield
    api.patch("/settings", json=before)


def test_hiding_maps_removes_them_from_the_sidebar(
    restore_sidebar: None, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _tab(driver, settings, "application")
    nav_maps = page.nav_locator("/maps")
    assert page.has(nav_maps)

    box = driver.find_element(By.ID, "hide_maps")
    if not box.is_selected():
        driver.find_element(By.CSS_SELECTOR, 'label[for="hide_maps"]').click()
    waits.gone(driver, nav_maps)

    driver.find_element(By.CSS_SELECTOR, 'label[for="hide_maps"]').click()
    waits.visible(driver, nav_maps)


# --------------------------------------------------------------------------
# Metadata
# --------------------------------------------------------------------------


@pytest.fixture
def genre_name(api: ApiClient, destructive: None) -> Iterator[str]:
    name = f"E2E Genre {uuid.uuid4().hex[:6]}"
    yield name
    for genre in api.get("/genres")["genres"]:
        if genre["name"] == name:
            api.delete(f"/genres/{genre['id']}")


def test_adding_and_removing_a_genre(
    genre_name: str, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    page = _tab(driver, settings, "metadata")
    page.expand_group("lookupSettings.genresTitle")
    box = waits.visible(driver, L.aria("lookupSettings.namePlaceholder", tag="input"))
    box.send_keys(genre_name)
    page.click(L.button("lookupSettings.add"))

    remove = L.aria_text(f"{t('common.remove')} {genre_name}", tag="button")
    waits.visible(driver, remove)
    assert any(g["name"] == genre_name for g in api.get("/genres")["genres"])

    page.click(remove)
    waits.gone(driver, remove)


# --------------------------------------------------------------------------
# Logs
# --------------------------------------------------------------------------


@pytest.fixture
def logs(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> SettingsPage:
    page = _tab(driver, settings, "logs")
    waits.wait_for(
        driver,
        lambda d: d.find_elements(By.CSS_SELECTOR, '[role="log"] [role="row"]'),
        timeout=settings.slow_timeout,
        message="no log entries rendered",
    )
    return page


def _rows(page: SettingsPage) -> list[str]:
    return [
        waits.safe_text(r)
        for r in page.driver.find_elements(By.CSS_SELECTOR, '[role="log"] [role="row"]')
    ]


def test_log_entries_are_shown(logs: SettingsPage) -> None:
    assert _rows(logs)


def test_level_buttons_filter_and_report_their_state(logs: SettingsPage) -> None:
    error = L.aria("logs.showLevelAbove", tag="button", level="error")
    logs.click(error)
    waits.wait_for(
        logs.driver,
        lambda d: d.find_element(*error).get_attribute("aria-pressed") == "true",
    )
    info = L.aria("logs.showLevelAbove", tag="button", level="info")
    assert logs.driver.find_element(*info).get_attribute("aria-pressed") == "false"


def test_searching_the_log(logs: SettingsPage) -> None:
    box = waits.visible(logs.driver, (By.ID, "logs-search"))
    box.send_keys(f"zzqx-{uuid.uuid4().hex[:6]}")
    waits.wait_for(
        logs.driver,
        lambda d: logs.has_text(t("logs.noEntriesMatch")) or not _rows(logs),
        message="a nonsense search still matched log entries",
    )


def test_pausing_and_resuming_the_live_tail(logs: SettingsPage) -> None:
    pause = L.aria("logs.pauseAriaLabel", tag="button")
    resume = L.aria("logs.resumeAriaLabel", tag="button")
    if not logs.has(pause):
        logs.click(resume)
    logs.click(pause)
    waits.visible(logs.driver, resume)
    logs.click(resume)
    waits.visible(logs.driver, pause)


# --------------------------------------------------------------------------
# Tabs that render without being driven
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tab, group_keys",
    [
        (
            "maintenance",
            [
                "maintenance.groups.scanning",
                "maintenance.groups.library",
                "maintenance.groups.metadata",
                "maintenance.groups.backups",
            ],
        ),
        ("metadata", ["lookupSettings.familiesTitle", "lookupSettings.licensesTitle"]),
    ],
)
def test_every_settings_group_opens(
    tab: str, group_keys: list[str], as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _tab(driver, settings, tab)
    for key in group_keys:
        page.expand_group(key)


def test_a_player_is_kept_to_the_account_tab(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user
) -> None:
    as_user(temp_user["username"], temp_user["password"], landing="/settings/logs")
    page = SettingsPage(driver, settings)
    page.wait_for_app_shell()
    assert not driver.find_elements(By.CSS_SELECTOR, '[role="log"]')
    assert not driver.find_elements(By.ID, "hide_maps")
