"""Editing a game system: its form, its cover, and where its details come from.

Covers the metadata form (every kind of field, and that a rescan leaves what
was typed alone), the cover (one of the system's books, a file, a picture from
the library, taking it off again), fetching details from an installed scraper
and from GrimoireCodexDB, sending a new system and a correction back to it,
marking a system explicit, restricting it to GMs or to admins, deleting an
empty one, and what a GM and a player are offered. The compendium links in the
same form are in test_compendium.py.
"""
from __future__ import annotations

import pathlib
import shutil
from typing import Iterator

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.api import ApiError
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import scan, temporary_system, unique
from grimoire_e2e.mockdata import media
from grimoire_e2e.mocks import MockServices
from grimoire_e2e.pages import LibraryPage, LoginPage
from grimoire_e2e.pages.bulk_edit import SystemBulkEditDialog
from grimoire_e2e.pages.system_editor import SystemEditor
from grimoire_e2e.server import GrimoireServer

pytestmark = pytest.mark.system

CODEX = "grimoire-codex"
SCRAPER = "wreck-registry"


@pytest.fixture
def system(api: ApiClient, managed_server: GrimoireServer, destructive: None) -> Iterator[dict]:
    """A game system of the test's own, with nothing filled in."""
    with temporary_system(api, managed_server, unique("system")) as made:
        yield api.get_system(made["id"])


@pytest.fixture
def editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, system: dict
) -> SystemEditor:
    """The editor of that system, open."""
    return SystemEditor(driver, settings).open_editor(system)


# --------------------------------------------------------------------------
# The form
# --------------------------------------------------------------------------


def test_every_kind_of_detail_can_be_filled_in(
    editor: SystemEditor, api: ApiClient, system: dict
) -> None:
    editor.set_field("system-field-description", "Bell divers of the drowned city.")
    editor.set_field("system-field-year", "2019")
    editor.set_field("system-edition", "Second")
    editor.set_field("system-license", "Tide Licence 2")
    editor.set_field("system-family", "Lantern Engine")
    # Publishers and links start with one empty row.
    editor.set_field("publisher-name-0", "Eel & Daughter")
    editor.set_field("publisher-url-0", "https://eel.e2e.test/")
    editor.add_row("systemEditor.addPublisher")
    editor.set_field("publisher-name-1", "Second Bell")
    editor.set_field("system-url-label-0", "Shop")
    editor.set_field("system-url-url-0", "https://shop.e2e.test/divers")
    editor.add_chip(SystemEditor.GENRE_INPUT, "Cosmic Horror")
    editor.add_chip(SystemEditor.TAG_INPUT, "bell lore")
    editor.save()

    # The header shows it at once, and again from the server after a reload.
    for reload in (False, True):
        if reload:
            editor.driver.refresh()
            editor.wait_loaded(system["name"])
        for shown in (
            "Bell divers of the drowned city.",
            "Eel & Daughter",
            "Second Bell",
            "Cosmic Horror",
            "2019",
            "Tide Licence 2",
            "Lantern Engine",
        ):
            assert editor.has_text(shown), (shown, reload)
        publisher = editor.driver.find_element(
            By.CSS_SELECTOR, 'main a[href="https://eel.e2e.test/"]'
        )
        assert "Eel & Daughter" in publisher.text

    saved = api.get_system(system["id"])
    assert saved["edition"] == "Second"
    assert [(u["label"], u["url"]) for u in saved["urls"]] == [
        ("Shop", "https://shop.e2e.test/divers")
    ]
    assert [tag.lower() for tag in saved["tags"]] == ["bell lore"]


def test_leaving_the_form_without_saving_changes_nothing(
    editor: SystemEditor, api: ApiClient, system: dict
) -> None:
    editor.set_field("system-field-description", "Never saved.")
    editor.click(SystemEditor.DONE_EDITING)
    waits.gone(editor.driver, SystemEditor.TITLE)
    assert not editor.has_text("Never saved.")
    assert not api.get_system(system["id"])["description"]


def test_a_new_name_is_kept_by_a_rescan(
    editor: SystemEditor, api: ApiClient, system: dict
) -> None:
    renamed = unique("renamed")
    editor.set_field("system-field-name", renamed)
    editor.set_field("system-field-description", "Typed by hand.")
    editor.save()
    editor.wait_loaded(renamed)

    # Even one told to read every file's metadata again.
    scan(api, system["scope_path"], metadata_mode="replace")
    editor.driver.refresh()
    editor.wait_loaded(renamed)
    assert editor.has_text("Typed by hand.")

    library = LibraryPage(editor.driver, editor.settings)
    library.open()
    library.wait_loaded()
    assert system["id"] in library.grid_ids()
    assert renamed in library.grid_names()


def test_the_name_of_an_edition_says_where_it_comes_from(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    managed_server: GrimoireServer,
) -> None:
    """A collection's systems are named after their folders until somebody renames them."""
    child = next(
        s
        for s in api.list_systems(include_children=True)
        if s["name"] == "Emberfall 1st Edition"
    )
    editor = SystemEditor(driver, settings).open_editor(child)
    assert editor.has_text(t("systemEditor.nameDerivedHint"))
    try:
        editor.set_field("system-field-name", "Emberfall Classic")
        editor.save()
        editor.wait_loaded("Emberfall Classic")
        editor.click(SystemEditor.EDIT)
        waits.visible(driver, SystemEditor.TITLE)
        assert editor.has_text(t("systemEditor.nameCustomHint"))
    finally:
        managed_server.put_back(
            "game_systems",
            child["id"],
            name=child["name"],
            name_is_custom=0,
            # Saving the form also pins the cover it was showing.
            cover_book_id=None,
        )


# --------------------------------------------------------------------------
# The cover
# --------------------------------------------------------------------------


BESTIARY = "Bestiary of the Shelf"
#: Under the covers, naming the chosen one beside the button that clears it.
SELECTED = (
    By.XPATH,
    "//div[button]"
    f"[starts-with(normalize-space(.), '{t('systemEditor.selected', title=BESTIARY)}')]",
)


@pytest.fixture
def tidewrack(api: ApiClient, managed_server: GrimoireServer) -> Iterator[dict]:
    """Tidewrack, whose books have covers. Loses any cover chosen for it."""
    system = next(s for s in api.list_systems() if s["name"] == "Tidewrack")
    yield system
    managed_server.put_back("game_systems", system["id"], cover_book_id=None)


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason="A system's own editor never offers its books as covers: the page loads the system"
    " with include_books=false (useShelf.ts), so SystemEditor gives CoverPicker an empty list"
    " and it draws nothing. The bulk editor, which fetches the books, does offer them.",
)
def test_the_editor_offers_the_systems_books_as_covers(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, tidewrack: dict
) -> None:
    editor = SystemEditor(driver, settings).open_editor(tidewrack)
    waits.visible(driver, SystemEditor.book_cover(BESTIARY))
    editor.click(SystemEditor.book_cover(BESTIARY))
    waits.visible(driver, SELECTED)


def test_one_of_its_books_can_be_the_cover(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    tidewrack: dict,
) -> None:
    """Chosen in the bulk editor, which one selected system is enough to open."""
    book = next(
        b
        for b in api.list_books(system_id=tidewrack["id"], limit=500)
        if b["title"] == BESTIARY
    )
    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()

    def cover_src() -> str:
        cover = library.card(tidewrack["id"]).find_element(By.CSS_SELECTOR, 'img[src*="/api/"]')
        return cover.get_attribute("src") or ""

    assert book["id"] not in cover_src()
    bar = library.bar.enter_select_mode()
    library.toggle_card("Tidewrack")
    bar.wait_for_count(1)
    bar.open_bulk_edit()
    dialog = SystemBulkEditDialog(driver)
    dialog.wait_showing("Tidewrack")
    waits.clickable(driver, SystemEditor.book_cover(BESTIARY)).click()
    waits.visible(driver, SELECTED)
    dialog.save()

    library.open()
    library.wait_loaded()
    waits.wait_for(
        driver,
        lambda d: book["id"] in cover_src(),
        message="the library card never showed the chosen cover",
    )


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason="A chosen cover cannot be cleared again: the form sends cover_book_id null, and"
    " update_system and bulk_update_systems (routers/systems/core.py) drop every null with"
    " model_dump(exclude_none=True), so the save succeeds and changes nothing.",
)
def test_a_chosen_cover_can_be_cleared(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    tidewrack: dict,
) -> None:
    books = api.list_books(system_id=tidewrack["id"], limit=500)
    chosen = next(b["id"] for b in books if b["title"] == BESTIARY)
    api.update_system(tidewrack["id"], cover_book_id=chosen)
    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()
    bar = library.bar.enter_select_mode()
    library.toggle_card("Tidewrack")
    bar.wait_for_count(1)
    bar.open_bulk_edit()
    dialog = SystemBulkEditDialog(driver)
    dialog.wait_showing("Tidewrack")
    # Pressing the chosen cover again is how it is let go.
    waits.visible(driver, SELECTED)
    waits.clickable(driver, SystemEditor.book_cover(BESTIARY)).click()
    waits.gone(driver, SELECTED)
    dialog.save()
    waits.wait_for(
        driver,
        lambda d: api.get_system(tidewrack["id"])["cover_book_id"] != chosen,
        message="the cover is still the one that was cleared",
    )


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason="A year cannot be taken off again: the form sends null for an empty year, which"
    " update_system (routers/systems/core.py) drops with model_dump(exclude_none=True).",
)
def test_a_year_can_be_taken_off_again(editor: SystemEditor, api: ApiClient, system: dict) -> None:
    editor.set_field("system-field-year", "2019")
    editor.save()
    assert api.get_system(system["id"])["year"] == 2019
    editor.open_editor(system)
    editor.set_field("system-field-year", "")
    editor.save()
    waits.wait_for(
        editor.driver,
        lambda d: api.get_system(system["id"])["year"] is None,
        message="the year is still there",
    )


def test_uploading_and_removing_a_cover(
    editor: SystemEditor, api: ApiClient, system: dict, tmp_path: pathlib.Path
) -> None:
    assert not api.get_system(system["id"])["has_cover"]
    image = tmp_path / "harbour-cover.png"
    media.cover(image)
    picker = editor.choose_image()
    picker.upload(image)
    picker.save()

    # Saved on its own: the form's Save is never pressed.
    waits.wait_for(editor.driver, lambda d: api.get_system(system["id"])["has_cover"])
    editor.open_editor(system)
    preview = waits.visible(editor.driver, SystemEditor.COVER_PREVIEW)
    waits.wait_for(
        editor.driver,
        lambda d: d.execute_script("return arguments[0].naturalWidth > 0", preview),
        message="the uploaded cover never loaded",
    )

    waits.visible(editor.driver, SystemEditor.COVER_REPLACE)
    editor.click(SystemEditor.COVER_REMOVE)
    waits.visible(editor.driver, SystemEditor.COVER_CHOOSE)
    waits.gone(editor.driver, SystemEditor.COVER_PREVIEW)
    assert not api.get_system(system["id"])["has_cover"]


def test_a_cover_can_come_from_a_picture_in_the_library(
    editor: SystemEditor, api: ApiClient, system: dict
) -> None:
    token = api.get("/tokens", params={"per_page": 1})["tokens"][0]
    picker = editor.choose_image()
    picker.open_tab("token")
    picker.search(token["filename"].rsplit(".", 1)[0])
    picker.pick(token["filename"])
    picker.save()
    waits.visible(editor.driver, SystemEditor.COVER_PREVIEW)
    assert api.get_system(system["id"])["has_cover"]


# --------------------------------------------------------------------------
# Fetching details
# --------------------------------------------------------------------------


@pytest.fixture
def scraper(api: ApiClient, destructive: None) -> Iterator[None]:
    """The wreck registry, a scraper from the mock add-on catalogue, installed."""
    api.post(f"/addons/{SCRAPER}/install", json={"approve_script": False})
    yield
    api.delete(f"/addons/{SCRAPER}")


def test_fetching_from_a_scraper_takes_only_the_fields_chosen(
    scraper: None, editor: SystemEditor, api: ApiClient, system: dict
) -> None:
    dialog = editor.fetch_metadata()
    assert dialog.sources()[SCRAPER] == "Wreck Registry"
    dialog.search_source(SCRAPER, "Tidewrack")
    dialog.choose("Tidewrack (2021)")

    dialog.choose_only("description", "publishers")
    assert "Data from the Wreck Registry" in dialog.text()
    dialog.apply(2)

    # Applying saves, without the form's own Save.
    waits.gone(editor.driver, SystemEditor.TITLE)
    tagline = "Salvage divers and the city below, from the Wreck Registry."
    assert editor.has_text(tagline)
    editor.driver.refresh()
    editor.wait_loaded(system["name"])
    assert editor.has_text(tagline)
    saved = api.get_system(system["id"])
    assert [p["name"] for p in saved["publishers"]] == ["Hollow Lantern Press"]
    assert not saved["year"]
    assert not saved["genres"]


def test_a_search_no_source_can_answer(scraper: None, editor: SystemEditor) -> None:
    dialog = editor.fetch_metadata()
    dialog.search_source(SCRAPER, "zzqxv")
    waits.wait_for(
        editor.driver,
        lambda d: t("metadataFetch.noMatches") in dialog.text(),
        message="the dialog never said nothing matched",
    )


@pytest.fixture
def codex(mocks: MockServices, destructive: None) -> Iterator[MockServices]:
    """GrimoireCodexDB as the suite starts it, and put back that way."""
    mocks.codex.reset()
    yield mocks
    mocks.codex.reset()


def test_fetching_from_the_codex_links_the_system(
    codex: MockServices, editor: SystemEditor, api: ApiClient, system: dict
) -> None:
    panel = editor.codex_panel(system["id"])
    panel.wait_for_text("codex.panel.notLinked")

    dialog = editor.fetch_metadata()
    dialog.search_source(CODEX, "Tidewrack")
    dialog.choose("Tidewrack")
    dialog.field_box("description")
    selected = [
        box
        for box in dialog.root.find_elements(By.CSS_SELECTOR, 'input[type="checkbox"]')
        if box.is_selected()
    ]
    dialog.apply(len(selected))

    waits.gone(editor.driver, SystemEditor.TITLE)
    editor.open_editor(system)
    panel.wait_for_text("codex.panel.linked")
    assert editor.has_text("Salvage divers and the city below, from GrimoireCodexDB.")
    assert api.get_system(system["id"])["codex_id"] == "sy_tidewrack"

    # Unlinking keeps the details and forgets only where they came from.
    panel.click("codex.panel.unlink")
    panel.wait_for_text("codex.panel.notLinked")
    saved = api.get_system(system["id"])
    assert not saved["codex_id"]
    assert "GrimoireCodexDB" in saved["description"]


# --------------------------------------------------------------------------
# Sending to GrimoireCodexDB
# --------------------------------------------------------------------------


def test_adding_a_system_to_the_codex(
    codex: MockServices,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    system: dict,
) -> None:
    api.update_system(system["id"], description="Written here first.", year=2020)
    panel = SystemEditor(driver, settings).open_editor(system).codex_panel(system["id"])
    panel.click("codex.panel.add")
    name, year = t("systemEditor.name"), t("systemEditor.year")
    assert {name, year, t("systemEditor.description")} <= set(panel.fields())
    # The year is left out, so it must not arrive.
    panel.choose_only(name, t("systemEditor.description"))
    panel.note("Checked against the cover.")
    panel.click("codex.panel.send")
    panel.wait_for_text("codex.panel.applied")
    panel.wait_for_text("codex.panel.linked")

    (sent,) = codex.codex.submitted
    assert sent["kind"] == "systems"
    assert sent["record"] == {"name": system["name"], "description": "Written here first."}
    assert "Checked against the cover." in str(sent)
    assert not sent.get("codex_id")
    assert api.get_system(system["id"])["codex_id"]


def test_sending_a_correction_offers_only_what_differs(
    codex: MockServices,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    system: dict,
) -> None:
    api.update_system(system["id"], year=2021, edition="Drowned Edition", codex_id="sy_tidewrack")
    panel = SystemEditor(driver, settings).open_editor(system).codex_panel(system["id"])
    panel.click("codex.panel.sendCorrection")
    # The year already agrees with the record; the name and edition do not.
    offered = panel.fields()
    assert t("systemEditor.year") not in offered
    assert t("systemEditor.edition") in offered
    panel.choose_only(t("systemEditor.edition"))
    panel.wait_for_text("codex.send.theirs", value="1st Edition")
    panel.click("codex.panel.send")
    panel.wait_for_text("codex.panel.applied")

    (sent,) = codex.codex.submitted
    assert sent["codex_id"] == "sy_tidewrack"
    assert sent["record"] == {"edition": "Drowned Edition"}


# --------------------------------------------------------------------------
# Who may see it
# --------------------------------------------------------------------------


def _finds(driver: WebDriver, settings: Settings, system: dict) -> bool:
    """Whether the signed-in user's library lists the system.

    Its own address is checked to agree: hidden from the grid means not found.
    """
    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()
    listed = system["id"] in library.grid_ids()
    page = SystemEditor(driver, settings)
    page.open_system(system["id"])
    if listed:
        page.wait_loaded(system["name"])
    else:
        waits.visible(driver, L.text("common.notFound", tag="p"))
    return listed


@pytest.mark.parametrize("level, gm_sees_it", [("gm", True), ("admin", False)])
def test_restricting_a_system(
    editor: SystemEditor,
    driver: WebDriver,
    settings: Settings,
    as_user,
    temp_gm: dict,
    temp_user: dict,
    system: dict,
    level: str,
    gm_sees_it: bool,
) -> None:
    assert editor.access() == ""
    editor.set_access(level)
    editor.save()
    editor.open_editor(system)
    assert editor.access() == level

    as_user(temp_gm["username"], temp_gm["password"])
    assert _finds(driver, settings, system) is gm_sees_it
    as_user(temp_user["username"], temp_user["password"])
    assert _finds(driver, settings, system) is False


def test_marking_a_system_explicit(
    editor: SystemEditor,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    as_user,
    temp_user: dict,
    system: dict,
) -> None:
    library = LibraryPage(driver, settings)
    editor.set_explicit(True)
    editor.save()
    library.open()
    library.wait_loaded()
    assert "18+" in library.card_text(system["id"])

    as_user(temp_user["username"], temp_user["password"])
    assert _finds(driver, settings, system) is True
    api.patch(f"/users/{temp_user['id']}", json={"allow_explicit": False})
    assert _finds(driver, settings, system) is False


def test_a_gm_edits_a_system_but_does_not_decide_who_sees_it(
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    as_user,
    temp_gm: dict,
    system: dict,
) -> None:
    as_user(temp_gm["username"], temp_gm["password"])
    editor = SystemEditor(driver, settings).open_editor(system)
    assert not editor.has(SystemEditor.ACCESS)
    editor.set_field("system-field-description", "From the GM's chair.")
    editor.save()
    assert api.get_system(system["id"])["description"] == "From the GM's chair."


# --------------------------------------------------------------------------
# Deleting
# --------------------------------------------------------------------------


def _delete(editor: SystemEditor, system: dict) -> None:
    editor.open_editor(system)
    editor.click(SystemEditor.DELETE)
    dialog = editor.wait_for_dialog_titled("systemEditor.deleteTitle", name=system["name"])
    dialog.find_element(*L.button("systemEditor.deleteSystem")).click()
    LibraryPage(editor.driver, editor.settings).wait_loaded()


def test_a_system_left_empty_can_be_deleted(
    editor: SystemEditor, api: ApiClient, managed_server: GrimoireServer, system: dict
) -> None:
    # It still holds a book.
    waits.visible(editor.driver, SystemEditor.SAVE)
    assert not editor.has(SystemEditor.DELETE)

    # Its one book moves to another system's folder. A scan follows the book,
    # and keeps the system it left because somebody has described it.
    api.update_system(system["id"], description="Kept for its description.")
    library = managed_server.library
    with temporary_system(api, managed_server, unique("other")) as other:
        shutil.move(
            library / system["scope_path"] / "Core/Primer.txt",
            library / "books" / other["name"] / "Core/Moved Primer.txt",
        )
        scan(api)
        _delete(editor, system)
        with pytest.raises(ApiError) as gone:
            api.get_system(system["id"])
        assert gone.value.status == 404


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason="Delete system is hidden while a system's only books are missing from the disk."
    " SystemEditor.tsx asks for a book_count of 0, and the summary (routers/systems/core.py)"
    " counts missing books, though DELETE /systems/{id} accepts such a system and"
    " docs/file-management.md says it stays with 0 books and can be removed here.",
)
def test_a_system_whose_folder_is_gone_can_be_deleted(
    editor: SystemEditor, api: ApiClient, managed_server: GrimoireServer, system: dict
) -> None:
    api.update_system(system["id"], description="Kept for its description.")
    shutil.rmtree(managed_server.library / system["scope_path"])
    scan(api)
    _delete(editor, system)
