"""A media item's own page: /maps/:id, /tokens/:id, /audio/:id, /models/:id.

The four detail views are separate components built from the same parts —
back button, previous/next within the folder with an "x of y" position, a
download menu, a ⋮ menu (favorite, add to campaign, share), and two tag
sections (the folder's and the item's) — so one page object covers the shared surface and
tests add the kind-specific panes on top.
"""
from __future__ import annotations

from typing import Optional

from selenium.common.exceptions import StaleElementReferenceException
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

    def back(self) -> None:
        self.click(L.aria(f"{self.ns}.back", tag="button"))

    def next(self) -> None:
        self.click(L.aria(f"{self.ns}.next", tag="button"))

    def previous(self) -> None:
        self.click(L.aria(f"{self.ns}.previous", tag="button"))

    def has_sibling_nav(self) -> bool:
        return self.has(L.aria(f"{self.ns}.next", tag="button"))

    def position(self) -> Optional[tuple[int, int]]:
        """(current, total) from the "x / y" counter, or None for a lone item."""
        for span in self.driver.find_elements(By.CSS_SELECTOR, "span[aria-label]"):
            text = waits.safe_text(span).replace(" ", "")
            if "/" in text and text.replace("/", "").isdigit():
                current, total = text.split("/")
                return int(current), int(total)
        return None

    def wait_for_position(self, current: int, total: int) -> None:
        expected = t(f"{self.ns}.position", current=current, total=total)
        waits.wait_for(
            self.driver,
            lambda d: self.position() == (current, total)
            and d.find_elements(*L.aria_text(expected, tag="span")),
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

    def tag_section(self, label_key: str) -> WebElement:
        """A TagSection by its label: label div -> header row -> section."""
        label = waits.visible(self.driver, L.text(label_key, tag="div"))
        return label.find_element(By.XPATH, "../..")

    def item_tags(self) -> WebElement:
        return self.tag_section(ITEM_TAGS_KEY[self.kind_name])

    def item_tag_text(self) -> str:
        return waits.safe_text(self.item_tags())

    def add_item_tag(self, tag: str) -> None:
        section = self.item_tags()
        section.find_element(*L.button(f"{self.ns}.editTags")).click()
        box = waits.visible(self.driver, self.TAG_INPUT)
        box.send_keys(tag, Keys.ENTER)
        waits.wait_for(
            self.driver,
            # The pill's remove button is named after the tag ("Remove <tag>").
            lambda d: d.find_elements(*L.aria_text(t("tags.removeTag", tag=tag), tag="button")),
            message=f"tag {tag!r} was never added",
        )
        # Saving a change currently closes the editor (see the xfail in
        # test_media_detail.py), so Done is only there to click if it stayed open.
        for done in self.driver.find_elements(*L.button("common.done")):
            try:
                if done.is_displayed():
                    done.click()
            except StaleElementReferenceException:
                pass  # the editor closed itself as we looked

    def open_item_tag_editor(self) -> WebElement:
        self.item_tags().find_element(*L.button(f"{self.ns}.editTags")).click()
        return waits.visible(self.driver, self.TAG_INPUT)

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
