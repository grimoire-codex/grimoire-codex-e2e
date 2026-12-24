"""Content packs and rulesets: the Content tab of Characters' sheet manager.

A pack is ready-made content an admin installs for the server; a ruleset is
content people edit. Covers finding, installing and uninstalling a pack, and a
player who may only look; making a ruleset, adding, changing and deleting its
entries, and picking one on a sheet; a campaign's ruleset, which its players
read and strangers never see; copying a pack into a ruleset; and importing a
document, with each answer to an entry that is there already, and exporting one.
"""
from __future__ import annotations

import json
import pathlib
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import client_for, installed_sheet, join, temporary_campaign
from grimoire_e2e.character_setup import (
    PACK,
    add_character,
    clear_characters,
    content_pack,
)
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import accept_confirm, dismiss_confirm
from grimoire_e2e.pages.characters import (
    CharacterSheetPage,
    CharactersPage,
    ContentBrowser,
    ContentTab,
    SheetManager,
    accept_alert,
)

pytestmark = pytest.mark.characters


@pytest.fixture
def diver(api: ApiClient, destructive: None) -> Iterator[str]:
    """The diver sheet for the admin, and none of the content a test leaves behind."""
    with installed_sheet(api, "diver") as schema:
        yield schema
        for ruleset in api.get("/rulesets")["rulesets"]:
            api.delete(f"/rulesets/{ruleset['id']}")
        clear_characters(api)


@pytest.fixture
def content(
    diver: str, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> ContentTab:
    """The Content tab, open, for the admin."""
    return _open_tab(driver, settings)


@pytest.fixture
def ruleset(api: ApiClient, diver: str) -> dict:
    """A ruleset for the whole server, holding one calling."""
    made = api.post("/rulesets", json={"schema_id": diver, "name": unique("house rules")})
    _add_calling(api, made, "Net Mender", "Aft")
    return made


def _open_tab(driver: WebDriver, settings: Settings) -> ContentTab:
    # The address other pages link to, which opens on this tab.
    page = CharactersPage(driver, settings).open_list("?manage=rulesets")
    return ContentTab(SheetManager(page.driver))


def _add_calling(client: ApiClient, ruleset: dict, name: str, berth: str) -> dict:
    return client.post(
        f"/rulesets/{ruleset['id']}/entries",
        json={"content_type": "calling", "data": {"name": name, "berth": berth}},
    )


def _document(*callings: tuple[str, str]) -> str:
    entries = [{"name": name, "berth": berth} for name, berth in callings]
    return json.dumps({"entries": {"calling": entries}})


def _berths(client: ApiClient, ruleset: dict) -> list[tuple[str, str]]:
    """Every calling in a ruleset, with its berth."""
    rows = client.get(f"/rulesets/{ruleset['id']}/entries")["entries"]
    full = [client.get(f"/rulesets/{ruleset['id']}/entries/{r['id']}") for r in rows]
    return sorted((e["data"]["name"], e["data"]["berth"]) for e in full)


# --------------------------------------------------------------------------
# Packs
# --------------------------------------------------------------------------


@pytest.fixture
def packs_cleared(api: ApiClient, destructive: None) -> Iterator[None]:
    yield
    for pack in api.get("/content/packs")["packs"]:
        api.delete(f"/rulesets/packs/{pack['pack_id']}")


def test_installing_a_pack_and_uninstalling_it(
    packs_cleared: None, content: ContentTab, driver: WebDriver, settings: Settings,
    api: ApiClient,
) -> None:
    content.wait_for_pack(t("contentPacks.emptyInstalled"))
    catalogue = content.browse_packs()
    catalogue.search("nothing by this name")
    catalogue.wait_for_text(t("contentPacks.noneFound"))
    catalogue.find(catalogue.SEARCH).clear()
    catalogue.search("tidewrack")
    catalogue.press(catalogue.INSTALL)
    content.wait_for_pack(PACK)

    content = _open_tab(driver, settings)
    content.wait_for_pack(PACK)
    assert t("contentPacks.entries", count=5) in content.packs_text()
    remove = L.aria("contentPacks.uninstall", tag="button", name=PACK)
    content.manager.press(remove)
    dismiss_confirm(driver)
    assert content.manager.has(remove)
    content.manager.press(remove)
    accept_confirm(driver, contains=PACK)
    content.wait_for_pack(t("contentPacks.emptyInstalled"))
    assert api.get("/content/packs")["packs"] == []


@pytest.mark.xfail(
    strict=True,
    reason="installing a pack closes the catalogue it was installed from, before it can say so: "
    "RulesetsPanel.tsx swaps the whole tab, open catalogue included, for a spinner as it reloads",
)
def test_the_pack_catalogue_stays_open_to_install_another(
    packs_cleared: None, content: ContentTab
) -> None:
    catalogue = content.browse_packs()
    catalogue.press(catalogue.INSTALL)
    content.wait_for_pack(PACK)
    catalogue.wait_for_text(t("contentPacks.installedVersion", version="1.0.0"), timeout=5)


def test_a_player_may_look_at_packs_but_not_install_them(
    temp_user: dict, as_user: Callable[..., LoginPage], driver: WebDriver, settings: Settings,
    api: ApiClient,
) -> None:
    with content_pack(api):
        as_user(temp_user["username"], temp_user["password"], landing="/characters")
        content = _open_tab(driver, settings)
        content.wait_for_pack(PACK)
        assert not content.manager.has(
            L.aria("contentPacks.uninstall", tag="button", name=PACK)
        )
        catalogue = content.browse_packs()
        catalogue.wait_for_text(t("contentPacks.adminOnly"))
        catalogue.wait_for_text(PACK)
        assert not catalogue.has(L.button("contentPacks.reinstall"))
        # And with no sheet there is nothing to make a ruleset for.
        catalogue.close()
        assert not content.manager.find(content.NEW_RULESET).is_enabled()


# --------------------------------------------------------------------------
# Rulesets
# --------------------------------------------------------------------------


def test_homebrew_is_made_changed_and_picked_on_a_sheet(
    content: ContentTab, diver: str, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    assert t("rulesets.empty") in content.manager.text()
    name = unique("homebrew")
    content.new_ruleset(name, diver)
    # It opens by itself, ready to fill.
    content.manager.wait_for_text(name)
    assert t("rulesets.noEntries") in content.manager.text()

    entry = content.new_entry("Callings")
    entry.box("Name").send_keys("Tide Clerk")
    entry.box("Berth").send_keys("Aft")
    entry.save()
    content.wait_entries(["Tide Clerk"])

    entry = content.edit_entry("Tide Clerk")
    # Everything it held is there to change, not only its name.
    assert entry.box("Berth").get_attribute("value") == "Aft"
    entry.box("Berth").clear()
    entry.box("Berth").send_keys("Fore")
    entry.save()
    waits.gone(driver, entry.ROOT)

    character = add_character(api, diver)
    sheet = CharacterSheetPage(driver, settings).open_character(character["id"])
    sheet.choose_entry("Calling")
    browser = ContentBrowser(driver, "Callings")
    browser.wait_names(["Tide Clerk"])
    assert "berth Fore" in browser.text()
    browser.add("Tide Clerk")
    waits.wait_for(driver, lambda d: sheet.chosen("Calling") == "Tide Clerk")


def test_deleting_an_entry_and_then_the_ruleset(
    ruleset: dict, content: ContentTab, driver: WebDriver
) -> None:
    waits.wait_for(
        driver,
        lambda d: t("rulesets.entryCount", count=1) in content.ruleset_text(ruleset["name"]),
    )
    content.open_ruleset(ruleset["name"])
    content.wait_entries(["Net Mender"])
    content.manager.press(content.delete_entry_button("Net Mender"))
    dismiss_confirm(driver)
    assert content.entries() == ["Net Mender"]
    content.manager.press(content.delete_entry_button("Net Mender"))
    accept_confirm(driver, contains="Net Mender")
    content.wait_entries([])

    content.manager.press(L.button("rulesets.delete"))
    accept_confirm(driver, contains=ruleset["name"])
    content.manager.wait_for_text(t("rulesets.empty"))


def test_an_entry_of_the_same_name_is_refused(ruleset: dict, content: ContentTab) -> None:
    content.open_ruleset(ruleset["name"])
    entry = content.new_entry("Callings")
    entry.box("Name").send_keys("Net Mender")
    entry.save()
    entry.wait_for_text("already has a calling")
    entry.close()
    assert content.entries() == ["Net Mender"]


def test_a_campaigns_ruleset_is_read_by_its_players_only(
    diver: str, content: ContentTab, temp_user: dict, as_user: Callable[..., LoginPage],
    driver: WebDriver, settings: Settings, api: ApiClient,
) -> None:
    name = unique("table rules")
    with temporary_campaign(api, "rulesets") as campaign:
        content = _open_tab(driver, settings)
        content.new_ruleset(name, diver, campaign)
        content.manager.press(L.aria("common.back", tag="button"))
        waits.wait_for(driver, lambda d: campaign["name"] in content.ruleset_text(name))
        made = next(r for r in api.get("/rulesets")["rulesets"] if r["name"] == name)
        _add_calling(api, made, "Quay Watch", "Fore")

        player = client_for(settings, temp_user)
        with installed_sheet(player, "diver"):
            as_user(temp_user["username"], temp_user["password"], landing="/characters")
            content = _open_tab(driver, settings)
            content.manager.wait_for_text(t("rulesets.empty"))
            assert not content.has_ruleset(name)

            join(api, settings, campaign, temp_user)
            content = _open_tab(driver, settings)
            content.open_ruleset(name)
            content.wait_entries(["Quay Watch"])
            assert t("rulesets.readOnly") in content.manager.text()
            assert not content.manager.has(content.NEW_ENTRY)
            assert not content.manager.has(content.delete_entry_button("Quay Watch"))
            assert not content.manager.has(L.button("rulesets.delete"))


def test_copying_a_pack_into_a_ruleset(
    ruleset: dict, api: ApiClient, diver: str, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    with content_pack(api):
        content = _open_tab(driver, settings)
        content.open_ruleset(ruleset["name"])
        content.manager.press(L.button("rulesets.importPack", name=PACK, count=5))
        said = accept_alert(driver)
        assert said == t(
            "rulesets.importResult", imported=5, skipped=0, renamed=0, overwritten=0
        )
        content.wait_entries(
            ["Bellwright", "Eel Singer", "Lamp Warden", "Net Mender", "Slow Heart", "Wreck Sense"]
        )
        # The copies are the ruleset's own, to change as it likes.
        assert content.edit_entry("Bellwright").box("Berth").get_attribute("value") == "Fore"


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("skip", [("Net Mender", "Aft"), ("Rope Wright", "Fore")]),
        ("rename", [("Net Mender", "Aft"), ("Net Mender", "Fore"), ("Rope Wright", "Fore")]),
        ("overwrite", [("Net Mender", "Fore"), ("Rope Wright", "Fore")]),
    ],
)
def test_importing_a_document_over_what_is_there(
    answer: str, expected: list, ruleset: dict, content: ContentTab, driver: WebDriver,
    api: ApiClient,
) -> None:
    content.manager.press(content.IMPORT_DOCUMENT)
    Select(content.manager.find((By.ID, "rs-target"))).select_by_value(ruleset["id"])
    Select(content.manager.find((By.ID, "rs-conflict"))).select_by_value(answer)
    content.manager.fill_box(
        "rs-document", _document(("Net Mender", "Fore"), ("Rope Wright", "Fore"))
    )
    content.manager.press(L.button("rulesets.import"))
    accept_alert(driver)
    count = t("rulesets.entryCount", count=len(expected))
    waits.wait_for(driver, lambda d: count in content.ruleset_text(ruleset["name"]))
    found = _berths(api, ruleset)
    # One added alongside may be given a name of its own, so compare how each starts.
    assert [berth for _, berth in found] == [berth for _, berth in expected]
    assert all(got.startswith(want) for (got, _), (want, _) in zip(found, expected))


@pytest.mark.parametrize(
    "document", ["entries: [unclosed", '{"name": "no entries"}'], ids=["unreadable", "no-entries"]
)
def test_a_document_that_is_no_ruleset_is_refused(
    document: str, ruleset: dict, content: ContentTab, api: ApiClient
) -> None:
    content.manager.press(content.IMPORT_DOCUMENT)
    Select(content.manager.find((By.ID, "rs-target"))).select_by_value(ruleset["id"])
    content.manager.fill_box("rs-document", document)
    content.manager.press(L.button("rulesets.import"))
    assert content.manager.error()
    assert _berths(api, ruleset) == [("Net Mender", "Aft")]


def test_an_exported_ruleset_can_be_imported(
    ruleset: dict, content: ContentTab, driver: WebDriver, api: ApiClient, diver: str
) -> None:
    link = L.aria("a11y.characters.exportNamed", tag="a", name=ruleset["name"])
    href = content.manager.find(link).get_attribute("href")
    document = driver.execute_async_script(
        "const done = arguments[1]; fetch(arguments[0]).then(r => r.text()).then(done, done)",
        href,
    )
    copy = api.post("/rulesets", json={"schema_id": diver, "name": unique("copy")})
    driver.refresh()
    content = ContentTab(SheetManager(driver))
    content.manager.press(content.IMPORT_DOCUMENT)
    Select(content.manager.find((By.ID, "rs-target"))).select_by_value(copy["id"])
    content.manager.fill_box("rs-document", document)
    content.manager.press(L.button("rulesets.import"))
    accept_alert(driver)
    assert _berths(api, copy) == [("Net Mender", "Aft")]


@pytest.mark.xfail(
    strict=True,
    reason="the ruleset export link (RulesetsPanel.tsx) has no download attribute and the server "
    "sends no filename, so the app is replaced by a page of raw JSON instead of saving a file",
)
def test_exporting_a_ruleset_saves_a_file(
    ruleset: dict, content: ContentTab, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    allow_downloads(driver, tmp_path / "out")
    content.manager.press(
        L.aria("a11y.characters.exportNamed", tag="a", name=ruleset["name"])
    )
    document = json.loads(downloaded(driver, tmp_path / "out", "*.json").read_text())
    [calling] = document["entries"]["calling"]
    assert (calling["name"], calling["berth"]) == ("Net Mender", "Aft")
