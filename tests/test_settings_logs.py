"""Settings > Logs: the server's own log, read in the browser.

Tidying the database writes one line in the name of whoever asked for it, so that
is the line these tests look for.
"""
from __future__ import annotations

import uuid

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = [pytest.mark.settings, pytest.mark.admin]

ROWS = (By.CSS_SELECTOR, "[role=log] [role=rowgroup]:not(.sr-only) [role=row]")
LINE = "Cleanup complete"


def _level(level: str) -> waits.Locator:
    return L.aria("logs.showLevelAbove", tag="button", level=level)


def _lines(page: SettingsPage) -> list[str]:
    return [waits.safe_text(r) for r in page.driver.find_elements(*ROWS)]


def _write_a_line(api: ApiClient) -> None:
    api.post("/maintenance/cleanup-missing")
    # Cleanup forgets how tags that are only on folders are written, until a scan.
    api.rescan()
    api.wait_for_scan()


@pytest.fixture
def logs(
    managed_server, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> SettingsPage:
    _write_a_line(api)
    page = SettingsPage(driver, settings).open_area("logs")
    waits.wait_for(driver, lambda d: _lines(page), message="no log entries rendered")
    return page


def test_searching_the_log(logs: SettingsPage) -> None:
    logs.type_into((By.ID, "logs-search"), LINE)
    waits.wait_for(logs.driver, lambda d: _lines(logs) and all(LINE in r for r in _lines(logs)))
    marks = logs.driver.find_elements(By.CSS_SELECTOR, "[role=log] mark")
    assert {m.text for m in marks} == {LINE}

    nonsense = f"zzqx-{uuid.uuid4().hex[:6]}"
    logs.type_into((By.ID, "logs-search"), nonsense)
    waits.wait_for(
        logs.driver, lambda d: logs.has_text(t("logs.noEntriesMatch", query=nonsense))
    )
    assert not _lines(logs)


def test_the_level_buttons_leave_out_lesser_lines(logs: SettingsPage) -> None:
    assert logs.find(_level("info")).get_attribute("aria-pressed") == "true"
    logs.type_into((By.ID, "logs-search"), LINE)
    waits.wait_for(logs.driver, lambda d: _lines(logs))
    logs.click(_level("critical"))
    # The line was written at INFO.
    waits.wait_for(logs.driver, lambda d: not _lines(logs))
    assert logs.find(_level("critical")).get_attribute("aria-pressed") == "true"
    assert logs.find(_level("info")).get_attribute("aria-pressed") == "false"
    logs.click(_level("info"))
    waits.wait_for(logs.driver, lambda d: _lines(logs))


def test_live_updates_can_be_paused(logs: SettingsPage, api: ApiClient) -> None:
    logs.type_into((By.ID, "logs-search"), LINE)
    waits.wait_for(logs.driver, lambda d: _lines(logs))
    before = len(_lines(logs))
    _write_a_line(api)
    waits.wait_for(
        logs.driver,
        lambda d: len(_lines(logs)) == before + 1,
        message="a new line never arrived by itself",
    )

    live = L.aria("a11y.settingsAdmin.liveUpdates", tag="button")
    assert logs.find(live).get_attribute("aria-pressed") == "true"
    logs.click(live)
    waits.wait_for(
        logs.driver, lambda d: logs.find(live).get_attribute("aria-pressed") == "false"
    )
    assert t("logs.pausedButton") in logs.text_of(live)
    _write_a_line(api)
    logs.click(live)
    # Resuming catches up with what was missed.
    waits.wait_for(logs.driver, lambda d: len(_lines(logs)) == before + 2)


def test_one_persons_lines(logs: SettingsPage, settings: Settings) -> None:
    logs.type_into((By.ID, "logs-search"), LINE)
    chip = L.aria("logs.filterToUser", tag="button", user=settings.admin_username)
    logs.click(chip)
    waits.url_contains(logs.driver, f"user={settings.admin_username}")
    picker = L.aria("logs.userFilterAriaLabel", tag="select")
    assert Select(logs.find(picker)).first_selected_option.text == settings.admin_username
    waits.wait_for(logs.driver, lambda d: _lines(logs))

    # The filter is in the address, so it outlives a reload.
    logs.driver.refresh()
    waits.wait_for(logs.driver, lambda d: _lines(logs))
    assert Select(logs.find(picker)).first_selected_option.text == settings.admin_username
    # What the server did on its own account is not theirs.
    assert not any("Uvicorn running" in line for line in _lines(logs))


def test_a_player_gets_no_log(
    temp_user: dict, as_user, driver: WebDriver, settings: Settings
) -> None:
    as_user(temp_user["username"], temp_user["password"], landing="/settings/logs")
    page = SettingsPage(driver, settings)
    page.wait_for_area("account")
    assert not page.has((By.CSS_SELECTOR, "[role=log]"))
    assert "logs" not in page.areas()
