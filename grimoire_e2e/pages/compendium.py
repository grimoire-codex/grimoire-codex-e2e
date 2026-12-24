"""A system's Compendium tab: its content types, their entries, and searching them."""
from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .system_detail import SystemDetailPage


class CompendiumPage(SystemDetailPage):
    TABS = L.aria("compendium.systemSections", tag="nav")
    TYPES = L.aria("compendium.types", tag="nav")
    TYPE_HEADING = (By.ID, "compendium-type-heading")
    ENTRY_NAME = (By.ID, "compendium-entry-name")
    SEARCH_ALL = L.aria("compendium.searchAll", tag="input")
    SEARCH_RESULTS = L.aria("compendium.searchResults", tag="section")
    CREDITS = (By.CSS_SELECTOR, 'section[aria-labelledby="compendium-credits-heading"]')
    ENTRY_CREDITS = L.aria("compendium.credits", tag="section")

    def open_compendium(self, system: dict, path: str = "") -> "CompendiumPage":
        """Go to the tab, or to a type or entry in it, by its address."""
        self.driver.get(
            self.settings.url(f"/library/system/{system['id']}/compendium{path}")
        )
        self.wait_loaded(system["name"])
        return self

    def open_tab(self) -> None:
        self._tab("compendium.tab").click()
        waits.url_contains(self.driver, "/compendium")

    def open_books(self) -> None:
        self._tab("compendium.booksTab").click()

    def _tab(self, key: str) -> WebElement:
        nav = waits.visible(self.driver, self.TABS)
        return nav.find_element(By.XPATH, f".//a[normalize-space(.)={L.xpath_string(t(key))}]")

    def current_tab(self) -> str:
        nav = waits.visible(self.driver, self.TABS)
        return waits.safe_text(nav.find_element(By.CSS_SELECTOR, '[aria-current="page"]'))

    def types(self) -> dict[str, int]:
        """Each kind of content -> how many entries it has."""
        nav = waits.visible(self.driver, self.TYPES)
        rows = [
            [s.text for s in a.find_elements(By.TAG_NAME, "span")]
            for a in nav.find_elements(By.TAG_NAME, "a")
        ]
        return {name: int(count) for name, count in rows}

    def open_type(self, label: str) -> None:
        nav = waits.visible(self.driver, self.TYPES)
        nav.find_element(By.XPATH, f".//a[span[1][.={L.xpath_string(label)}]]").click()
        waits.wait_for(
            self.driver,
            lambda d: waits.safe_text(waits.visible(d, self.TYPE_HEADING)) == label,
            message=f"{label!r} never opened",
        )

    def entries(self) -> list[str]:
        """The names listed, for a type or for a search, in order."""
        return [
            waits.safe_text(a).split("\n")[0]
            for a in self.driver.find_elements(By.CSS_SELECTOR, 'main li a[href*="origin="]')
        ]

    def wait_for_entries(self, expected: list[str]) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.entries() == expected,
            message=f"the list never became {expected}",
        )

    def entry(self, name: str) -> WebElement:
        return waits.clickable(
            self.driver,
            (
                By.XPATH,
                f"//main//li/a[contains(@href, 'origin=')][span[1][.={L.xpath_string(name)}]]",
            ),
        )

    def open_entry(self, name: str) -> None:
        self.entry(name).click()
        waits.wait_for(
            self.driver,
            lambda d: waits.safe_text(waits.visible(d, self.ENTRY_NAME)) == name,
            message=f"{name!r} never opened",
        )

    def search_type(self, label: str, text: str) -> None:
        self.type_into(L.aria("compendium.searchType", tag="input", label=label), text)

    def filter_by(self, field: str, value: str) -> None:
        self.facet(field).select_by_value(value)

    def facet(self, field: str) -> Select:
        return Select(waits.visible(self.driver, (By.ID, f"compendium-facet-{field}")))
