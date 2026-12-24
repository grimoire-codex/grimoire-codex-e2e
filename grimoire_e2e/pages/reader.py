"""The book reader (/library/book/:id).

PDFs render page by page as server-side images ("page" and "spread" modes) or
in the browser's own viewer ("pdf" mode, an iframe of the file). Images
indexed as books are shown as the file itself, text documents in their own
viewer, and archives get a download in place of a reader.

Page images render server-side, so waits on them use the slow timeout — a
cold page cache means a real render round trip.
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qs, urlparse

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage

_PAGE_IN_SRC = re.compile(r"/page/(\d+)")
_ZOOM = re.compile(r"^(\d+)%$")


class BookReaderPage(BasePage):
    CANVAS = (By.CSS_SELECTOR, "canvas, img[src*='/page/']")
    PAGE_IMAGES = (By.CSS_SELECTOR, "img[src*='/page/']")
    #: An image indexed as a one-page book (a handout or map inside an
    #: adventure folder) is shown as the file itself, not a server render.
    IMAGE_BOOK = (By.CSS_SELECTOR, "img[src*='/api/books/'][src$='/file']")
    PDF_FRAME = (By.CSS_SELECTOR, "iframe[src*='/file']")

    PAGE_INPUT = (By.ID, "reader-page-input")
    PREV = L.aria("reader.previousPage", tag="button")
    NEXT = L.aria("reader.nextPage", tag="button")
    BACK = L.aria("reader.back", tag="button")
    ZOOM_IN = L.aria("reader.zoomIn", tag="button")
    ZOOM_OUT = L.aria("reader.zoomOut", tag="button")
    ZOOM_RESET = L.aria("reader.zoomReset", tag="button")
    BOOKMARK_PAGE = L.title("reader.bookmarkPage", tag="button")
    MORE = L.aria("bookActions.menu", tag="button")
    MENU_ITEMS = (By.CSS_SELECTOR, '[role="menu"] [role^="menuitem"]')
    SIDEBAR = (By.CSS_SELECTOR, '[data-testid="reader-sidebar"]')
    SEARCH_INPUT = (By.ID, "search-sidebar-input")
    BOOKMARK_LABEL = (By.ID, "bookmark-label")
    BOOKMARK_NOTES = (By.ID, "bookmark-notes")

    def open_book(
        self, book_id: str, page: Optional[int] = None, view: Optional[str] = None
    ) -> None:
        params = (("page", page), ("view", view))
        query = "&".join(f"{k}={v}" for k, v in params if v is not None)
        path = f"/library/book/{book_id}" + (f"?{query}" if query else "")
        self.driver.get(self.settings.url(path))

    def wait_for_page_render(self, timeout: Optional[int] = None) -> WebElement:
        return waits.visible(self.driver, self.CANVAS, timeout or self.settings.slow_timeout)

    def wait_for_image_book(self, timeout: Optional[int] = None) -> WebElement:
        """Wait for the image book to be shown *and* actually decoded.

        Visible is not enough: a broken <img> still lays out. `naturalWidth`
        stays 0 unless the authenticated `/file` request returned an image.
        """
        budget = timeout or self.settings.slow_timeout
        image = waits.visible(self.driver, self.IMAGE_BOOK, budget)
        waits.wait_for(
            self.driver,
            lambda d: d.execute_script(
                "return arguments[0].complete && arguments[0].naturalWidth > 0", image
            ),
            timeout=budget,
            message="image book never finished loading",
        )
        return image

    # -- pages ------------------------------------------------------------

    def shown_pages(self) -> list[int]:
        """Page numbers of the page images currently displayed, left to right.

        Read in one script: the reader swaps its <img> elements as pages turn
        and preload, so element-by-element reads race into stale references.
        """
        return self.driver.execute_script(
            """
            return [...document.querySelectorAll("img[src*='/page/']")]
              .filter(i => i.offsetParent !== null && getComputedStyle(i).visibility !== 'hidden')
              .map(i => { const m = i.getAttribute('src').match(/\\/page\\/(\\d+)/);
                          return m ? Number(m[1]) : null; })
              .filter(n => n !== null);
            """
        )

    def page_number(self) -> int:
        return int(waits.visible(self.driver, self.PAGE_INPUT).get_attribute("value") or 0)

    def url_page(self) -> Optional[int]:
        values = parse_qs(urlparse(self.driver.current_url).query).get("page")
        return int(values[0]) if values else None

    def url_view(self) -> Optional[str]:
        values = parse_qs(urlparse(self.driver.current_url).query).get("view")
        return values[0] if values else None

    def wait_for_page(self, page: int) -> None:
        """Wait until the reader is on `page`: input, URL and image all agree."""
        waits.wait_for(
            self.driver,
            lambda d: self.page_number() == page and page in self.shown_pages(),
            timeout=self.settings.slow_timeout,
            message=f"reader never settled on page {page} (showing {self.shown_pages()})",
        )

    def next_page(self) -> None:
        waits.clickable(self.driver, self.NEXT).click()

    def previous_page(self) -> None:
        waits.clickable(self.driver, self.PREV).click()

    def go_to_page(self, page: int) -> None:
        box = waits.visible(self.driver, self.PAGE_INPUT)
        box.click()
        # Select the current value so typing replaces it. A select-all chord is
        # platform-specific (Cmd on macOS), and clear() bypasses React's onChange.
        self.driver.execute_script("arguments[0].select()", box)
        box.send_keys(str(page), Keys.ENTER)

    def press(self, key: str) -> None:
        """Fire a reader shortcut, by `KeyboardEvent.key` name ("ArrowRight", "?", "f").

        Dispatched as a DOM event rather than typed through WebDriver: native
        key synthesis maps punctuation through the host's keyboard layout, so
        "+" can arrive as "}" on one machine and "+" on the next. The reader
        listens on `window`, so this exercises the same handler a real key does.
        """
        self.driver.execute_script(
            "document.activeElement && document.activeElement.blur();"
            "document.body.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: arguments[0], bubbles: true, cancelable: true}));",
            key,
        )

    # -- zoom -------------------------------------------------------------

    #: The zoom readout between the -/+ buttons, announced to screen readers.
    ZOOM_LEVEL = (By.CSS_SELECTOR, 'span[aria-live="polite"]')

    def zoom_percent(self) -> int:
        for el in self.driver.find_elements(*self.ZOOM_LEVEL):
            match = _ZOOM.match(waits.safe_text(el).strip())
            if match:
                return int(match.group(1))
        raise AssertionError("no zoom percentage shown")

    def click(self, locator: waits.Locator, timeout: Optional[int] = None) -> None:
        waits.clickable(self.driver, locator, timeout).click()

    # -- side panels --------------------------------------------------------

    def panel_button(self, key: str) -> WebElement:
        return waits.clickable(self.driver, L.title(key, tag="button"))

    def sidebar(self) -> Optional[WebElement]:
        found = [e for e in self.driver.find_elements(*self.SIDEBAR) if e.is_displayed()]
        return found[0] if found else None

    def wait_for_sidebar(self, title_key: str) -> WebElement:
        expected = t(title_key)
        return waits.wait_for(
            self.driver,
            lambda d: (s := self.sidebar()) is not None and expected in waits.safe_text(s) and s,
            message=f"sidebar {expected!r} never opened",
        )

    def wait_sidebar_closed(self) -> None:
        waits.wait_for(self.driver, lambda d: self.sidebar() is None, message="sidebar stayed open")

    def toc_entries(self) -> list[WebElement]:
        sidebar = self.sidebar()
        return sidebar.find_elements(By.CSS_SELECTOR, "button[title]") if sidebar else []

    def search_hits(self) -> list[int]:
        """Page numbers of the search panel's results ("p. 12"), in order."""
        return self.driver.execute_script(
            """
            const bar = document.querySelector('[data-testid="reader-sidebar"]');
            if (!bar) return [];
            return [...bar.querySelectorAll('button')]
              .map(b => (b.textContent.match(/\\bp\\. (\\d+)/) || [])[1])
              .filter(Boolean).map(Number);
            """
        )

    def open_search_hit(self, page: int) -> None:
        """Click the result for `page`, re-finding it until the list stops changing."""

        def click(driver) -> bool:
            buttons = driver.find_elements(By.CSS_SELECTOR, '[data-testid="reader-sidebar"] button')
            for button in buttons:
                try:
                    if re.search(rf"\bp\. {page}\b", button.text):
                        button.click()
                        return True
                except StaleElementReferenceException:
                    return False
            return False

        waits.wait_for(self.driver, click, message=f"no search result for page {page}")

    # -- more menu ----------------------------------------------------------

    def open_more_menu(self) -> list[WebElement]:
        waits.clickable(self.driver, self.MORE).click()

        def items(driver):
            found = driver.find_elements(*self.MENU_ITEMS)
            return found if found and all(waits.safe_text(i) for i in found) else None

        return waits.wait_for(self.driver, items, message="reader menu never opened")

    def menu_item(self, key: str, **values) -> WebElement:
        expected = t(key, **values)
        return next(
            i for i in self.open_more_menu() if waits.safe_text(i).strip().startswith(expected)
        )

    def mode(self) -> str:
        """The view mode, as the reader records it in the URL (`page` has no param)."""
        return self.url_view() or "page"

    def set_mode(self, key: str) -> None:
        self.menu_item(f"reader.{key}").click()

    def menu_labels(self) -> list[str]:
        """What the ⋮ menu offers. It is closed again afterwards."""
        labels = [waits.safe_text(i).split("\n")[0].strip() for i in self.open_more_menu()]
        self.close_more_menu()
        return labels

    def close_more_menu(self) -> None:
        self.driver.switch_to.active_element.send_keys(Keys.ESCAPE)
        waits.gone(self.driver, self.MENU_ITEMS)

    def menu_checked(self, key: str) -> bool:
        """Whether a tickable menu item is ticked, with the menu already open."""
        expected = t(key)
        item = next(
            i
            for i in self.driver.find_elements(*self.MENU_ITEMS)
            if waits.safe_text(i).strip().startswith(expected)
        )
        return item.get_attribute("aria-checked") == "true"

    # -- what is on the page -------------------------------------------------

    def wait_for_page_image(self) -> None:
        """Wait until a page's picture has really arrived, not just its frame."""
        waits.wait_for(
            self.driver,
            lambda d: d.execute_script(
                "return [...document.querySelectorAll(\"img[src*='/page/']\")]"
                ".some(i => i.offsetParent && i.complete && i.naturalWidth > 0);"
            ),
            timeout=self.settings.slow_timeout,
            message="page image never decoded",
        )

    def offers_panel(self, key: str) -> bool:
        """Whether the toolbar has a button for a side panel."""
        return self.has(L.title(key, tag="button"))

    def highlighted_words(self) -> list[str]:
        """Words marked on the page, by a search or by a bookmark of a passage."""
        return self.driver.execute_script(
            "return [...document.querySelectorAll('.text-overlay-word')]"
            ".filter(w => w.style.backgroundColor).map(w => w.textContent.trim());"
        )

    def wait_for_highlight(self, words: set[str]) -> None:
        waits.wait_for(
            self.driver,
            lambda d: set(self.highlighted_words()) == words,
            timeout=self.settings.slow_timeout,
            message=f"{words} never marked on the page (marked: {self.highlighted_words()})",
        )

    def word(self, text: str) -> WebElement:
        """One word in the selectable text that lies over a page's picture."""

        def find(driver):
            for word in driver.find_elements(By.CSS_SELECTOR, ".text-overlay-word"):
                if (word.get_attribute("textContent") or "").strip() == text:
                    return word
            return None

        return waits.wait_for(
            self.driver,
            find,
            timeout=self.settings.slow_timeout,
            message=f"the page has no selectable word {text!r}",
        )

    def alert_text(self) -> str:
        """The message shown in place of a book that cannot be opened."""
        return waits.visible(
            self.driver, (By.CSS_SELECTOR, 'main [role="alert"]'), self.settings.slow_timeout
        ).text


class TextBookPage(BookReaderPage):
    """The reader a .txt, .md or .rtf file gets: its words, not a picture of them."""

    #: A .md file is drawn as Markdown, the others as they were written.
    MARKDOWN = (By.CSS_SELECTOR, "div.wiki-markdown[data-selectable]")
    PLAIN = (By.CSS_SELECTOR, "pre[data-selectable]")
    CONTENT = (By.CSS_SELECTOR, f"{MARKDOWN[1]}, {PLAIN[1]}")
    COUNTER = (By.XPATH, "//span[contains(., ' / ') and preceding-sibling::button]")

    def text(self) -> str:
        return waits.visible(self.driver, self.CONTENT, self.settings.slow_timeout).text

    def markdown(self) -> WebElement:
        """The page of a .md file, drawn as Markdown."""
        return waits.visible(self.driver, self.MARKDOWN, self.settings.slow_timeout)

    def counter(self) -> tuple[int, int]:
        """The page shown and how many there are."""
        page, total = waits.visible(self.driver, self.COUNTER).text.split("/")
        return int(page), int(total)

    def wait_for_counter(self, page: int) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.counter()[0] == page,
            message=f"the document never turned to page {page}",
        )
