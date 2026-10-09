"""The map (Universal VTT) editor: /maps/editor and /maps/:id/vtt-editor.

Covers the standalone flow — choose an image, calibrate the grid by cell
count, then draw: a wall (two clicks, Enter to finish), a light, undo and
redo — and opening a library map straight into the editor. Nothing here is
saved to the server; the standalone editor works on a local image.
"""
from __future__ import annotations

import pathlib
import struct
import zlib

import pytest
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.pages import BasePage, LoginPage

pytestmark = pytest.mark.vtt


def _png(path: pathlib.Path, size: int = 400) -> pathlib.Path:
    """Write a plain grey square PNG using only the standard library."""
    row = b"\x00" + b"\x80\x80\x80" * size
    raw = zlib.compress(row * size)

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")
    )
    return path


class VttEditorPage(BasePage):
    CANVAS = (By.CSS_SELECTOR, '[data-testid="vtt-canvas"]')
    OVERLAY = (By.CSS_SELECTOR, '[data-testid="vtt-overlay"]')

    def open_layers(self) -> None:
        """The per-layer counts live in a collapsible sidebar section."""
        section = waits.visible(self.driver, (By.CSS_SELECTOR, '[data-testid="section-layers"]'))
        if not self.driver.find_elements(By.CSS_SELECTOR, '[data-testid^="count-"]'):
            section.find_element(By.CSS_SELECTOR, "button[aria-expanded]").click()
            waits.visible(self.driver, (By.CSS_SELECTOR, '[data-testid^="count-"]'))

    def count(self, layer: str) -> int:
        self.open_layers()
        element = self.driver.find_element(By.CSS_SELECTOR, f'[data-testid="count-{layer}"]')
        return int((element.get_attribute("textContent") or "0").strip() or 0)

    def wait_count(self, layer: str, value: int) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.count(layer) == value,
            message=f"{layer} count never reached {value} (is {self.count(layer)})",
        )

    def tool(self, key: str) -> None:
        self.click(L.aria(f"maps.vtt.tools.{key}", tag="button"))

    def click_at(self, x: int, y: int) -> None:
        """Click the canvas at an offset from its centre."""
        overlay = waits.visible(self.driver, self.OVERLAY)
        ActionChains(self.driver).move_to_element_with_offset(overlay, x, y).click().perform()

    def press(self, key: str) -> None:
        self.driver.execute_script(
            "document.activeElement && document.activeElement.blur();"
            "window.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: arguments[0], bubbles: true, cancelable: true}));",
            key,
        )


@pytest.fixture
def editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, tmp_path: pathlib.Path
) -> VttEditorPage:
    page = VttEditorPage(driver, settings)
    driver.get(settings.url("/maps/editor"))
    page.wait_for_app_shell()
    waits.visible(driver, (By.CSS_SELECTOR, '[data-testid="vtt-source-dropzone"]'))
    driver.find_element(By.CSS_SELECTOR, '[data-testid="vtt-source-input"]').send_keys(
        str(_png(tmp_path / "e2e-map.png"))
    )

    # Calibrate by count: a 400px square split into 8x8 cells.
    for key in ("maps.vtt.calibrate.cellsAcross", "maps.vtt.calibrate.cellsDown"):
        box = waits.visible(driver, L.aria(key, tag="input"))
        box.clear()
        box.send_keys("8")
    page.click(L.button("maps.vtt.calibrate.confirm"))
    waits.visible(driver, VttEditorPage.CANVAS, settings.slow_timeout)
    return page


def test_choosing_an_image_and_calibrating_opens_the_canvas(editor: VttEditorPage) -> None:
    assert editor.has((By.CSS_SELECTOR, '[data-testid="canvas-grid"]'))
    for layer in ("line_of_sight", "portals", "lights"):
        assert editor.count(layer) == 0


def test_drawing_a_wall(editor: VttEditorPage) -> None:
    editor.tool("wall")
    editor.click_at(-100, -100)
    editor.click_at(100, -100)
    editor.press("Enter")
    editor.wait_count("line_of_sight", 1)


def test_placing_a_light_then_undo_and_redo(editor: VttEditorPage) -> None:
    editor.tool("light")
    editor.click_at(0, 0)
    editor.wait_count("lights", 1)
    waits.visible(editor.driver, (By.CSS_SELECTOR, '[data-testid="light-marker"]'))

    editor.click(L.aria("maps.vtt.undo", tag="button"))
    editor.wait_count("lights", 0)
    editor.click(L.aria("maps.vtt.redo", tag="button"))
    editor.wait_count("lights", 1)


def test_the_tool_buttons_report_which_is_active(editor: VttEditorPage) -> None:
    editor.tool("portal")
    active = editor.driver.find_element(*L.aria("maps.vtt.tools.portal", tag="button"))
    assert active.get_attribute("aria-pressed") == "true"
    other = editor.driver.find_element(*L.aria("maps.vtt.tools.wall", tag="button"))
    assert other.get_attribute("aria-pressed") == "false"


def test_a_library_map_opens_straight_into_the_editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    maps = api.get("/maps", params={"limit": 500})["maps"]
    image = next((m for m in maps if m["filename"].lower().endswith(".jpg")), None)
    if image is None:
        pytest.skip("no JPG map")
    page = VttEditorPage(driver, settings)
    driver.get(settings.url(f"/maps/{image['id']}/vtt-editor"))
    page.wait_for_app_shell()
    # No source picker: the map is the source. Depending on whether its grid
    # is known, it opens on the calibrator or straight on the canvas.
    waits.wait_for(
        driver,
        lambda d: d.find_elements(*VttEditorPage.CANVAS)
        or d.find_elements(By.CSS_SELECTOR, '[data-testid="calibrator-canvas"]'),
        timeout=settings.slow_timeout,
        message="the library map never opened in the editor",
    )
    assert not driver.find_elements(By.CSS_SELECTOR, '[data-testid="vtt-source-dropzone"]')
