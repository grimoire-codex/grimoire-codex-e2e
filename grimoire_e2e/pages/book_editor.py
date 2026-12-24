"""Changing one book: the editor on its shelf, the one in the reader, its versions.

The shelf's editor is a draft sent by Save, except for the cover, the versions
and the GrimoireCodexDB panel under it, which save what you do there and then.
"""
from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .reader import BookReaderPage
from .system_editor import SystemEditor


class BookEditor(SystemEditor):
    """A book's editor, open in its shelf. Shares its pickers with a system's."""

    TITLE = L.text("bookEditor.editMetadata", tag="span")
    SAVE = L.button("bookEditor.save")
    CANCEL = L.button("bookEditor.cancel")
    FETCH = L.button("bookEditor.fetchMetadata")
    EXPLICIT = (By.ID, "book-is-explicit")
    ACCESS = (By.ID, "book-access-level")
    CATEGORY = L.aria("bookEditor.categoryLabel", tag="input")
    COVER_PREVIEW = (By.CSS_SELECTOR, '[data-testid="book-cover-preview"]')
    COVER_CHOOSE = L.button("bookEditor.uploadCover")
    COVER_REPLACE = L.button("bookEditor.replaceCover")
    COVER_REMOVE = L.button("bookEditor.removeCustomCover")

    def open_shelf(self, system: dict) -> None:
        """The system's books as a flat list, the layout with a menu on every row."""
        self.open_system(system["id"])
        self.wait_loaded(system["name"])
        self.set_grouped(False)
        self.set_view_mode("list")

    def open_for(self, system: dict, title: str) -> "BookEditor":
        self.open_shelf(system)
        self.edit_book(title)
        waits.visible(self.driver, self.TITLE)
        return self

    def value(self, field: str) -> str:
        return self.field(f"book-field-{field}").get_attribute("value") or ""

    def fill(self, **values: str) -> None:
        for field, value in values.items():
            self.set_field(f"book-field-{field}", value)

    def set_language(self, code: str) -> None:
        Select(self.field("book-field-language")).select_by_value(code)

    def set_category(self, name: str) -> None:
        """Type a category and take what is offered, which may be to create it."""
        box = waits.clickable(self.driver, self.CATEGORY)
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", box)
        box.click()
        self.driver.execute_script("arguments[0].select()", box)
        box.send_keys(name)
        waits.wait_for(
            self.driver,
            lambda d: any(
                name in waits.safe_text(o)
                for o in d.find_elements(By.CSS_SELECTOR, '[role="option"]')
            ),
            message=f"category {name!r} was never offered",
        )
        box.send_keys(Keys.ENTER)

    def details(self, title: str) -> str:
        """What the book's details window says."""
        self.details_button(title).click()
        dialog = self.wait_for_dialog()
        return waits.safe_text(dialog)

    def close_details(self) -> None:
        self.click(self.CLOSE)
        waits.gone(self.driver, self.DIALOG)


class BookVersions(BookEditor):
    """The list of a book's versions, in its editor or in its details window."""

    DELETE_FILE = L.button("variants.deleteFile")
    DELETE_ENTRY = L.button("variants.deleteEntryOnly")

    def wait_for_count(self, count: int) -> None:
        waits.visible(
            self.driver, L.text("variants.versionsHeading", tag="div", count=count)
        )

    def row(self, filename: str) -> WebElement:
        """One version's line, found by its file."""
        name = L.xpath_string(filename)
        return waits.visible(
            self.driver,
            (
                By.XPATH,
                f"//div[div/div[normalize-space(text())={name}]][a[contains(@href, '/file')]]",
            ),
        )

    def described_as(self, filename: str) -> str:
        """What kind of version a file is, as its line says. Empty mid-redraw."""
        lines = waits.safe_text(self.row(filename)).split("\n")
        if filename not in lines:
            return ""
        return lines[lines.index(filename) + 1].rsplit(" · ", 1)[0]

    def wait_for_description(self, filename: str, expected: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.described_as(filename) == expected,
            message=f"{filename} was never described as {expected!r}",
        )

    def set_kind(self, filename: str, kind: str) -> None:
        select = self.row(filename).find_element(*L.aria("variants.changeKind", tag="select"))
        Select(select).select_by_value(kind)

    def rename(self, filename: str, label: str) -> None:
        self.row(filename).find_element(*L.title("variants.rename", tag="button")).click()
        form = waits.wait_for(
            self.driver, lambda d: self.row(filename).find_element(By.TAG_NAME, "form")
        )
        box = form.find_element(By.TAG_NAME, "input")
        box.clear()
        box.send_keys(label)
        form.find_element(By.CSS_SELECTOR, 'button[type="submit"]').click()

    def press(self, filename: str, key: str) -> None:
        self.row(filename).find_element(*L.button(key)).click()

    def ask_to_delete(self, filename: str) -> None:
        self.row(filename).find_element(
            *L.aria("variants.deleteVersion", tag="button")
        ).click()


class ReaderDetails(BookReaderPage):
    """The reader's details panel, and the editor inside it."""

    EDIT = L.aria("bookActions.edit", tag="button")
    SAVE = L.button("bookEditor.save")
    TITLE_FIELD = (By.ID, "reader-book-field-title")
    FETCH = L.button("bookEditor.fetchMetadata")

    def open_details(self) -> WebElement:
        self.menu_item("bookActions.details").click()
        return self.wait_for_sidebar("bookActions.details")

    def edit(self) -> None:
        self.click(self.EDIT)
        waits.visible(self.driver, self.TITLE_FIELD)

    def set_field(self, field: str, value: str) -> None:
        box = waits.visible(self.driver, (By.ID, f"reader-book-field-{field}"))
        box.clear()
        box.send_keys(value)

    def save(self) -> None:
        button = waits.clickable(self.driver, self.SAVE)
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", button)
        button.click()
        waits.gone(self.driver, self.TITLE_FIELD)

    def wait_for_detail(self, text: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: text in waits.safe_text(self.sidebar()),
            message=f"the details never showed {text!r}",
        )


class BookFileDialogs(BookReaderPage):
    """Moving, renaming and deleting the open book's file, from the reader's menu."""

    MOVE_ITEM = (By.CSS_SELECTOR, '[data-testid="reader-move-file"]')
    RENAME_ITEM = (By.CSS_SELECTOR, '[data-testid="reader-rename-file"]')
    DELETE_ITEM = (By.CSS_SELECTOR, '[data-testid="reader-delete-file"]')
    MOVE = L.dialog("files.moveTitle")
    RENAME = L.dialog("files.rename")
    NEW_NAME = L.aria("files.newName", tag="input")
    TREE = (By.CSS_SELECTOR, '[data-testid="move-tree"]')
    ERASE = (By.CSS_SELECTOR, '[data-testid="delete-files-toggle"]')
    DELETE = (By.CSS_SELECTOR, '[data-testid="delete-submit"]')

    def open_item(self, item: waits.Locator) -> None:
        self.open_more_menu()
        self.click(item)

    def offers_file_actions(self) -> bool:
        self.open_more_menu()
        offered = [self.has(i) for i in (self.MOVE_ITEM, self.RENAME_ITEM, self.DELETE_ITEM)]
        self.close_more_menu()
        return any(offered)

    def move_to(self, folder: str) -> None:
        """Choose a folder of the library in the open dialog, and move there."""
        dialog = waits.visible(self.driver, self.MOVE)
        parts = folder.split("/")
        for depth in range(1, len(parts)):
            parent = "/".join(parts[: depth + 1])
            shown = (By.CSS_SELECTOR, f"button[title={L.css_string(parent)}]")
            if not dialog.find_elements(*shown):
                name = parts[depth - 1]
                waits.wait_for(
                    self.driver,
                    lambda d: dialog.find_element(
                        *L.aria("files.expandFolder", tag="button", name=name)
                    ),
                ).click()
            waits.wait_for(
                self.driver,
                lambda d: dialog.find_elements(*shown),
                message=f"the tree never showed {parent!r}",
            )
        dialog.find_element(
            By.CSS_SELECTOR, f"button[title={L.css_string(folder)}]"
        ).click()
        dialog.find_element(*L.button("files.moveHere")).click()
        waits.gone(self.driver, self.MOVE)

    def rename_to(self, stem: str) -> None:
        box = waits.visible(self.driver, self.NEW_NAME)
        self.driver.execute_script("arguments[0].select()", box)
        box.send_keys(stem)
        self.driver.find_element(*self.RENAME).find_element(*L.button("files.rename")).click()
        waits.gone(self.driver, self.RENAME)


def kind(name: str) -> str:
    """How a version of this kind is described."""
    return t(f"variants.kind.{name}")
