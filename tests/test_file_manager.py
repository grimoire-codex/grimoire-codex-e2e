"""The file manager (/settings/files): the library tree on disk.

This page changes files, so every write happens inside a scratch folder the
fixture creates under maps/ and deletes (with everything in it) afterwards —
the seeded library is never touched. Covers the root's collections,
entering folders, creating a folder, uploading a file, renaming it, moving
it into a subfolder, deleting it, and splitting into two panes.
"""
from __future__ import annotations

import base64
import pathlib
import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import BasePage, LoginPage

pytestmark = pytest.mark.files

#: A 1x1 transparent PNG — the smallest thing the maps collection accepts.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class FileManagerPage(BasePage):
    path = "/settings/files"

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.visible(self.driver, (By.CSS_SELECTOR, '[data-testid="file-list-primary"]'))

    def entry(self, name: str, side: str = "primary") -> WebElement:
        return waits.visible(
            self.driver,
            (By.CSS_SELECTOR, f'[data-testid="file-list-{side}"] [data-testid="entry-{name}"]'),
            self.settings.slow_timeout,
        )

    def has_entry(self, name: str, side: str = "primary") -> bool:
        return bool(
            self.driver.find_elements(
                By.CSS_SELECTOR, f'[data-testid="file-list-{side}"] [data-testid="entry-{name}"]'
            )
        )

    def enter(self, *names: str) -> None:
        """Double-click into each folder in turn, from wherever the pane is."""
        for name in names:
            ActionChains(self.driver).double_click(self.entry(name)).perform()
            # Entering re-anchors the pane; the folder's own row leaves the list.
            waits.wait_for(self.driver, lambda d, n=name: not self.has_entry(n))

    def context(self, name: str, action: str) -> None:
        """Right-click an entry and pick a context-menu action (by test id)."""
        ActionChains(self.driver).context_click(self.entry(name)).perform()
        menu = waits.visible(self.driver, (By.CSS_SELECTOR, '[data-testid="file-context-menu"]'))
        menu.find_element(By.CSS_SELECTOR, f'[data-testid="{action}"]').click()

    def dialog(self) -> WebElement:
        return waits.wait_for(
            self.driver,
            lambda d: next((x for x in d.find_elements(*self.DIALOG) if x.is_displayed()), None),
        )


@pytest.fixture
def scratch(api: ApiClient, destructive: None) -> Iterator[str]:
    if not api.library_writable():
        pytest.skip("the library is read-only")
    name = f"e2e-scratch-{uuid.uuid4().hex[:6]}"
    api.create_folder("maps", name)
    yield name
    api.delete("/files/folder", json={"path": f"maps/{name}", "confirm_name": name})


@pytest.fixture
def manager(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> FileManagerPage:
    page = FileManagerPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


@pytest.fixture
def png(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "e2e-upload.png"
    path.write_bytes(PNG)
    return path


def _upload(page: FileManagerPage, file: pathlib.Path) -> None:
    # The toolbar button records which folder the upload targets, then opens
    # the (hidden) file input; Selenium hands the input the file directly.
    page.driver.execute_script(
        "HTMLInputElement.prototype.click = function () {};"  # no native dialog
    )
    # The Upload menu only appears once the folder has loaded and is known to
    # be writable.
    label = L.xpath_string(t("files.upload"))
    page.click(
        (By.XPATH, f"//*[@data-testid='file-pane-primary']//button[normalize-space(.)={label}]")
    )
    page.click((By.CSS_SELECTOR, '[data-testid="upload-files-primary"]'))
    page.driver.find_element(By.CSS_SELECTOR, '[data-testid="file-input"]').send_keys(str(file))


def test_the_root_holds_the_collections(manager: FileManagerPage) -> None:
    for collection in ("books", "maps", "tokens", "audio", "models"):
        manager.entry(collection)


def test_entering_a_folder(manager: FileManagerPage, scratch: str) -> None:
    manager.enter("maps")
    manager.entry(scratch)


def test_creating_a_folder(manager: FileManagerPage, scratch: str, api: ApiClient) -> None:
    manager.enter("maps", scratch)
    manager.click((By.CSS_SELECTOR, '[data-testid="new-folder-primary"]'))
    dialog = manager.dialog()
    dialog.find_element(*L.aria("files.folderName", tag="input")).send_keys("Sub Folder")
    dialog.find_element(*L.button("files.create")).click()
    manager.entry("Sub Folder")
    assert any(e["name"] == "Sub Folder" for e in api.browse(f"maps/{scratch}")["entries"])


def test_uploading_renaming_moving_and_deleting_a_file(
    manager: FileManagerPage, scratch: str, api: ApiClient, png: pathlib.Path
) -> None:
    api.create_folder(f"maps/{scratch}", "Destination")
    manager.enter("maps", scratch)

    _upload(manager, png)
    manager.entry(png.name)

    manager.context(png.name, "rename-entry")
    box = manager.dialog().find_element(*L.aria("files.newName", tag="input"))
    box.clear()
    box.send_keys("renamed")  # the extension is fixed beside the field
    manager.dialog().find_element(*L.button("files.rename")).click()
    manager.entry("renamed.png")

    manager.context("renamed.png", "move-entry")
    # The move tree starts at the library root: open maps, then the scratch
    # folder, then pick the destination by its path.
    waits.visible(manager.driver, (By.CSS_SELECTOR, '[data-testid="move-tree"]'))
    for folder in ("maps", scratch):
        manager.click(L.aria("files.expandFolder", tag="button", name=folder))
    destination = f"maps/{scratch}/Destination"
    manager.click((By.CSS_SELECTOR, f'[data-testid="move-tree"] button[title="{destination}"]'))
    manager.dialog().find_element(*L.button("files.moveHere")).click()
    waits.wait_for(manager.driver, lambda d: not manager.has_entry("renamed.png"))
    moved = api.browse(f"maps/{scratch}/Destination")["entries"]
    assert [e["name"] for e in moved] == ["renamed.png"]

    manager.enter("Destination")
    manager.context("renamed.png", "delete-entry")
    toggle = manager.driver.find_element(By.CSS_SELECTOR, '[data-testid="delete-files-toggle"]')
    if not toggle.is_selected():
        toggle.click()
    manager.click((By.CSS_SELECTOR, '[data-testid="delete-submit"]'))
    waits.wait_for(manager.driver, lambda d: not manager.has_entry("renamed.png"))
    assert not api.browse(f"maps/{scratch}/Destination")["entries"]


def test_pinning_a_folder_open_in_a_second_pane(manager: FileManagerPage) -> None:
    manager.context("maps", "pin-submenu")
    waits.clickable(manager.driver, (By.CSS_SELECTOR, '[data-testid="pin-right"]')).click()
    waits.visible(manager.driver, (By.CSS_SELECTOR, '[data-testid="split-right"]'))
    waits.visible(manager.driver, (By.CSS_SELECTOR, '[data-testid="file-pane-secondary"]'))
    manager.click((By.CSS_SELECTOR, '[data-testid="close-pane-secondary"]'))
    waits.visible(manager.driver, (By.CSS_SELECTOR, '[data-testid="split-none"]'))
