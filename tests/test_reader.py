"""The book reader."""
from __future__ import annotations

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient
from grimoire_e2e.config import Settings
from grimoire_e2e.pages import BookReaderPage, LoginPage

pytestmark = pytest.mark.reader


def _first_book(api: ApiClient, mime_prefix: str) -> dict:
    """The first indexed book of a type, or skip.

    A realistic library mixes PDFs with images and archives indexed as books,
    so "the first book" says nothing about which reader path a test exercises.
    """
    book = next(
        (
            b
            for b in api.list_books(limit=500)
            if b.get("mime_type", "").startswith(mime_prefix)
            and b.get("page_count")
            and not b.get("is_missing")
        ),
        None,
    )
    if book is None:
        pytest.skip(f"library has no {mime_prefix}* books indexed")
    return book


def test_book_reader_renders_a_page(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    """A PDF page goes through the server-side render (PyMuPDF -> WebP)."""
    book = _first_book(api, "application/pdf")

    reader = BookReaderPage(driver, settings)
    reader.open_book(book["id"])
    # Server-side render on a cold cache is genuinely slow; uses slow_timeout.
    assert reader.wait_for_page_render().is_displayed()


def test_book_reader_shows_an_image_book(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    """An image indexed as a book is served as the file itself, token in hand."""
    book = _first_book(api, "image/")

    reader = BookReaderPage(driver, settings)
    reader.open_book(book["id"])
    assert reader.wait_for_image_book().is_displayed()
