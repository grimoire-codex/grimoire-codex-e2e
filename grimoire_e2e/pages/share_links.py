"""Share links: the dialog that makes them, and the public page one opens."""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage


class ShareDialog(BasePage):
    """Share, from an item's ⋮ menu: a form, and the links already made for that item."""

    ROOT = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="share-dialog-title"]')

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def _field(self, key: str, tag: str) -> WebElement:
        label = L.xpath_string(t(f"share.form.{key}"))
        xpath = f".//label[span[normalize-space(.)={label}]]//{tag}"
        return self.root.find_element(By.XPATH, xpath)

    def type_password(self, password: str) -> None:
        box = self._field("password", "input")
        # Rubbed out a key at a time: the form redraws as it checks the length,
        # and would put back what clear() took away.
        box.send_keys(Keys.BACKSPACE * len(box.get_attribute("value") or ""), password)

    def can_create(self) -> bool:
        return self.root.find_element(*L.button("share.form.create")).is_enabled()

    def create(self, label: str, expiry: str = "", password: str = "") -> None:
        """Make a link and wait for it to be listed. `expiry` is a key of share.expiry."""
        self._field("label", "input").send_keys(label)
        if expiry:
            Select(self._field("expiry", "select")).select_by_visible_text(
                t(f"share.expiry.{expiry}")
            )
        if password:
            self.type_password(password)
        self.root.find_element(*L.button("share.form.create")).click()
        self.row(label)

    def rows(self) -> list[WebElement]:
        return self.root.find_elements(By.TAG_NAME, "li")

    def row(self, label: str) -> WebElement:
        return waits.wait_for(
            self.driver,
            lambda d: next((r for r in self.rows() if label in waits.safe_text(r)), None),
            message=f"no share link labelled {label!r}",
        )

    def offers(self, label: str, key: str) -> bool:
        """Whether a link's row has this button."""
        return bool(self.row(label).find_elements(*L.button(f"share.row.{key}")))

    def copy(self, label: str, key: str = "copyLink") -> str:
        """Press a link's Copy button and read what it put on the clipboard."""
        origin = self.settings.base_url
        self.driver.execute_cdp_cmd(
            "Browser.grantPermissions",
            {"origin": origin, "permissions": ["clipboardReadWrite", "clipboardSanitizedWrite"]},
        )
        self.row(label).find_element(*L.button(f"share.row.{key}")).click()
        waits.wait_for(
            self.driver, lambda d: t("share.row.copied") in waits.safe_text(self.row(label))
        )
        return self.driver.execute_async_script(
            "navigator.clipboard.readText().then(arguments[0]);"
        )

    def revoke(self, label: str) -> None:
        self.row(label).find_element(*L.button("share.row.revoke")).click()
        waits.wait_for(
            self.driver,
            lambda d: t("share.state.revoked") in waits.safe_text(self.row(label)),
            message="the link never said it was revoked",
        )

    def delete(self, label: str) -> None:
        self.row(label).find_element(*L.button("share.row.delete")).click()
        self.row(label).find_element(*L.button("share.row.confirmDelete")).click()
        waits.wait_for(self.driver, lambda d: t("share.dialog.none") in waits.safe_text(self.root))


class SharePage(BasePage):
    """/share/:token, as somebody without an account sees it."""

    PASSWORD = (By.ID, "share-password")
    DOWNLOAD = (By.CSS_SELECTOR, "main a[download]")

    def open_link(self, url: str) -> "SharePage":
        self.driver.get(url)
        return self

    def heading(self) -> str:
        """What the page is headed with, once it knows."""
        return waits.wait_for(
            self.driver,
            lambda d: waits.safe_text(d.find_element(By.CSS_SELECTOR, "main h1")),
            message="the share page never loaded",
        )

    def wait_for_heading(self, text: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.heading() == text,
            message=f"the share page was never headed {text!r}",
        )

    def unlock(self, password: str) -> None:
        self.type_into(self.PASSWORD, password)
        self.click(L.button("sharePage.unlock"))

    def fetched(self, link: Optional[WebElement] = None) -> dict:
        """What the Download link brings back: its status, type and size in bytes."""
        link = link or self.find(self.DOWNLOAD)
        return self.driver.execute_async_script(
            "fetch(arguments[0]).then(async (r) => arguments[1]({"
            " status: r.status, type: r.headers.get('content-type'),"
            " size: (await r.arrayBuffer()).byteLength}));",
            link.get_attribute("href"),
        )
