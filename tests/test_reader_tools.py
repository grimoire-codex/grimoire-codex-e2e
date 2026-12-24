"""What a reader can do with an open book besides reading it.

Covers bookmarks with notes (of a page and of a passage, and that they are
yours alone), marking what a search found, how a spread pairs its pages, zoom
while turning pages, the wheel, the keyboard shortcuts, forgetting how far you
had read, exporting pages and cut-outs (downloaded, or saved into the library),
and the app's own PDF viewer that phones get, where a form can be filled in.
"""
from __future__ import annotations

import io
import pathlib
import zipfile
from typing import Callable, Iterator

import pymupdf
import pytest
from PIL import Image
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.actions.wheel_input import ScrollOrigin
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.book_setup import Shelf, book_named, temporary_shelf
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.pages import BookReaderPage, LoginPage, SystemDetailPage
from grimoire_e2e.pages.reader_panels import (
    BookmarksPanel,
    ExportPanel,
    PdfViewer,
    pose_as_phone,
)
from grimoire_e2e.server import GrimoireServer

pytestmark = pytest.mark.reader

TITLE = "Tidewrack Core Rules"
#: On the first page of each of the book's four chapters, starting with page 2.
WORD = "brinewarden"


@pytest.fixture(scope="module")
def book(api: ApiClient) -> dict:
    return book_named(api, TITLE)


@pytest.fixture
def reader(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> BookReaderPage:
    return BookReaderPage(driver, settings)


# --------------------------------------------------------------------------
# Bookmarks
# --------------------------------------------------------------------------


@pytest.fixture
def bookmarks(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    book: dict,
    destructive: None,
) -> Iterator[BookmarksPanel]:
    panel = BookmarksPanel(driver, settings)
    panel.open_book(book["id"], page=2)
    panel.wait_for_page(2)
    yield panel
    for mark in api.get("/bookmarks", params={"book_id": book["id"]}):
        api.delete(f"/bookmarks/{mark['id']}")


def test_a_bookmark_keeps_its_notes_and_can_be_reworded(bookmarks: BookmarksPanel) -> None:
    bookmarks.bookmark_page("Salvage rules", "Read before session two.")
    bookmarks.open_panel()
    bookmarks.wait_for_panel_text("Read before session two.")

    bookmarks.click(BookmarksPanel.EDIT)
    label = waits.visible(bookmarks.driver, BookmarksPanel.EDIT_LABEL)
    bookmarks.driver.execute_script("arguments[0].select()", label)
    label.send_keys("Salvage, again")
    notes = bookmarks.driver.find_element(*BookmarksPanel.EDIT_NOTES)
    bookmarks.driver.execute_script("arguments[0].select()", notes)
    notes.send_keys("Read it twice.")
    bookmarks.click(BookmarksPanel.SAVE_EDIT)
    bookmarks.wait_for_panel_text("Salvage, again")

    bookmarks.driver.refresh()
    bookmarks.wait_for_page(2)
    bookmarks.open_panel()
    bookmarks.wait_for_panel_text("Salvage, again")
    text = waits.safe_text(bookmarks.sidebar())
    assert "Read it twice." in text
    assert "Salvage rules" not in text


def test_leaving_the_bookmark_dialog_makes_no_bookmark(bookmarks: BookmarksPanel) -> None:
    bookmarks.click(BookmarksPanel.BOOKMARK_PAGE)
    waits.visible(bookmarks.driver, BookmarksPanel.BOOKMARK_LABEL).send_keys("Never mind")
    bookmarks.click(BookmarksPanel.CANCEL)
    waits.gone(bookmarks.driver, BookmarksPanel.DIALOG)
    bookmarks.open_panel()
    bookmarks.wait_for_panel_text(t("bookmark.noBookmarks"))


def test_a_bookmarked_passage_is_marked_on_its_page(bookmarks: BookmarksPanel) -> None:
    bookmarks.select_words(WORD, "ledger.")
    popup = waits.visible(bookmarks.driver, BookmarksPanel.BOOKMARK_SELECTION)
    popup.click()
    dialog = waits.visible(bookmarks.driver, BookmarksPanel.DIALOG)
    assert f"{WORD} keeps the salvage ledger." in dialog.text
    bookmarks.fill_and_save("Who keeps the ledger")

    bookmarks.go_to_page(1)
    bookmarks.wait_for_page(1)
    bookmarks.open_panel()
    bookmarks.go_to("Who keeps the ledger")
    bookmarks.wait_for_page(2)
    waits.wait_for(
        bookmarks.driver,
        lambda d: {WORD, "salvage", "ledger."} <= set(bookmarks.highlighted_words()),
        message="the passage was never marked",
    )


def test_bookmarks_belong_to_the_person_who_made_them(
    bookmarks: BookmarksPanel, as_user: Callable[..., LoginPage], temp_user: dict, book: dict
) -> None:
    bookmarks.bookmark_page("The admin's place")
    as_user(temp_user["username"], temp_user["password"])
    bookmarks.open_book(book["id"], page=2)
    bookmarks.wait_for_page(2)
    bookmarks.open_panel()
    bookmarks.wait_for_panel_text(t("bookmark.noBookmarks"))
    # A player makes their own all the same.
    bookmarks.bookmark_page("The player's place")
    bookmarks.wait_for_panel_text("The player's place")


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------


def test_a_search_hit_is_marked_on_the_page(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    reader.press("s")
    waits.visible(reader.driver, BookReaderPage.SEARCH_INPUT).send_keys(WORD)
    # Best match first, so not in page order.
    waits.wait_for(
        reader.driver,
        lambda d: sorted(reader.search_hits()) == [2, 4, 8, 11],
        timeout=reader.settings.slow_timeout,
        message="expected one hit per chapter",
    )
    reader.open_search_hit(8)
    reader.wait_for_page(8)
    reader.wait_for_highlight({WORD})


def test_typing_in_the_search_box_is_not_a_shortcut(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    reader.press("s")
    box = waits.visible(reader.driver, BookReaderPage.SEARCH_INPUT)
    # Each letter is a shortcut anywhere else: bookmarks, contents, export.
    box.send_keys("bte")
    assert box.get_attribute("value") == "bte"
    # Still the search panel, whose own answer to that has arrived.
    waits.wait_for(
        reader.driver,
        lambda d: t("searchSidebar.noResults") in waits.safe_text(reader.sidebar()),
        timeout=reader.settings.slow_timeout,
        message="the search panel gave way to another",
    )


# --------------------------------------------------------------------------
# Views
# --------------------------------------------------------------------------


def _wait_for_spread(reader: BookReaderPage, pages: list[int]) -> None:
    waits.wait_for(
        reader.driver,
        lambda d: reader.shown_pages() == pages,
        timeout=reader.settings.slow_timeout,
        message=f"the spread never showed pages {pages} (showing {reader.shown_pages()})",
    )


def test_a_spread_can_pair_the_cover_and_remembers_it(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"], view="spread")
    _wait_for_spread(reader, [1])  # a cover stands alone unless told otherwise

    reader.menu_item("reader.spreadPairCover").click()
    # The menu stays open here, to show what the tick did.
    waits.wait_for(reader.driver, lambda d: reader.menu_checked("reader.spreadPairCover"))
    reader.close_more_menu()
    _wait_for_spread(reader, [1, 2])
    reader.next_page()
    _wait_for_spread(reader, [3, 4])

    reader.open_book(book["id"], page=1, view="spread")
    _wait_for_spread(reader, [1, 2])


def test_a_spread_can_be_joined_into_one_picture(reader: BookReaderPage, book: dict) -> None:
    def gap() -> float:
        """How far apart the two pages stand on screen."""
        left, right = reader.driver.execute_script(
            "return [...document.querySelectorAll(\"img[src*='/page/']\")]"
            ".filter(i => i.offsetParent).map(i => i.getBoundingClientRect())"
            ".map(r => [r.left, r.right])"
        )
        return right[0] - left[1]

    reader.open_book(book["id"], page=2, view="spread")
    _wait_for_spread(reader, [2, 3])
    assert gap() > 1

    reader.menu_item("reader.spreadJoinPages").click()
    waits.wait_for(reader.driver, lambda d: reader.menu_checked("reader.spreadJoinPages"))
    reader.close_more_menu()
    reader.driver.refresh()
    _wait_for_spread(reader, [2, 3])
    waits.wait_for(reader.driver, lambda d: abs(gap()) < 1, message="the pages stayed apart")


def test_zoom_is_kept_while_pages_turn(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    start = reader.zoom_percent()
    reader.click(BookReaderPage.ZOOM_IN)
    waits.wait_for(reader.driver, lambda d: reader.zoom_percent() > start)
    zoomed = reader.zoom_percent()
    reader.next_page()
    reader.wait_for_page(2)
    assert reader.zoom_percent() == zoomed


def test_the_wheel_turns_pages(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"], page=2)
    reader.wait_for_page(2)
    image = waits.visible(reader.driver, BookReaderPage.PAGE_IMAGES)
    over_the_page = ScrollOrigin.from_element(image)
    ActionChains(reader.driver).scroll_from_origin(over_the_page, 0, 200).perform()
    reader.wait_for_page(3)


def test_letters_open_and_close_the_panels(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    for key, title in (
        ("t", "toc.sidebarTitle"),
        ("b", "bookmark.sidebarTitle"),
        ("e", "pageExport.title"),
    ):
        reader.press(key)
        reader.wait_for_sidebar(title)
        reader.press(key)
        reader.wait_sidebar_closed()


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason=(
        "App bug: the shortcut list says Esc closes panels, but ReaderView's Escape only "
        "closes the shortcut list itself; a side panel stays open."
    ),
)
def test_escape_closes_the_open_panel(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    reader.press("t")
    reader.wait_for_sidebar("toc.sidebarTitle")
    reader.press("Escape")
    reader.wait_sidebar_closed()


def test_keeping_the_screen_awake_is_a_switch(reader: BookReaderPage, book: dict) -> None:
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    item = reader.menu_item("reader.keepAwake")
    assert item.get_attribute("aria-checked") == "false"
    # The menu stays open here, to show what the tick did.
    item.click()
    waits.wait_for(
        reader.driver,
        lambda d: reader.menu_checked("reader.keepAwake"),
        message="the switch never turned on",
    )


def test_progress_can_be_forgotten_from_the_shelf(
    reader: BookReaderPage, driver: WebDriver, settings: Settings, api: ApiClient, book: dict
) -> None:
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    reader.go_to_page(6)
    reader.wait_for_page(6)

    system = api.get_system(book["game_system_id"])
    shelf = SystemDetailPage(driver, settings).open_system(system["id"])
    shelf.wait_loaded(system["name"])
    shelf.set_grouped(False)
    shelf.set_view_mode("list")
    # Only a book that has been started has anything to forget.
    assert t("bookActions.resetProgress") not in shelf.open_actions_menu("Diver's Handbook")
    shelf.click(SystemDetailPage.HEADING)
    waits.gone(driver, SystemDetailPage.MENU_ITEMS)
    shelf.open_actions_menu(TITLE)
    reset = (By.CSS_SELECTOR, '[data-testid="book-reset-progress"]')
    shelf.click(reset)
    waits.text_in(driver, reset, t("bookActions.progressReset"))

    reader.open_book(book["id"])
    reader.wait_for_page(1)


# --------------------------------------------------------------------------
# Exporting pages
# --------------------------------------------------------------------------


@pytest.fixture
def export(as_admin: LoginPage, driver: WebDriver, settings: Settings, book: dict) -> ExportPanel:
    panel = ExportPanel(driver, settings)
    panel.open_book(book["id"], page=4)
    panel.wait_for_page(4)
    panel.open_export()
    return panel


@pytest.fixture
def folder(driver: WebDriver, tmp_path: pathlib.Path) -> pathlib.Path:
    allow_downloads(driver, tmp_path / "downloads")
    return tmp_path / "downloads"


def test_a_section_is_exported_as_a_pdf_of_its_own(
    export: ExportPanel, folder: pathlib.Path
) -> None:
    assert export.pages() == "4"  # the page on screen, to begin with
    export.wait_for_text("pageExport.quickSection", title="Making a Diver")
    export.pick("pageExport.quickSection", title="Making a Diver")
    assert export.pages() == "4-7"
    export.wait_for_text("pageExport.summaryPdf", count=4)
    export.download()

    with pymupdf.open(downloaded(export.driver, folder, f"{TITLE}*.pdf")) as saved:
        assert len(saved) == 4
        assert "Making a Diver" in saved[0].get_text()


def test_several_pages_as_pictures_come_in_a_zip(
    export: ExportPanel, folder: pathlib.Path
) -> None:
    export.set_pages("1-2, 5")
    export.choose("pageExport.format.png")
    export.choose("pageExport.dpi.screen")
    export.wait_for_text("pageExport.summaryImages", count=3, format="PNG")
    export.download()

    with zipfile.ZipFile(downloaded(export.driver, folder, "*.zip")) as pack:
        names = pack.namelist()
        assert names == [f"{TITLE} (p{n}).png" for n in (1, 2, 5)]
        with pack.open(names[0]) as first:
            screen_width = Image.open(first).width

    # The same page for print is three times as wide.
    export.set_pages("1")
    export.choose("pageExport.dpi.print")
    export.download()
    with Image.open(downloaded(export.driver, folder, "*.png")) as picture:
        assert picture.format == "PNG"
        assert picture.width == pytest.approx(screen_width * 300 / 96, abs=4)


def test_pages_that_do_not_exist_cannot_be_exported(export: ExportPanel) -> None:
    export.set_pages("12-20")
    export.wait_for_text("pageExport.errors.pastEnd", page=20, total=13)
    assert not export.can_download()
    export.set_pages("cover")
    export.wait_for_text("pageExport.errors.notAPage", part="cover")
    assert not export.can_download()
    export.pick("pageExport.quickAll", count=13)
    export.wait_for_text("pageExport.summaryPdf", count=13)
    assert export.can_download()


def test_a_player_exports_but_cannot_save_into_the_library(
    driver: WebDriver,
    settings: Settings,
    as_user: Callable[..., LoginPage],
    temp_user: dict,
    book: dict,
    folder: pathlib.Path,
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    export = ExportPanel(driver, settings)
    export.open_book(book["id"], page=2)
    export.wait_for_page(2)
    export.open_export()
    export.wait_for_text("pageExport.summaryPdf", count=1)
    assert not export.has(ExportPanel.SAVE_TO_LIBRARY)
    export.download()
    with pymupdf.open(downloaded(driver, folder, "*.pdf")) as saved:
        assert WORD in saved[0].get_text()


# --------------------------------------------------------------------------
# Cut-outs
# --------------------------------------------------------------------------


def _token_sheet(path: pathlib.Path) -> None:
    """One white page with two pictures on it: a red square and a blue one."""
    with pymupdf.open() as sheet:
        page = sheet.new_page(width=400, height=600)
        for colour, place in (
            ((150, 25, 25), (40, 40, 160, 160)),
            ((25, 50, 150), (240, 300, 360, 420)),
        ):
            token = io.BytesIO()
            Image.new("RGB", (120, 120), colour).save(token, "PNG")
            page.insert_image(place, stream=token.getvalue())
        sheet.save(str(path))


@pytest.fixture
def sheet_shelf(
    api: ApiClient, managed_server: GrimoireServer, destructive: None
) -> Iterator[Shelf]:
    files = {"Core/Token Sheet.pdf": _token_sheet}
    with temporary_shelf(api, managed_server, unique("sheets"), files) as shelf:
        yield shelf


@pytest.fixture
def cut(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, sheet_shelf: Shelf
) -> ExportPanel:
    panel = ExportPanel(driver, settings)
    panel.open_book(sheet_shelf.book("Token Sheet")["id"])
    panel.wait_for_page(1)
    panel.open_export()
    panel.choose("pageExport.tabCut")
    panel.wait_for_text("pageExport.emptyTitle")
    return panel


def test_a_piece_drawn_on_the_page_is_cut_out_and_named(
    cut: ExportPanel, folder: pathlib.Path
) -> None:
    assert not cut.can_download()
    cut.draw("1", 0.12, 0.08, 0.38, 0.25)  # inside the red square
    assert t("pageExport.tool.rect") in cut.cutouts()[0].shape_and_size
    cut.name_cutout(1, "Red crab")
    cut.choose("pageExport.format.png")
    cut.wait_for_text("pageExport.summaryFiles", count=1, format="PNG")
    cut.download()
    with Image.open(downloaded(cut.driver, folder, "Red crab.png")) as piece:
        # Nothing but red: it is that part of the page and no other.
        red, green, blue = piece.convert("RGB").getpixel((piece.width // 2, piece.height // 2))
        assert red > 120 and green < 60 and blue < 60
        corner = piece.convert("RGB").getpixel((2, 2))
        assert corner[0] > 120 and corner[1] < 60


def test_a_round_piece_is_see_through_and_cannot_be_a_pdf(
    cut: ExportPanel, folder: pathlib.Path
) -> None:
    assert cut.can_choose("pageExport.format.pdf")
    cut.choose("pageExport.tool.circle")
    cut.draw("1", 0.12, 0.08, 0.38, 0.25)
    cut.choose("pageExport.format.png")
    waits.wait_for(cut.driver, lambda d: not cut.can_choose("pageExport.format.pdf"))
    cut.download()
    with Image.open(downloaded(cut.driver, folder, "*.png")) as piece:
        pixels = piece.convert("RGBA")
        assert pixels.getpixel((1, 1))[3] == 0
        assert pixels.getpixel((pixels.width // 2, pixels.height // 2))[3] == 255


def test_the_pieces_on_a_page_are_found_and_can_be_thrown_out(cut: ExportPanel) -> None:
    cut.click(L.button("pageExport.findShapes"))
    cut.wait_for_text("pageExport.foundSome", count=2)
    assert len(cut.cutouts()) == 2
    # Looking again does not add the same ones twice.
    cut.click(L.button("pageExport.findShapes"))
    cut.wait_for_text("pageExport.foundAlready")

    cut.remove_cutout(1)
    waits.wait_for(cut.driver, lambda d: len(cut.cutouts()) == 1)
    cut.click(L.button("pageExport.clearAll"))
    cut.wait_for_text("pageExport.emptyTitle")
    assert not cut.driver.find_elements(*ExportPanel.BOXES)


def test_an_export_saved_into_the_library_becomes_a_book(
    cut: ExportPanel, api: ApiClient, sheet_shelf: Shelf
) -> None:
    cut.choose("pageExport.tabPages")
    cut.wait_for_text("pageExport.summaryPdf", count=1)
    said = cut.save_beside_the_original()
    name = "Token Sheet (p1)"
    assert f"{name}.pdf" in said
    assert (sheet_shelf.path / "Core" / f"{name}.pdf").is_file()
    # The scan that files it is started by the save.
    waits.wait_for(
        cut.driver,
        lambda d: name in sheet_shelf.books(),
        timeout=cut.settings.slow_timeout,
        message="the saved pages never reached the shelf",
    )


# --------------------------------------------------------------------------
# The PDF viewer a phone gets
# --------------------------------------------------------------------------


@pytest.fixture
def viewer(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> PdfViewer:
    """The mock library's fillable sheet, opened on its form page as a phone would."""
    pose_as_phone(driver)
    page = PdfViewer(driver, settings)
    page.open_book(book_named(api, "Diver Sheet")["id"], page=3, view="pdf")
    page.wait_ready()
    return page


def test_a_form_can_be_filled_in_and_saved_as_a_copy(
    viewer: PdfViewer, folder: pathlib.Path
) -> None:
    assert not viewer.has(PdfViewer.SAVE)  # nothing written yet
    viewer.fill("Odalys", "Bell diver", "7")
    viewer.click(PdfViewer.SAVE)
    copy = downloaded(viewer.driver, folder, "*.pdf")
    with pymupdf.open(copy) as saved:
        values = {w.field_name: w.field_value for w in saved[2].widgets()}
    assert values == {"Name": "Odalys", "Calling": "Bell diver", "Breath": "7"}


def test_leaving_a_filled_in_form_asks_first(viewer: PdfViewer) -> None:
    viewer.fill("Odalys")
    waits.visible(viewer.driver, PdfViewer.SAVE)

    viewer.click(BookReaderPage.BACK)
    question = waits.wait_for(viewer.driver, lambda d: d.switch_to.alert)
    assert question.text == t("reader.pdfViewer.discardConfirm")
    question.dismiss()
    assert viewer.fields()[0].get_attribute("value") == "Odalys"

    viewer.click(BookReaderPage.BACK)
    waits.wait_for(viewer.driver, lambda d: d.switch_to.alert).accept()
    waits.wait_for(viewer.driver, lambda d: "/library/book/" not in d.current_url)


def test_the_viewer_zooms_and_has_one_tool_at_a_time(viewer: PdfViewer) -> None:
    fitted = viewer.scale()
    viewer.click(PdfViewer.ZOOM_IN)
    waits.wait_for(viewer.driver, lambda d: viewer.scale() > fitted)
    viewer.click(PdfViewer.FIT_WIDTH)
    waits.wait_for(viewer.driver, lambda d: viewer.scale() == fitted)

    assert viewer.active_tool() == "none"
    viewer.tool_button("draw").click()
    waits.wait_for(viewer.driver, lambda d: viewer.active_tool() == "draw")
