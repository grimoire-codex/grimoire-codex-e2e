"""The media galleries: /maps, /tokens, /audio and /models.

All four are one component (GalleryLayout) driven by a per-kind config, so one
page object serves them, parameterised by `kind`. The grid has two layouts:
grouped by folder (the default — every folder starts collapsed and loads its
items when opened) and a flat, virtualised list that only renders the rows
on screen. Counts therefore come from the header, never from counting cards.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .components import SortFilterBar
from .library import SPINNER


@dataclass(frozen=True)
class Kind:
    """What differs between the four galleries."""

    route: str  # "/maps"
    i18n: str  # "maps" — the locale namespace
    item_type: str  # "map" — favorites/bulk resource type
    count_key: str  # "mapCount"
    empty_key: str  # "noMaps"


KINDS = {
    "maps": Kind("/maps", "maps", "map", "mapCount", "noMaps"),
    "tokens": Kind("/tokens", "tokens", "token", "tokenCount", "noTokens"),
    "audio": Kind("/audio", "audio", "audio", "audioCount", "noAudio"),
    "models": Kind("/models", "models", "model", "modelCount", "noModels"),
}


def card_label(kind: str, item: dict) -> str:
    """The label a gallery card carries (its link's aria-label) for an API item.

    A filename, except for audio, which reads its tags (app issue #494, mirrored
    from frontend/src/components/audio/trackLabel.js): the title, led by a
    zero-padded track number when there is one; with no title, the filename
    without its extension; an archive keeps its whole filename.
    """
    filename = item["filename"]
    if kind != "audio" or item.get("is_archive"):
        return filename
    title = item.get("title")
    if not title:
        dot = filename.rfind(".")
        return filename[:dot] if dot > 0 else filename
    number = item.get("track_number")
    return f"{int(number):02d} · {title}" if number else title


class GalleryPage(BasePage):
    MAIN = (By.TAG_NAME, "main")

    def __init__(self, driver, settings=None, kind: str = "maps") -> None:
        super().__init__(driver, settings)
        self.kind = KINDS[kind]
        self.path = self.kind.route
        self.bar = SortFilterBar(driver)

    # -- loading ----------------------------------------------------------

    def wait_loaded(self) -> None:
        """Wait for the header and for the folder list (or flat list) to land."""
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        heading = L.text(f"{self.kind.i18n}.title", tag="h2")
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*heading)
            and not d.find_elements(*SPINNER)
            and (self.folder_headers() or self.cards() or self.empty_text()),
            timeout=self.settings.slow_timeout,
            message=f"{self.path} never finished loading",
        )

    def wait_settled(self, polls: int = 4) -> None:
        """Wait until the gallery stops reloading.

        A flat list pages its items in behind the first screenful, and before
        grimoire#611 each reload re-mounted the gallery (see test_galleries.py).
        Anything clicked mid-load could be swallowed, so this waits for the
        spinner to be gone and the rendered cards to hold still across
        consecutive polls.
        """
        history: list[tuple] = []

        def still(driver) -> bool:
            snapshot = (bool(driver.find_elements(*SPINNER)), tuple(self.card_ids()))
            history.append(snapshot)
            recent = history[-polls:]
            return len(recent) == polls and not snapshot[0] and len(set(recent)) == 1

        waits.wait_for(
            self.driver, still, timeout=self.settings.slow_timeout, message="gallery never settled"
        )

    def subtitle(self) -> str:
        """The count line under the title; "" while the gallery is (re)loading —
        filter and search changes refetch through a full-page spinner."""
        headings = self.driver.find_elements(*L.text(f"{self.kind.i18n}.title", tag="h2"))
        if not headings:
            return ""
        lines = headings[0].find_elements(By.XPATH, "following-sibling::p[1]")
        return waits.safe_text(lines[0]) if lines else ""

    def wait_for_subtitle(self, key: str, **values) -> None:
        expected = t(f"{self.kind.i18n}.{key}", **values)
        waits.wait_for(
            self.driver,
            lambda d: self.subtitle() == expected,
            timeout=self.settings.slow_timeout,
            message=f"subtitle never read {expected!r} (was {self.subtitle()!r})",
        )

    def empty_text(self) -> str:
        """The empty-state message, if one is showing."""
        for key in (self.kind.empty_key, f"{self.kind.empty_key}Filter"):
            if self.driver.find_elements(*L.text(f"{self.kind.i18n}.{key}", tag="p")):
                return t(f"{self.kind.i18n}.{key}")
        if self.driver.find_elements(*L.text("favorites.noFavoritesInView", tag="p")):
            return t("favorites.noFavoritesInView")
        return ""

    # -- search -----------------------------------------------------------

    @property
    def search_box(self) -> WebElement:
        return waits.visible(
            self.driver, L.aria(f"{self.kind.i18n}.filterPlaceholder", tag="input")
        )

    def search(self, text: str) -> None:
        def type_query() -> None:
            box = self.search_box
            box.clear()
            box.send_keys(text)

        waits.retrying(type_query)

    def clear_search(self) -> None:
        """Clear the search with its ✕ button, re-clicking until it sticks.

        On servers before grimoire#611 a click that landed while the gallery
        re-mounted for the previous query was lost, so this keeps clicking the
        button while it is still shown.
        """
        clear = L.aria("common.clearSearch", tag="button")

        def cleared(driver) -> bool:
            if not self.search_box.get_attribute("value"):
                return True
            buttons = [b for b in driver.find_elements(*clear) if b.is_displayed()]
            if buttons:
                buttons[0].click()
            return False

        waits.wait_for(self.driver, cleared, message="the search never cleared")

    # -- layout -------------------------------------------------------------

    @property
    def group_toggle_id(self) -> str:
        return f"{self.kind.i18n}-group-toggle"

    def is_grouped(self) -> bool:
        return self.driver.find_element(By.ID, self.group_toggle_id).is_selected()

    def set_grouped(self, grouped: bool) -> None:
        if self.is_grouped() != grouped:
            label = f'label[for="{self.group_toggle_id}"]'
            self.driver.find_element(By.CSS_SELECTOR, label).click()
            waits.wait_for(self.driver, lambda d: self.is_grouped() == grouped)
            self.wait_loaded()

    # -- folders ----------------------------------------------------------

    def folder_headers(self) -> list[WebElement]:
        return self.driver.find_elements(By.CSS_SELECTOR, "main button[aria-expanded]")

    def folder_header(self, folder: str) -> WebElement:
        """A folder's collapse/expand header, by the folder's raw path segment.

        Headers are labelled "Expand <folder>" / "Collapse <folder>" with the
        raw name, while the visible text is title-cased — so the label is the
        reliable handle. The models gallery's strings omit the folder name
        ("Collapse folder"), so there the visible name is compared instead.
        """
        labels = {
            t(f"{self.kind.i18n}.expandFolder", folder=folder),
            t(f"{self.kind.i18n}.collapseFolder", folder=folder),
        }

        def find(driver):
            for header in self.folder_headers():
                try:
                    label = header.get_attribute("aria-label") or ""
                    if label in labels and folder in label:
                        return header
                    lines = header.text.strip().splitlines()
                    if lines and lines[0].casefold() == folder.casefold():
                        return header
                except StaleElementReferenceException:
                    return None  # re-rendered mid-read; the wait retries
            return None

        return waits.wait_for(self.driver, find, message=f"no folder header for {folder!r}")

    def folder_expanded(self, folder: str) -> bool:
        return self.folder_header(folder).get_attribute("aria-expanded") == "true"

    def toggle_folder(self, folder: str) -> None:
        before = self.folder_expanded(folder)
        self.folder_header(folder).click()
        waits.wait_for(self.driver, lambda d: self.folder_expanded(folder) != before)

    def folder_row(self, folder: str) -> WebElement:
        """The header's whole row, which also holds the folder's count and actions."""
        return self.folder_header(folder).find_element(By.XPATH, "..")

    def collapse_all(self) -> None:
        waits.clickable(self.driver, L.button("common.collapseAll")).click()

    def expand_all(self) -> None:
        waits.clickable(self.driver, L.button("common.expandAll")).click()

    # -- cards ------------------------------------------------------------

    def cards(self) -> list[WebElement]:
        """Item links currently rendered (not every item — the grid virtualises)."""
        return self.driver.find_elements(
            By.CSS_SELECTOR, f'main a[href^="{self.kind.route}/"][aria-label]'
        )

    def _card_attrs(self) -> list[tuple[str, str]]:
        """(id, filename) for each rendered card, read in one script — the grid
        re-renders as folders load and filters apply, so per-element reads
        race into stale references."""
        return self.driver.execute_script(
            "return [...document.querySelectorAll(arguments[0])].map(a =>"
            " [a.getAttribute('href').split('/').pop(), a.getAttribute('aria-label')]);",
            f'main a[href^="{self.kind.route}/"][aria-label]',
        )

    def card_names(self) -> list[str]:
        return [name for _, name in self._card_attrs()]

    def card_ids(self) -> list[str]:
        return [item_id for item_id, _ in self._card_attrs()]

    def card(self, filename: str) -> WebElement:
        return waits.visible(
            self.driver, L.aria_text(filename, tag=f'a[href^="{self.kind.route}/"]')
        )

    def wait_for_card(self, filename: str) -> WebElement:
        return waits.wait_for(
            self.driver,
            lambda d: [
                c for c in d.find_elements(*L.aria_text(filename, tag="a")) if c.is_displayed()
            ],
            timeout=self.settings.slow_timeout,
            message=f"no card for {filename!r}",
        )[0]

    def card_toggle(self, filename: str) -> WebElement:
        """In select mode a card is a toggle button named after the file."""
        toggle = L.aria_text(filename, tag='[role="button"][aria-pressed]')
        return waits.visible(self.driver, toggle)

    def card_container(self, filename: str) -> WebElement:
        """The card around an item's link overlay."""
        return self.card(filename).find_element(By.XPATH, "..")

    def dialog(self) -> Optional[WebElement]:
        dialogs = [d for d in self.driver.find_elements(*self.DIALOG) if d.is_displayed()]
        return dialogs[0] if dialogs else None

    def close_dialog(self) -> None:
        dialog = waits.wait_for(self.driver, lambda d: self.dialog())
        dialog.find_element(*self.CLOSE).click()
        waits.wait_for(self.driver, lambda d: self.dialog() is None)
