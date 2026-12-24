"""A 3D model's page: the shared media page, and the viewer in the middle of it."""
from __future__ import annotations

import io

from PIL import Image
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .media_detail import MediaDetailPage


class ModelDetailPage(MediaDetailPage):
    CANVAS = (By.CSS_SELECTOR, '[data-testid="model-canvas"] canvas')
    WIREFRAME = L.title("models.wireframe", tag="button")
    RESET = L.title("models.resetView", tag="button")
    LOAD_ANYWAY = L.button("models.viewerLoadAnyway")
    SUPPORTS = L.title("models.detail.cycleSupports", tag="button")
    EXPLICIT = (By.ID, "model-is-explicit")

    def __init__(self, driver, settings=None) -> None:
        super().__init__(driver, settings, "models")

    # -- the viewer ---------------------------------------------------------------

    def wait_for_viewer(self) -> None:
        """Wait until the model is loaded, which is when its controls appear, and drawn."""
        waits.visible(self.driver, self.WIREFRAME, timeout=self.settings.slow_timeout)
        waits.wait_for(self.driver, lambda d: self.ink() > 0, message="the viewer drew nothing")

    def picture(self) -> Image.Image:
        """The middle of the viewer as it looks now, clear of the buttons around its edge."""
        canvas = self.driver.find_element(*self.CANVAS)
        image = Image.open(io.BytesIO(canvas.screenshot_as_png)).convert("L")
        w, h = image.size
        return image.crop((w // 5, h // 8, w * 4 // 5, h * 7 // 8))

    def ink(self) -> int:
        """How much of the picture is model rather than the near-black behind it."""
        return sum(self.picture().histogram()[50:])

    def wireframe_on(self) -> bool:
        return self.find(self.WIREFRAME).get_attribute("aria-pressed") == "true"

    def toggle_wireframe(self) -> None:
        self.click(self.WIREFRAME)

    def turn(self) -> None:
        """Drag across the model, which turns it."""
        canvas = self.driver.find_element(*self.CANVAS)
        ActionChains(self.driver).move_to_element(canvas).click_and_hold().move_by_offset(
            160, 40
        ).release().perform()

    # -- what is known of it --------------------------------------------------------

    def supports(self) -> str:
        return self.detail("supports")

    def change_supports(self, expected_key: str) -> None:
        """Press the supports setting on to its next value."""
        self.click(self.SUPPORTS)
        waits.wait_for(
            self.driver,
            lambda d: self.supports() == t(expected_key),
            message=f"the supports never read {t(expected_key)!r}",
        )

    def version(self, name: str) -> WebElement:
        return next(v for v in self.versions() if name in waits.safe_text(v))
