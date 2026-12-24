"""Settings > Library: scanning, how files and folders are read, and tidying up.

Files are really added to and taken from this worker's copy of the mock library.
The folder watcher is held off while a test is about finding files some other way,
or it could get there first; one test is about the watcher itself.
"""
from __future__ import annotations

import pathlib
import shutil
import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.mockdata import documents, media
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = [pytest.mark.settings, pytest.mark.admin]

SCAN_KEYS = (
    "library_watch_enabled",
    "library_watch_mode",
    "rescan_schedule_enabled",
    "rescan_schedule_interval",
    "rescan_schedule_hour",
    "rescan_schedule_minute",
    "rescan_schedule_weekday",
    "cleanup_on_rescan",
    "disable_folder_category_inference",
    "book_folder_media_in_galleries",
)


@pytest.fixture
def scanning(managed_server, api: ApiClient) -> Iterator[None]:
    """Settings that change how the library is scanned, put back afterwards."""
    before = api.get("/settings")
    api.patch("/settings", json={"library_watch_enabled": False})
    yield
    api.patch("/settings", json={k: before[k] for k in SCAN_KEYS})


@pytest.fixture
def new_file(managed_server, api: ApiClient) -> Iterator[pathlib.Path]:
    """Somewhere to put a book nothing else counts, cleared away with its record."""
    path = managed_server.library / "books" / "Tidewrack" / "Supplements"
    path /= f"Tide Table {uuid.uuid4().hex[:6]}.txt"
    yield path
    path.unlink(missing_ok=True)
    api.wait_for_scan()
    api.post("/maintenance/cleanup-missing")
    # Which also forgets how tags that are only on folders are written, until a scan.
    api.rescan()
    api.wait_for_scan()


@pytest.fixture
def library(
    scanning: None, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> SettingsPage:
    return SettingsPage(driver, settings).open_area("library")


def _is_known(api: ApiClient, path: pathlib.Path) -> bool:
    return path.stem in [b["title"] for b in api.list_books(limit=500)]


# --------------------------------------------------------------------------
# Scanning
# --------------------------------------------------------------------------


def test_rescanning_finds_a_new_file(
    new_file: pathlib.Path, library: SettingsPage, api: ApiClient
) -> None:
    documents.text(new_file, new_file.stem, 1)
    assert not _is_known(api, new_file)
    library.click_within("rescan", L.button("maintenance.rescan.button"))
    dialog = (By.CSS_SELECTOR, "[role=dialog][aria-labelledby='rescan-modal-title']")
    waits.visible(library.driver, dialog)
    library.click(L.button("rescan.modal.confirm"))
    waits.gone(library.driver, dialog)
    library.wait_for_text(
        "rescan", t("maintenance.rescan.complete"), timeout=library.settings.slow_timeout
    )
    assert _is_known(api, new_file)
    library.wait_for_text("rescan", t("maintenance.rescan.books", count=1))


def test_the_watcher_finds_a_new_file_by_itself(
    new_file: pathlib.Path, library: SettingsPage, api: ApiClient
) -> None:
    state = (By.CSS_SELECTOR, "[data-testid='library-watch-state']")
    waits.text_in(library.driver, state, t("maintenance.watch.state.off"))
    library.click((By.ID, "library-watch-enabled"))
    library.click_within("watch", L.button("maintenance.watch.save"))
    waits.text_in(library.driver, state, t("maintenance.watch.state.watching"))

    documents.text(new_file, new_file.stem, 1)
    waits.wait_for(
        library.driver,
        lambda d: _is_known(api, new_file),
        timeout=90,
        message="the watcher never picked the new file up",
    )


def test_scheduling_a_rescan(library: SettingsPage, api: ApiClient) -> None:
    weekly = L.button("maintenance.scheduledRescan.weekly")
    library.click_within("scheduled-rescan", weekly)
    library.click_within(
        "scheduled-rescan", L.button("maintenance.scheduledRescan.weekdays.thu")
    )
    time = library.within("scheduled-rescan", (By.ID, "rescan-time"))
    time.send_keys("0415AM")
    assert library.value_of("rescan-time") == "04:15"
    library.click((By.ID, "cleanup-on-rescan"))
    library.click_within(
        "scheduled-rescan", L.button("maintenance.scheduledRescan.saveSchedule")
    )
    library.wait_for_text("scheduled-rescan", t("maintenance.scheduledRescan.saved"))
    saved = api.get("/settings")
    assert saved["rescan_schedule_enabled"] and saved["cleanup_on_rescan"]
    assert saved["rescan_schedule_interval"] == "weekly"

    library.driver.refresh()
    assert library.within("scheduled-rescan", weekly).get_attribute("aria-pressed") == "true"
    assert library.value_of("rescan-time") == "04:15"
    # The overview says when.
    library.open_area("overview")
    waits.wait_for(
        library.driver,
        lambda d: library.has_text(t("maintenance.scheduledRescan.weekly")),
    )


# --------------------------------------------------------------------------
# Files and folders
# --------------------------------------------------------------------------


@pytest.fixture
def map_beside_books(new_file: pathlib.Path) -> Iterator[str]:
    """A map in a system's own maps folder, rather than the library's."""
    folder = new_file.parent / f"Floor Maps {uuid.uuid4().hex[:6]}"
    drawn = folder / f"Cellar {uuid.uuid4().hex[:6]}.png"
    media.map_image(drawn, 6, 8)
    yield drawn.name
    # new_file clears the record away once the file is gone.
    shutil.rmtree(folder)


def test_media_kept_beside_books_joins_the_galleries(
    map_beside_books: str, library: SettingsPage, api: ApiClient
) -> None:
    def maps() -> list[str]:
        listed = api.get("/maps", params={"limit": 500})
        rows = listed["maps"] if isinstance(listed, dict) else listed
        return [m["filename"] for m in rows]

    api.rescan()
    api.wait_for_scan()
    assert map_beside_books not in maps()
    library.set_toggle("book_folder_media_in_galleries", True)
    waits.wait_for(
        library.driver, lambda d: api.get("/settings")["book_folder_media_in_galleries"]
    )
    api.rescan()
    waits.wait_for(
        library.driver,
        lambda d: map_beside_books in maps(),
        timeout=library.settings.slow_timeout,
        message="the map beside the books never joined the others",
    )
    library.driver.refresh()
    assert library.is_on("book_folder_media_in_galleries")


def test_turning_folder_categories_off(
    new_file: pathlib.Path, library: SettingsPage, api: ApiClient
) -> None:
    library.set_toggle("disable_folder_category_inference", True)
    assert api.get("/settings")["disable_folder_category_inference"] is True
    documents.text(new_file, new_file.stem, 1)
    api.rescan()
    api.wait_for_scan()
    book = next(b for b in api.list_books(limit=500) if b["title"] == new_file.stem)
    assert book["category"] != "Supplements"


@pytest.fixture
def no_naming_rules(api: ApiClient, managed_server) -> Iterator[None]:
    before = api.get("/naming/variant-rules")["rules"]
    yield
    api.put("/naming/variant-rules", json={"rules": before})
    for rule in api.get("/naming/folders")["rules"]:
        api.delete("/naming/folders", params={"path": rule["path"]})


def test_a_naming_pattern_for_a_folder(
    no_naming_rules: None, library: SettingsPage, api: ApiClient
) -> None:
    folder = "books/Tidewrack"
    library.wait_for_text("folder-naming", t("filenameRules.folders.empty"))
    library.click_within("folder-naming", L.button("filenameRules.folders.add"))
    dialog = library.wait_for_dialog_titled("filenameRules.dialog.titleNew")
    library.click((By.CSS_SELECTOR, f"button[title='{folder}']"))
    hint = L.css_string(t("filenameRules.dialog.patternPlaceholder"))
    pattern = dialog.find_element(By.CSS_SELECTOR, f"input[placeholder={hint}]")
    pattern.send_keys("{title}")
    # The preview shows what the pattern makes of the files really there.
    waits.wait_for(library.driver, lambda d: "Nine Fathoms" in waits.safe_text(dialog))
    dialog.find_element(*L.button("filenameRules.dialog.save")).click()
    waits.wait_for(
        library.driver, lambda d: t("filenameRules.dialog.saved") in waits.safe_text(dialog)
    )
    dialog.find_element(*L.button("common.close")).click()
    waits.gone(library.driver, library.DIALOG)
    remove = L.aria("filenameRules.folders.removeLabel", tag="button", path=folder)
    library.within("folder-naming", remove)
    assert [r["path"] for r in api.get("/naming/folders")["rules"]] == [folder]

    library.click_within("folder-naming", remove)
    library.confirm()
    library.wait_for_text("folder-naming", t("filenameRules.folders.empty"))


def test_a_rule_for_naming_versions(
    no_naming_rules: None, library: SettingsPage, api: ApiClient
) -> None:
    before = len(api.get("/naming/variant-rules")["rules"])
    library.click_within("variant-rules", L.button("filenameRules.variant.add"))
    row = library.within(
        "variant-rules", L.aria("filenameRules.variant.ruleLabel", n=before + 1)
    )
    row.find_element(*L.aria("filenameRules.variant.value", tag="input")).send_keys("lowtide")
    row.find_element(*L.aria("filenameRules.variant.label", tag="input")).send_keys("Low tide")
    Select(
        row.find_element(*L.aria("filenameRules.variant.collection", tag="select"))
    ).select_by_value("map")
    library.click_within("variant-rules", L.button("filenameRules.variant.save"))
    library.wait_for_text("variant-rules", t("filenameRules.variant.saved"))
    rules = api.get("/naming/variant-rules")["rules"]
    assert len(rules) == before + 1
    assert (rules[-1]["value"], rules[-1]["label"]) == ("lowtide", "Low tide")

    library.click_within(
        "variant-rules", L.aria("filenameRules.variant.remove", tag="button", n=before + 1)
    )
    library.click_within("variant-rules", L.button("filenameRules.variant.save"))
    library.wait_for_text("variant-rules", t("filenameRules.variant.saved"))
    assert len(api.get("/naming/variant-rules")["rules"]) == before


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "section, path", [("file-manager", "/settings/files"), ("duplicates", "/settings/duplicates")]
)
def test_the_tools_open(library: SettingsPage, section: str, path: str) -> None:
    library.click_within(section, (By.CSS_SELECTOR, f"a[href='{path}']"))
    waits.url_contains(library.driver, path)


def test_clearing_records_of_files_that_have_gone(
    new_file: pathlib.Path, library: SettingsPage, api: ApiClient
) -> None:
    find = L.button("maintenance.cleanup.find")
    library.click_within("cleanup", find)
    library.wait_for_text("cleanup", t("maintenance.cleanup.allPresent"))

    documents.text(new_file, new_file.stem, 1)
    api.rescan()
    api.wait_for_scan()
    assert _is_known(api, new_file)
    new_file.unlink()

    library.click_within("cleanup", find)
    dialog = library.wait_for_dialog_titled("maintenance.cleanup.confirmTitle")
    assert t("maintenance.cleanup.books", count=1) in waits.safe_text(dialog)
    library.confirm("maintenance.cleanup.confirmButton", count=1)
    library.wait_for_text("cleanup", t("maintenance.cleanup.removed", count=1))
    assert not _is_known(api, new_file)


def test_cleanup_will_not_run_with_the_library_gone(launch, driver: WebDriver) -> None:
    """An unmounted library must not read as every file having been deleted."""
    server = launch(env={"LIBRARY_WATCH": "false"})
    settings, api = server.settings(), server.admin()
    api.wait_for_scan()
    books = len(api.list_books(limit=500))
    server.library.rename(server.workdir / "elsewhere")
    server.library.mkdir()

    from grimoire_e2e.session import authenticate

    authenticate(driver, settings, (settings.admin_username, settings.admin_password))
    page = SettingsPage(driver, settings).open_area("library")
    page.click_within("cleanup", L.button("maintenance.cleanup.find"))
    page.wait_for_text("cleanup", t("maintenance.cleanup.unavailableTitle"))
    assert not page.has(page.DIALOG)
    assert len(api.list_books(limit=500)) == books
