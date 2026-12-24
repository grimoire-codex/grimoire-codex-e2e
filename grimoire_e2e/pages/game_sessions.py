"""The "Sessions" section of a campaign: proposals, sign-ups and what was played."""
from __future__ import annotations

from typing import Iterable, Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .campaign_panels import set_date
from .campaigns import field_labelled, pick_menu_item


class SessionDialog:
    """Any of the section's dialogs: propose, schedule, edit, or who came."""

    ROOT = (By.CSS_SELECTOR, 'form[role="dialog"]')

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def fill(
        self,
        title: Optional[str] = None,
        details: Optional[str] = None,
        date: Optional[str] = None,
        time: Optional[str] = None,
        seats: Optional[int] = None,
    ) -> None:
        texts = {"name": title, "details": details, "seats": seats}
        for key, value in texts.items():
            if value is not None:
                box = waits.visible(self.driver, field_labelled(f"gameSessions.form.{key}"))
                box.clear()
                box.send_keys(str(value))
        if date is not None:
            set_date(self.driver, field_labelled("gameSessions.form.date"), date)
        if time is not None:
            field = self.driver.find_element(*self.ROOT).find_element(
                By.CSS_SELECTOR, 'input[type="time"]'
            )
            set_date(self.driver, (By.ID, field.get_attribute("id")), time)

    def set_gm(self, name: str) -> None:
        select = waits.visible(self.driver, field_labelled("gameSessions.form.gm"))
        Select(select).select_by_visible_text(name)

    def _box(self, text: str) -> WebElement:
        return self.driver.find_element(*self.ROOT).find_element(
            By.XPATH, f".//label[contains(normalize-space(.), {L.xpath_string(text)})]//input"
        )

    def ticked(self, text: str) -> bool:
        return self._box(text).is_selected()

    def tick(self, text: str, on: bool = True) -> None:
        """Tick a box by its label: an option, or a person by name."""
        if self._box(text).is_selected() != on:
            self._box(text).click()

    def tick_people(self, names: Iterable[str]) -> None:
        for name in names:
            self.tick(name)

    def press(self, key: str) -> None:
        waits.clickable(self.driver, L.button(key)).click()

    def submit(self, key: str) -> None:
        self.press(key)
        waits.gone(self.driver, self.ROOT)

    def error(self) -> str:
        return waits.visible(self.driver, (By.CSS_SELECTOR, 'form[role="dialog"] [role="alert"]')
                             ).text


class SessionsPanel:
    ROOT = L.aria("gameSessions.title", tag="section")

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def text(self) -> str:
        return waits.safe_text(self.driver.find_element(*self.ROOT))

    def offers(self, key: str) -> bool:
        """Whether the section has this button at all."""
        section = self.driver.find_element(*self.ROOT)
        return bool(section.find_elements(*L.button(f"gameSessions.{key}")))

    def show(self, tab: str) -> None:
        """`ahead` or `past`."""
        waits.clickable(self.driver, L.button(f"gameSessions.{tab}")).click()

    def open(self, key: str) -> SessionDialog:
        """`propose` a session, or `record` one already played."""
        waits.clickable(self.driver, L.button(f"gameSessions.{key}")).click()
        return SessionDialog(self.driver)

    # -- one session --------------------------------------------------------

    def card(self, title: str) -> waits.Locator:
        return L.aria_text(title, tag="article")

    def card_text(self, title: str) -> str:
        return waits.safe_text(waits.visible(self.driver, self.card(title)))

    def wait_card(self, title: str, *texts: str) -> None:
        """Wait until the session's card says all of `texts`."""
        waits.wait_for(
            self.driver,
            lambda d: all(text in self.card_text(title) for text in texts),
            message=f"{title!r} never said {texts!r}",
        )

    def press(self, title: str, key: str) -> None:
        """Press a button on the card itself: `join`, `leave`, `writeReport`."""
        card = waits.visible(self.driver, self.card(title))
        card.find_element(*L.button(f"gameSessions.{key}")).click()

    def _menu(self, title: str) -> waits.Locator:
        return L.aria("gameSessions.menu", tag="button", title=title)

    def has_menu(self, title: str) -> bool:
        return waits.is_present(self.driver, self._menu(title))

    def act(self, title: str, key: str) -> None:
        """Choose from the card's menu, such as `schedule` or `callOff`."""
        pick_menu_item(self.driver, self._menu(title), t(f"gameSessions.{key}"))

    def report_links(self, title: str) -> list[str]:
        card = waits.visible(self.driver, self.card(title))
        return [
            waits.safe_text(a) for a in card.find_elements(By.CSS_SELECTOR, 'a[href*="note="]')
        ]
