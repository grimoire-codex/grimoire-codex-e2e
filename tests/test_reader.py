"""The book reader (/library/book/:id).

Covers rendering a PDF's pages, page navigation by button, input, keyboard and
deep link, resuming where you left off, zoom, the page / spread / native-PDF
modes, the contents, search, bookmarks and details panels, favoriting, the
shortcut overlay, and the back button. Other kinds of file are in
test_reader_formats.py, and the reader's tools in test_reader_tools.py.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.book_setup import book_named
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import BookReaderPage, LoginPage
from grimoire_e2e.pages.system_detail import SystemDetailPage

pytestmark = pytest.mark.reader


@pytest.fixture(scope="module")
def pdf(api: ApiClient) -> dict:
    """The mock library's 13-page rulebook, with its table of contents."""
    book = book_named(api, "Tidewrack Core Rules")
    return {**book, "toc": api.get(f"/books/{book['id']}/toc")["toc"]}


@pytest.fixture
def reader(as_admin: LoginPage, driver: WebDriver, settings: Settings, pdf: dict) -> BookReaderPage:
    page = BookReaderPage(driver, settings)
    page.open_book(pdf["id"])
    page.wait_for_page(1)
    return page


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def test_page_images_are_real_images(reader: BookReaderPage) -> None:
    """A page goes through the server-side render (PyMuPDF -> WebP) and arrives.

    The image is re-queried on every poll: the reader swaps its <img> as it
    renders and preloads, and a held reference would just go stale.
    """
    waits.wait_for(
        reader.driver,
        lambda d: d.execute_script(
            "return [...document.querySelectorAll(\"img[src*='/page/']\")]"
            ".some(i => i.complete && i.naturalWidth > 0);"
        ),
        timeout=reader.settings.slow_timeout,
        message="page image never decoded",
    )


# --------------------------------------------------------------------------
# Navigation
# --------------------------------------------------------------------------


def test_next_and_previous_buttons(reader: BookReaderPage) -> None:
    reader.next_page()
    reader.wait_for_page(2)
    assert reader.url_page() == 2
    reader.next_page()
    reader.wait_for_page(3)
    reader.previous_page()
    reader.wait_for_page(2)


def test_previous_is_disabled_on_the_first_page(reader: BookReaderPage) -> None:
    assert not reader.driver.find_element(*BookReaderPage.PREV).is_enabled()


def test_next_is_disabled_on_the_last_page(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, pdf: dict
) -> None:
    reader = BookReaderPage(driver, settings)
    reader.open_book(pdf["id"], page=pdf["page_count"])
    reader.wait_for_page(pdf["page_count"])
    assert not driver.find_element(*BookReaderPage.NEXT).is_enabled()


def test_typing_a_page_number_jumps_to_it(reader: BookReaderPage, pdf: dict) -> None:
    target = 5
    reader.go_to_page(target)
    reader.wait_for_page(target)
    assert reader.url_page() == target


def test_arrow_keys_turn_pages(reader: BookReaderPage) -> None:
    reader.press("ArrowRight")
    reader.wait_for_page(2)
    reader.press("ArrowDown")
    reader.wait_for_page(3)
    reader.press("ArrowLeft")
    reader.wait_for_page(2)


def test_deep_link_opens_the_requested_page(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, pdf: dict
) -> None:
    target = 4
    reader = BookReaderPage(driver, settings)
    reader.open_book(pdf["id"], page=target)
    reader.wait_for_page(target)


def test_reopening_a_book_resumes_on_the_last_page(reader: BookReaderPage, pdf: dict) -> None:
    target = 4
    reader.go_to_page(target)
    reader.wait_for_page(target)
    reader.open_book(pdf["id"])  # no ?page — progress comes from the saved prefs
    reader.wait_for_page(target)


def test_back_returns_to_where_the_book_was_opened(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient, pdf: dict
) -> None:
    system = api.get_system(pdf["game_system_id"])
    shelf = SystemDetailPage(driver, settings).open_system(system["id"])
    shelf.wait_loaded(system["name"])
    shelf.set_grouped(False)
    shelf.book_link(pdf["title"]).click()

    reader = BookReaderPage(driver, settings)
    reader.wait_for_page(1)
    reader.click(BookReaderPage.BACK)
    waits.url_contains(driver, f"/library/system/{system['id']}")


# --------------------------------------------------------------------------
# Zoom and modes
# --------------------------------------------------------------------------


def test_zoom_in_out_and_reset(reader: BookReaderPage) -> None:
    start = reader.zoom_percent()
    # Fit-to-width is the floor: nothing to zoom out of, nothing to reset.
    assert not reader.driver.find_element(*BookReaderPage.ZOOM_OUT).is_enabled()
    assert not reader.driver.find_element(*BookReaderPage.ZOOM_RESET).is_enabled()

    reader.click(BookReaderPage.ZOOM_IN)
    reader.click(BookReaderPage.ZOOM_IN)
    waits.wait_for(reader.driver, lambda d: reader.zoom_percent() > start)
    zoomed = reader.zoom_percent()

    reader.click(BookReaderPage.ZOOM_OUT)
    waits.wait_for(reader.driver, lambda d: start < reader.zoom_percent() < zoomed)
    reader.click(BookReaderPage.ZOOM_RESET)
    waits.wait_for(reader.driver, lambda d: reader.zoom_percent() == start)


def test_keyboard_zoom(reader: BookReaderPage) -> None:
    start = reader.zoom_percent()
    reader.press("+")
    waits.wait_for(reader.driver, lambda d: reader.zoom_percent() > start)
    reader.press("0")
    waits.wait_for(reader.driver, lambda d: reader.zoom_percent() == start)


def test_spread_mode_shows_two_pages_and_steps_by_two(reader: BookReaderPage) -> None:
    reader.set_mode("spread")
    waits.wait_for(reader.driver, lambda d: reader.mode() == "spread")
    reader.go_to_page(2)
    waits.wait_for(
        reader.driver,
        lambda d: reader.shown_pages() == [2, 3],
        timeout=reader.settings.slow_timeout,
        message=f"spread did not show pages 2 and 3 ({reader.shown_pages()})",
    )
    reader.next_page()
    waits.wait_for(
        reader.driver,
        lambda d: reader.shown_pages() == [4, 5],
        timeout=reader.settings.slow_timeout,
        message=f"spread did not advance by two ({reader.shown_pages()})",
    )


def test_pdf_mode_uses_the_browsers_viewer(reader: BookReaderPage, pdf: dict) -> None:
    reader.set_mode("pdf")
    frame = waits.visible(reader.driver, BookReaderPage.PDF_FRAME)
    assert f"/books/{pdf['id']}/file" in frame.get_attribute("src")
    # The page-image controls go away with the page images.
    assert not reader.has(BookReaderPage.ZOOM_IN)

    reader.set_mode("page")
    reader.wait_for_page_render()


def test_mode_survives_a_reload(reader: BookReaderPage) -> None:
    reader.set_mode("spread")
    waits.wait_for(reader.driver, lambda d: reader.mode() == "spread")
    reader.driver.refresh()
    waits.wait_for(
        reader.driver,
        lambda d: len(reader.shown_pages()) >= 1 and reader.mode() == "spread",
        timeout=reader.settings.slow_timeout,
    )


# --------------------------------------------------------------------------
# Panels
# --------------------------------------------------------------------------


def test_contents_panel_jumps_to_an_entry(reader: BookReaderPage, pdf: dict) -> None:
    entry = next(e for e in pdf["toc"] if e["page"] > 1)

    reader.panel_button("reader.contents").click()
    reader.wait_for_sidebar("toc.sidebarTitle")
    button = next(b for b in reader.toc_entries() if b.get_attribute("title") == entry["title"])
    button.click()
    reader.wait_for_page(entry["page"])

    reader.press("t")
    reader.wait_sidebar_closed()


def test_search_panel_finds_text_and_jumps_to_it(reader: BookReaderPage) -> None:
    word, page = "brinewarden", 4  # on the first page of every chapter

    reader.panel_button("common.search").click()
    box = waits.visible(reader.driver, BookReaderPage.SEARCH_INPUT)
    box.send_keys(word)
    hits = waits.wait_for(
        reader.driver,
        lambda d: reader.search_hits(),
        timeout=reader.settings.slow_timeout,
        message=f"no results for {word!r}",
    )
    assert page in hits, f"{word!r} is on page {page}, but results were {hits}"
    reader.open_search_hit(page)
    reader.wait_for_page(page)


def test_search_panel_reports_no_results(reader: BookReaderPage) -> None:
    reader.press("s")
    box = waits.visible(reader.driver, BookReaderPage.SEARCH_INPUT)
    box.send_keys(f"zzqx{uuid.uuid4().hex[:8]}")
    waits.wait_for(
        reader.driver,
        lambda d: t("searchSidebar.noResults") in waits.safe_text(reader.sidebar()),
        timeout=reader.settings.slow_timeout,
    )


@pytest.fixture
def bookmarks_cleanup(api: ApiClient, pdf: dict, destructive: None) -> Iterator[None]:
    yield
    data = api.get("/bookmarks", params={"book_id": pdf["id"]})
    rows = data if isinstance(data, list) else (data or {}).get("bookmarks", [])
    for bm in rows:
        api.delete(f"/bookmarks/{bm['id']}")


def test_bookmarking_a_page_and_jumping_back_to_it(
    reader: BookReaderPage, pdf: dict, bookmarks_cleanup: None
) -> None:
    label = f"e2e bookmark {uuid.uuid4().hex[:6]}"
    target = 3
    reader.go_to_page(target)
    reader.wait_for_page(target)

    reader.click(BookReaderPage.BOOKMARK_PAGE)
    box = waits.visible(reader.driver, BookReaderPage.BOOKMARK_LABEL)
    box.clear()
    box.send_keys(label)
    save = t("bookmark.save")
    reader.click(("xpath", f"//*[@role='dialog']//button[normalize-space(.)='{save}']"))
    waits.wait_for(reader.driver, lambda d: not d.find_elements(*BookReaderPage.BOOKMARK_LABEL))

    reader.go_to_page(1)
    reader.wait_for_page(1)
    reader.panel_button("reader.bookmarks").click()
    reader.wait_for_sidebar("bookmark.sidebarTitle")
    reader.click(("css selector", f'[aria-label="{t("bookmark.goToBookmark", label=label)}"]'))
    reader.wait_for_page(target)

    reader.click(("css selector", f'[aria-label="{t("bookmark.deleteBookmark")}"]'))
    waits.wait_for(
        reader.driver,
        lambda d: t("bookmark.noBookmarks") in waits.safe_text(reader.sidebar()),
        message="bookmark was not deleted",
    )


def test_details_panel_shows_the_books_metadata(reader: BookReaderPage, pdf: dict) -> None:
    reader.menu_item("bookActions.details").click()
    sidebar = reader.wait_for_sidebar("bookActions.details")
    text = waits.safe_text(sidebar)
    assert t("bookDetails.pages") in text
    assert str(pdf["page_count"]) in text


# --------------------------------------------------------------------------
# Favorites, menu, shortcuts
# --------------------------------------------------------------------------


@pytest.fixture
def unfavorite(api: ApiClient, pdf: dict, destructive: None) -> Iterator[None]:
    api.remove_favorite("book", pdf["id"])
    yield
    api.remove_favorite("book", pdf["id"])


def test_favoriting_from_the_menu_and_the_keyboard(
    reader: BookReaderPage, unfavorite: None
) -> None:
    reader.menu_item("reader.addToFavorites").click()
    waits.wait_for(
        reader.driver,
        lambda d: any(
            waits.safe_text(i).startswith(t("reader.removeFromFavorites"))
            for i in reader.open_more_menu()
        ),
        message="menu did not switch to 'remove from favorites'",
    )
    reader.press("Escape")
    reader.driver.find_element(*BookReaderPage.PAGE_INPUT).click()

    reader.press("f")
    waits.wait_for(
        reader.driver,
        lambda d: any(
            waits.safe_text(i).startswith(t("reader.addToFavorites"))
            for i in reader.open_more_menu()
        ),
        message="'f' did not toggle the favorite off",
    )


def test_download_item_links_to_the_file(reader: BookReaderPage, pdf: dict) -> None:
    item = reader.menu_item("reader.downloadFile")
    link = item.find_element(By.XPATH, "ancestor-or-self::a")
    href = link.get_attribute("href") or ""
    assert f"/books/{pdf['id']}/file" in href


def test_shortcut_overlay_opens_and_closes(reader: BookReaderPage) -> None:
    heading = ("xpath", f"//*[normalize-space(.)='{t('reader.keyboardShortcuts')}']")
    reader.press("?")
    waits.visible(reader.driver, heading)
    reader.press("Escape")
    waits.gone(reader.driver, heading)
