"""The tags page (/tags): every tag in categories, and the selected tag's items.

The left pane lists tags grouped by category ("shared" for tags on more than
one kind of item, otherwise the item type), with search, a favorites-only
toggle and sorting. Selecting a tag (`?tag=<internal>`) opens its detail:
rename, favorite, download-all, delete, and its items by type.
"""
from __future__ import annotations

from urllib.parse import quote, unquote

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .library import SPINNER


class TagsPage(BasePage):
    path = "/tags"
    SEARCH = L.aria("tags.searchPlaceholder", tag="input")
    FAVORITES_ONLY = L.aria("tags.favoritesOnly", tag="button")
    SORT = L.aria("sortFilter.sort", tag="select")
    RENAME = L.aria("tags.rename", tag="button")
    RENAME_INPUT = L.aria("tags.renameDisplay", tag="input")
    SAVE_RENAME = L.aria("tags.save", tag="button")
    DELETE = L.aria("tags.deleteTag", tag="button")
    DETAIL_TITLE = (By.ID, "tag-detail-title")
    # The app's own hook for one tag in the list (`.tag-row` in its index.css).
    ROW = "li.tag-row"

    def open_tag(self, internal: str) -> "TagsPage":
        self.driver.get(self.settings.url(f"/tags?tag={internal}"))
        return self

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: not d.find_elements(*SPINNER)
            and (d.find_elements(*self.SEARCH) or self.has_text(t("tags.empty"))),
            timeout=self.settings.slow_timeout,
            message="tags page never loaded",
        )
        self.wait_for_fade_in()

    # -- list -------------------------------------------------------------

    def listed(self) -> list[str]:
        """Internal keys of the tags in the list, in display order."""
        return [
            unquote((a.get_attribute("href") or "").split("tag=", 1)[-1])
            for a in self.driver.find_elements(
                By.CSS_SELECTOR, f'{self.ROW} a[href*="/tags?tag="]'
            )
        ]

    def wait_listed(self, predicate, message: str = "tag list never matched") -> None:
        waits.wait_for(self.driver, lambda d: predicate(self.listed()), message=message)

    def list_item(self, internal: str) -> WebElement:
        link = waits.visible(
            self.driver, (By.CSS_SELECTOR, f'{self.ROW} a[href$="tag={quote(internal)}"]')
        )
        return link.find_element(By.XPATH, "ancestor::li[1]")

    def display_names(self) -> list[str]:
        return [
            waits.safe_text(e)
            for e in self.driver.find_elements(By.CSS_SELECTOR, f"{self.ROW} .tag-row-name")
        ]

    def select(self, internal: str) -> None:
        self.list_item(internal).find_element(By.CSS_SELECTOR, "a").click()
        waits.url_contains(self.driver, "tag=")
        waits.visible(self.driver, self.DETAIL_TITLE)

    def search(self, text: str) -> None:
        box = waits.visible(self.driver, self.SEARCH)
        box.clear()
        box.send_keys(text)

    def category(self, category: str) -> WebElement:
        """A category's heading, which opens and closes its tags."""
        label = t(f"tags.category_{category}").casefold()

        def find(d):
            headings = d.find_elements(By.CSS_SELECTOR, "nav h2 > button[aria-expanded]")
            # Uppercased by CSS, and followed by how many tags it holds.
            return next(
                (h for h in headings if waits.safe_text(h).casefold().startswith(label)), None
            )

        return waits.wait_for(self.driver, find, message=f"no {category!r} category")

    def tags_in(self, category: str) -> list[str]:
        """Internal keys of the tags under one category."""
        links = self.category(category).find_elements(
            By.XPATH, "../following-sibling::ul//a[contains(@href, 'tag=')]"
        )
        return [unquote((a.get_attribute("href") or "").split("tag=", 1)[-1]) for a in links]

    def is_list_favorite(self, internal: str) -> bool:
        heart = self.list_item(internal).find_element(By.CSS_SELECTOR, "button")
        return heart.get_attribute("title") == t("tags.unfavorite")

    def toggle_list_favorite(self, internal: str) -> None:
        before = self.is_list_favorite(internal)
        self.list_item(internal).find_element(By.CSS_SELECTOR, "button").click()
        waits.wait_for(self.driver, lambda d: self.is_list_favorite(internal) != before)

    def sort_by(self, value: str) -> None:
        Select(waits.visible(self.driver, self.SORT)).select_by_value(value)

    def set_order(self, order: str) -> None:
        key = "sortFilter.ascending" if order == "asc" else "sortFilter.descending"
        other = "sortFilter.descending" if order == "asc" else "sortFilter.ascending"
        if self.has(L.aria(other, tag="button")):
            self.click(L.aria(other, tag="button"))
        waits.visible(self.driver, L.aria(key, tag="button"))

    # -- detail -----------------------------------------------------------

    def detail_links(self, prefix: str) -> list[str]:
        return [
            (a.get_attribute("href") or "").rstrip("/").rsplit("/", 1)[-1]
            for a in self.driver.find_elements(By.CSS_SELECTOR, f'main a[href^="{prefix}"]')
        ]

    def detail_title(self) -> str:
        return waits.safe_text(waits.visible(self.driver, self.DETAIL_TITLE))

    def rename_to(self, display: str) -> None:
        self.click(self.RENAME)
        box = waits.visible(self.driver, self.RENAME_INPUT)
        box.clear()
        box.send_keys(display)
        self.click(self.SAVE_RENAME)
        waits.gone(self.driver, self.RENAME_INPUT)
