"""A GM's own board of tools (/campaigns/:id/gm-screen).

A panel is named by its title, which starts out as the name of its kind. What a
panel does lives in its body; its settings take the body's place while open.
"""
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
from .campaigns import accept_confirm, pick_menu_item


class Panel:
    """One tool on the board. Found again on every use: a save redraws it."""

    def __init__(self, driver, title: str) -> None:
        self.driver = driver
        self.title = title

    @property
    def _locator(self) -> waits.Locator:
        return (
            By.XPATH,
            "//*[@data-panel-id][.//section[contains(@class, 'gm-panel')]"
            f"/header/h2[normalize-space(.)={L.xpath_string(self.title)}]]",
        )

    def root(self) -> WebElement:
        return waits.visible(self.driver, self._locator)

    def find(self, locator: waits.Locator) -> WebElement:
        return self.root().find_element(*locator)

    def has(self, locator: waits.Locator) -> bool:
        return bool(self.root().find_elements(*locator))

    def text(self) -> str:
        return waits.safe_text(self.root())

    def box(self) -> dict[str, int]:
        """Where the panel is on the page and how large."""
        return self.root().rect

    def click(self, locator: waits.Locator) -> None:
        waits.retrying(lambda: self.find(locator).click())

    def type_into(self, locator: waits.Locator, text: str) -> None:
        box = self.find(locator)
        box.clear()
        box.send_keys(text)

    # -- the frame ----------------------------------------------------------

    def nudge(self, key: str, resize: bool = False) -> None:
        """One step from the keyboard: an arrow key moves, with Shift resizes."""
        grip = self.find(L.aria("gmScreen.panel.move", tag="button", title=self.title))
        # Pressing the grip starts a drag rather than focusing it.
        self.driver.execute_script("arguments[0].focus()", grip)
        grip.send_keys(Keys.SHIFT + key if resize else key)

    def open_settings(self) -> None:
        self.click(L.aria("gmScreen.panel.settings", tag="button", title=self.title))
        waits.wait_for(self.driver, lambda d: self.has(L.button("gmScreen.panel.done")))

    def setting(self, key: str) -> WebElement:
        """A settings field by its label, which wraps it."""
        label = L.xpath_string(t(key))
        return self.find(
            (
                By.XPATH,
                f".//label[starts-with(normalize-space(.), {label})]"
                "//*[self::input or self::select]",
            )
        )

    def set(self, key: str, value: str) -> None:
        field = self.setting(key)
        if field.tag_name == "select":
            Select(field).select_by_value(value)
        else:
            field.clear()
            field.send_keys(value)

    def done(self, title: Optional[str] = None) -> None:
        """Save the settings. Give `title` when they rename the panel."""
        self.click(L.button("gmScreen.panel.done"))
        if title is not None:
            self.title = title
        waits.wait_for(self.driver, lambda d: not self.has(L.button("gmScreen.panel.done")))

    def remove(self) -> None:
        self.click(L.aria("gmScreen.panel.remove", tag="button", title=self.title))
        accept_confirm(self.driver, contains=self.title)
        waits.gone(self.driver, self._locator)

    # -- shared controls ----------------------------------------------------

    def step(self, label: str, up: bool = True) -> None:
        key = "increase" if up else "decrease"
        self.click(L.aria(f"gmScreen.stepper.{key}", tag="button", label=label))

    def reading(self, label: str) -> str:
        """What a stepper shows."""
        return waits.safe_text(self.find(L.aria_text(label, tag="output")))

    def pip(self, label: str, number: int) -> waits.Locator:
        return L.aria_text(f"{label} {number}", tag="input")


class GmScreen(BasePage):
    ROOT = L.aria("gmScreen.toolbar", tag="[role=toolbar]")
    PANELS = (By.CSS_SELECTOR, "[data-panel-id] section > header > h2")
    IMPORT = (By.CSS_SELECTOR, 'main input[type="file"][accept*="json"]')

    def open_board(self, campaign_id: str) -> "GmScreen":
        self.driver.get(self.settings.url(f"/campaigns/{campaign_id}/gm-screen"))
        return self

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*self.ROOT)
            and (d.find_elements(*self.PANELS) or self.has_text(t("gmScreen.empty"))),
            timeout=self.settings.slow_timeout,
            message="the GM screen never loaded",
        )

    def titles(self) -> list[str]:
        return [waits.safe_text(h) for h in self.driver.find_elements(*self.PANELS)]

    def panel(self, title: str) -> Panel:
        return Panel(self.driver, title)

    def add_tool(self, kind: str) -> Panel:
        title = t(f"gmScreen.kinds.{kind}")
        pick_menu_item(self.driver, L.button("gmScreen.addTool"), title)
        panel = self.panel(title)
        panel.root()
        return panel

    def reset(self, scope: str) -> None:
        """End a `scene` or a `session`, or `rest`."""
        self.click(L.button(f"gmScreen.resets.action.{scope}"))
        self.wait_status(t(f"gmScreen.resets.done.{scope}"))

    def wait_status(self, text: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: any(
                text in waits.safe_text(e)
                for e in d.find_elements(By.CSS_SELECTOR, 'main [role="status"]')
            ),
            message=f"the board never said {text!r}",
        )

    def board_menu(self, key: str) -> None:
        """`presets`, `copy`, `export` or `import`."""
        pick_menu_item(
            self.driver, L.button("gmScreen.board.menu"), t(f"gmScreen.board.{key}")
        )

    def in_dialog(self, text: str) -> waits.Locator:
        """The input of the dialog's choice whose label starts with `text`."""
        return (
            By.XPATH,
            f"//*[@role='dialog']//label[starts-with(normalize-space(.), "
            f"{L.xpath_string(text)})]/input",
        )
