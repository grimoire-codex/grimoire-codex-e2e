"""Describing one book: its editor on the shelf, and the shorter one in the reader.

Covers every kind of detail being saved and shown, a category that moves the
file, covers, fetching from a scraper and from GrimoireCodexDB, sending a book
to GrimoireCodexDB, sidecar files kept in step, who may see a book, and who may
edit one. Links between a book and other systems are in test_system_editing.py.

Each test edits a book on a shelf of its own.
"""
from __future__ import annotations

import json
import pathlib
from typing import Callable, Iterator

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.book_setup import Shelf, get_book, temporary_shelf
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.mockdata import documents as doc
from grimoire_e2e.mockdata import media
from grimoire_e2e.mocks import MockServices
from grimoire_e2e.pages import BookReaderPage, LoginPage, SystemDetailPage
from grimoire_e2e.pages.book_editor import BookEditor, ReaderDetails
from grimoire_e2e.server import GrimoireServer

pytestmark = pytest.mark.metadata

#: Both sources in the mocks know a book by this name.
TITLE = "Nine Fathoms"
SCRAPER = "wreck-books"
CODEX = "grimoire-codex"


def _book(path: pathlib.Path) -> None:
    doc.pdf(path, path.stem, [("The Wreck", 2)], "A bell on the seabed.")


@pytest.fixture
def shelf(
    api: ApiClient, managed_server: GrimoireServer, destructive: None
) -> Iterator[Shelf]:
    files = {f"Core/{TITLE}.pdf": _book, "Supplements/Tide Tables.pdf": _book}
    with temporary_shelf(api, managed_server, unique("described"), files) as made:
        yield made


@pytest.fixture
def editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, shelf: Shelf
) -> BookEditor:
    """The book's editor, open on its shelf."""
    return BookEditor(driver, settings).open_for(shelf.system, TITLE)


# --------------------------------------------------------------------------
# Every kind of detail
# --------------------------------------------------------------------------


def test_every_kind_of_detail_can_be_filled_in(editor: BookEditor, shelf: Shelf) -> None:
    book = shelf.book(TITLE)
    editor.fill(
        title="Nine Fathoms Down",
        description="Four divers and one bell.",
        authors="Perrin Vale, Odalys Finch",
        artists="Ama Thorne",
        publisher="Hollow Lantern Press",
        isbn="978-0-00-000000-2",
        product_code="HLP-0042",
        version="1.2",
        license="Tide Licence 2",
        year="2022",
        month="3",
        day="14",
    )
    editor.set_language("french")
    editor.add_chip(BookEditor.GENRE_INPUT, "Cosmic Horror")
    editor.add_chip(BookEditor.TAG_INPUT, "salvage")
    editor.set_field("book-url-label-0", "Shop")
    editor.set_field("book-url-url-0", "https://shop.e2e.test/fathoms")
    editor.save()

    editor.driver.refresh()
    editor.wait_loaded(shelf.system["name"])
    details = editor.details("Nine Fathoms Down")
    for shown in (
        "Four divers and one bell.",
        "Perrin Vale, Odalys Finch",
        "Ama Thorne",
        "Hollow Lantern Press",
        "978-0-00-000000-2",
        "HLP-0042",
        "1.2",
        "Tide Licence 2",
        "Cosmic Horror",
        "Salvage",
    ):
        assert shown in details, shown
    link = editor.driver.find_element(
        By.CSS_SELECTOR, '[role="dialog"] a[href="https://shop.e2e.test/fathoms"]'
    )
    assert link.text == "Shop"

    saved = get_book(shelf.api, book["id"])
    assert (saved["year"], saved["month"], saved["day"]) == (2022, 3, 14)
    assert saved["language"] == "french"


def test_the_form_opens_with_what_was_saved(editor: BookEditor, shelf: Shelf) -> None:
    editor.fill(authors="Perrin Vale", version="1.2")
    editor.save()
    editor.driver.refresh()
    editor.wait_loaded(shelf.system["name"])
    editor.edit_book(TITLE)
    waits.visible(editor.driver, BookEditor.TITLE)
    assert editor.value("title") == TITLE
    assert editor.value("authors") == "Perrin Vale"
    assert editor.value("version") == "1.2"


def test_cancelling_leaves_the_book_as_it_was(editor: BookEditor, shelf: Shelf) -> None:
    editor.fill(title="Never saved", description="Nor this.")
    editor.click(BookEditor.CANCEL)
    waits.gone(editor.driver, BookEditor.TITLE)
    assert TITLE in editor.book_titles()
    assert not get_book(shelf.api, shelf.book(TITLE)["id"])["description"]


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason=(
        "App bug: when the server refuses an edit (here month 13, a 422), the shelf's editor "
        "says nothing: BookEditor.handleSave catches the error and only re-enables Save. The "
        "reader's editor shows bookEditor.failed for the same thing."
    ),
)
def test_an_edit_the_server_refuses_says_so(editor: BookEditor) -> None:
    editor.fill(year="2022", month="13")
    editor.click(BookEditor.SAVE)
    waits.visible(editor.driver, L.text("bookEditor.failed"))


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason=(
        "App bug: a year cannot be taken off again. The form sends null for an empty one, and "
        "update_book (routers/books/core.py) drops it with model_dump(exclude_none=True), so "
        "the save succeeds and the old year stays."
    ),
)
def test_a_year_can_be_taken_off_again(editor: BookEditor, shelf: Shelf) -> None:
    book = shelf.book(TITLE)
    shelf.api.patch(f"/books/{book['id']}", json={"year": 2022})
    editor.driver.refresh()
    editor.wait_loaded(shelf.system["name"])
    editor.edit_book(TITLE)
    waits.wait_for(editor.driver, lambda d: editor.value("year") == "2022")
    editor.fill(year="")
    assert editor.value("year") == ""
    editor.save()
    waits.wait_for(
        editor.driver,
        lambda d: get_book(shelf.api, book["id"])["year"] is None,
        message="the year is still there",
    )


# --------------------------------------------------------------------------
# The category
# --------------------------------------------------------------------------


def test_another_category_moves_the_file_to_its_folder(editor: BookEditor, shelf: Shelf) -> None:
    assert (shelf.path / "Core" / f"{TITLE}.pdf").is_file()
    book = shelf.book(TITLE)
    editor.set_category("Supplements")
    editor.save()
    waits.wait_for(
        editor.driver,
        lambda d: (shelf.path / "Supplements" / f"{TITLE}.pdf").is_file(),
        message="the file never moved",
    )
    assert not (shelf.path / "Core" / f"{TITLE}.pdf").exists()
    # The same book, with the same id, on another shelf.
    assert shelf.book(TITLE)["id"] == book["id"]

    editor.driver.refresh()
    editor.wait_loaded(shelf.system["name"])
    editor.set_grouped(True)
    waits.wait_for(
        editor.driver,
        lambda d: list(editor.section_counts().values()) == [2],
        message=f"the books are not on one shelf: {editor.section_counts()}",
    )


def test_a_category_can_be_made_up(editor: BookEditor, shelf: Shelf) -> None:
    editor.set_category("Salvage Logs")
    editor.save()
    waits.wait_for(
        editor.driver, lambda d: shelf.book(TITLE)["category"] not in ("core", "supplements")
    )
    editor.set_grouped(True)
    waits.wait_for(
        editor.driver,
        lambda d: "Salvage Logs" in editor.section_labels(),
        message=f"no shelf for the new category: {editor.section_labels()}",
    )


# --------------------------------------------------------------------------
# The cover
# --------------------------------------------------------------------------


def _shown_cover(editor: BookEditor) -> str:
    """The address of the cover in the form, once the picture has loaded."""

    def loaded(driver: WebDriver) -> str:
        image = driver.find_element(*BookEditor.COVER_PREVIEW)
        ready = driver.execute_script(
            "return arguments[0].complete && arguments[0].naturalWidth > 0", image
        )
        return (image.get_attribute("src") or "") if ready else ""

    return waits.wait_for(editor.driver, loaded, message="the cover never loaded")


def test_a_cover_of_your_own_replaces_the_first_page(
    editor: BookEditor, shelf: Shelf, tmp_path: pathlib.Path
) -> None:
    made_from_the_file = _shown_cover(editor)
    image = tmp_path / "fathoms-cover.png"
    media.cover(image)
    picker = editor.choose_image()
    picker.upload(image)
    picker.save()
    waits.visible(editor.driver, BookEditor.COVER_REPLACE)
    waits.wait_for(editor.driver, lambda d: _shown_cover(editor) != made_from_the_file)
    # Saved there and then, so the shelf shows it although Save was not pressed.
    assert get_book(shelf.api, shelf.book(TITLE)["id"])["has_custom_cover"]

    editor.open_for(shelf.system, TITLE)
    editor.click(BookEditor.COVER_REMOVE)
    waits.visible(editor.driver, BookEditor.COVER_CHOOSE)
    _shown_cover(editor)  # the first page is the cover again
    assert not get_book(shelf.api, shelf.book(TITLE)["id"])["has_custom_cover"]


def test_a_cover_can_come_from_a_picture_in_the_library(
    editor: BookEditor, api: ApiClient, shelf: Shelf
) -> None:
    token = api.get("/tokens", params={"per_page": 1})["tokens"][0]
    picker = editor.choose_image()
    # The picker opens on the cover there is, so the library is a tab away.
    picker.set_mode("browse")
    picker.open_tab("token")
    picker.search(token["filename"].rsplit(".", 1)[0])
    picker.pick(token["filename"])
    picker.save()
    waits.visible(editor.driver, BookEditor.COVER_REPLACE)
    assert get_book(api, shelf.book(TITLE)["id"])["has_custom_cover"]


# --------------------------------------------------------------------------
# Fetching details
# --------------------------------------------------------------------------


@pytest.fixture
def scraper(api: ApiClient, destructive: None) -> Iterator[None]:
    """The wreck registry's books, a scraper from the mock add-on catalogue, installed."""
    api.post(f"/addons/{SCRAPER}/install", json={"approve_script": False})
    yield
    api.delete(f"/addons/{SCRAPER}")


def test_fetching_from_a_scraper_takes_only_the_fields_chosen(
    scraper: None, editor: BookEditor, shelf: Shelf
) -> None:
    dialog = editor.fetch_metadata()
    assert dialog.sources()[SCRAPER] == "Wreck Registry Books"
    dialog.search_source(SCRAPER, TITLE)
    dialog.choose("Nine Fathoms (2022)")
    dialog.choose_only("description", "authors")
    assert "Data from the Wreck Registry" in dialog.text()
    dialog.apply(2)

    # Saved by then, and the open form follows.
    summary = "A wreck dive for four, from the Wreck Registry."
    waits.wait_for(editor.driver, lambda d: editor.value("description") == summary)
    assert editor.value("authors") == "Perrin Vale"
    assert editor.value("publisher") == ""
    saved = get_book(shelf.api, shelf.book(TITLE)["id"])
    assert saved["description"] == summary
    assert not saved["publisher"] and not saved["year"]


def test_fetching_reads_what_the_books_own_file_says(editor: BookEditor, shelf: Shelf) -> None:
    """The source that is there with nothing installed."""
    # Written since the scan, so nothing else can have filled these in.
    written = shelf.path / "Core" / f"{TITLE}.pdf"
    doc.pdf(written, TITLE, author="Ivo Szabo", subject="Written into the file.")
    dialog = editor.fetch_metadata()
    assert dialog.sources()["file-metadata"] == "File metadata"
    dialog.search_source("file-metadata", TITLE)
    dialog.choose(TITLE)
    dialog.choose_only("authors", "description")
    dialog.apply(2)
    waits.wait_for(editor.driver, lambda d: editor.value("authors") == "Ivo Szabo")
    assert editor.value("description") == "Written into the file."


@pytest.fixture
def codex(mocks: MockServices, destructive: None) -> Iterator[MockServices]:
    """GrimoireCodexDB as the suite starts it, and put back that way."""
    mocks.codex.reset()
    yield mocks
    mocks.codex.reset()


def test_fetching_from_the_codex_links_the_book(
    codex: MockServices, editor: BookEditor, shelf: Shelf
) -> None:
    book = shelf.book(TITLE)
    panel = editor.codex_panel(book["id"])
    panel.wait_for_text("codex.panel.notLinked")
    dialog = editor.fetch_metadata()
    dialog.search_source(CODEX, TITLE)
    dialog.choose(TITLE)
    # The link itself is one of the things to take.
    dialog.choose_only("description", "codex_id")
    dialog.apply(2)

    panel.wait_for_text("codex.panel.linked")
    assert editor.value("description") == "A wreck dive for four, from GrimoireCodexDB."
    editor.open_for(shelf.system, TITLE)
    panel.wait_for_text("codex.panel.linked")
    assert get_book(shelf.api, book["id"])["codex_id"] == "bk_ninefathoms"

    # Unlinking keeps the details and forgets only where they came from.
    panel.click("codex.panel.unlink")
    panel.wait_for_text("codex.panel.notLinked")
    saved = get_book(shelf.api, book["id"])
    assert not saved["codex_id"]
    assert "GrimoireCodexDB" in saved["description"]


# --------------------------------------------------------------------------
# Sending to GrimoireCodexDB
# --------------------------------------------------------------------------


def test_adding_a_book_brings_its_unknown_system_along(
    codex: MockServices, editor: BookEditor, shelf: Shelf
) -> None:
    book = shelf.book(TITLE)
    shelf.api.patch(f"/books/{book['id']}", json={"year": 2022, "publisher": "Hollow Lantern"})
    panel = editor.codex_panel(book["id"])
    panel.click("codex.panel.add")
    name = shelf.system["name"]
    panel.wait_for_text("codex.send.systemPrompt", name=name)
    panel.wait_for_text("codex.send.systemCreate", name=name)
    title, year = t("bookEditor.titleLabel"), t("bookEditor.yearLabel")
    assert {title, year, t("bookEditor.publisherLabel")} <= set(panel.fields())
    # The publisher is left out, so it must not arrive.
    panel.choose_only(title, year)
    panel.click("codex.panel.send")
    panel.wait_for_text("codex.panel.applied")
    panel.wait_for_text("codex.panel.linked")

    system, sent = codex.codex.submitted
    assert (system["kind"], system["record"]["name"]) == ("systems", name)
    assert (sent["kind"], sent["record"]["title"], sent["record"]["year"]) == (
        "books",
        TITLE,
        2022,
    )
    assert "publisher" not in sent["record"]
    assert get_book(shelf.api, book["id"])["codex_id"]
    assert shelf.api.get_system(shelf.system["id"])["codex_id"]


def test_sending_a_correction_offers_only_what_differs(
    codex: MockServices,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    shelf: Shelf,
) -> None:
    book = shelf.book(TITLE)
    shelf.api.patch(
        f"/books/{book['id']}",
        json={"year": 2022, "publisher": "Eel & Daughter", "codex_id": "bk_ninefathoms"},
    )
    panel = BookEditor(driver, settings).open_for(shelf.system, TITLE).codex_panel(book["id"])
    panel.click("codex.panel.sendCorrection")
    publisher = t("bookEditor.publisherLabel")
    # The title and year already agree with the record; the publisher does not.
    offered = set(panel.fields())
    assert publisher in offered
    assert not {t("bookEditor.titleLabel"), t("bookEditor.yearLabel")} & offered
    panel.choose_only(publisher)
    panel.wait_for_text("codex.send.theirs", value="Hollow Lantern Press")
    panel.note("Checked against the cover.")
    panel.click("codex.panel.send")
    panel.wait_for_text("codex.panel.applied")

    (sent,) = codex.codex.submitted
    assert sent["codex_id"] == "bk_ninefathoms"
    assert sent["record"] == {"publisher": "Eel & Daughter"}
    assert "Checked against the cover." in str(sent)


# --------------------------------------------------------------------------
# Sidecar files
# --------------------------------------------------------------------------


@pytest.fixture
def sidecars(api: ApiClient, managed_server: GrimoireServer, shelf: Shelf) -> Iterator[None]:
    """JSON sidecars written beside every book, and tidied away afterwards."""
    before = api.get("/maintenance/sidecars/settings")
    api.put(
        "/maintenance/sidecars/settings",
        json={"formats": ["json"], "covers": False, "overwrite_foreign": False},
    )
    api.post("/maintenance/sidecars/export")
    yield
    api.put("/maintenance/sidecars/settings", json=before)
    for written in managed_server.library.rglob("*.grimoire.json"):
        written.unlink()


def test_an_edit_is_written_into_the_books_sidecar(
    sidecars: None, editor: BookEditor, shelf: Shelf
) -> None:
    sidecar = shelf.path / "Core" / f"{TITLE}.grimoire.json"
    assert "Four divers" not in sidecar.read_text(encoding="utf-8")
    editor.fill(description="Four divers and one bell.")
    editor.save()
    waits.wait_for(
        editor.driver,
        lambda d: json.loads(sidecar.read_text(encoding="utf-8")).get("description")
        == "Four divers and one bell.",
        message="the sidecar was never brought up to date",
    )


# --------------------------------------------------------------------------
# Who may see it
# --------------------------------------------------------------------------


@pytest.mark.parametrize("level, gm_sees_it", [("gm", True), ("admin", False)])
def test_restricting_a_book(
    editor: BookEditor,
    driver: WebDriver,
    settings: Settings,
    as_user: Callable[..., LoginPage],
    temp_gm: dict,
    temp_user: dict,
    shelf: Shelf,
    level: str,
    gm_sees_it: bool,
) -> None:
    book = shelf.book(TITLE)
    assert editor.access() == "inherit"
    editor.set_access(level)
    editor.save()
    editor.open_for(shelf.system, TITLE)
    assert editor.access() == level

    for account, sees_it in ((temp_gm, gm_sees_it), (temp_user, False)):
        as_user(account["username"], account["password"])
        page = SystemDetailPage(driver, settings).open_system(shelf.system["id"])
        page.wait_loaded(shelf.system["name"])
        page.set_grouped(False)
        # The other book on the shelf is everyone's.
        page.wait_for_book_count(2 if sees_it else 1)
        assert (TITLE in page.book_titles()) is sees_it

        # Its own address agrees with the shelf.
        reader = BookReaderPage(driver, settings)
        reader.open_book(book["id"])
        if sees_it:
            reader.wait_for_page(1)
        else:
            assert reader.alert_text() in (t("reader.notFound"), t("reader.loadFailed"))


def test_marking_a_book_explicit(
    editor: BookEditor,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    as_user: Callable[..., LoginPage],
    temp_user: dict,
    shelf: Shelf,
) -> None:
    editor.set_explicit(True)
    editor.save()

    as_user(temp_user["username"], temp_user["password"])
    page = SystemDetailPage(driver, settings).open_system(shelf.system["id"])
    page.wait_loaded(shelf.system["name"])
    page.set_grouped(False)
    page.wait_for_book_count(2)

    api.patch(f"/users/{temp_user['id']}", json={"allow_explicit": False})
    driver.refresh()
    page.wait_loaded(shelf.system["name"])
    page.wait_for_book_count(1)
    assert page.book_titles() == ["Tide Tables"]


# --------------------------------------------------------------------------
# Who may edit it
# --------------------------------------------------------------------------


def test_a_gm_edits_a_book_but_cannot_choose_who_sees_it(
    driver: WebDriver,
    settings: Settings,
    as_user: Callable[..., LoginPage],
    temp_gm: dict,
    shelf: Shelf,
) -> None:
    as_user(temp_gm["username"], temp_gm["password"])
    editor = BookEditor(driver, settings).open_for(shelf.system, TITLE)
    assert editor.has(BookEditor.EXPLICIT)
    assert not editor.has(BookEditor.ACCESS)
    editor.fill(description="A GM's note on it.")
    editor.save()
    assert "A GM's note on it." in editor.details(TITLE)


def test_a_player_reads_the_details_and_cannot_change_them(
    driver: WebDriver,
    settings: Settings,
    as_user: Callable[..., LoginPage],
    temp_user: dict,
    shelf: Shelf,
) -> None:
    book = shelf.book(TITLE)
    shelf.api.patch(f"/books/{book['id']}", json={"publisher": "Hollow Lantern Press"})
    as_user(temp_user["username"], temp_user["password"])
    page = BookEditor(driver, settings)
    page.open_shelf(shelf.system)
    assert "Hollow Lantern Press" in page.details(TITLE)
    page.close_details()
    assert t("bookActions.edit") not in page.open_actions_menu(TITLE)

    reader = ReaderDetails(driver, settings)
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    reader.open_details()
    reader.wait_for_detail("Hollow Lantern Press")
    assert not reader.has(ReaderDetails.EDIT)


# --------------------------------------------------------------------------
# In the reader
# --------------------------------------------------------------------------


@pytest.fixture
def details(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, shelf: Shelf
) -> ReaderDetails:
    page = ReaderDetails(driver, settings)
    page.open_book(shelf.book(TITLE)["id"])
    page.wait_for_page(1)
    page.open_details()
    return page


def test_details_can_be_changed_while_reading(details: ReaderDetails, shelf: Shelf) -> None:
    details.edit()
    details.set_field("title", "Nine Fathoms Down")
    details.set_field("authors", "Perrin Vale, Odalys Finch")
    details.set_field("year", "2022")
    details.save()
    details.wait_for_detail("Perrin Vale, Odalys Finch")
    # The bar over the page takes the new title at once.
    waits.visible(details.driver, L.literal_text("Nine Fathoms Down", tag="h1"))

    details.driver.refresh()
    details.wait_for_page(1)
    waits.visible(details.driver, L.literal_text("Nine Fathoms Down", tag="h1"))
    details.open_details()
    details.wait_for_detail("2022")


def test_an_edit_refused_while_reading_says_so_and_keeps_the_form(
    details: ReaderDetails, shelf: Shelf
) -> None:
    details.edit()
    details.set_field("month", "13")
    details.click(ReaderDetails.SAVE)
    details.wait_for_detail(t("bookEditor.failed"))
    assert details.driver.find_element(*ReaderDetails.TITLE_FIELD).is_displayed()
    assert not get_book(shelf.api, shelf.book(TITLE)["id"])["month"]


def test_details_can_be_fetched_while_reading(
    scraper: None, details: ReaderDetails, shelf: Shelf
) -> None:
    details.edit()
    dialog = BookEditor(details.driver, details.settings).fetch_metadata()
    dialog.search_source(SCRAPER, TITLE)
    dialog.choose("Nine Fathoms (2022)")
    dialog.choose_only("publisher")
    dialog.apply(1)
    waits.wait_for(
        details.driver,
        lambda d: get_book(shelf.api, shelf.book(TITLE)["id"])["publisher"]
        == "Hollow Lantern Press",
        message="the fetched publisher was never saved",
    )
