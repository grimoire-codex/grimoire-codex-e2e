"""A campaign's notes (/campaigns/:id/notes): a wiki of markdown pages.

The left pane is the page tree (with search and filters); the right pane
shows the selected page (`?note=<id>`), rendered from markdown, or the editor.
`||text||` marks a GM secret and `[[Page Title]]` links another page.
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import parse_qs, urlparse

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .library import SPINNER


class WikiPage(BasePage):
    TREE = (By.CSS_SELECTOR, '[data-testid="wiki-page-tree"]')
    # The tree's search box has no accessible name; its placeholder is the handle.
    SEARCH = (
        By.CSS_SELECTOR,
        f"input[placeholder={L.css_string(t('wiki.searchPlaceholder'))}]",
    )
    TITLE = L.aria("wiki.titleLabel", tag="input")
    BODY = L.aria("wiki.markdown", tag="textarea")
    VISIBILITY = L.aria("wiki.visibilityLabel", tag="select")
    DELETE = L.aria("common.delete", tag="button")

    def open_notes(self, campaign_id: str, note: Optional[str] = None) -> "WikiPage":
        query = f"?note={note}" if note else ""
        self.driver.get(self.settings.url(f"/campaigns/{campaign_id}/notes{query}"))
        return self

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: not d.find_elements(*SPINNER)
            and (d.find_elements(*self.TREE) or self.has_text(t("wiki.noPages"))),
            timeout=self.settings.slow_timeout,
            message="notes never loaded",
        )

    def selected_note(self) -> Optional[str]:
        values = parse_qs(urlparse(self.driver.current_url).query).get("note")
        return values[0] if values else None

    # -- tree -------------------------------------------------------------

    def tree_titles(self) -> list[str]:
        trees = self.driver.find_elements(*self.TREE)
        if not trees:
            return []
        return [line.strip() for line in waits.safe_text(trees[0]).splitlines() if line.strip()]

    def select(self, title: str) -> None:
        tree = waits.visible(self.driver, self.TREE)
        name = L.xpath_string(title)
        tree.find_element(By.XPATH, f".//*[normalize-space(text())={name}]").click()

    def search(self, text: str) -> None:
        box = waits.visible(self.driver, self.SEARCH)
        box.clear()
        box.send_keys(text)

    # -- viewing ----------------------------------------------------------

    def article(self) -> WebElement:
        """The rendered page body (everything right of the tree)."""
        main = self.driver.find_element(By.TAG_NAME, "main")
        return main

    def rendered_text(self) -> str:
        return waits.safe_text(self.article())

    def secrets(self) -> list[str]:
        """Text of every GM-secret highlight (inline span or block) on the page."""
        hint = t("wiki.secretHint")
        marked = self.driver.find_elements(By.CSS_SELECTOR, f"main [title={L.css_string(hint)}]")
        return [waits.safe_text(m) for m in marked]

    # -- editing ----------------------------------------------------------

    def new_page(self) -> None:
        waits.clickable(
            self.driver,
            (By.XPATH, f"//main//button[contains(., {L.xpath_string(t('wiki.newPage'))})]"),
        ).click()
        waits.visible(self.driver, self.TITLE)

    def edit(self) -> None:
        waits.clickable(self.driver, L.button("common.edit")).click()
        waits.visible(self.driver, self.TITLE)

    def fill(self, title: Optional[str] = None, body: Optional[str] = None,
             visibility: Optional[str] = None) -> None:
        if title is not None:
            box = waits.visible(self.driver, self.TITLE)
            box.clear()
            box.send_keys(title)
        if body is not None:
            area = waits.visible(self.driver, self.BODY)
            area.clear()
            area.send_keys(body)
        if visibility is not None:
            Select(waits.visible(self.driver, self.VISIBILITY)).select_by_value(visibility)

    def save(self) -> None:
        waits.clickable(self.driver, L.button("common.save")).click()
        waits.gone(self.driver, self.TITLE)
