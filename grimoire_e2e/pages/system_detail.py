"""A game system's page (/library/system/:id, or /armory/system/:id for a wargame).

Three shapes share the route: an ordinary system (category shelves of books),
a container (a grid of child systems), and the system-agnostic collection
(an ordinary shelf whose categories are its subfolders).
"""
from __future__ import annotations

import re
from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .components import BulkBar, SortFilterBar
from .library import _CARDS_JS, SPINNER

_BOOK_ID = re.compile(r"/books?/([^/?]+)")
_COUNT = re.compile(r"\((\d+)\)\s*$")


class SystemDetailPage(BasePage):
    HEADING = (By.CSS_SELECTOR, "main h1")
    SEARCH = (By.ID, "system-detail-search")
    SEARCH_CLEAR = (By.XPATH, "//input[@id='system-detail-search']/following-sibling::button")
    GROUP_TOGGLE = (By.ID, "category-group-toggle")
    #: A book opens in the reader, or downloads when there is nothing to read.
    BOOK_LINKS = (
        By.CSS_SELECTOR,
        'main a[href^="/library/book/"][aria-label], main a[download][href*="/books/"][aria-label]',
    )
    BTN_ROW = (By.CSS_SELECTOR, ".system-btn-row")
    EDIT = L.button("common.edit")
    DONE_EDITING = L.button("systemDetail.done")
    DOWNLOAD_ALL = L.title("systemDetail.downloadAllTitle", tag="button")
    CATEGORY_DOWNLOAD = L.title("systemDetail.download", tag="button")
    RESCAN = L.aria("rescan.button.title", tag="button")
    #: Over the books a collection keeps for all of its systems.
    SHARED_BOOKS = (By.ID, "container-books-heading")
    PAGE_HITS = (By.CSS_SELECTOR, 'main a[href^="/library/book/"][href*="?page="]')
    #: Which kind of rescan to run, in the dialog the rescan button opens.
    RESCAN_MODES = (By.CSS_SELECTOR, 'input[name="rescan-mode"]')
    CHANGED_NOTICE = L.text("library.changed.message", tag="*")
    SHOW_CHANGES = L.button("library.changed.show")
    COLLAPSE_ALL = L.button("common.collapseAll")
    EXPAND_ALL = L.button("common.expandAll")
    MENU_ITEMS = (By.CSS_SELECTOR, '[role="menu"] [role="menuitem"]')

    def __init__(self, driver, settings=None) -> None:
        super().__init__(driver, settings)
        self.bar = SortFilterBar(driver)

    def open_system(self, system_id: str, base: str = "/library") -> "SystemDetailPage":
        self.driver.get(self.settings.url(f"{base}/system/{system_id}"))
        return self

    def wait_loaded(self, name: str) -> None:
        """Wait for the system's heading and for its first shelf fetch to land."""
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: name in self.heading() and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
            message=f"system page for {name!r} never finished loading",
        )
        self.wait_for_fade_in()

    def heading(self) -> str:
        return " ".join(waits.safe_text(h) for h in self.driver.find_elements(*self.HEADING))

    def page_text(self) -> str:
        return waits.safe_text(self.driver.find_element(By.TAG_NAME, "main"))

    # -- navigation -----------------------------------------------------------

    def back_button(self, key: str, **values) -> WebElement:
        """The way back out: a link on a system, a button on a container."""
        label = L.xpath_string(t(key, **values))
        return waits.clickable(
            self.driver,
            (By.XPATH, f"//main//*[self::a or self::button][normalize-space(.)={label}]"),
        )

    def child_cards(self, base: str = "/library") -> list[dict]:
        """A container's systems in display order, as `{id, name, label}`."""
        return self.driver.execute_script(_CARDS_JS, base)

    def child_system_ids(self, base: str = "/library") -> list[str]:
        return [c["id"] for c in self.child_cards(base)]

    # -- books --------------------------------------------------------------

    def book_ids(self) -> list[str]:
        """Books on screen, in order, from their links."""
        return [
            _BOOK_ID.search(a.get_attribute("href") or "").group(1)
            for a in self.driver.find_elements(*self.BOOK_LINKS)
        ]

    def book_titles(self) -> list[str]:
        prefix, suffix = t("bookRow.openBook", title="\0").split("\0")
        links = self.driver.find_elements(*self.BOOK_LINKS)
        labels = [a.get_attribute("aria-label") or "" for a in links]
        return [label[len(prefix) : len(label) - len(suffix) or None] for label in labels]

    def book_link(self, title: str) -> WebElement:
        """A book's card link, scrolling the shelf until its page has loaded."""
        locator = L.aria_text(t("bookRow.openBook", title=title), tag="a")

        def find(driver):
            found = [e for e in driver.find_elements(*locator) if e.is_displayed()]
            if not found:
                self.scroll_to_bottom()
            return found[0] if found else None

        link = waits.wait_for(
            self.driver, find, timeout=self.settings.slow_timeout, message=f"no card for {title!r}"
        )
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", link)
        return link

    def book_card(self, title: str) -> WebElement:
        """The card containing a book's link (the link is an overlay inside it)."""
        return self.book_link(title).find_element(By.XPATH, "..")

    def wait_for_book_count(self, count: int, message: str = "") -> None:
        waits.wait_for(
            self.driver,
            lambda d: len(set(self.book_ids())) == count,
            timeout=self.settings.slow_timeout,
            message=message or f"never showed {count} books",
        )

    def scroll_to_bottom(self) -> None:
        # <main> is the app's scroll container (AppShell); the load-more
        # sentinel observes intersection with it.
        self.driver.execute_script(
            "const m = document.querySelector('main'); m.scrollTop = m.scrollHeight;"
        )

    # -- grouping / sections -------------------------------------------------

    def is_grouped(self) -> bool:
        return self.driver.find_element(*self.GROUP_TOGGLE).is_selected()

    def set_grouped(self, grouped: bool) -> None:
        if self.is_grouped() != grouped:
            self.driver.find_element(By.CSS_SELECTOR, 'label[for="category-group-toggle"]').click()
            waits.wait_for(self.driver, lambda d: self.is_grouped() == grouped)

    def sections(self) -> list[WebElement]:
        """Category headers, each "<icon> Label (count)".

        A category is an h2; the folders inside one are not headings.
        """
        return self.driver.find_elements(By.CSS_SELECTOR, "main h2 > button[aria-expanded]")

    def section_labels(self) -> list[str]:
        return [_COUNT.sub("", waits.safe_text(h)).strip() for h in self.sections()]

    def section_counts(self) -> dict[str, int]:
        """Category label -> the count shown beside it."""
        out: dict[str, int] = {}
        for header in self.sections():
            text = waits.safe_text(header)
            match = _COUNT.search(text)
            if match:
                out[_COUNT.sub("", text).strip()] = int(match.group(1))
        return out

    @staticmethod
    def folder_locator(name: str) -> waits.Locator:
        """The header of a folder inside a category; its heading is an h3 or deeper."""
        starts = " or ".join(
            f"starts-with(normalize-space(.), {L.xpath_string(f'{name}{gap}(')})"
            for gap in ("", " ")
        )
        return (
            By.XPATH,
            f"//main//*[self::h3 or self::h4 or self::h5]/button[@aria-expanded][{starts}]",
        )

    def folder(self, name: str) -> WebElement:
        return waits.visible(self.driver, self.folder_locator(name))

    def section(self, label: str) -> WebElement:
        return next(h for h in self.sections() if waits.safe_text(h).startswith(label))

    @staticmethod
    def is_expanded(header: WebElement) -> bool:
        return header.get_attribute("aria-expanded") == "true"

    # -- search --------------------------------------------------------------

    def search(self, query: str) -> None:
        box = waits.visible(self.driver, self.SEARCH)
        box.clear()
        box.send_keys(query)

    def page_hits(self) -> list[WebElement]:
        """Links to the pages a search inside the system found."""
        return self.driver.find_elements(*self.PAGE_HITS)

    def wait_for_search_text(self, key: str, **values) -> None:
        expected = t(key, **values)
        waits.wait_for(
            self.driver,
            lambda d: expected in self.page_text(),
            timeout=self.settings.slow_timeout,
            message=f"search never showed {expected!r}",
        )

    def clear_search(self) -> None:
        waits.clickable(self.driver, self.SEARCH_CLEAR).click()
        waits.wait_for(
            self.driver, lambda d: not d.find_element(*self.SEARCH).get_attribute("value")
        )

    # -- header actions ------------------------------------------------------

    def system_favorite(self) -> WebElement:
        row = waits.visible(self.driver, self.BTN_ROW)
        return row.find_element(By.CSS_SELECTOR, "button.reveal-on-focus")

    def system_is_favorite(self) -> bool:
        return self.system_favorite().get_attribute("aria-label") == t("common.removeFromFavorites")

    def toggle_system_favorite(self) -> None:
        before = self.system_is_favorite()
        self.system_favorite().click()
        waits.wait_for(self.driver, lambda d: self.system_is_favorite() != before)

    def field(self, field_id: str) -> WebElement:
        return waits.visible(self.driver, (By.ID, field_id))

    def set_field(self, field_id: str, value: str) -> None:
        box = self.field(field_id)
        box.clear()
        box.send_keys(value)

    def save_editor(self) -> None:
        waits.clickable(self.driver, L.button("systemEditor.saveChanges")).click()

    # -- pins and rescans ------------------------------------------------------

    def pin_button(self, name: str) -> WebElement:
        return waits.clickable(self.driver, L.aria("pins.pin", tag="button", name=name))

    def set_pinned(self, name: str, pinned: bool) -> None:
        if (self.pin_button(name).get_attribute("aria-pressed") == "true") != pinned:
            self.pin_button(name).click()
        waits.wait_for(
            self.driver,
            lambda d: (self.pin_button(name).get_attribute("aria-pressed") == "true") == pinned,
        )

    def open_rescan(self) -> WebElement:
        """Open the whole system's rescan dialog (the first button; the rest are per shelf)."""
        waits.clickable(self.driver, self.RESCAN).click()
        return self.wait_for_dialog()

    # -- per-book actions ------------------------------------------------------

    def details_button(self, title: str) -> WebElement:
        return self.book_card(title).find_element(
            *L.aria("a11y.bookDetails", tag="button", title=title)
        )

    def book_heart(self, title: str) -> WebElement:
        labels = (t("a11y.addToFavorites", name=title), t("a11y.removeFromFavorites", name=title))
        buttons = self.book_card(title).find_elements(By.CSS_SELECTOR, "button[aria-label]")
        return next(b for b in buttons if b.get_attribute("aria-label") in labels)

    def book_is_favorite(self, title: str) -> bool:
        label = self.book_heart(title).get_attribute("aria-label")
        return label == t("a11y.removeFromFavorites", name=title)

    def set_view_mode(self, mode: str) -> None:
        while self.bar.view_mode() != mode:
            self.bar.cycle_view_mode()

    def open_actions_menu(self, title: str) -> list[str]:
        """Open a book's ⋮ menu (list layout) and return its item labels."""
        row = self.book_card(title)
        row.find_element(*L.aria("a11y.bookActions", tag="button", title=title)).click()

        # The menu is measured while hidden, then positioned and shown; its
        # items have no rendered text until then.
        def labels(driver):
            texts = [waits.safe_text(i) for i in driver.find_elements(*self.MENU_ITEMS)]
            return texts if texts and all(texts) else None

        return waits.wait_for(self.driver, labels, message="actions menu never opened")

    def menu_item(self, key: str) -> WebElement:
        expected = t(key)
        items = self.driver.find_elements(*self.MENU_ITEMS)
        return next(i for i in items if waits.safe_text(i).startswith(expected))

    def book_toggle(self, title: str) -> WebElement:
        """In select mode a book is a toggle button named after it."""
        return waits.visible(
            self.driver,
            L.aria("bulk.selectItem", tag="[aria-pressed]", name=title),
        )

    def toggle_book(self, title: str) -> None:
        toggle = self.book_toggle(title)
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", toggle)
        before = toggle.get_attribute("aria-pressed")
        toggle.click()
        waits.wait_for(
            self.driver, lambda d: self.book_toggle(title).get_attribute("aria-pressed") != before
        )

    def edit_book(self, title: str) -> None:
        """Open a book's inline editor from its menu, in the flat list."""
        self.set_grouped(False)
        self.set_view_mode("list")
        self.open_actions_menu(title)
        self.menu_item("bookActions.edit").click()
        waits.gone(self.driver, self.MENU_ITEMS)

    def bulk_bar(self) -> BulkBar:
        return BulkBar(self.driver)

    def dialog(self) -> Optional[WebElement]:
        dialogs = [d for d in self.driver.find_elements(*self.DIALOG) if d.is_displayed()]
        return dialogs[0] if dialogs else None

    def wait_for_dialog(self) -> WebElement:
        """The dialog that is opening, once it can be read."""
        dialog = waits.wait_for(self.driver, lambda d: self.dialog())
        self.wait_for_fade_in()
        return dialog

    def close_dialog(self) -> None:
        dialog = waits.wait_for(self.driver, lambda d: self.dialog())
        dialog.find_element(*self.CLOSE).click()
        waits.wait_for(self.driver, lambda d: self.dialog() is None)
