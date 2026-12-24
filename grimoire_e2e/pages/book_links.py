"""The "Also shown in" part of the book editor: a book on other systems' shelves."""
from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t


class BookLinksSection:
    # The section is its heading's parent; it has no handle of its own.
    ROOT = (
        By.XPATH,
        f"//div[div[normalize-space(.)={L.xpath_string(t('bookLinks.heading'))}]]",
    )
    PICK = L.aria("bookLinks.pick", tag="select")

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def linked(self) -> list[str]:
        """The systems whose shelves list the book as well."""
        return [waits.safe_text(a) for a in self.root.find_elements(By.CSS_SELECTOR, "li a")]

    def add(self, name: str) -> None:
        self.root.find_element(*L.button("bookLinks.add")).click()

        def loaded(_d):
            select = Select(self.root.find_element(*self.PICK))
            return select if any(o.text == name for o in select.options) else None

        waits.wait_for(
            self.driver, loaded, message=f"{name!r} was never offered"
        ).select_by_visible_text(name)
        self.root.find_element(*L.button("bookLinks.addButton")).click()
        waits.wait_for(self.driver, lambda d: name in self.linked())

    def remove(self, name: str) -> None:
        self.root.find_element(*L.aria("bookLinks.remove", tag="button", name=name)).click()
        waits.wait_for(self.driver, lambda d: name not in self.linked())
