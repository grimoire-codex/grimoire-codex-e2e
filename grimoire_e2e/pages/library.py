"""Library browsing: the system grid, a system's books, and the reader."""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .components import SortFilterBar

#: The shared loading spinner (components/Spinner.jsx).
SPINNER = L.aria("common.loading", tag="svg")


class LibraryPage(BasePage):
    """The library home: recent books, special collections, and the system grid."""

    path = "/library"

    # Every system link goes to its detail route. Grid cards carry the system's
    # name as aria-label (CardLink); the special-collection chips do not.
    SYSTEM_CARDS = (By.CSS_SELECTOR, 'a[href^="/library/system/"][aria-label]')
    SPECIAL_CHIPS = (By.CSS_SELECTOR, 'a[href^="/library/system/"]:not([aria-label])')
    BOOK_CARDS = (By.CSS_SELECTOR, 'a[href^="/library/book/"]')
    SORT_FILTER_BAR = SortFilterBar.ROOT
    GROUP_TOGGLE = (By.ID, "system-group-toggle")
    RECENT_TOGGLE = (
        By.XPATH,
        "//button[@aria-expanded]"
        f"[normalize-space(.)={L.xpath_string(t('library.recentlyOpened'))}]",
    )
    REMOVE_RECENT = L.aria("library.removeFromRecent", tag="button")

    def __init__(self, driver, settings=None) -> None:
        super().__init__(driver, settings)
        self.bar = SortFilterBar(driver)

    def wait_loaded(self) -> None:
        """Wait until the library has settled into content or an empty state.

        An empty library is a legitimate state, so this waits for the shell and
        for the systems fetch to resolve (the spinner to go) rather than for
        cards that may never come.
        """
        self.wait_for_app_shell()
        waits.url_contains(self.driver, "/library")
        # The section heading renders in both the populated and the empty
        # state, and only once the systems fetch has resolved.
        heading = L.text("library.title", tag="h2")
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*heading) and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
            message="library never finished loading",
        )

    # -- grid -------------------------------------------------------------

    def system_cards(self) -> list[WebElement]:
        return self.driver.find_elements(*self.SYSTEM_CARDS)

    def grid_ids(self) -> list[str]:
        """System ids in the grid, in display order."""
        return [_id_from_href(a.get_attribute("href")) for a in self.system_cards()]

    def grid_names(self) -> list[str]:
        return [a.get_attribute("aria-label") or "" for a in self.system_cards()]

    def wait_for_grid(self, predicate, message: str = "grid never reached the expected state"):
        return waits.wait_for(self.driver, lambda d: predicate(self.grid_ids()), message=message)

    def special_chip_ids(self) -> list[str]:
        chips = self.driver.find_elements(*self.SPECIAL_CHIPS)
        return [_id_from_href(a.get_attribute("href")) for a in chips]

    def has_subtitle(self, key: str, **values) -> bool:
        return self.has(L.text(key, tag="p", **values))

    def card_text(self, system_id: str) -> str:
        """Everything a grid card shows (name, count, genre and tag chips).

        The card link is a transparent overlay inside the card, so the card
        itself is the link's parent.
        """
        link = self.driver.find_element(
            By.CSS_SELECTOR, f'a[href="/library/system/{system_id}"][aria-label]'
        )
        return waits.safe_text(link.find_element(By.XPATH, ".."))

    def is_link(self, system_id: str) -> bool:
        return self.has((By.CSS_SELECTOR, f'a[href="/library/system/{system_id}"][aria-label]'))

    def open_system(self, system_id: str) -> None:
        waits.clickable(
            self.driver, (By.CSS_SELECTOR, f'a[href="/library/system/{system_id}"]')
        ).click()
        waits.url_contains(self.driver, f"/library/system/{system_id}")

    def open_first_system(self) -> None:
        waits.visible(self.driver, self.SYSTEM_CARDS).click()
        waits.url_contains(self.driver, "/library/system/")

    def book_cards(self) -> list[WebElement]:
        return self.driver.find_elements(*self.BOOK_CARDS)

    def open_first_book(self) -> None:
        waits.visible(self.driver, self.BOOK_CARDS).click()
        waits.url_contains(self.driver, "/library/book/")

    # -- container grouping -------------------------------------------------

    def has_group_toggle(self) -> bool:
        return self.has(self.GROUP_TOGGLE)

    def is_grouped(self) -> bool:
        return self.driver.find_element(*self.GROUP_TOGGLE).is_selected()

    def set_grouped(self, grouped: bool) -> None:
        if self.is_grouped() != grouped:
            # The checkbox is visually replaced by the switch; its label is the
            # clickable control.
            self.driver.find_element(
                By.CSS_SELECTOR, 'label[for="system-group-toggle"]'
            ).click()
            waits.wait_for(self.driver, lambda d: self.is_grouped() == grouped)

    # -- bulk selection -----------------------------------------------------

    def card_by_name(self, name: str) -> WebElement:
        """A system card by its displayed name — the only handle in select mode,
        where cards stop being links."""
        return waits.visible(self.driver, L.literal_text(name))

    def toggle_card(self, name: str) -> None:
        self.card_by_name(name).click()

    # -- recently opened -----------------------------------------------------

    def has_recent(self) -> bool:
        return self.has(self.RECENT_TOGGLE)

    def recent_expanded(self) -> bool:
        toggle = self.driver.find_element(*self.RECENT_TOGGLE)
        return toggle.get_attribute("aria-expanded") == "true"

    def toggle_recent(self) -> None:
        before = self.recent_expanded()
        self.driver.find_element(*self.RECENT_TOGGLE).click()
        waits.wait_for(self.driver, lambda d: self.recent_expanded() != before)

    def recent_titles(self) -> list[str]:
        """Titles in the recent strip; each item is the parent of its remove button."""
        return [
            waits.safe_text(b.find_element(By.XPATH, "..")).replace("✕", "").strip().split("\n")[0]
            for b in self.driver.find_elements(*self.REMOVE_RECENT)
            if b.is_displayed()
        ]

    def remove_recent(self, title: str) -> None:
        item = self.driver.find_element(
            By.XPATH,
            f"//button[@aria-label={L.xpath_string(t('library.removeFromRecent'))}]"
            f"/parent::div[.//*[normalize-space(.)={L.xpath_string(title)}]]",
        )
        item.find_element(*self.REMOVE_RECENT).click()

    def open_recent(self, title: str) -> None:
        waits.clickable(
            self.driver,
            (
                By.XPATH,
                f"//button[@aria-label={L.xpath_string(t('library.removeFromRecent'))}]"
                f"/parent::div//*[normalize-space(.)={L.xpath_string(title)}]",
            ),
        ).click()
        waits.url_contains(self.driver, "/library/book/")


def _id_from_href(href: str | None) -> str:
    return (href or "").rstrip("/").rsplit("/", 1)[-1]


class BookReaderPage(BasePage):
    """The PDF/EPUB reader. Page images render server-side, so waits here use
    the slow timeout — a cold page cache means a real render round trip."""

    CANVAS = (By.CSS_SELECTOR, "canvas, img[src*='/page/']")
    #: An image indexed as a one-page book (a handout or map inside an
    #: adventure folder) is shown as the file itself, not a server render.
    IMAGE_BOOK = (By.CSS_SELECTOR, "img[src*='/api/books/'][src$='/file']")

    def open_book(self, book_id: str) -> None:
        self.driver.get(self.settings.url(f"/library/book/{book_id}"))

    def wait_for_page_render(self, timeout: Optional[int] = None) -> WebElement:
        return waits.visible(
            self.driver, self.CANVAS, timeout or self.settings.slow_timeout
        )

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
