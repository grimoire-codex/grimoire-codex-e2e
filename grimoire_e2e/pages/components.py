"""Controls shared across many pages.

The sort/filter bar, its filter modal, the saved-filters menu, the view-mode
toggle and the bulk-selection bar appear on the library, a system's books,
maps, tokens, audio and models alike. Each gets one object here so a page
object composes them rather than re-deriving their locators.
"""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t

VIEW_MODES = ("card", "compact", "list")


class FilterModal:
    """The Filters dialog opened from the sort/filter bar."""

    ROOT = L.dialog("sortFilter.filters")

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    @property
    def root(self) -> WebElement:
        # Re-found on every use: some pages re-mount the dialog when a filter
        # changes, which would leave a cached element stale.
        return waits.visible(self.driver, self.ROOT)

    def _find(self, locator: waits.Locator) -> WebElement:
        return self.root.find_element(*locator)

    def select(self, label_key: str, value: str) -> None:
        """Pick an option in one of the dropdown filters (genre, family, …)."""
        Select(self._find(L.aria(label_key, tag="select"))).select_by_value(value)

    def options(self, label_key: str) -> list[str]:
        """The concrete values a dropdown filter offers (no 'all'/presence entries)."""
        select = Select(self._find(L.aria(label_key, tag="select")))
        values = [o.get_attribute("value") or "" for o in select.options]
        return [v for v in values if v and not v.startswith("__")]

    def set_toggle(self, label_key: str, on: bool) -> None:
        """Tick or untick a boolean filter such as 'Favorites only'."""
        box = self._find(
            (
                By.XPATH,
                f".//label[span[normalize-space(.)={L.xpath_string(t(label_key))}]]"
                "/input[@type='checkbox']",
            )
        )
        if box.is_selected() != on:
            box.click()

    def search(self, query: str) -> None:
        box = self._find(L.aria("sortFilter.searchLabel", tag="input"))
        box.clear()
        box.send_keys(query)

    def pick_tags(self, *names: str, group: int = 1) -> None:
        """Tick tags, by the names shown, in one of the tag query's groups."""
        toggle = L.aria("sortFilter.tagGroupTags", tag="button", n=group)
        self._find(toggle).click()
        panel = (By.CSS_SELECTOR, '[data-testid="multiselect-panel"]')
        for name in names:
            waits.visible(self.driver, panel).find_element(*L.aria_text(name, tag="input")).click()
        self._find(toggle).click()
        waits.gone(self.driver, panel)

    def save_preset(self, name: str, as_default: bool = False) -> None:
        box = self._find(L.aria("sortFilter.savePrompt", tag="input"))
        box.clear()
        box.send_keys(name)
        if as_default:
            self._find(
                (
                    By.XPATH,
                    f".//label[normalize-space(.)={L.xpath_string(t('sortFilter.saveAsDefault'))}]"
                    "/input[@type='checkbox']",
                )
            ).click()
        self._find(L.button("common.save")).click()

    def clear(self) -> None:
        self._find(L.button("sortFilter.clear")).click()

    def is_open(self) -> bool:
        return any(e.is_displayed() for e in self.driver.find_elements(*self.ROOT))

    def close(self) -> None:
        """Close the dialog — a no-op if the page already closed it.

        The media galleries currently re-mount on every filter change, which
        takes the dialog down with them (see test_galleries.py); the filter
        still applied, so tests carry on from there.
        """
        if self.is_open():
            self._find(L.aria("common.close")).click()
        waits.gone(self.driver, self.ROOT)


class SortFilterBar:
    """The sticky sort / filters / saved-filters / view-mode row above a grid."""

    ROOT = (By.CSS_SELECTOR, '[data-testid="sort-filter-bar"]')
    SORT = L.aria("sortFilter.sort", tag="select")
    ASC = L.aria("sortFilter.ascending", tag="button")
    DESC = L.aria("sortFilter.descending", tag="button")
    FILTERS = L.aria("sortFilter.filters", tag="button")
    CLEAR = L.aria("sortFilter.clearFilters", tag="button")
    SAVED = L.aria("sortFilter.savedFilters", tag="button")
    SELECT_MODE = L.aria("common.select", tag="button")
    CANCEL_SELECT = L.aria("common.cancel", tag="button")

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def _find(self, locator: waits.Locator) -> WebElement:
        return self.root.find_element(*locator)

    def _has(self, locator: waits.Locator) -> bool:
        return bool(self.root.find_elements(*locator))

    # -- sorting ----------------------------------------------------------

    def sort_by(self, value: str) -> None:
        Select(self._find(self.SORT)).select_by_value(value)

    def sort_value(self) -> str:
        return Select(self._find(self.SORT)).first_selected_option.get_attribute("value") or ""

    def order(self) -> str:
        return "asc" if self._has(self.ASC) else "desc"

    def set_order(self, order: str) -> None:
        if self.order() != order:
            (self._find(self.ASC) if self.order() == "asc" else self._find(self.DESC)).click()
            waits.wait_for(self.driver, lambda d: self.order() == order)

    # -- filters ----------------------------------------------------------

    def open_filters(self) -> FilterModal:
        self._find(self.FILTERS).click()
        return FilterModal(self.driver)

    def active_filter_count(self) -> int:
        """The badge on the Filters button; 0 when no badge is shown."""
        text = waits.safe_text(self._find(self.FILTERS))
        digits = "".join(ch for ch in text if ch.isdigit())
        return int(digits) if digits else 0

    def can_clear(self) -> bool:
        return self._find(self.CLEAR).is_enabled()

    def clear_filters(self) -> None:
        self._find(self.CLEAR).click()
        waits.wait_for(self.driver, lambda d: not self.can_clear())

    # -- saved filters ----------------------------------------------------

    def toggle_saved_menu(self) -> None:
        self._find(self.SAVED).click()

    def saved_names(self) -> list[str]:
        """Names in the open saved-filters menu (each row's delete button names it)."""
        prefix = t("sortFilter.delete") + " "
        return [
            (b.get_attribute("aria-label") or "")[len(prefix) :]
            for b in self.root.find_elements(By.CSS_SELECTOR, "button[aria-label]")
            if (b.get_attribute("aria-label") or "").startswith(prefix)
        ]

    def apply_saved(self, name: str) -> None:
        delete = self._find(L.aria_text(f"{t('sortFilter.delete')} {name}", tag="button"))
        # The preset's own button is the first in its row; the star and the
        # delete button follow it.
        delete.find_element(By.XPATH, "../button[1]").click()

    def delete_saved(self, name: str) -> None:
        self._find(L.aria_text(f"{t('sortFilter.delete')} {name}", tag="button")).click()
        waits.wait_for(
            self.driver,
            lambda d: name not in self.saved_names(),
            message=f"saved filter {name!r} was not removed",
        )

    # -- trailing controls -------------------------------------------------

    def view_mode(self) -> Optional[str]:
        for mode in VIEW_MODES:
            label = t("library.viewMode.toggleWithMode", mode=t(f"library.viewMode.{mode}"))
            if self._has(L.aria_text(label, tag="button")):
                return mode
        return None

    def cycle_view_mode(self) -> str:
        before = self.view_mode()
        label = t("library.viewMode.toggleWithMode", mode=t(f"library.viewMode.{before}"))
        self._find(L.aria_text(label, tag="button")).click()
        waits.wait_for(self.driver, lambda d: self.view_mode() != before)
        return self.view_mode() or ""

    def has_select_mode(self) -> bool:
        return self._has(self.SELECT_MODE)

    def enter_select_mode(self) -> "BulkBar":
        self._find(self.SELECT_MODE).click()
        return BulkBar(self.driver)

    def exit_select_mode(self) -> None:
        self._find(self.CANCEL_SELECT).click()
        waits.gone(self.driver, BulkBar.ROOT)


class BulkBar:
    """The bar pinned to the bottom of a grid while items are being selected."""

    ROOT = (By.CSS_SELECTOR, ".bulk-bar")
    TAGS = L.aria("bulk.tagsPlaceholder", tag="input")

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        self.tags_input = waits.visible(driver, self.TAGS)

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def status_text(self) -> str:
        return waits.safe_text(self.root)

    def wait_for_count(self, count: int) -> None:
        expected = t("common.selected", count=count) if count else t("common.nothingSelected")
        waits.wait_for(
            self.driver,
            lambda d: expected in self.status_text(),
            message=f"bulk bar never showed {expected!r}",
        )

    def add_tags(self, *tags: str) -> None:
        self.tags_input.clear()
        self.tags_input.send_keys(", ".join(tags))
        self.root.find_element(*L.button("bulk.addTags")).click()
        # The button reads "Applying…" while the request is in flight.
        waits.wait_for(
            self.driver,
            lambda d: self.root.find_elements(*L.button("bulk.addTags")),
            message="bulk tag request never finished",
        )

    def open_bulk_edit(self) -> None:
        self.root.find_element(*L.button("bulk.edit")).click()

    def done(self) -> None:
        self.root.find_element(*L.button("common.done")).click()
        waits.gone(self.driver, self.ROOT)
