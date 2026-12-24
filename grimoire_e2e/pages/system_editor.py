"""The form an editor gets on a system's page, and the dialogs it opens.

Most of the form is one draft that Save Changes sends. The cover upload, the
GrimoireCodexDB panel and the compendium links are not part of it: each of those
saves what you do there and then.
"""
from __future__ import annotations

import pathlib

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .system_detail import SystemDetailPage


class SystemEditor(SystemDetailPage):
    """A system's page with its editor open."""

    TITLE = L.text("systemEditor.title", tag="h4")
    SAVE = L.button("systemEditor.saveChanges")
    FETCH = L.button("systemEditor.fetchMetadata")
    DELETE = L.button("systemEditor.deleteSystem")
    EXPLICIT = (By.ID, "system-is-explicit")
    ACCESS = (By.ID, "system-access-level")
    TAG_INPUT = L.aria("tags.addTag", tag="input")
    GENRE_INPUT = L.aria("metadata.addGenre", tag="input")
    COVER_CLEAR = L.button("systemEditor.clearCover")
    COVER_PREVIEW = (By.CSS_SELECTOR, '[data-testid="cover-preview"]')
    COVER_CHOOSE = L.button("systemEditor.chooseImage")
    COVER_REPLACE = L.button("systemEditor.replaceCover")
    COVER_REMOVE = L.button("systemEditor.removeCover")

    def open_editor(self, system: dict, base: str = "/library") -> "SystemEditor":
        self.open_system(system["id"], base)
        self.wait_loaded(system["name"])
        self.click(self.EDIT)
        waits.visible(self.driver, self.TITLE)
        return self

    def save(self) -> None:
        """Save the draft. The form closes once the server has taken it."""
        button = waits.clickable(self.driver, self.SAVE)
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", button)
        button.click()
        waits.gone(self.driver, self.TITLE)

    def add_row(self, key: str) -> None:
        """Press one of the "Add ..." buttons under a list of fields."""
        self.click(L.button(key))

    def add_chip(self, locator: waits.Locator, text: str) -> None:
        """Type a tag or a genre and take the first thing offered for it."""
        box = waits.visible(self.driver, locator)
        box.send_keys(text)
        # The list follows the typing after a pause; Enter before then would
        # act on whatever was listed first.
        waits.wait_for(
            self.driver,
            lambda d: any(
                text in waits.safe_text(o)
                for o in d.find_elements(By.CSS_SELECTOR, '[role="option"]')
            ),
            message=f"{text!r} was never offered",
        )
        box.send_keys(Keys.ENTER)

    def set_explicit(self, on: bool) -> None:
        box = waits.clickable(self.driver, self.EXPLICIT)
        if box.is_selected() != on:
            box.click()

    def set_access(self, level: str) -> None:
        Select(waits.visible(self.driver, self.ACCESS)).select_by_value(level)

    def access(self) -> str:
        select = Select(waits.visible(self.driver, self.ACCESS))
        return select.first_selected_option.get_attribute("value") or ""

    # -- cover ---------------------------------------------------------------

    @staticmethod
    def book_cover(title: str) -> waits.Locator:
        """A book offered as the system's cover, here or in the bulk editor."""
        return (By.CSS_SELECTOR, f'button[title="{title}"]')

    def choose_image(self) -> "ImagePicker":
        self.click(self.COVER_CHOOSE)
        return ImagePicker(self.driver, self.settings)

    # -- dialogs and panels -----------------------------------------------------

    def fetch_metadata(self) -> "MetadataFetchDialog":
        self.click(self.FETCH)
        return MetadataFetchDialog(self.driver, self.settings)

    def codex_panel(self, system_id: str) -> "CodexPanel":
        return CodexPanel(self.driver, system_id)

    def compendium_box(self, system_id: str, name: str) -> WebElement:
        """The checkbox linking a content pack or a character sheet."""
        return waits.visible(
            self.driver,
            (
                By.XPATH,
                f"//section[@aria-labelledby='compendium-links-{system_id}']"
                f"//label[starts-with(normalize-space(.), {L.xpath_string(name)})]"
                "/input[@type='checkbox']",
            ),
        )

    def set_compendium_link(self, system_id: str, name: str, on: bool) -> None:
        """Tick or untick a pack or sheet, and wait for the server to agree."""
        if self.compendium_box(system_id, name).is_selected() != on:
            self.compendium_box(system_id, name).click()
        waits.wait_for(
            self.driver,
            lambda d: self.compendium_box(system_id, name).is_enabled()
            and self.compendium_box(system_id, name).is_selected() == on,
            message=f"the link to {name!r} was never saved",
        )


class ImagePicker(SystemDetailPage):
    """The dialog that sets a picture from a file or from the library."""

    PANEL = (By.CSS_SELECTOR, '[data-testid="image-picker-panel"]')
    FILE = (By.CSS_SELECTOR, '[data-testid="image-picker-input"]')
    SEARCH = L.aria("imagePicker.searchPlaceholder", tag="input")
    SAVE = L.button("imagePicker.save")

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.PANEL)

    def set_mode(self, mode: str) -> None:
        """"upload" for a file, "browse" for the library."""
        self.root.find_element(*L.button(f"imagePicker.mode.{mode}")).click()

    def upload(self, path: pathlib.Path) -> None:
        def ready(d) -> list[WebElement]:
            if not d.find_elements(*self.FILE):
                # A click while the dialog is still sliding in can miss the button.
                self.set_mode("upload")
            return d.find_elements(*self.FILE)

        waits.wait_for(
            self.driver, ready, message="the picker never offered to upload a file"
        )[0].send_keys(str(path))

    def open_tab(self, kind: str) -> None:
        self.root.find_element(*L.button(f"imagePicker.tab.{kind}")).click()

    def search(self, text: str) -> None:
        self.root.find_element(*self.SEARCH).send_keys(text)

    def pick(self, name: str) -> None:
        """Choose a picture by its name; where it is kept may follow that in the title."""
        waits.wait_for(
            self.driver,
            lambda d: self.root.find_elements(By.CSS_SELECTOR, f'button[title^="{name}"]'),
            message=f"the picker never offered {name!r}",
        )[0].click()

    def save(self) -> None:
        waits.wait_for(
            self.driver, lambda d: self.root.find_element(*self.SAVE).is_enabled()
        )
        self.root.find_element(*self.SAVE).click()
        waits.gone(self.driver, self.PANEL)


class MetadataFetchDialog(SystemDetailPage):
    """Search a metadata source, pick a match, choose which fields to take."""

    ROOT = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="metadata-fetch-title"]')
    SOURCE = L.aria("metadataFetch.source", tag="select")
    QUERY = L.aria("metadataFetch.searchPlaceholder", tag="input")
    SEARCH = L.button("metadataFetch.search")

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def text(self) -> str:
        return waits.safe_text(self.root)

    def sources(self) -> dict[str, str]:
        """Source id -> the name it is offered under."""
        select = Select(waits.visible(self.driver, self.SOURCE))
        return {o.get_attribute("value"): o.text for o in select.options}

    def search_source(self, source: str, query: str) -> None:
        Select(waits.visible(self.driver, self.SOURCE)).select_by_value(source)
        box = self.root.find_element(*self.QUERY)
        waits.replace_text(box, query)
        self.root.find_element(*self.SEARCH).click()

    def choose(self, label: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: next(
                (
                    b
                    for b in self.root.find_elements(By.CSS_SELECTOR, "ul li button")
                    if label in waits.safe_text(b)
                ),
                None,
            ),
            message=f"no match reading {label!r}",
        ).click()

    def field_box(self, field: str) -> WebElement:
        """The checkbox that takes or leaves one field of the match."""
        locator = (By.CSS_SELECTOR, f'input[type="checkbox"][aria-label="{field}"]')
        return waits.wait_for(
            self.driver,
            lambda d: next(iter(self.root.find_elements(*locator)), None),
            message=f"the match has no {field!r}",
        )

    def choose_only(self, *fields: str) -> None:
        """Take these fields of the match and no others."""
        self.field_box(fields[0])
        for box in self.root.find_elements(By.CSS_SELECTOR, 'input[type="checkbox"]'):
            wanted = box.get_attribute("aria-label") in fields
            if box.is_enabled() and box.is_selected() != wanted:
                box.click()

    def apply(self, count: int) -> None:
        """Save the chosen fields. That closes the dialog and the editor under it."""
        self.root.find_element(*L.button("metadataFetch.apply", count=count)).click()
        waits.gone(self.driver, self.ROOT)


class CodexPanel:
    """Where a system stands with GrimoireCodexDB, and the form that sends it."""

    def __init__(self, driver, resource_id: str) -> None:
        self.driver = driver
        self.root_locator = (By.CSS_SELECTOR, f'section[aria-labelledby="codex-{resource_id}"]')

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.root_locator)

    def wait_for_text(self, key: str, **values) -> None:
        expected = t(key, **values)
        waits.wait_for(
            self.driver,
            lambda d: expected in waits.safe_text(self.root),
            message=f"the panel never said {expected!r}",
        )

    def has_button(self, key: str) -> bool:
        return bool(self.root.find_elements(*L.button(key)))

    def click(self, key: str) -> None:
        button = waits.wait_for(
            self.driver,
            lambda d: next(
                (b for b in self.root.find_elements(*L.button(key)) if b.is_enabled()), None
            ),
            message=f"no {t(key)!r} to press",
        )
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", button)
        button.click()

    def fields(self) -> dict[str, WebElement]:
        """The fields that can be sent: their label -> their checkbox."""

        def find(driver):
            rows = self.root.find_elements(By.XPATH, ".//label[input[@type='checkbox']]")
            return {
                waits.safe_text(row).split("\n")[0]: row.find_element(By.TAG_NAME, "input")
                for row in rows
            }

        return waits.wait_for(self.driver, find, message="there was nothing to send")

    def choose_only(self, *labels: str) -> None:
        for label, box in self.fields().items():
            if box.is_selected() != (label in labels):
                box.click()

    def note(self, text: str) -> None:
        self.root.find_element(By.CSS_SELECTOR, '[id^="codex-note-"]').send_keys(text)
