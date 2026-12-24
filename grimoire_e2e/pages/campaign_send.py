"""Sending things to a virtual tabletop: one page, or a whole campaign."""
from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .campaigns import headed_dialog


def _choose(driver, field_id: str, name: str) -> None:
    """Pick from a list of places, which the service is asked for first."""
    select = waits.wait_for(
        driver, lambda d: next(iter(d.find_elements(By.ID, field_id)), None),
        message="the service's places were never listed",
    )
    Select(select).select_by_visible_text(name)


class _Dialog:
    ROOT: waits.Locator

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def text(self) -> str:
        return waits.safe_text(self.driver.find_element(*self.ROOT))

    def wait_for_text(self, text: str) -> None:
        waits.wait_for(
            self.driver, lambda d: text in self.text(), message=f"the dialog never said {text!r}"
        )

    def close(self) -> None:
        self.driver.find_element(*self.ROOT).find_element(*L.aria("common.close")).click()
        waits.gone(self.driver, self.ROOT)


class SendPageDialog(_Dialog):
    """Send one thing. Opened by the paper plane on its page."""

    ROOT = headed_dialog("send-dialog-title")
    NOTICE = (By.CSS_SELECTOR, '[data-testid="send-notice"]')
    BEFORE = (By.CSS_SELECTOR, '[data-testid="send-before"]')

    @classmethod
    def open(cls, driver, service: str) -> "SendPageDialog":
        button = L.aria("connectors.send.menu", tag="button", service=service)
        waits.clickable(driver, button).click()
        return cls(driver)

    def places(self) -> list[str]:
        select = waits.visible(self.driver, (By.ID, "send-target-campaign"))
        return [o.text for o in Select(select).options]

    def send(self, service: str) -> None:
        waits.clickable(self.driver, L.button("connectors.send.submit", service=service)).click()


class SendCampaignDialog(_Dialog):
    """Send a campaign's maps, tokens, audio and shared pages at once."""

    ROOT = headed_dialog("bulk-send-title")

    def send_to(self, place: str) -> None:
        _choose(self.driver, "bulk-target-campaign", place)

    def _row(self, name: str) -> WebElement:
        return self.driver.find_element(*self.ROOT).find_element(
            By.XPATH, f".//li[label/span[normalize-space(.)={L.xpath_string(name)}]]"
        )

    def items(self) -> list[str]:
        """What is offered, by name."""
        spans = self.driver.find_element(*self.ROOT).find_elements(
            By.XPATH, ".//li/label/span[last()]"
        )
        return [waits.safe_text(s) for s in spans]

    def leave_out(self, name: str) -> None:
        self._row(name).find_element(By.TAG_NAME, "input").click()

    def outcome(self, name: str) -> str:
        """What came of one item, in the line under it."""
        return waits.safe_text(self._row(name).find_element(By.XPATH, "./div"))

    def submit(self, count: int, service: str) -> None:
        waits.clickable(
            self.driver, L.button("connectors.bulk.submit", count=count, service=service)
        ).click()

    def wait_summary(self, sent: int, failed: int) -> None:
        self.wait_for_text(t("connectors.bulk.summary", sent=sent, failed=failed))
