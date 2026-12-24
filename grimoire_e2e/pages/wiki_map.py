"""Map pages of the campaign wiki: a picture with pins, and fog over it."""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .campaigns import field_labelled, headed_dialog
from .wiki import WikiPage


class MapPage(WikiPage):
    REGION = L.aria("wikiMap.mapRegion", tag="section")
    CANVAS = (By.CSS_SELECTOR, '[data-testid="wiki-map-canvas"]')
    PICTURE = (By.CSS_SELECTOR, '[data-testid="wiki-map-canvas"] img')
    PINS = (By.CSS_SELECTOR, "[data-pin-id]")
    FOG = (By.CSS_SELECTOR, '[data-testid="fog-layer"]')
    PICKER = headed_dialog("wiki-map-picker-title")

    def wait_picture(self) -> None:
        """Wait until the map itself has loaded, not only its frame."""
        waits.wait_for(
            self.driver,
            lambda d: d.execute_script(
                "return arguments[0].complete && arguments[0].naturalWidth > 0",
                d.find_element(*self.PICTURE),
            ),
            timeout=self.settings.slow_timeout,
            message="the map's picture never loaded",
        )

    def region_text(self) -> str:
        return waits.safe_text(waits.visible(self.driver, self.REGION))

    # -- making one ---------------------------------------------------------

    def new_map_page(self) -> None:
        waits.clickable(self.driver, L.aria("wikiMap.newMapPage", tag="button")).click()
        waits.visible(self.driver, self.TITLE)

    def choose_from_library(self, name: str) -> None:
        """Pick a library map in the dialog, which `chooseMap` or `replaceMap` opens."""
        waits.visible(self.driver, self.PICKER)
        waits.visible(self.driver, L.aria("wikiMap.searchLibrary", tag="input")).send_keys(name)
        tile = (By.CSS_SELECTOR, f'[role="dialog"] button[title={L.css_string(name)}]')
        waits.clickable(self.driver, tile).click()
        waits.gone(self.driver, self.PICKER)

    def press_map(self, key: str) -> None:
        """Press one of the map's own buttons, such as `editPins` or `fog.button`."""
        waits.clickable(self.driver, L.button(f"wikiMap.{key}")).click()

    # -- pins ---------------------------------------------------------------

    def pins(self) -> list[str]:
        """Each pin's accessible name: its label, what it opens, who sees it."""
        return [
            p.get_attribute("aria-label") or "" for p in self.driver.find_elements(*self.PINS)
        ]

    def pin(self, name: str) -> waits.Locator:
        return (By.CSS_SELECTOR, f"[data-pin-id][aria-label^={L.css_string(name)}]")

    def click_map(self, x: float, y: float) -> None:
        """Click the picture at a fraction of its width and height."""
        picture = waits.visible(self.driver, self.PICTURE)
        size = picture.rect
        ActionChains(self.driver).move_to_element_with_offset(
            picture, int((x - 0.5) * size["width"]), int((y - 0.5) * size["height"])
        ).click().perform()
        waits.visible(self.driver, L.button("common.save"))

    def fill_pin(
        self, label: Optional[str] = None, target: Optional[str] = None,
        gm_only: Optional[bool] = None,
    ) -> None:
        text = L.xpath_string(t("wikiMap.pinLabel"))
        fields = {
            (By.XPATH, f"//label[span[normalize-space(.)={text}]]/input"): label,
            field_labelled("wikiMap.pinTarget"): target,
        }
        for locator, value in fields.items():
            if value is not None:
                box = waits.visible(self.driver, locator)
                box.clear()
                box.send_keys(value)
        if gm_only is not None:
            hidden = L.xpath_string(t("wikiMap.pinGmOnly"))
            box = waits.visible(
                self.driver, (By.XPATH, f"//label[normalize-space(.)={hidden}]/input")
            )
            if box.is_selected() != gm_only:
                box.click()

    def save_pin(self) -> None:
        waits.clickable(self.driver, L.button("common.save")).click()
        waits.gone(self.driver, L.button("common.save"))

    # -- fog ----------------------------------------------------------------

    def switch_fog(self, on: bool = True) -> None:
        """The checkbox in the fog panel, which `fog.button` opens."""
        label = L.xpath_string(t("wikiMap.fog.enable"))
        box = waits.clickable(
            self.driver, (By.XPATH, f"//label[normalize-space(.)={label}]/input")
        )
        if box.is_selected() != on:
            box.click()
        if on:
            waits.visible(self.driver, self.FOG)
        else:
            waits.gone(self.driver, self.FOG)

    def brush(self, size: str) -> None:
        """`one`, `small` or `large`."""
        label = L.xpath_string(t("wikiMap.fog.brush"))
        select = waits.visible(
            self.driver, (By.XPATH, f"//label[starts-with(normalize-space(.), {label})]/select")
        )
        Select(select).select_by_visible_text(t(f"wikiMap.fog.brushSizes.{size}"))

    def paint_centre(self) -> None:
        """Reveal around the middle of the map, from the keyboard."""
        layer = waits.visible(self.driver, self.FOG)
        self.driver.execute_script("arguments[0].focus()", layer)
        layer.send_keys(Keys.SPACE)

    def pixel(self, x: float, y: float) -> list[int]:
        """The colour of the picture at a fraction of its width and height."""
        return self.driver.execute_script(
            """const img = arguments[0]
               const canvas = document.createElement('canvas')
               canvas.width = img.naturalWidth
               canvas.height = img.naturalHeight
               const ctx = canvas.getContext('2d')
               ctx.drawImage(img, 0, 0)
               return [...ctx.getImageData(
                 Math.floor(arguments[1] * canvas.width),
                 Math.floor(arguments[2] * canvas.height), 1, 1).data].slice(0, 3)""",
            self.driver.find_element(*self.PICTURE),
            x,
            y,
        )
