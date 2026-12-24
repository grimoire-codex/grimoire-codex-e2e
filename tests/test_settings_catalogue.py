"""Settings > Metadata: the lists the editors offer, sidecar files, and the Codex.

Each lookup list is added to and removed from, and one entry is removed while a
system still uses it. Sidecars are really written into the mock library and
cleaned up. GrimoireCodexDB is the mock one the server is started against.
"""
from __future__ import annotations

import pathlib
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
from grimoire_e2e.mocks import MockServices
from grimoire_e2e.pages import LoginPage, SettingsPage, SystemDetailPage

pytestmark = [pytest.mark.settings, pytest.mark.admin]

ADD = L.button("lookupSettings.add")


@pytest.fixture
def catalogue(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> SettingsPage:
    return SettingsPage(driver, settings).open_area("catalogue")


#: Section id, the i18n key naming its field, and where the API keeps the list.
LISTS = {
    "genres": ("namePlaceholder", "/genres", "genres"),
    "system-families": ("namePlaceholder", "/system-families", "families"),
    "parent-systems": ("parentSystemPlaceholder", "/parent-systems", "parent_systems"),
    "licenses": ("licensePlaceholder", "/licenses", "licenses"),
    "dice-materials": ("diceNamePlaceholder", "/dice-materials", "dice_materials"),
}


def _names(api: ApiClient, section: str) -> dict[str, str]:
    _, path, key = LISTS[section]
    return {row["name"]: row["id"] for row in api.get(path)[key]}


@pytest.fixture
def entry(api: ApiClient, destructive: None) -> Iterator[str]:
    name = f"E2E {uuid.uuid4().hex[:6]}"
    yield name
    for section, (_, path, _key) in LISTS.items():
        if name in _names(api, section):
            api.delete(f"{path}/{_names(api, section)[name]}?force=true")


def _remove(name: str) -> waits.Locator:
    return L.aria_text(f"{t('common.remove')} {name}", tag="button")


def _add(page: SettingsPage, section: str, name: str) -> None:
    field = L.aria(f"lookupSettings.{LISTS[section][0]}", tag="input")
    page.within(section, field).send_keys(name)
    page.click_within(section, ADD)


@pytest.mark.parametrize("section", LISTS)
def test_adding_to_and_removing_from_a_list(
    section: str, entry: str, catalogue: SettingsPage, api: ApiClient
) -> None:
    catalogue.expand(section)
    _add(catalogue, section, entry)
    catalogue.within(section, _remove(entry))
    assert entry in _names(api, section)

    # The same name twice is refused, and says so.
    _add(catalogue, section, entry)
    catalogue.within(section, (By.CSS_SELECTOR, "[role=alert]"))
    assert len(catalogue.section(section).find_elements(*_remove(entry))) == 1

    catalogue.click_within(section, _remove(entry))
    catalogue.gone_within(section, _remove(entry))
    assert entry not in _names(api, section)


def test_a_genre_under_another_genre(
    entry: str, catalogue: SettingsPage, api: ApiClient
) -> None:
    catalogue.expand("genres")
    parent = Select(
        catalogue.within("genres", L.aria("lookupSettings.parentLabel", tag="select"))
    )
    parent.select_by_index(1)
    chosen = parent.first_selected_option.get_attribute("value")
    _add(catalogue, "genres", entry)
    catalogue.within("genres", _remove(entry))
    made = next(g for g in api.get("/genres")["genres"] if g["name"] == entry)
    assert made["parent_id"] == chosen


def test_a_licence_a_system_uses_is_only_removed_when_you_insist(
    managed_server, entry: str, catalogue: SettingsPage, api: ApiClient, driver: WebDriver
) -> None:
    system = next(s for s in api.list_systems() if s["name"] == "Moth & Marrow")
    catalogue.expand("licenses")
    _add(catalogue, "licenses", entry)
    catalogue.within("licenses", _remove(entry))

    # What is added here is what the system editor offers.
    page = SystemDetailPage(driver, catalogue.settings)
    page.open_system(system["id"])
    page.wait_loaded("Moth & Marrow")
    page.click(page.EDIT)
    # The suggestions are the browser's own list, so read them rather than click.
    page.field("system-license")
    waits.wait_for(
        driver,
        lambda d: entry
        in [
            o.get_attribute("value")
            for o in d.find_elements(By.CSS_SELECTOR, "#system-license-options option")
        ],
        message="the new licence was not suggested",
    )
    page.set_field("system-license", entry)
    page.save_editor()
    waits.wait_for(
        driver, lambda d: api.get_system(system["id"]).get("license") == entry
    )

    try:
        catalogue.open_area("catalogue")
        catalogue.expand("licenses")
        catalogue.click_within("licenses", _remove(entry))
        dialog = catalogue.wait_for_dialog_titled("lookupSettings.removeTitle", name=entry)
        assert t("lookupSettings.inUseWarning", name=entry, count=1) in waits.safe_text(dialog)
        catalogue.confirm("common.cancel")
        assert entry in _names(api, "licenses")

        catalogue.click_within("licenses", _remove(entry))
        catalogue.wait_for_dialog_titled("lookupSettings.removeTitle", name=entry)
        catalogue.confirm("lookupSettings.confirmRemove")
        catalogue.gone_within("licenses", _remove(entry))
        assert entry not in _names(api, "licenses")
    finally:
        api.update_system(system["id"], license="")
        # Saving the form also pins the cover it was showing.
        managed_server.put_back("game_systems", system["id"], cover_book_id=None)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="The warning says removing an entry in use detaches it from what uses it, but "
    "delete_license (backend/routers/lookups/core.py:230) only drops the list entry and "
    "the system keeps the name. The other lists are removed the same way",
)
def test_removing_a_licence_in_use_detaches_it(
    entry: str, catalogue: SettingsPage, api: ApiClient
) -> None:
    system = next(s for s in api.list_systems() if s["name"] == "Moth & Marrow")
    catalogue.expand("licenses")
    _add(catalogue, "licenses", entry)
    catalogue.within("licenses", _remove(entry))
    api.update_system(system["id"], license=entry)
    try:
        catalogue.click_within("licenses", _remove(entry))
        catalogue.wait_for_dialog_titled("lookupSettings.removeTitle", name=entry)
        catalogue.confirm("lookupSettings.confirmRemove")
        catalogue.gone_within("licenses", _remove(entry))
        assert not api.get_system(system["id"]).get("license")
    finally:
        api.update_system(system["id"], license="")


# --------------------------------------------------------------------------
# Sidecar files
# --------------------------------------------------------------------------


@pytest.fixture
def no_sidecars(managed_server, api: ApiClient) -> Iterator[pathlib.Path]:
    """The library, tidied of any sidecar the test had written."""
    before = api.get("/maintenance/sidecars/settings")
    yield managed_server.library
    api.put("/maintenance/sidecars/settings", json=before)
    for written in managed_server.library.rglob("*.grimoire.json"):
        written.unlink()


def test_writing_sidecar_files(
    no_sidecars: pathlib.Path, catalogue: SettingsPage, api: ApiClient
) -> None:
    export = L.button("maintenance.sidecars.export")
    catalogue.expand("sidecar-files")
    # Nothing to write until a format is chosen and saved.
    assert not catalogue.within("sidecars", export).is_enabled()

    catalogue.click((By.ID, "sidecar-format-json"))
    catalogue.click_within("sidecars", L.button("maintenance.sidecars.save"))
    catalogue.wait_for_text("sidecars", t("maintenance.sidecars.saved"))
    assert not list(no_sidecars.rglob("*.grimoire.json"))

    catalogue.click_within("sidecars", export)
    waits.wait_for(
        catalogue.driver,
        lambda d: list(no_sidecars.rglob("*.grimoire.json")),
        timeout=catalogue.settings.slow_timeout,
        message="no sidecar was written",
    )
    core = no_sidecars / "books" / "Tidewrack" / "Core"
    catalogue.within("sidecars", export, timeout=catalogue.settings.slow_timeout)
    assert [p.name for p in core.glob("*.grimoire.json")]
    written = len(list(no_sidecars.rglob("*.grimoire.json")))
    catalogue.wait_for_text("sidecars", t("maintenance.sidecars.written", count=written))

    catalogue.driver.refresh()
    catalogue.section("sidecar-files")
    assert catalogue.is_on("sidecar-format-json")


# --------------------------------------------------------------------------
# GrimoireCodexDB
# --------------------------------------------------------------------------


def test_the_codex_connection(
    managed_server, catalogue: SettingsPage, mocks: MockServices, api: ApiClient
) -> None:
    address = waits.visible(catalogue.driver, (By.ID, "codex-url"))
    # Pinned by the server's configuration, which the page says.
    assert address.get_attribute("value") == mocks.url("/codex")
    assert not address.is_enabled()
    assert t("codex.settings.lockedBy", name="GRIMOIRE_CODEX_DB_URL") in catalogue.section_text(
        "codex"
    )
    seen = len(mocks.received("/codex"))
    catalogue.click_within("codex", L.button("codex.settings.test"))
    waits.wait_for(
        catalogue.driver,
        lambda d: t("codex.settings.connectedAs", name="e2e-librarian", role="editor")
        in catalogue.section_text("codex"),
        message="the connection was never confirmed",
    )
    assert len(mocks.received("/codex")) > seen


def test_choosing_whether_file_hashes_are_sent(
    catalogue: SettingsPage, api: ApiClient, destructive: None
) -> None:
    before = api.get("/codex/settings")["send_hashes"]
    try:
        catalogue.set_toggle("codex-send-hashes", not before)
        catalogue.driver.refresh()
        waits.visible(catalogue.driver, (By.ID, "codex-send-hashes"))
        assert catalogue.is_on("codex-send-hashes") is not before
    finally:
        api.put("/codex/settings", json={"send_hashes": before})
