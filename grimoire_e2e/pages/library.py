"""Library browsing: the system grid, its pins and its recently opened books.

The armory (/armory) is the same page over the wargames, so `ArmoryPage` differs
only in its route and its wording.
"""
from __future__ import annotations

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .components import SortFilterBar

#: The shared loading spinner (components/Spinner.jsx).
SPINNER = L.aria("common.loading", tag="svg")

#: `[{id, name, label}]` for every system card under the route in arguments[0].
#: A card is a link stretched over its content, named with a badge and a count
#: as well as the system ("Publisher, Hollow Lantern Press, 2 systems"), so the
#: bare name is read from the card's own heading.
_CARDS_JS = """
return [...document.querySelectorAll(`main a[href^="${arguments[0]}/system/"][aria-label]`)]
  .filter(a => a.parentElement.querySelector('h3'))
  .map(a => ({
    id: a.getAttribute('href').split('/').pop(),
    name: a.parentElement.querySelector('h3').textContent,
    label: a.getAttribute('aria-label'),
  }))
"""


class LibraryPage(BasePage):
    """The library home: pins, recent books, special collections, the system grid."""

    path = "/library"
    #: Which of the app's own strings the page speaks with.
    copy = "library"

    BOOK_CARDS = (By.CSS_SELECTOR, 'a[href^="/library/book/"]')
    SORT_FILTER_BAR = SortFilterBar.ROOT
    GROUP_TOGGLE = (By.ID, "system-group-toggle")
    RECENT_TOGGLE = (By.CSS_SELECTOR, "#recently-opened-heading button")
    RECENT_ITEMS = (By.CSS_SELECTOR, 'section[aria-labelledby="recently-opened-heading"] li')
    SPECIAL_CHIPS = (
        By.CSS_SELECTOR,
        'section[aria-labelledby="special-collections-heading"] a[href*="/system/"]',
    )
    PINS = L.aria("pins.systemsLabel", tag="nav")

    def __init__(self, driver, settings=None) -> None:
        super().__init__(driver, settings)
        self.bar = SortFilterBar(driver)
        #: Every system link goes to its detail route; grid cards are the ones
        #: with an aria-label.
        self.SYSTEM_CARDS = (By.CSS_SELECTOR, f'main a[href^="{self.path}/system/"][aria-label]')
        self.SEARCH = L.aria(f"{self.copy}.searchPlaceholder", tag="input")

    def wait_loaded(self) -> None:
        """Wait until the page has settled into content or an empty state.

        An empty library is a legitimate state, so this waits for the shell and
        for the systems fetch to resolve (the spinner to go) rather than for
        cards that may never come.
        """
        self.wait_for_app_shell()
        waits.url_contains(self.driver, self.path)
        # The section heading renders in both the populated and the empty
        # state, and only once the systems fetch has resolved.
        heading = L.text(f"{self.copy}.title", tag="h2")
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*heading) and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
            message=f"{self.path} never finished loading",
        )
        self.wait_for_fade_in()

    # -- grid -------------------------------------------------------------

    def cards(self) -> list[dict]:
        """The grid's cards in display order, as `{id, name, label}`."""
        return self.driver.execute_script(_CARDS_JS, self.path)

    def grid_ids(self) -> list[str]:
        """System ids in the grid, in display order."""
        return [c["id"] for c in self.cards()]

    def grid_names(self) -> list[str]:
        return [c["name"] for c in self.cards()]

    def card_label(self, system_id: str) -> str:
        """What a card is called to a screen reader: badge, name and count."""
        return next(c["label"] for c in self.cards() if c["id"] == system_id)

    def wait_for_grid(self, predicate, message: str = "grid never reached the expected state"):
        return waits.wait_for(self.driver, lambda d: predicate(self.grid_ids()), message=message)

    def special_chip_ids(self) -> list[str]:
        chips = self.driver.find_elements(*self.SPECIAL_CHIPS)
        return [_id_from_href(a.get_attribute("href")) for a in chips]

    def has_subtitle(self, key: str, **values) -> bool:
        return self.has(L.text(f"{self.copy}.{key}", tag="p", **values))

    def _card_link(self, system_id: str) -> str:
        return f'main a[href="{self.path}/system/{system_id}"][aria-label]'

    def card(self, system_id: str) -> WebElement:
        """The whole card: its link is an overlay inside it."""
        link = waits.present(self.driver, (By.CSS_SELECTOR, self._card_link(system_id)))
        return link.find_element(By.XPATH, "..")

    def card_text(self, system_id: str) -> str:
        """Everything a grid card shows (name, count, genre and tag chips)."""
        return waits.safe_text(self.card(system_id))

    def is_link(self, system_id: str) -> bool:
        return self.has((By.CSS_SELECTOR, self._card_link(system_id)))

    def toggle_favorite(self, system_id: str) -> None:
        """Click a card's heart, which shows while the card is hovered."""
        name = next(c["name"] for c in self.cards() if c["id"] == system_id)
        card = self.card(system_id)
        self.hover(card)
        labels = {t("a11y.addToFavorites", name=name), t("a11y.removeFromFavorites", name=name)}

        def heart(_d):
            buttons = self.card(system_id).find_elements(By.CSS_SELECTOR, "button[aria-label]")
            return next((b for b in buttons if b.get_attribute("aria-label") in labels), None)

        before = waits.wait_for(self.driver, heart).get_attribute("aria-label")
        heart(self.driver).click()
        waits.wait_for(
            self.driver, lambda d: heart(d).get_attribute("aria-label") != before,
            message=f"the heart on {name!r} never changed",
        )

    def hover(self, element: WebElement) -> None:
        ActionChains(self.driver).move_to_element(element).perform()

    def open_system(self, system_id: str) -> None:
        waits.clickable(
            self.driver, (By.CSS_SELECTOR, f'main a[href="{self.path}/system/{system_id}"]')
        ).click()
        waits.url_contains(self.driver, f"{self.path}/system/{system_id}")

    def open_first_system(self) -> None:
        waits.visible(self.driver, self.SYSTEM_CARDS).click()
        waits.url_contains(self.driver, f"{self.path}/system/")

    def book_cards(self) -> list[WebElement]:
        return self.driver.find_elements(*self.BOOK_CARDS)

    def open_first_book(self) -> None:
        waits.visible(self.driver, self.BOOK_CARDS).click()
        waits.url_contains(self.driver, "/library/book/")

    # -- finding by name ----------------------------------------------------

    def search(self, text: str) -> None:
        box = waits.visible(self.driver, self.SEARCH)
        box.clear()
        box.send_keys(text)

    def clear_search(self) -> None:
        self.click(L.aria("common.clearSearch", tag="button"))

    def press_slash(self) -> None:
        """The shortcut that jumps to the search box from anywhere on the page.

        Dispatched rather than typed: chromedriver maps characters to keys with
        the machine's keyboard layout, and on some a "/" arrives as another key.
        """
        self.driver.execute_script(
            "document.body.dispatchEvent("
            "new KeyboardEvent('keydown', {key: '/', bubbles: true, cancelable: true}))"
        )

    def search_has_focus(self) -> bool:
        box = waits.visible(self.driver, self.SEARCH)
        return self.driver.switch_to.active_element == box

    # -- pins -----------------------------------------------------------------

    def pinned(self) -> list[str]:
        """Names in the pinned strip, in order; empty when there is no strip."""
        links = self.driver.find_elements(By.CSS_SELECTOR, f"{self.PINS[1]} a")
        return [waits.safe_text(a) for a in links]

    def open_pinned(self, name: str) -> None:
        strip = waits.visible(self.driver, self.PINS)
        strip.find_element(*L.literal_text(name, tag="a")).click()

    def unpin(self, name: str) -> None:
        strip = waits.visible(self.driver, self.PINS)
        strip.find_element(*L.aria("pins.unpin", tag="button", name=name)).click()
        waits.wait_for(self.driver, lambda d: name not in self.pinned())

    # -- container grouping -------------------------------------------------

    def has_group_toggle(self) -> bool:
        return self.has(self.GROUP_TOGGLE)

    def is_grouped(self) -> bool:
        return self.driver.find_element(*self.GROUP_TOGGLE).is_selected()

    def set_grouped(self, grouped: bool) -> None:
        if self.is_grouped() != grouped:
            # The checkbox is visually replaced by the switch; its label is the
            # clickable control.
            self.driver.find_element(
                By.CSS_SELECTOR, 'label[for="system-group-toggle"]'
            ).click()
            waits.wait_for(self.driver, lambda d: self.is_grouped() == grouped)

    # -- bulk selection -----------------------------------------------------

    def card_toggle(self, name: str) -> WebElement:
        """In select mode a card is a toggle button named after its system."""
        toggle = waits.visible(self.driver, L.aria("bulk.selectItem", tag="button", name=name))
        # Clear of the selection bar, which covers the bottom of the window.
        self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", toggle)
        return toggle

    def is_selectable(self, name: str) -> bool:
        return self.has(L.aria("bulk.selectItem", tag="button", name=name))

    def toggle_card(self, name: str) -> None:
        toggle = self.card_toggle(name)
        before = toggle.get_attribute("aria-pressed")
        toggle.click()
        waits.wait_for(
            self.driver, lambda d: self.card_toggle(name).get_attribute("aria-pressed") != before
        )

    def shift_click_card(self, name: str) -> None:
        """Extend the selection from the last card chosen to this one."""
        toggle = self.card_toggle(name)
        ActionChains(self.driver).key_down(Keys.SHIFT).click(toggle).key_up(Keys.SHIFT).perform()

    # -- recently opened -----------------------------------------------------

    def has_recent(self) -> bool:
        return self.has(self.RECENT_TOGGLE)

    def recent_expanded(self) -> bool:
        toggle = self.driver.find_element(*self.RECENT_TOGGLE)
        return toggle.get_attribute("aria-expanded") == "true"

    def toggle_recent(self) -> None:
        before = self.recent_expanded()
        self.driver.find_element(*self.RECENT_TOGGLE).click()
        waits.wait_for(self.driver, lambda d: self.recent_expanded() != before)

    def recent_titles(self) -> list[str]:
        """Titles in the recent strip, read from each entry's remove button.

        The strip stays in the page while it is collapsed, only hidden.
        """
        prefix, suffix = t("a11y.removeFromRecent", title="\0").split("\0")
        return [
            label[len(prefix) : len(label) - len(suffix) or None]
            for b in self.driver.find_elements(By.CSS_SELECTOR, f"{self.RECENT_ITEMS[1]} button")
            if b.is_displayed() and (label := b.get_attribute("aria-label") or "")
        ]

    def remove_recent(self, title: str) -> None:
        self.click(L.aria("a11y.removeFromRecent", tag="button", title=title))

    def open_recent(self, title: str) -> None:
        remove = waits.visible(
            self.driver, L.aria("a11y.removeFromRecent", tag="button", title=title)
        )
        remove.find_element(By.XPATH, "../a").click()
        waits.url_contains(self.driver, "/library/book/")


class ArmoryPage(LibraryPage):
    """The armory: the wargames, which the library's own grid leaves out."""

    path = "/armory"
    copy = "armory"


def _id_from_href(href: str | None) -> str:
    return (href or "").rstrip("/").rsplit("/", 1)[-1]
