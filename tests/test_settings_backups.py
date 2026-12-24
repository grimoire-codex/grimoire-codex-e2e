"""Settings > Backups: making, downloading and deleting one, the schedule, and a restore.

The backup is a zip a person is meant to be able to rely on, so it is opened, and
one is really put back: a server is stopped, its database replaced by the one in
the zip, and started again. There is no restore button; that is the documented
way (docs/restore-from-backup.md).
"""
from __future__ import annotations

import pathlib
import sqlite3
import zipfile
from datetime import datetime, timezone
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage
from grimoire_e2e.session import authenticate

pytestmark = [pytest.mark.settings, pytest.mark.admin]

CREATE = L.button("backups.list.createButton")


def _action(action: str) -> waits.Locator:
    """A row's button. Its name ends in the backup's date, so go by how it starts."""
    label = t("a11y.settingsAdmin.actionOn", action=t(f"backups.list.{action}"), name="")
    return (By.CSS_SELECTOR, f"button[aria-label^={L.css_string(label.strip())}]")


def _make_a_backup(page: SettingsPage) -> None:
    before = len(page.section("backup-list").find_elements(*_action("download")))
    page.click_within("backup-list", CREATE)
    waits.wait_for(
        page.driver,
        lambda d: len(page.section("backup-list").find_elements(*_action("download")))
        == before + 1,
        timeout=page.settings.slow_timeout,
        message="the backup never appeared in the list",
    )


@pytest.fixture
def backups(
    managed_server, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> Iterator[SettingsPage]:
    before = api.get("/backups/settings")
    yield SettingsPage(driver, settings).open_area("backups")
    api.put(
        "/backups/settings",
        json={k: v for k, v in before.items() if k.startswith("backup_")},
    )
    for item in api.get("/backups")["backups"]:
        api.delete(f"/backups/{item['id']}")


def test_making_downloading_and_deleting_a_backup(
    backups: SettingsPage, tmp_path: pathlib.Path
) -> None:
    backups.wait_for_text("backup-list", t("backups.list.empty"))
    _make_a_backup(backups)

    allow_downloads(backups.driver, tmp_path)
    backups.click_within("backup-list", _action("download"))
    archive = downloaded(backups.driver, tmp_path, "*.zip")
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        z.extract("grimoire.db", tmp_path)
    with sqlite3.connect(tmp_path / "grimoire.db") as db:
        names = [row[0] for row in db.execute("SELECT username FROM users")]
    assert backups.settings.admin_username in names

    # The overview stops warning that there is none.
    backups.open_area("overview")
    waits.wait_for(
        backups.driver, lambda d: backups.has_text(t("settings.overview.backups.kept", count=1))
    )
    assert not backups.has_text(t("settings.overview.backups.none"))

    backups.open_area("backups")
    backups.click_within("backup-list", _action("delete"))
    backups.driver.switch_to.alert.accept()
    backups.wait_for_text("backup-list", t("backups.list.empty"))


def test_scheduling_backups(backups: SettingsPage, api: ApiClient) -> None:
    daily = L.button("backups.schedule.daily")
    backups.click_within("backup-schedule", daily)
    backups.within("backup-schedule", (By.ID, "backup-time")).send_keys("0230AM")
    backups.replace_text((By.ID, "backup-retention-count"), "3")
    backups.click_within("backup-schedule", L.button("backups.schedule.save"))
    backups.wait_for_text("backup-schedule", t("backups.schedule.saved"))

    backups.driver.refresh()
    assert backups.within("backup-schedule", daily).get_attribute("aria-pressed") == "true"
    assert backups.value_of("backup-time") == "02:30"
    assert backups.value_of("backup-retention-count") == "3"


def test_only_so_many_backups_are_kept(backups: SettingsPage, api: ApiClient) -> None:
    backups.replace_text((By.ID, "backup-retention-count"), "1")
    backups.click_within("backup-schedule", L.button("backups.schedule.save"))
    backups.wait_for_text("backup-schedule", t("backups.schedule.saved"))
    _make_a_backup(backups)
    first = api.get("/backups")["backups"][0]["id"]
    # A backup is called after the second it was made in, so let that one pass.
    waits.wait_for(
        backups.driver, lambda d: datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") > first
    )
    backups.click_within("backup-list", CREATE)
    waits.wait_for(
        backups.driver,
        lambda d: [b["id"] for b in api.get("/backups")["backups"] if b["id"] == first] == []
        and len(api.get("/backups")["backups"]) == 1,
        timeout=backups.settings.slow_timeout,
        message="the older backup was not cleared away for the newer one",
    )


def test_backups_can_go_to_another_folder(
    backups: SettingsPage, tmp_path: pathlib.Path
) -> None:
    elsewhere = tmp_path / "second disk"
    elsewhere.mkdir()
    backups.replace_text((By.ID, "backup-dir"), str(elsewhere))
    backups.click_within("backup-schedule", L.button("backups.schedule.save"))
    backups.wait_for_text("backup-schedule", t("backups.schedule.saved"))
    _make_a_backup(backups)
    assert len(list(elsewhere.glob("*.zip"))) == 1


def test_putting_a_backup_back(
    launch, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    server = launch()
    settings, api = server.settings(), server.admin()
    api.wait_for_scan()
    system = next(s for s in api.list_systems() if s["name"] == "Tidewrack")
    api.update_system(system["id"], description="Before the storm.")

    authenticate(driver, settings, (settings.admin_username, settings.admin_password))
    page = SettingsPage(driver, settings).open_area("backups")
    _make_a_backup(page)
    allow_downloads(driver, tmp_path)
    page.click_within("backup-list", _action("download"))
    archive = downloaded(driver, tmp_path, "*.zip")

    api.update_system(system["id"], description="Everything was lost.")
    server.stop()
    data = server.workdir / "data"
    for leftover in ("grimoire.db-wal", "grimoire.db-shm"):
        (data / leftover).unlink(missing_ok=True)
    with zipfile.ZipFile(archive) as z:
        z.extract("grimoire.db", data)
    server.start()

    # The session was in the backup too, so the browser is still signed in.
    driver.get(settings.url(f"/library/system/{system['id']}"))
    waits.wait_for(
        driver,
        lambda d: page.has_text("Before the storm."),
        timeout=settings.slow_timeout,
        message="the description from the backup did not come back",
    )
    assert not page.has_text("Everything was lost.")
