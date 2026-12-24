"""The Universal VTT editor: /maps/editor, and /maps/:id/vtt-editor for a library map.

Two steps, calibrating the grid and then drawing on it. Everything is drawn in
grid squares, so the clicks here are too: `click_at(2, 3)` lands two squares
across and three down whatever the size of the window.
"""
from __future__ import annotations

import json
import pathlib

from selenium.webdriver.common.actions.action_builder import ActionBuilder
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage

#: What the sidebar counts, by the names a .uvtt gives them.
LAYERS = ("line_of_sight", "objects_line_of_sight", "portals", "lights")


def _test_id(name: str) -> waits.Locator:
    return (By.CSS_SELECTOR, f'[data-testid="{name}"]')


class VttEditorPage(BasePage):
    path = "/maps/editor"

    DROPZONE = _test_id("vtt-source-dropzone")
    FILE = _test_id("vtt-source-input")
    CALIBRATOR = _test_id("calibrator-canvas")
    CANVAS = _test_id("vtt-canvas")
    OVERLAY = _test_id("vtt-overlay")
    GRID = _test_id("canvas-grid")
    TOKEN = _test_id("preview-token")
    SHROUD = _test_id("preview-shroud")
    SEND_DIALOG = L.aria("maps.vtt.send.title", tag='[role="dialog"]')
    EXPORT_LINK = (By.CSS_SELECTOR, 'a[href*="/export.uvtt"]')

    #: Squares across the map, which is what a click in squares is measured by.
    across: int = 0

    # -- opening ------------------------------------------------------------

    def open_map(self, map_id: str) -> None:
        """Open a library map, which goes to the grid first unless it has been drawn on."""
        self.driver.get(self.settings.url(f"/maps/{map_id}/vtt-editor"))
        self.wait_for_app_shell()
        waits.wait_for(
            self.driver,
            lambda d: self.has(self.CANVAS) or self.has(self.CALIBRATOR),
            timeout=self.settings.slow_timeout,
            message="the map never opened in the editor",
        )

    def choose_file(self, path: pathlib.Path) -> None:
        waits.present(self.driver, self.FILE).send_keys(str(path))

    # -- the grid ------------------------------------------------------------

    def set_cells(self, across: int, down: int) -> None:
        for key, value in (("cellsAcross", across), ("cellsDown", down)):
            self.type_into(L.aria(f"maps.vtt.calibrate.{key}", tag="input"), str(value))
        expected = t("maps.vtt.calibrate.result", width=across, height=down)
        waits.text_in(self.driver, _test_id("calibrator-dims"), expected)

    def confirm_grid(self, across: int) -> None:
        self.click(L.button("maps.vtt.calibrate.confirm"))
        self.wait_drawing(across)

    def wait_drawing(self, across: int) -> None:
        """Wait for the drawing step, on a map this many squares across."""
        waits.visible(self.driver, self.CANVAS, self.settings.slow_timeout)
        self.across = across

    # -- drawing -------------------------------------------------------------

    def tool(self, key: str) -> None:
        self.click(L.aria(f"maps.vtt.tools.{key}", tag="button"))

    def snap(self, key: str) -> None:
        """"grid", "half" or "free"."""
        self.click(L.button(f"maps.vtt.snap.{key}"))

    def click_at(self, x: float, y: float) -> None:
        """Click the map this many squares across and down from its corner."""
        left, top, width = self.driver.execute_script(
            "const r = arguments[0].getBoundingClientRect(); return [r.left, r.top, r.width];",
            waits.present(self.driver, self.OVERLAY),
        )
        square = width / self.across
        actions = ActionBuilder(self.driver)
        actions.pointer_action.move_to_location(round(left + x * square), round(top + y * square))
        actions.pointer_action.click()
        actions.perform()

    def draw_line(self, *points: tuple[float, float]) -> None:
        """Click each point in turn, and finish the wall with Enter."""
        for point in points:
            self.click_at(*point)
        self.press_key("Enter")

    def press_key(self, key: str, **modifiers: bool) -> None:
        """Dispatch a key to the window, where the editor listens for its shortcuts."""
        self.driver.execute_script(
            "document.activeElement && document.activeElement.blur();"
            "document.body.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: arguments[0], bubbles: true, cancelable: true, ...arguments[1]}));",
            key,
            modifiers,
        )

    # -- the sidebar ---------------------------------------------------------

    def section(self, name: str) -> WebElement:
        """A sidebar section by its test id's ending, opened if it is folded away."""
        section = waits.visible(self.driver, _test_id(f"section-{name}"))
        header = section.find_element(By.CSS_SELECTOR, "button[aria-expanded]")
        if header.get_attribute("aria-expanded") != "true":
            header.click()
            waits.wait_for(self.driver, lambda d: header.get_attribute("aria-expanded") == "true")
        return section

    def counts(self) -> dict[str, int]:
        self.section("layers")
        return {
            layer: int(self.driver.find_element(*_test_id(f"count-{layer}")).text or 0)
            for layer in LAYERS
        }

    def wait_for_counts(self, walls: int = 0, objects: int = 0, portals: int = 0, lights: int = 0):
        expected = dict(zip(LAYERS, (walls, objects, portals, lights)))
        waits.wait_for(
            self.driver,
            lambda d: self.counts() == expected,
            message=f"the layers never held {expected} (hold {self.counts()})",
        )

    def selection_text(self) -> str:
        return waits.safe_text(self.section("selection"))

    def delete_selected(self) -> None:
        self.section("selection").find_element(*L.button("maps.vtt.deleteSelected")).click()

    def set_number(self, key: str, value: float) -> None:
        self.type_into(L.aria(key, tag="input"), str(value))

    # -- the player's view -----------------------------------------------------

    def show_player_view(self) -> None:
        self.section("preview").find_element(*L.button("maps.vtt.preview.show")).click()
        waits.present(self.driver, self.TOKEN)

    def token_square(self) -> tuple[float, float]:
        """Where the player's token stands, in squares."""
        cx, cy, width = self.driver.execute_script(
            "const c = document.querySelector('[data-testid=\"preview-token\"] circle');"
            "const width = c.ownerSVGElement.viewBox.baseVal.width;"
            "return [c.cx.baseVal.value, c.cy.baseVal.value, width];"
        )
        return round(cx / width * self.across, 2), round(cy / width * self.across, 2)

    # -- leaving with it -------------------------------------------------------

    def is_unsaved(self) -> bool:
        return self.has_text_anywhere(t("maps.vtt.unsaved"))

    def save(self) -> None:
        self.click(L.button("common.save"))
        waits.wait_for(
            self.driver, lambda d: not self.is_unsaved(), message="the drawing was never saved"
        )

    def export(self) -> None:
        """Download the finished file of a map that is not in the library."""
        self.click(L.button("maps.vtt.export"))

    def exported(self) -> dict:
        """The .uvtt a library map exports, read through the header's Export link."""
        href = waits.visible(self.driver, self.EXPORT_LINK).get_attribute("href")
        text = self.driver.execute_async_script(
            "fetch(arguments[0]).then(r => r.text()).then(arguments[1]);", href
        )
        return json.loads(text)

    def back(self) -> None:
        self.click(L.aria("maps.detail.back"))

    def send_to(self, campaign: str) -> None:
        """Send the file to a campaign, leaving it in no category."""
        self.click(L.button("maps.vtt.send.button"))
        dialog = waits.visible(self.driver, self.SEND_DIALOG)
        rows = (By.XPATH, f".//button[contains(., {L.xpath_string(campaign)})]")
        waits.wait_for(self.driver, lambda d: dialog.find_elements(*rows))[0].click()
        none = L.xpath_string(t("maps.vtt.send.defaultCategory"))
        default = (By.XPATH, f".//button[contains(., {none})]")
        waits.wait_for(self.driver, lambda d: dialog.find_elements(*default))[0].click()
