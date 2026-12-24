"""A media item's own page: /maps/:id, /tokens/:id, /audio/:id, /models/:id.

The four detail views are separate components built from the same parts —
back button, previous/next within the folder with an "x of y" position, a
download menu, a ⋮ menu (favorite, add to campaign, share), and two tag
sections (the folder's and the item's) — so one page object covers the shared surface and
tests add the kind-specific panes on top.
"""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .gallery import KINDS
from .library import SPINNER

#: The item-tag section's label key, per kind (the folder's is `folderTags`).
ITEM_TAGS_KEY = {
    "maps": "maps.detail.mapTags",
    "tokens": "tokens.detail.tokenTags",
    "audio": "audio.detail.trackTags",
    "models": "models.detail.modelTags",
}


class MediaDetailPage(BasePage):
    TAG_INPUT = L.aria("tags.addTag", tag="input")
    # The audio page has its own id for the same panel.
    DETAILS = (By.CSS_SELECTOR, "#media-details-panel, #audio-detail-meta")

    def __init__(self, driver, settings=None, kind: str = "maps") -> None:
        super().__init__(driver, settings)
        self.kind_name = kind
        self.kind = KINDS[kind]
        self.ns = f"{self.kind.i18n}.detail"

    def open_item(self, item_id: str) -> "MediaDetailPage":
        self.driver.get(self.settings.url(f"{self.kind.route}/{item_id}"))
        return self

    def wait_loaded(self, filename: str) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: filename in waits.safe_text(d.find_element(By.TAG_NAME, "main"))
            and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
            message=f"detail page for {filename!r} never loaded",
        )

    def item_id(self) -> str:
        return self.driver.current_url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]

    # -- navigation -------------------------------------------------------

    def _arrow(self, direction: str) -> waits.Locator:
        # Named after where it goes: "Next map: Bell Tower.jpg".
        label = L.css_string(t(f"{self.ns}.{direction}"))
        return (By.CSS_SELECTOR, f"main button[aria-label^={label}]")

    def back(self) -> None:
        self.click(L.aria(f"{self.ns}.back"))

    def next(self) -> None:
        self.click(self._arrow("next"))

    def previous(self) -> None:
        self.click(self._arrow("previous"))

    def has_next(self) -> bool:
        return self.has(self._arrow("next"))

    def has_previous(self) -> bool:
        return self.has(self._arrow("previous"))

    def wait_for_position(self, current: int, total: int) -> None:
        """Wait until the counter says this is item `current` of `total` in its folder."""
        expected = t(f"{self.ns}.position", current=current, total=total)
        waits.wait_for(
            self.driver,
            # Said to a screen reader, and shown as "1 / 4" beside it.
            lambda d: d.execute_script(
                "return [...document.querySelectorAll('main [role=status]')]"
                ".some(e => e.textContent === arguments[0]);",
                expected,
            ),
            message=f"position never read {current} of {total}",
        )

    def press(self, key: str) -> None:
        """Dispatch a key to the window (see BookReaderPage.press for why)."""
        self.driver.execute_script(
            "document.activeElement && document.activeElement.blur();"
            "document.body.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: arguments[0], bubbles: true, cancelable: true}));",
            key,
        )

    # -- the ⋮ menu -----------------------------------------------------------
    # Favourite, add to campaign and share live in the toolbar's overflow menu
    # (DetailMoreMenu), portalled to <body>. Choosing an entry closes it.

    MORE_MENU = L.aria("bookActions.menu", tag="button")
    MENU_ITEMS = (By.CSS_SELECTOR, '[role="menu"] [role="menuitem"]')

    def open_more_menu(self) -> list[WebElement]:
        trigger = waits.clickable(self.driver, self.MORE_MENU)
        if trigger.get_attribute("aria-expanded") != "true":
            trigger.click()

        def items(driver) -> Optional[list[WebElement]]:
            found = driver.find_elements(*self.MENU_ITEMS)
            return found if found and all(waits.safe_text(i) for i in found) else None

        return waits.wait_for(self.driver, items, message="the ⋮ menu never opened")

    def close_more_menu(self) -> None:
        trigger = self.driver.find_element(*self.MORE_MENU)
        if trigger.get_attribute("aria-expanded") == "true":
            trigger.click()
        waits.gone(self.driver, self.MENU_ITEMS)

    def more_menu_item(self, key: str) -> WebElement:
        expected = t(key)
        return waits.wait_for(
            self.driver,
            lambda d: next(
                (i for i in self.open_more_menu() if waits.safe_text(i).strip() == expected),
                None,
            ),
            message=f"no {expected!r} in the ⋮ menu",
        )

    # -- favorite ------------------------------------------------------------

    def is_favorite(self) -> bool:
        labels = [waits.safe_text(i).strip() for i in self.open_more_menu()]
        self.close_more_menu()
        return t("common.removeFromFavorites") in labels

    def toggle_favorite(self) -> None:
        before = self.is_favorite()
        key = "common.removeFromFavorites" if before else "common.addToFavorites"
        self.more_menu_item(key).click()
        # Choosing it closes the menu; opening it again before then would only shut it.
        waits.gone(self.driver, self.MENU_ITEMS)
        waits.wait_for(
            self.driver,
            lambda d: self.is_favorite() != before,
            message="the favorite never toggled",
        )

    # -- campaigns -------------------------------------------------------------

    def add_to_campaign(self) -> None:
        """Open the add-to-campaign dialog from the ⋮ menu."""
        self.more_menu_item("resources.addToCampaign").click()

    # -- tags ---------------------------------------------------------------

    def open_details(self) -> None:
        """Open the panel of details, which a phone folds away; elsewhere it is always there."""
        for toggle in self.driver.find_elements(*L.aria(f"{self.ns}.details", tag="button")):
            if toggle.get_attribute("aria-expanded") != "true":
                toggle.click()
        waits.visible(self.driver, self.DETAILS)

    def detail(self, key: str) -> str:
        """The value of one row of the details panel, by its label's key within the page."""
        self.open_details()
        label = L.xpath_string(t(f"{self.ns}.{key}"))
        value = f"//main//div[normalize-space(.)={label}]/following-sibling::div[1]"
        return waits.safe_text(waits.visible(self.driver, (By.XPATH, value)))

    def tag_section(self, label_key: str) -> WebElement:
        """A group of tags in the details panel, by its label: heading, then row, then group."""
        self.open_details()
        label = waits.visible(self.driver, L.text(label_key, tag="h3"))
        return label.find_element(By.XPATH, "../..")

    def item_tags(self) -> WebElement:
        return self.tag_section(ITEM_TAGS_KEY[self.kind_name])

    def item_tag_names(self) -> list[str]:
        return self.tags(ITEM_TAGS_KEY[self.kind_name])

    def _edit_tags(self, label_key: str) -> WebElement:
        section = self.tag_section(label_key)
        section.find_element(*L.aria("a11y.mediaDetail.editNamed", name=t(label_key))).click()
        return waits.visible(self.driver, self.TAG_INPUT)

    def add_folder_tag(self, tag: str) -> None:
        self._add_tag(f"{self.ns}.folderTags", tag)

    def add_item_tag(self, tag: str) -> None:
        self._add_tag(ITEM_TAGS_KEY[self.kind_name], tag)

    def _add_tag(self, label_key: str, tag: str) -> None:
        """Add a tag and wait until it is saved, which is when the page lists it."""
        self._edit_tags(label_key).send_keys(tag, Keys.ENTER)

        def listed(driver) -> bool:
            # Saving currently closes the editor (see the xfail in
            # test_media_detail.py); Done is there to click if it stays open.
            for done in driver.find_elements(*L.button("common.done")):
                done.click()
            return tag in self.tags(label_key)

        waits.wait_for(self.driver, listed, message=f"tag {tag!r} was never added")

    def tags(self, label_key: str) -> list[str]:
        section = self.tag_section(label_key)
        return [waits.safe_text(li) for li in section.find_elements(By.TAG_NAME, "li")]

    def open_item_tag_editor(self) -> WebElement:
        return self._edit_tags(ITEM_TAGS_KEY[self.kind_name])

    def tag_editor_open(self) -> bool:
        return any(e.is_displayed() for e in self.driver.find_elements(*self.TAG_INPUT))

    # -- download -------------------------------------------------------------

    def download_link(self) -> Optional[WebElement]:
        """The link to the item's file.

        A plain link for a lone file; an item with variants (a map's .uvtt
        sidecar, say) gets a Download menu instead, opened here to reach it.
        """
        selector = f'a[href*="/{self.item_id()}/file"]'
        links = self.driver.find_elements(By.CSS_SELECTOR, selector)
        if not links:
            menus = [
                b
                for b in self.driver.find_elements(By.CSS_SELECTOR, "button[aria-expanded]")
                if waits.safe_text(b).strip() == t("common.download")
            ]
            if menus:
                if menus[0].get_attribute("aria-expanded") != "true":
                    menus[0].click()
                links = self.driver.find_elements(By.CSS_SELECTOR, f'[role="menu"] {selector}')
        return links[0] if links else None

    # -- versions ---------------------------------------------------------------

    VERSIONS = L.aria("variants.switchLabel", tag="button")

    def versions(self) -> list[WebElement]:
        """The files that are versions of this one, in the menu that switches between them."""
        trigger = waits.clickable(self.driver, self.VERSIONS)
        if trigger.get_attribute("aria-expanded") != "true":
            trigger.click()
        return waits.wait_for(self.driver, lambda d: d.find_elements(*self.MENU_ITEMS))

    def switch_to_version(self, filename: str) -> None:
        next(v for v in self.versions() if filename in waits.safe_text(v)).click()

    # -- the file behind a link --------------------------------------------------

    def fetched(self, link: WebElement) -> dict:
        """What following a link brings back: its status, type and size in bytes.

        Fetched by the page itself, so with the browser's own sign-in.
        """
        return self.driver.execute_async_script(
            "const done = arguments[1];"
            "fetch(arguments[0]).then(async (r) => done({"
            " status: r.status, type: r.headers.get('content-type'),"
            " size: (await r.arrayBuffer()).byteLength}));",
            link.get_attribute("href"),
        )


class MapDetailPage(MediaDetailPage):
    """What only a map has: its grid, the pages of a PDF, and the OTFBM setup."""

    EDIT_GRID = (By.CSS_SELECTOR, '[data-testid="open-grid-editor"]')
    PAGE_NUMBER = L.aria("reader.currentPageNumber", tag="input")
    OTFBM_COMMAND = (By.ID, "otfbm-command")
    OTFBM_CELL = (By.ID, "otfbm-cell")

    def __init__(self, driver, settings=None) -> None:
        super().__init__(driver, settings, "maps")

    def grid(self) -> str:
        return self.detail("gridDimensions")

    def wait_for_grid(self, width: str, height: str) -> None:
        expected = t("maps.detail.gridDimensionsValue", width=width, height=height)
        waits.wait_for(
            self.driver,
            lambda d: self.grid() == expected,
            message=f"the grid never read {expected}",
        )

    def set_grid(self, width: str, height: str, cell: str) -> None:
        """Fill in the grid editor and press Save once."""
        self.click(self.EDIT_GRID)
        for key, value in (("gridWidth", width), ("gridHeight", height), ("gridCellSize", cell)):
            self.type_into(L.aria(f"maps.detail.{key}", tag="input"), value)
        self.click(L.button("common.save"))

    def reset_grid(self) -> None:
        self.click(self.EDIT_GRID)
        self.click(L.button("maps.detail.gridReset"))

    def page_number(self) -> int:
        return int(self.find(self.PAGE_NUMBER).get_attribute("value"))

    def wait_for_page(self, number: int) -> None:
        """Wait until a PDF map is on this page and has drawn it."""
        waits.wait_for(
            self.driver,
            lambda d: self.page_number() == number
            and d.execute_script(
                "return [...document.querySelectorAll('main img')].some("
                " i => i.src.includes(arguments[0]) && i.complete && i.naturalWidth > 0);",
                f"/page/{number}",
            ),
            timeout=self.settings.slow_timeout,
            message=f"page {number} of the PDF never showed",
        )
