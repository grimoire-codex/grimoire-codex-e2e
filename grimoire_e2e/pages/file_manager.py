"""The file manager at /settings/files: the library's folders as a tree, in one pane or two."""
from __future__ import annotations

import pathlib

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage


def by_test_id(name: str) -> waits.Locator:
    return (By.CSS_SELECTOR, f"[data-testid={L.css_string(name)}]")



class FileManagerPage(BasePage):
    path = "/settings/files"

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.visible(self.driver, by_test_id("file-list-primary"))

    # -- the tree --------------------------------------------------------------

    @staticmethod
    def _entry(name: str, side: str) -> waits.Locator:
        list_id, entry_id = L.css_string(f"file-list-{side}"), L.css_string(f"entry-{name}")
        return (By.CSS_SELECTOR, f"[data-testid={list_id}] [data-testid={entry_id}]")

    def entry(self, name: str, side: str = "primary") -> WebElement:
        return waits.visible(self.driver, self._entry(name, side), self.settings.slow_timeout)

    def has_entry(self, name: str, side: str = "primary") -> bool:
        return waits.is_present(self.driver, self._entry(name, side))

    def wait_gone(self, name: str, side: str = "primary") -> None:
        waits.gone(self.driver, self._entry(name, side))

    def entry_text(self, name: str) -> str:
        return waits.safe_text(self.entry(name))

    def wait_for_chip(self, name: str, key: str, shown: bool = True) -> None:
        """Wait for a row to gain, or lose, one of the small labels after its name."""
        waits.wait_for(
            self.driver,
            lambda d: (t(key) in self.entry_text(name)) == shown,
            message=f"{name!r} {'never' if shown else 'still'} said {t(key)!r}",
        )

    def enter(self, *names: str, side: str = "primary") -> None:
        """Double-click into each folder in turn, from wherever the pane is."""
        for name in names:
            ActionChains(self.driver).double_click(self.entry(name, side)).perform()
            # Entering re-anchors the pane; the folder's own row leaves the list.
            self.wait_gone(name, side)

    def up(self) -> None:
        self.click(L.button("files.up"))

    def expand(self, name: str) -> None:
        self.click(by_test_id(f"twisty-{name}"))

    def select(self, *names: str) -> None:
        """Select several rows of the first pane together, as Ctrl or Cmd-clicking does."""
        self.entry(names[0]).click()
        for name in names[1:]:
            self.driver.execute_script(
                "arguments[0].dispatchEvent(new MouseEvent('click',"
                " {bubbles: true, cancelable: true, ctrlKey: true}));",
                self.entry(name),
            )
        waits.wait_for(
            self.driver,
            lambda d: all(self.entry(n).get_attribute("aria-selected") == "true" for n in names),
        )

    def is_selected(self, name: str) -> bool:
        return self.entry(name).get_attribute("aria-selected") == "true"

    def press(self, *keys: str) -> None:
        """Type at the first pane, which has to have been clicked in first."""
        self.find(by_test_id("file-list-primary")).send_keys(*keys)

    # -- menus -----------------------------------------------------------------

    def open_menu(self, name: str) -> WebElement:
        """Right-click an entry."""
        ActionChains(self.driver).context_click(self.entry(name)).perform()
        return waits.visible(self.driver, by_test_id("file-context-menu"))

    def menu_offers(self, menu: WebElement, action: str) -> bool:
        return bool(menu.find_elements(*by_test_id(action)))

    def close_menu(self) -> None:
        # Escape does nothing here: only a click elsewhere puts it away.
        self.click((By.CSS_SELECTOR, "main h2"))
        waits.gone(self.driver, by_test_id("file-context-menu"))

    def context(self, name: str, *actions: str) -> None:
        """Right-click an entry and pick from its menu, submenu first, by test id."""
        self.open_menu(name)
        for action in actions:
            self.click(by_test_id(action))

    # -- dialogs ----------------------------------------------------------------

    def dialog(self, key: str) -> WebElement:
        """The open dialog with this name."""
        return waits.visible(self.driver, L.aria(key, tag='[role="dialog"]'))

    def wait_dialog_closed(self) -> None:
        waits.gone(self.driver, self.DIALOG)

    def create_folder(self, name: str, kind: str = "", frames: bool = False) -> None:
        self.click(by_test_id("new-folder-primary"))
        dialog = self.dialog("files.newFolder")
        dialog.find_element(*L.aria("files.folderName", tag="input")).send_keys(name)
        if kind:
            dialog.find_element(By.CSS_SELECTOR, f'#container-kind option[value="{kind}"]').click()
        if frames:
            label = L.xpath_string(t("files.markFrames"))
            dialog.find_element(By.XPATH, f".//label[contains(., {label})]//input").click()
        dialog.find_element(*L.button("files.create")).click()
        self.wait_dialog_closed()

    def rename_to(self, new_name: str) -> WebElement:
        """Fill in the rename dialog and save it. Returns the dialog."""
        dialog = self.dialog("files.rename")
        box = dialog.find_element(*L.aria("files.newName", tag="input"))
        box.send_keys(Keys.END, Keys.BACKSPACE * len(box.get_attribute("value") or ""), new_name)
        dialog.find_element(*L.button("files.rename")).click()
        return dialog

    def move_to(self, destination: str) -> None:
        """Pick a folder in the move dialog, by its path within the library."""
        waits.visible(self.driver, by_test_id("move-tree"))
        for folder in destination.split("/")[:-1]:
            self.click(L.aria("files.expandFolder", tag="button", name=folder))
        self.click((By.CSS_SELECTOR, f'[data-testid="move-tree"] button[title="{destination}"]'))
        self.click(L.button("files.moveHere"))
        self.wait_dialog_closed()

    def set_delete_files(self, on: bool) -> None:
        """Whether the removal dialog takes the files off the disk as well."""
        box = self.find(by_test_id("delete-files-toggle"))
        if box.is_selected() != on:
            box.click()

    def can_delete(self) -> bool:
        return self.find(by_test_id("delete-submit")).is_enabled()

    def confirm_delete(self) -> None:
        self.click(by_test_id("delete-submit"))
        self.wait_dialog_closed()

    # -- uploading -----------------------------------------------------------------

    def upload(self, *files: pathlib.Path) -> None:
        """Upload into the folder the first pane is showing."""
        # The button notes which folder is meant, then opens the browser's own
        # file window, which nothing here could close; the hidden input behind
        # it takes the files instead.
        self.driver.execute_script("HTMLInputElement.prototype.click = function () {};")
        label = L.xpath_string(t("files.upload"))
        # Only there once the folder is known to be writable.
        self.click(
            (By.XPATH, f"//*[@data-testid='file-pane-primary']//button[normalize-space(.)={label}]")
        )
        self.click(by_test_id("upload-files-primary"))
        chosen = "\n".join(str(f) for f in files)
        self.driver.find_element(*by_test_id("file-input")).send_keys(chosen)

    def upload_panel(self) -> str:
        return waits.safe_text(self.find(by_test_id("upload-panel")))

    # -- messages ----------------------------------------------------------------------

    def flash(self) -> str:
        """The line under the header saying how the last thing went."""
        return " ".join(
            waits.safe_text(e) for e in self.driver.find_elements(By.CSS_SELECTOR, "[role=status]")
        )

    def wait_for_flash(self, text: str) -> None:
        waits.wait_for(
            self.driver, lambda d: text in self.flash(), message=f"the page never said {text!r}"
        )
