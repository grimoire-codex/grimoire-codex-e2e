"""The reader's working panels: bookmarks, export, and the in-app PDF viewer.

Contents, search and the ⋮ menu are simple enough to live on `BookReaderPage`.
These have forms of their own.
"""
from __future__ import annotations

import dataclasses
from typing import Optional

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .reader import BookReaderPage

#: A phone's browser, which has no PDF viewer of its own.
PHONE_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Mobile Safari/537.36"
)


def pose_as_phone(driver: WebDriver) -> None:
    """Send a phone's user agent from here on. Chrome only; the window keeps its size."""
    driver.execute_cdp_cmd("Network.setUserAgentOverride", {"userAgent": PHONE_AGENT})


class BookmarksPanel(BookReaderPage):
    """Making a bookmark, and the side panel that lists them."""

    DIALOG = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="bookmark-dialog-title"]')
    SAVE = (By.XPATH, f"//*[@role='dialog']//button[normalize-space(.)='{t('bookmark.save')}']")
    CANCEL = (By.XPATH, f"//*[@role='dialog']//button[normalize-space(.)='{t('bookmark.cancel')}']")
    BOOKMARK_SELECTION = L.button("selectionPopup.bookmarkSelection")
    EDIT = L.aria("bookmark.editBookmark", tag="button")
    SAVE_EDIT = L.aria("bookmark.saveBookmark", tag="button")
    DELETE = L.aria("bookmark.deleteBookmark", tag="button")
    EDIT_LABEL = (By.CSS_SELECTOR, '[data-testid="reader-sidebar"] input[id^="bookmark-label-"]')
    EDIT_NOTES = (By.CSS_SELECTOR, '[data-testid="reader-sidebar"] textarea[id^="bookmark-notes-"]')

    def fill_and_save(self, label: str, notes: str = "") -> None:
        """Complete the dialog that is open."""
        waits.visible(self.driver, self.BOOKMARK_LABEL).send_keys(label)
        if notes:
            self.driver.find_element(*self.BOOKMARK_NOTES).send_keys(notes)
        self.click(self.SAVE)
        waits.gone(self.driver, self.DIALOG)

    def bookmark_page(self, label: str, notes: str = "") -> None:
        self.click(self.BOOKMARK_PAGE)
        self.fill_and_save(label, notes)

    def select_words(self, first: str, last: str) -> None:
        """Drag across the page's text from one word to the end of another."""
        start, end = self.word(first), self.word(last)
        ActionChains(self.driver).move_to_element_with_offset(
            start, 1 - start.size["width"] // 2, 0
        ).click_and_hold().move_to_element(end).move_to_element_with_offset(
            end, end.size["width"] // 2 - 1, 0
        ).release().perform()

    def open_panel(self) -> WebElement:
        self.panel_button("reader.bookmarks").click()
        return self.wait_for_sidebar("bookmark.sidebarTitle")

    def go_to(self, label: str) -> None:
        self.click(L.aria("bookmark.goToBookmark", tag="button", label=label))

    def wait_for_panel_text(self, text: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: text in waits.safe_text(self.sidebar()),
            message=f"the bookmarks panel never showed {text!r}",
        )


@dataclasses.dataclass
class CutOut:
    """One row of the cut-outs list."""

    name: str
    shape_and_size: str


class ExportPanel(BookReaderPage):
    """Whole pages, or pieces cut out of them, as files."""

    PAGES = (By.ID, "export-pages")
    DOWNLOAD = (
        By.XPATH,
        "//*[@data-testid='reader-sidebar']"
        f"//button[normalize-space(.)='{t('common.download')}']",
    )
    SAVE_TO_LIBRARY = L.button("pageExport.saveToLibrary")
    STAGE = (By.CSS_SELECTOR, '[data-testid="cutout-stage"]')
    BOXES = (By.CSS_SELECTOR, '[data-testid="cutout-stage"] [data-cutout-box]')
    SAVE_DIALOG = (By.CSS_SELECTOR, '[data-testid="save-to-library"] [role="dialog"]')

    def open_export(self) -> WebElement:
        self.menu_item("pageExport.menuItem").click()
        return self.wait_for_sidebar("pageExport.title")

    def set_pages(self, pages: str) -> None:
        box = waits.visible(self.driver, self.PAGES)
        self.driver.execute_script("arguments[0].select()", box)
        box.send_keys(pages)

    def pages(self) -> str:
        return waits.visible(self.driver, self.PAGES).get_attribute("value") or ""

    def pick(self, key: str, **values) -> None:
        """Press one of the quick choices under the page field."""
        self.click(L.button(key, **values))

    def _choice(self, key: str) -> waits.Locator:
        # A resolution carries its dpi on a second line, so match the start.
        label = L.xpath_string(t(key))
        return (By.XPATH, f"//button[@role='radio'][starts-with(normalize-space(.), {label})]")

    def choose(self, key: str) -> None:
        """Pick a tab, a format, a resolution or a drawing tool."""
        self.click(self._choice(key))
        waits.wait_for(
            self.driver,
            lambda d: d.find_element(*self._choice(key)).get_attribute("aria-checked") == "true",
            message=f"{t(key)!r} was never chosen",
        )

    def can_choose(self, key: str) -> bool:
        return self.driver.find_element(*self._choice(key)).is_enabled()

    def text(self) -> str:
        sidebar = self.sidebar()
        return waits.safe_text(sidebar) if sidebar else ""

    def wait_for_text(self, key: str, **values) -> None:
        expected = t(key, **values)
        waits.wait_for(
            self.driver,
            lambda d: expected in self.text(),
            timeout=self.settings.slow_timeout,
            message=f"the export panel never said {expected!r}",
        )

    def can_download(self) -> bool:
        return waits.visible(self.driver, self.DOWNLOAD).is_enabled()

    def download(self) -> None:
        self.click(self.DOWNLOAD)
        self.wait_for_text("pageExport.downloaded")

    # -- cut-outs ------------------------------------------------------------

    def frame(self, pages: str) -> WebElement:
        """The page (or "2-3" for a spread) as something to draw on."""
        return waits.visible(self.driver, L.aria("pageExport.stageLabel", pages=pages))

    def draw(self, pages: str, left: float, top: float, right: float, bottom: float) -> None:
        """Drag a box out, its corners given as shares of the page's width and height."""
        frame = self.frame(pages)
        width, height = frame.size["width"], frame.size["height"]
        before = len(self.driver.find_elements(*self.BOXES))
        ActionChains(self.driver).move_to_element_with_offset(
            frame, int(width * (left - 0.5)), int(height * (top - 0.5))
        ).click_and_hold().move_by_offset(
            int(width * (right - left) / 2), int(height * (bottom - top) / 2)
        ).move_by_offset(
            int(width * (right - left) / 2), int(height * (bottom - top) / 2)
        ).release().perform()
        waits.wait_for(
            self.driver,
            lambda d: len(d.find_elements(*self.BOXES)) == before + 1,
            message="no cut-out was made",
        )

    def cutouts(self) -> list[CutOut]:
        prefix = t("pageExport.nameLabel", n="")
        inputs = self.driver.find_elements(By.CSS_SELECTOR, f'li input[aria-label^="{prefix}"]')
        return [
            CutOut(
                box.get_attribute("value") or box.get_attribute("placeholder") or "",
                box.find_element(By.XPATH, "ancestor::li").text,
            )
            for box in inputs
        ]

    def name_cutout(self, number: int, name: str) -> None:
        waits.visible(
            self.driver, L.aria("pageExport.nameLabel", tag="input", n=number)
        ).send_keys(name)

    def remove_cutout(self, number: int) -> None:
        self.click(L.aria("pageExport.remove", tag="button", n=number))

    # -- saving into the library ----------------------------------------------

    def save_dialog(self) -> WebElement:
        return waits.visible(self.driver, self.SAVE_DIALOG)

    def save_beside_the_original(self) -> str:
        """Open the save dialog, keep the folder it suggests, and save. Its last words."""
        self.click(self.SAVE_TO_LIBRARY)
        dialog = self.save_dialog()
        waits.wait_for(
            self.driver,
            lambda d: dialog.find_element(*L.button("pageExport.quickBeside")).get_attribute(
                "aria-pressed"
            )
            == "true",
        )
        dialog.find_element(*L.button("pageExport.saveHere")).click()
        waits.wait_for(
            self.driver,
            lambda d: t("pageExport.savedTitle") in waits.safe_text(self.save_dialog()),
            timeout=self.settings.slow_timeout,
            message="the export was never saved",
        )
        return waits.safe_text(self.save_dialog())


class PdfViewer(BookReaderPage):
    """PDF mode on a phone or tablet, where the app draws the PDF itself."""

    PAGE = (By.CSS_SELECTOR, ".pdfViewer .page")
    SCALE = (By.CSS_SELECTOR, ".pdf-viewer-scale")
    FIT_WIDTH = L.aria("reader.pdfViewer.fitWidth", tag="button")
    SAVE = L.button("reader.pdfViewer.save")
    FIELDS = (By.CSS_SELECTOR, ".annotationLayer input")

    def wait_ready(self) -> None:
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*self.PAGE)
            and d.find_element(*self.FIT_WIDTH).is_enabled(),
            timeout=self.settings.slow_timeout,
            message="the PDF viewer never opened the file",
        )

    def scale(self) -> int:
        return int(waits.visible(self.driver, self.SCALE).text.rstrip("%"))

    def fields(self) -> list[WebElement]:
        """The form boxes of the pages drawn so far, top to bottom."""
        return waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*self.FIELDS),
            timeout=self.settings.slow_timeout,
            message="the page has no form to fill in",
        )

    def fill(self, *values: str) -> None:
        for box, value in zip(self.fields(), values):
            box.send_keys(value)
        # Moving off a box is what commits it to the document.
        self.fields()[0].send_keys(Keys.TAB)

    def tool_button(self, tool: str) -> WebElement:
        return waits.clickable(self.driver, L.aria(f"reader.pdfViewer.tool.{tool}", tag="button"))

    def active_tool(self) -> Optional[str]:
        for tool in ("none", "highlight", "text", "draw"):
            if self.tool_button(tool).get_attribute("aria-pressed") == "true":
                return tool
        return None
