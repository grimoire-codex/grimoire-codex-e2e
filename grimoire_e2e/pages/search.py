"""Global search (/search): one box over book text, titles, and every media type.

The query is debounced (350ms, two characters minimum) and mirrored into
`?q=`, so a search is shareable and survives back-navigation. Results are
grouped into collapsible sections; book page hits are grouped per book.
"""
from __future__ import annotations

import re
from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import pattern, t
from .base import BasePage

SECTIONS = ("books", "compendium", "maps", "tokens", "audio", "models")

#: Where the links in each section lead.
_LINKS = {
    "books": "/library/book/",
    "maps": "/maps/",
    "tokens": "/tokens/",
    "audio": "/audio/",
    "models": "/models/",
}


class SearchPage(BasePage):
    path = "/search"
    INPUT = (By.ID, "search-view-input")
    SYSTEM_FILTER = (By.ID, "search-system-filter")
    SORT = (By.ID, "search-sort")
    HELP = L.aria("search.help.open", tag="button")
    HELP_DIALOG = L.dialog("search.help.title")

    def open_query(self, query: str) -> "SearchPage":
        self.driver.get(self.settings.url(f"/search?q={query}"))
        return self

    def wait_ready(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.visible(self.driver, self.INPUT)

    def main_text(self) -> str:
        return waits.safe_text(self.driver.find_element(By.TAG_NAME, "main"))

    # -- querying -----------------------------------------------------------

    def type_query(self, query: str) -> None:
        box = waits.visible(self.driver, self.INPUT)
        box.clear()
        box.send_keys(query)

    def query_value(self) -> str:
        return self.driver.find_element(*self.INPUT).get_attribute("value") or ""

    def results_header(self) -> Optional[str]:
        """The "N results for "query"" line, once results are in."""
        header = pattern("search.results")
        for line in self.main_text().splitlines():
            if header.fullmatch(line.strip()):
                return line.strip()
        return None

    def result_count(self) -> Optional[int]:
        header = self.results_header()
        match = re.match(r"\d+", header or "")
        return int(match.group()) if match else None

    def search_for(self, query: str) -> None:
        """Type a query and wait for its own results, not the last query's."""
        self.type_query(query)
        waits.wait_for(
            self.driver,
            lambda d: (self.results_header() or "").endswith(f'"{query}"'),
            timeout=self.settings.slow_timeout,
            message=f"no results for {query!r}",
        )
        self.wait_for_fade_in()

    def wait_for_results(self) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.results_header() is not None,
            timeout=self.settings.slow_timeout,
            message="search results never arrived",
        )
        self.wait_for_fade_in()

    # -- sections -------------------------------------------------------------

    def section_header(self, key: str) -> Optional[WebElement]:
        """A result section's toggle ("Books 12"), by section key."""
        label = t(f"search.{key}")
        for button in self.driver.find_elements(By.CSS_SELECTOR, "main section > h2 > button"):
            lines = waits.safe_text(button).splitlines()
            # The headers are uppercased by CSS, and .text reports rendered text.
            if lines and lines[0].strip().casefold() == label.casefold():
                return button
        return None

    def sections_shown(self) -> list[str]:
        return [key for key in SECTIONS if self.section_header(key) is not None]

    def is_expanded(self, key: str) -> bool:
        header = self.section_header(key)
        return header is not None and header.get_attribute("aria-expanded") == "true"

    def set_expanded(self, key: str, expanded: bool = True) -> None:
        """Fold or unfold a section; one with many results starts folded."""
        waits.wait_for(
            self.driver, lambda d: self.section_header(key), message=f"no {key} section"
        )
        if self.is_expanded(key) != expanded:
            self.section_header(key).click()
        waits.wait_for(self.driver, lambda d: self.is_expanded(key) == expanded)

    def section_ids(self, key: str) -> list[str]:
        """What the links in an unfolded section lead to, in order, once each."""
        seen: dict[str, None] = {}
        for href in self.links_to(_LINKS[key]):
            seen.setdefault(href.split("?")[0].rstrip("/").rsplit("/", 1)[-1])
        return list(seen)

    def section_count(self, key: str) -> Optional[int]:
        header = self.section_header(key)
        if header is None:
            return None
        match = re.search(r"(\d+)\s*$", waits.safe_text(header))
        return int(match.group(1)) if match else None

    def links_to(self, prefix: str) -> list[str]:
        """hrefs of result links whose path starts with `prefix`."""
        return [
            a.get_attribute("href") or ""
            for a in self.driver.find_elements(By.CSS_SELECTOR, f'main a[href^="{prefix}"]')
        ]

    def book_groups(self) -> list[str]:
        """Titles of the books with matching pages, in order."""
        return [
            (span.get_attribute("textContent") or "").strip()
            for span in self.driver.find_elements(
                By.CSS_SELECTOR, "main h3 > button[aria-expanded] div > span:first-child"
            )
        ]

    def book_group(self, title: str) -> WebElement:
        """The toggle over one book's page hits: its title, system and how many."""
        return waits.visible(
            self.driver,
            (
                By.XPATH,
                "//main//h3/button[@aria-expanded]"
                f"[.//span[1][normalize-space(.)={L.xpath_string(title)}]]",
            ),
        )

    def expand_book(self, title: str) -> None:
        if self.book_group(title).get_attribute("aria-expanded") != "true":
            self.book_group(title).click()
            waits.wait_for(
                self.driver,
                lambda d: self.book_group(title).get_attribute("aria-expanded") == "true",
            )

    # -- controls -------------------------------------------------------------

    def filter_system(self, system_id: str) -> None:
        Select(waits.visible(self.driver, self.SYSTEM_FILTER)).select_by_value(system_id)

    def sort_by(self, value: str) -> None:
        Select(waits.visible(self.driver, self.SORT)).select_by_value(value)

    def open_help(self) -> WebElement:
        self.click(self.HELP)
        return waits.visible(self.driver, self.HELP_DIALOG)
