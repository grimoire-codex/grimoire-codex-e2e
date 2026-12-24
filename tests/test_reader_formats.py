"""What the reader makes of each kind of file a library holds.

Covers EPUBs and comics (paged like a PDF, with the tools that cannot work on
them left out), text documents (their words, page by page), pictures filed as
books, archives, and the messages for a book that is gone or not for you.
"""
from __future__ import annotations

from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.book_setup import book_named
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import BookReaderPage, LoginPage
from grimoire_e2e.pages.reader import TextBookPage

pytestmark = pytest.mark.reader

#: The toolbar's side panels.
CONTENTS, BOOKMARKS, SEARCH = "reader.contents", "reader.bookmarks", "common.search"


@pytest.fixture
def reader(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> BookReaderPage:
    return BookReaderPage(driver, settings)


@pytest.fixture
def text_book(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> TextBookPage:
    return TextBookPage(driver, settings)


# --------------------------------------------------------------------------
# EPUBs and comics
# --------------------------------------------------------------------------


def test_an_epub_is_laid_out_in_pages(reader: BookReaderPage, api: ApiClient) -> None:
    book = book_named(api, "Moth and Marrow")
    reader.open_book(book["id"])
    reader.wait_for_page(1)
    reader.wait_for_page_image()
    # Its two chapters each start a page.
    assert book["page_count"] >= 2
    reader.next_page()
    reader.wait_for_page(2)
    reader.wait_for_page_image()


def test_an_epub_can_be_searched(reader: BookReaderPage, api: ApiClient) -> None:
    reader.open_book(book_named(api, "Moth and Marrow")["id"])
    reader.wait_for_page(1)
    reader.panel_button(SEARCH).click()
    waits.visible(reader.driver, BookReaderPage.SEARCH_INPUT).send_keys("moonwright")
    # Both chapters mention one.
    waits.wait_for(
        reader.driver,
        lambda d: reader.search_hits() == [1, 2],
        timeout=reader.settings.slow_timeout,
        message="the word in the EPUB was not found",
    )
    reader.open_search_hit(2)
    reader.wait_for_page(2)


def test_an_epubs_chapters_are_listed_in_the_contents(
    reader: BookReaderPage, api: ApiClient
) -> None:
    reader.open_book(book_named(api, "Moth and Marrow")["id"])
    reader.wait_for_page(1)
    assert reader.offers_panel(BOOKMARKS)
    assert reader.offers_panel(CONTENTS)


def test_a_word_found_in_an_epub_is_marked_on_its_page(
    reader: BookReaderPage, api: ApiClient
) -> None:
    reader.open_book(book_named(api, "Moth and Marrow")["id"])
    reader.wait_for_page(1)
    reader.panel_button(SEARCH).click()
    waits.visible(reader.driver, BookReaderPage.SEARCH_INPUT).send_keys("moonwright")
    waits.wait_for(reader.driver, lambda d: 1 in reader.search_hits())
    reader.open_search_hit(1)
    reader.wait_for_highlight({"moonwright."})


@pytest.mark.parametrize("title", ["The Paper Moth", "Marrow Tales"])
def test_a_comic_opens_picture_by_picture(
    reader: BookReaderPage, api: ApiClient, title: str
) -> None:
    """One is a .cbz (a zip) and the other a .cbt (a tar)."""
    book = book_named(api, title)
    assert book["page_count"] == 4
    reader.open_book(book["id"])
    for page in range(1, 5):
        reader.wait_for_page(page)
        reader.wait_for_page_image()
        if page < 4:
            reader.next_page()
    assert not reader.driver.find_element(*BookReaderPage.NEXT).is_enabled()


def test_a_comic_leaves_out_the_tools_that_need_text(
    reader: BookReaderPage, api: ApiClient
) -> None:
    reader.open_book(book_named(api, "The Paper Moth")["id"])
    reader.wait_for_page(1)
    assert reader.offers_panel(BOOKMARKS)
    assert not reader.offers_panel(CONTENTS)
    assert not reader.offers_panel(SEARCH)

    labels = reader.menu_labels()
    assert t("reader.spread") in labels
    assert t("pageExport.menuItem") not in labels


def test_a_comic_can_be_read_two_pages_at_a_time(reader: BookReaderPage, api: ApiClient) -> None:
    reader.open_book(book_named(api, "Marrow Tales")["id"], page=2, view="spread")
    waits.wait_for(
        reader.driver,
        lambda d: reader.shown_pages() == [2, 3],
        timeout=reader.settings.slow_timeout,
        message="the comic never opened as a spread",
    )


@pytest.mark.parametrize("title", ["Moth and Marrow", "The Paper Moth"])
def test_the_browsers_pdf_viewer_is_only_offered_for_a_pdf(
    reader: BookReaderPage, api: ApiClient, title: str
) -> None:
    reader.open_book(book_named(api, title)["id"])
    reader.wait_for_page(1)
    labels = reader.menu_labels()
    assert t("reader.page") in labels
    assert t("reader.pdf") not in labels


# --------------------------------------------------------------------------
# Text documents
# --------------------------------------------------------------------------


def test_a_long_text_document_is_read_page_by_page(
    text_book: TextBookPage, api: ApiClient
) -> None:
    book = book_named(api, "Quick Rules")
    text_book.open_book(book["id"])
    assert "The moonwright mends the sky." in text_book.text()
    assert text_book.counter() == (1, book["page_count"])
    assert book["page_count"] > 1
    assert not text_book.driver.find_element(*TextBookPage.PREV).is_enabled()

    text_book.next_page()
    text_book.wait_for_counter(2)
    waits.wait_for(
        text_book.driver,
        lambda d: "moonwright" not in text_book.text(),
        message="the second page still shows the first page's words",
    )
    text_book.press("ArrowLeft")
    text_book.wait_for_counter(1)
    for page in range(2, book["page_count"] + 1):
        text_book.press("ArrowRight")
        text_book.wait_for_counter(page)
    assert not text_book.driver.find_element(*TextBookPage.NEXT).is_enabled()


def test_a_markdown_book_is_drawn_as_markdown(text_book: TextBookPage, api: ApiClient) -> None:
    text_book.open_book(book_named(api, "Quick Rules")["id"])
    page = text_book.markdown()

    def texts(selector: str) -> list[str]:
        return [el.text for el in page.find_elements(By.CSS_SELECTOR, selector)]

    assert texts("h1") == ["Quick Rules"]
    assert texts("h2:not(.sr-only)") == ["Charms"]
    assert texts("h3") == ["Dustlight"]
    assert texts("th") == ["Charm", "Kind", "Cost"]
    assert texts("td") == ["Dustlight", "Glow", "2", "Hushwing", "Quiet", "3"]
    assert texts("ul > li") == ["Lights a room", "Draws smaller moths"]
    assert texts("blockquote") == ["Never cast it near wool."]
    # The frontmatter is set apart from the page, like a block of code.
    assert texts("pre") == ["title: Quick Rules\ntags:\n- moths", "glow = 2d6 + nerve"]
    # A stat block keeps one property to a line.
    assert "Cost: 2 breath\nRange: arm's reach\nLasts: one candle" in page.text
    for markup in ("**", "| ---", "# Quick Rules", "```", "[^1]"):
        assert markup not in page.text


def test_a_markdown_book_only_links_and_loads_what_it_can(
    text_book: TextBookPage, api: ApiClient
) -> None:
    """A neighbouring file, a footnote's arrow and a picture lead nowhere from the reader."""
    text_book.open_book(book_named(api, "Quick Rules")["id"])
    page = text_book.markdown()
    (link,) = page.find_elements(By.TAG_NAME, "a")
    assert link.get_attribute("href") == "https://example.com/guild"
    assert link.get_attribute("target") == "_blank"
    assert "the errata" in page.text
    assert not page.find_elements(By.TAG_NAME, "img")
    assert "A moth at a lamp" in page.text
    # HTML in the file is shown, not run.
    assert "Snuff it<br>quickly." in page.text
    assert "Wet fingers help." in page.text


def test_a_plain_text_document_is_shown_as_written(
    text_book: TextBookPage, api: ApiClient
) -> None:
    text_book.open_book(book_named(api, "Errata")["id"])
    assert "# Errata" in text_book.text()
    assert not text_book.has(TextBookPage.MARKDOWN)


def test_a_short_text_document_has_nothing_to_turn(
    text_book: TextBookPage, api: ApiClient
) -> None:
    text_book.open_book(book_named(api, "Errata")["id"])
    assert "Errata" in text_book.text()
    assert not text_book.has(TextBookPage.NEXT)
    assert not text_book.offers_panel(BOOKMARKS)
    assert not text_book.offers_panel(SEARCH)


def test_a_rich_text_document_is_shown_without_its_markup(
    text_book: TextBookPage, api: ApiClient
) -> None:
    text_book.open_book(book_named(api, "Designer Notes")["id"])
    words = text_book.text()
    assert "Designer Notes" in words
    assert "\\par" not in words and "rtf1" not in words


def test_a_link_to_a_page_of_a_text_document_opens_there(
    text_book: TextBookPage, api: ApiClient
) -> None:
    """Search results link to the page they found the words on."""
    text_book.open_book(book_named(api, "Quick Rules")["id"], page=2)
    text_book.text()
    text_book.wait_for_counter(2)


# --------------------------------------------------------------------------
# Pictures and archives
# --------------------------------------------------------------------------


def test_a_picture_is_one_page_that_can_be_favorited_and_downloaded(
    reader: BookReaderPage, api: ApiClient, destructive: None
) -> None:
    book = book_named(api, "Moth Handout")
    reader.open_book(book["id"])
    reader.wait_for_image_book()
    assert not reader.has(BookReaderPage.NEXT)
    assert not reader.has(BookReaderPage.MORE)
    link = reader.find(L.aria("reader.downloadFile", tag="a"))
    assert f"/books/{book['id']}/file" in link.get_attribute("href")

    add, remove = L.aria("reader.addToFavorites"), L.aria("reader.removeFromFavorites")
    reader.click(add)
    try:
        waits.visible(reader.driver, remove)
        reader.driver.refresh()
        waits.visible(reader.driver, remove)
    finally:
        api.remove_favorite("book", book["id"])


def test_an_archive_says_why_it_cannot_be_read(reader: BookReaderPage, api: ApiClient) -> None:
    book = book_named(api, "Handout Pack")
    reader.open_book(book["id"])
    waits.visible(reader.driver, L.text("reader.archiveNotViewable", tag="p"))
    assert reader.driver.find_element(
        By.CSS_SELECTOR, f'a[download][href*="/books/{book["id"]}/file"]'
    ).is_displayed()
    assert not reader.has(BookReaderPage.PAGE_INPUT)


# --------------------------------------------------------------------------
# Books that cannot be opened
# --------------------------------------------------------------------------


def test_a_book_that_is_gone_says_so_and_leads_back(reader: BookReaderPage) -> None:
    reader.open_book("no-such-book")
    assert reader.alert_text() == t("reader.notFound")
    assert reader.find(L.aria("common.back", tag="button")).is_displayed()


@pytest.fixture
def explicit_book(api: ApiClient, destructive: None) -> Iterator[dict]:
    book = book_named(api, "Nine Fathoms")
    api.patch(f"/books/{book['id']}", json={"is_explicit": True})
    yield book
    api.patch(f"/books/{book['id']}", json={"is_explicit": False})


def test_an_explicit_book_is_not_opened_for_someone_who_turned_them_off(
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    as_user: Callable[..., LoginPage],
    explicit_book: dict,
    temp_user: dict,
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    reader = BookReaderPage(driver, settings)
    reader.open_book(explicit_book["id"])
    reader.wait_for_page(1)

    api.patch(f"/users/{temp_user['id']}", json={"allow_explicit": False})
    reader.open_book(explicit_book["id"])
    # As if there were no such book: the message gives away nothing, the title
    # least of all.
    assert reader.alert_text() == t("reader.notFound")
    assert not reader.has_text_anywhere(explicit_book["title"])
