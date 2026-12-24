"""The token editor: /tokens/editor, and /tokens/:id/editor for a library token."""
from __future__ import annotations

import io
import pathlib

from PIL import Image
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..downloads import allow_downloads, downloaded
from ..i18n import t
from .base import BasePage


class TokenEditorPage(BasePage):
    path = "/tokens/editor"

    DROPZONE = (By.CSS_SELECTOR, '[data-testid="token-source-dropzone"]')
    FILE = (By.CSS_SELECTOR, '[data-testid="token-source-input"]')
    CANVAS = (By.CSS_SELECTOR, '[data-testid="token-editor-canvas"]')
    PREVIEW = (By.CSS_SELECTOR, '[data-testid="token-editor-preview"]')
    SIZE = (By.ID, "token-editor-size")
    ZOOM = (By.ID, "token-editor-zoom")
    ROTATION = (By.ID, "token-editor-rotation")
    SEND_DIALOG = L.aria("tokenEditor.sendToCampaign", tag='[role="dialog"]')

    # -- the picture ----------------------------------------------------------

    def choose_file(self, path: pathlib.Path) -> None:
        waits.present(self.driver, self.FILE).send_keys(str(path))
        self.wait_for_canvas()

    def choose_from_library(self, name: str) -> None:
        self.click(L.button("tokenEditor.source.library"))
        # Where it is kept may follow its name in the title.
        self.click((By.CSS_SELECTOR, f"main button[title^={L.css_string(name)}]"))
        self.wait_for_canvas()

    def wait_for_canvas(self) -> None:
        """Wait for the picture to be loaded, which is when it can be downloaded."""
        waits.visible(self.driver, self.CANVAS, self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: d.find_element(*L.button("tokenEditor.download")).is_enabled(),
            timeout=self.settings.slow_timeout,
            message="the picture never loaded into the editor",
        )

    # -- placing it -------------------------------------------------------------

    def rotation(self) -> int:
        return int(float(self.find(self.ROTATION).get_attribute("value") or 0))

    def wait_for_rotation(self, degrees: int) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.rotation() % 360 == degrees % 360,
            message=f"the picture never turned to {degrees}°",
        )

    def drag(self, x: int, y: int) -> None:
        """Drag the picture this many pixels across and down."""
        ActionChains(self.driver).drag_and_drop_by_offset(self.find(self.CANVAS), x, y).perform()

    def size(self) -> int:
        return int(self.find(self.SIZE).get_attribute("value"))

    def set_size(self, pixels: int) -> None:
        Select(self.find(self.SIZE)).select_by_value(str(pixels))

    # -- frames -------------------------------------------------------------------

    def frame(self, name: str) -> WebElement:
        """A frame's tile, whose aria-pressed says whether it is the one chosen."""
        return waits.visible(
            self.driver, L.aria_text(name, tag="button[aria-pressed]"), self.settings.slow_timeout
        )

    def choose_frame(self, name: str) -> None:
        self.frame(name).click()
        waits.wait_for(
            self.driver, lambda d: self.frame(name).get_attribute("aria-pressed") == "true"
        )

    def has_frame(self, name: str) -> bool:
        return self.has(L.aria_text(name, tag="button[aria-pressed]"))

    def search_frames(self, text: str) -> None:
        self.type_into(L.aria("tokenEditor.searchFrames", tag="input"), text)

    # -- leaving with it ------------------------------------------------------------

    def download(self, folder: pathlib.Path) -> Image.Image:
        """Download the token and read the picture that arrives."""
        allow_downloads(self.driver, folder)
        self.click(L.button("tokenEditor.download"))
        path = downloaded(self.driver, folder, "*.png")
        picture = Image.open(io.BytesIO(path.read_bytes())).convert("RGBA")
        # Out of the way of the next one, which would have the same name.
        path.unlink()
        return picture

    def open_send_dialog(self) -> WebElement:
        self.click(L.button("tokenEditor.sendToCampaign"))
        return waits.visible(self.driver, self.SEND_DIALOG)

    def choose_destination(self, *steps: str) -> None:
        """Press these rows of the send dialog in turn."""
        for step in steps:
            row = f".//button[.//div[normalize-space(.)={L.xpath_string(step)}]]"
            waits.wait_for(
                self.driver,
                lambda d, row=row: next(
                    iter(d.find_element(*self.SEND_DIALOG).find_elements(By.XPATH, row)), None
                ),
                message=f"the send dialog never offered {step!r}",
            ).click()

    def no_campaigns(self) -> bool:
        return t("tokenEditor.noCampaigns") in waits.safe_text(self.find(self.SEND_DIALOG))
