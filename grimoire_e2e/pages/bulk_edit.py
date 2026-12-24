"""The bulk edit dialog, opened from the selection bar over systems or books.

One form, stepped through item by item. Nothing is saved until "Save all", and
"Apply to all" copies ticked fields from the item on screen to the others.
"""
from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t


class BulkEditDialog:
    #: How the form's field ids start. Subclasses say which kind of item it is.
    field_prefix = ""
    #: The edit dialog itself, and not one of the smaller dialogs it opens.
    ROOT = (
        By.XPATH,
        "//div[@role='dialog']"
        f"[.//button[normalize-space(.)={L.xpath_string(t('bulkEdit.saveAll'))}]]",
    )
    APPLY_TO_ALL = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="apply-all-title"]')
    CONFIRM = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="bulk-discard-title"]')

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def _click(self, locator: waits.Locator) -> None:
        self.root.find_element(*locator).click()

    def wait_showing(self, name: str) -> None:
        """Wait until the form is about the item called `name`."""
        waits.wait_for(
            self.driver,
            lambda d: name in waits.safe_text(self.root.find_element(By.TAG_NAME, "header")),
            message=f"the bulk editor never showed {name!r}",
        )

    def next(self) -> None:
        self._click(L.aria("bulkEdit.next", tag="button"))

    def previous(self) -> None:
        self._click(L.aria("bulkEdit.previous", tag="button"))

    def field(self, name: str) -> WebElement:
        return self.root.find_element(By.ID, f"{self.field_prefix}{name}")

    def field_value(self, name: str) -> str:
        return self.field(name).get_attribute("value") or ""

    def set_field(self, name: str, value: str) -> None:
        box = self.field(name)
        box.clear()
        box.send_keys(value)

    def apply_to_all(self, count: int, *label_keys: str) -> None:
        """Copy these fields, and only these, from the item on screen to all `count`."""
        self._click(L.button("bulkEdit.applyToAll", count=count))
        dialog = waits.visible(self.driver, self.APPLY_TO_ALL)
        for key in label_keys:
            dialog.find_element(*L.aria(key, tag="input")).click()
        dialog.find_element(*L.button("bulkEdit.applySelected", count=len(label_keys))).click()
        waits.gone(self.driver, self.APPLY_TO_ALL)

    def save(self) -> None:
        self._click(L.button("bulkEdit.saveAll"))
        waits.gone(self.driver, self.ROOT)

    def request_close(self) -> None:
        self._click(L.aria("common.close", tag="button"))

    def keep_editing(self) -> None:
        waits.visible(self.driver, self.CONFIRM).find_element(
            *L.button("bulkEdit.keepEditing")
        ).click()
        waits.gone(self.driver, self.CONFIRM)

    def discard(self) -> None:
        waits.visible(self.driver, self.CONFIRM).find_element(
            *L.button("bulkEdit.discardChanges")
        ).click()
        waits.gone(self.driver, self.ROOT)


class SystemBulkEditDialog(BulkEditDialog):
    field_prefix = "sys-bulk-"


class BookBulkEditDialog(BulkEditDialog):
    field_prefix = "book-bulk-"
