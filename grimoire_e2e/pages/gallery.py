"""The media galleries: /maps, /tokens, /audio and /models.

All four are one component (GalleryLayout) driven by a per-kind config, so one
page object serves them, parameterised by `kind`. The grid has two layouts:
grouped by folder (the default — every folder starts collapsed and loads its
items when opened) and a flat, virtualised list that only renders the rows
on screen. Counts therefore come from the header, never from counting cards.
A folder can also be opened as a page of its own, at `?folder=<path>`.
"""
from __future__ import annotations

from dataclasses import dataclass
from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .bulk_edit import BulkEditDialog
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


def card_name(kind: str, item: dict) -> str:
    """What a gallery card calls an API item.

    A filename, except for audio, which reads its tags (mirrored from
    frontend/src/components/audio/trackLabel.ts): the title, led by a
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
    HEADING = (By.CSS_SELECTOR, "main h1")

    def __init__(self, driver, settings=None, kind: str = "maps") -> None:
        super().__init__(driver, settings)
        self.kind = KINDS[kind]
        self.path = self.kind.route
        self.bar = SortFilterBar(driver)

    # -- loading ----------------------------------------------------------

    def wait_loaded(self) -> None:
        """Wait for the header and for the folder list (or flat list) to land."""
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*self.HEADING)
            and not d.find_elements(*SPINNER)
            and (self.folder_headers() or self.cards() or self.empty_text()),
            timeout=self.settings.slow_timeout,
            message=f"{self.path} never finished loading",
        )

    def wait_settled(self, polls: int = 4) -> None:
        """Wait until the gallery stops reloading.

        A flat list pages its items in behind the first screenful, so this
        waits for the spinner to be gone and the rendered cards to hold still
        across consecutive polls.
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

    def heading(self) -> str:
        """The page's title: the collection's, or an open folder's name."""
        return waits.safe_text(self.driver.find_element(*self.HEADING))

    def subtitle(self) -> str:
        """The count line under the title; "" while the gallery is reloading."""
        lines = self.driver.find_elements(By.CSS_SELECTOR, "main p[aria-live='polite']")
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
        """Clear the search with its ✕ button."""
        self.click(L.aria("common.clearSearch", tag="button"))
        waits.wait_for(self.driver, lambda d: not self.search_box.get_attribute("value"))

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
        return self.driver.find_elements(
            By.CSS_SELECTOR, "main :is(h2, h3, h4) > button[aria-expanded]"
        )

    def folder_header(self, folder: str) -> WebElement:
        """A folder's collapse/expand button, by the name it shows.

        A subfolder's goes by its path under the top folder ("Caves / Wet").
        """

        def find(driver):
            for header in self.folder_headers():
                try:
                    lines = header.text.strip().splitlines()
                except StaleElementReferenceException:
                    return None  # re-rendered mid-read; the wait retries
                if lines and lines[0].casefold() == folder.casefold():
                    return header
            return None

        return waits.wait_for(self.driver, find, message=f"no folder header for {folder!r}")

    def folder_expanded(self, folder: str) -> bool:
        return self.folder_header(folder).get_attribute("aria-expanded") == "true"

    def toggle_folder(self, folder: str) -> None:
        before = self.folder_expanded(folder)
        self.folder_header(folder).click()
        waits.wait_for(self.driver, lambda d: self.folder_expanded(folder) != before)

    def folder_row(self, folder: str) -> WebElement:
        """The header's whole row: the folder's name, count, actions and tags."""
        return self.folder_header(folder).find_element(By.XPATH, "../../..")

    def folder_select(self, folder: str) -> None:
        """In select mode, tick a folder. Its checkbox is an unnamed box beside the name."""
        self.folder_header(folder).find_element(
            By.XPATH, "../preceding-sibling::div[1]"
        ).click()

    def open_folder_page(self, folder: str) -> None:
        self.click(L.aria("folderNav.open", tag="a", folder=folder))
        waits.wait_for(self.driver, lambda d: self.heading() == folder)

    def download_folder(self, folder: str) -> "ArchiveDialog":
        self.click(L.aria(f"{self.kind.i18n}.downloadAllInFolder", tag="button", folder=folder))
        return ArchiveDialog(self.driver)

    # -- folder pages -------------------------------------------------------

    PATH_BAR = L.aria("folderNav.pathLabel", tag="nav")

    def path_links(self) -> list[str]:
        """The path bar's steps back up, outermost first."""
        bar = waits.visible(self.driver, self.PATH_BAR)
        return [a.text.strip() for a in bar.find_elements(By.TAG_NAME, "a")]

    def climb_to(self, step: str) -> None:
        waits.visible(self.driver, self.PATH_BAR).find_element(By.LINK_TEXT, step).click()

    def step_sideways(self, folder: str, sibling: str) -> None:
        """Move from an open folder to one beside it, by the path bar's menu."""
        self.click(L.aria("folderNav.siblings", tag="button", folder=folder))
        waits.visible(self.driver, self.PATH_BAR).find_element(By.LINK_TEXT, sibling).click()
        waits.wait_for(self.driver, lambda d: self.heading() == sibling)

    # -- pins -----------------------------------------------------------------

    def pin(self, name: str) -> WebElement:
        """A folder's Pin button, whose aria-pressed says whether it is pinned."""
        return waits.clickable(self.driver, L.aria("pins.pin", tag="button", name=name))

    def pinned(self) -> list[str]:
        """The folders in the strip across the top, or none if there is no strip."""
        label = t("pins.foldersLabel", collection=t(f"{self.kind.i18n}.title"))
        strips = self.driver.find_elements(*L.aria_text(label, tag="nav"))
        if not strips:
            return []
        return [a.text.strip() for a in strips[0].find_elements(By.TAG_NAME, "a")]

    # -- folder tags ----------------------------------------------------------

    def tag_folder(self, folder: str, tag: str) -> None:
        """Give a folder a tag, from its row in the gallery."""
        labels = [t(f"{self.kind.i18n}.{key}") for key in ("addTags", "editTags")]
        buttons = self.folder_row(folder).find_elements(By.TAG_NAME, "button")
        next(b for b in buttons if b.text.strip() in labels).click()
        waits.visible(self.driver, L.aria("tags.addTag", tag="input")).send_keys(tag, Keys.ENTER)
        waits.visible(self.driver, L.aria_text(t("tags.removeTag", tag=tag), tag="button"))
        self.click(L.button("common.done"))

    def folder_tags(self, folder: str) -> list[str]:
        links = self.folder_row(folder).find_elements(By.CSS_SELECTOR, 'a[href^="/tags?tag="]')
        return [a.text.strip() for a in links]

    def collapse_all(self) -> None:
        waits.clickable(self.driver, L.button("common.collapseAll")).click()

    def expand_all(self) -> None:
        waits.clickable(self.driver, L.button("common.expandAll")).click()

    # -- cards ------------------------------------------------------------

    @property
    def _card_selector(self) -> str:
        return f'main a[href^="{self.kind.route}/"][aria-label]:not([href$="/editor"])'

    def cards(self) -> list[WebElement]:
        """Item links currently rendered (not every item — the grid virtualises)."""
        return self.driver.find_elements(By.CSS_SELECTOR, self._card_selector)

    def _card_attrs(self) -> list[tuple[str, str]]:
        """(id, label) for each rendered card, read in one script — the grid
        re-renders as folders load and filters apply, so per-element reads
        race into stale references."""
        return self.driver.execute_script(
            "return [...document.querySelectorAll(arguments[0])].map(a =>"
            " [a.getAttribute('href').split('/').pop(), a.getAttribute('aria-label')]);",
            self._card_selector,
        )

    def card_ids(self) -> list[str]:
        return [item_id for item_id, _ in self._card_attrs()]

    def card_labels(self) -> list[str]:
        """Each card's accessible name: the item's name, then its size or artist."""
        return [label for _, label in self._card_attrs()]

    def card(self, item_id: str) -> WebElement:
        return waits.visible(
            self.driver,
            (By.CSS_SELECTOR, f'main a[href="{self.kind.route}/{item_id}"][aria-label]'),
            self.settings.slow_timeout,
        )

    def wait_for_cards(self, item_ids) -> None:
        """Wait until exactly these items are on screen."""
        expected = set(item_ids)
        waits.wait_for(
            self.driver,
            lambda d: set(self.card_ids()) == expected,
            timeout=self.settings.slow_timeout,
            message=f"{self.path} never showed exactly {sorted(expected)}"
            f" (last: {self.card_labels()})",
        )

    def card_toggle(self, name: str) -> WebElement:
        """In select mode a card is a toggle button instead of a link."""
        label = t("bulk.selectItem", name=name)
        return waits.visible(self.driver, L.aria_text(label, tag='[role="button"][aria-pressed]'))

    def select_cards(self, *names: str) -> None:
        for name in names:
            self.card_toggle(name).click()
            waits.wait_for(
                self.driver,
                lambda d, n=name: self.card_toggle(n).get_attribute("aria-pressed") == "true",
            )


class ArchiveDialog:
    """The dialog that asks which kind of archive to download."""

    ROOT = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="dl-modal-title"]')

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def download(self, fmt: str = "zip") -> None:
        root = waits.visible(self.driver, self.ROOT)
        root.find_element(By.CSS_SELECTOR, f'input[name="archive-fmt"][value="{fmt}"]').click()
        root.find_element(*L.button("download.download")).click()
        waits.gone(self.driver, self.ROOT)


class MediaBulkEditDialog(BulkEditDialog):
    """Bulk edit over maps, tokens, tracks or models. Its few fields have no ids."""

    def field(self, name: str) -> WebElement:
        label = L.xpath_string(t(f"bulkEdit.field_{name}"))
        return self.root.find_element(
            By.XPATH, f".//label[normalize-space(.)={label}]/following-sibling::input"
        )
