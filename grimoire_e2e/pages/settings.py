"""Settings: thirteen areas, each a route of its own (`/settings/:area`).

An area is a page of sections, and every section has a stable DOM id: its entry
in the app's registry (frontend/src/components/settings/registry.ts), which is
also its deep link. So sections are found by id and the controls inside them by
their i18n key, scoped to the section - "Save" alone is on most areas twice.
"""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage


class SettingsPage(BasePage):
    path = "/settings"

    #: Everyone's own settings, and the ones only an admin is offered.
    YOUR_AREAS = ("account", "preferences", "connections")
    SERVER_AREAS = (
        "overview",
        "people",
        "access",
        "sign-in",
        "library",
        "catalogue",
        "addons",
        "sidebar",
        "backups",
        "logs",
    )

    TITLE = (By.ID, "settings-area-title")
    AREA_LINKS = (By.CSS_SELECTOR, "nav.settings-nav a[href^='/settings/']")
    SEARCH = L.aria("settings.search.label", tag="input")
    SEARCH_RESULTS = (By.CSS_SELECTOR, ".settings-search-option")
    #: Everything in the sidebar below the app's name: links, stats, who you are.
    SIDEBAR = (By.CSS_SELECTOR, "[data-testid='sidebar-scroll']")
    LOGOUT = L.aria("nav.logOut", tag="button")

    # -- getting about ----------------------------------------------------

    def open_area(self, area: str) -> "SettingsPage":
        """Load an area by URL and wait until it is the one on screen."""
        self.driver.get(self.settings.url(f"/settings/{area}"))
        self.wait_for_area(area)
        return self

    def wait_for_area(self, area: str) -> None:
        # The slow budget: this follows a full page load, sometimes the first.
        waits.text_in(
            self.driver,
            self.TITLE,
            t(f"settings.areas.{area}.title"),
            timeout=self.settings.slow_timeout,
        )
        waits.url_contains(self.driver, f"/settings/{area}")

    def go_to_area(self, area: str) -> None:
        """Follow the area's link in the settings menu."""
        self.click((By.CSS_SELECTOR, f"nav.settings-nav a[href='/settings/{area}']"))

    def areas(self) -> list[str]:
        """The areas the settings menu offers, in order."""
        waits.visible(self.driver, self.AREA_LINKS)
        return [
            (link.get_attribute("href") or "").rsplit("/", 1)[-1]
            for link in self.driver.find_elements(*self.AREA_LINKS)
        ]

    def search_for(self, query: str) -> None:
        self.type_into(self.SEARCH, query)

    def search_results(self) -> list[str]:
        return [waits.safe_text(e) for e in self.driver.find_elements(*self.SEARCH_RESULTS)]

    # -- sections ---------------------------------------------------------

    def section(self, section_id: str) -> WebElement:
        return waits.visible(self.driver, (By.ID, section_id))

    def expand(self, section_id: str) -> None:
        """Open a group that starts closed (the catalogue's lists, guests)."""
        heading = (By.ID, f"{section_id}-heading")
        button = waits.clickable(self.driver, heading)
        if button.get_attribute("aria-expanded") != "true":
            button.click()
            waits.wait_for(
                self.driver,
                lambda d: d.find_element(*heading).get_attribute("aria-expanded") == "true",
                message=f"settings group {section_id!r} did not open",
            )

    def within(
        self, section_id: str, locator: waits.Locator, timeout: Optional[int] = None
    ) -> WebElement:
        """A visible element inside one section."""

        def find(_driver):
            root = self.driver.find_element(By.ID, section_id)
            return next((e for e in root.find_elements(*locator) if e.is_displayed()), None)

        return waits.wait_for(
            self.driver, find, timeout, message=f"{locator} not found in #{section_id}"
        )

    def has_within(self, section_id: str, locator: waits.Locator) -> bool:
        """Immediate check; wait for something else in the section first."""
        return bool(self.section(section_id).find_elements(*locator))

    def click_within(self, section_id: str, locator: waits.Locator) -> None:
        seen: list = [None]

        def ready(_driver):
            # Sections above fill in as they load and push this one down, so a
            # click aimed too early lands beside the button.
            element = self.within(section_id, locator)
            before, seen[0] = seen[0], element.rect
            return element if element.is_enabled() and element.rect == before else None

        waits.retrying(
            lambda: waits.wait_for(
                self.driver, ready, message=f"{locator} in #{section_id} stayed disabled"
            ).click()
        )

    def gone_within(self, section_id: str, locator: waits.Locator) -> None:
        waits.wait_for(
            self.driver,
            lambda d: not self.section(section_id).find_elements(*locator),
            message=f"{locator} was still in #{section_id}",
        )

    def section_text(self, section_id: str) -> str:
        return waits.safe_text(self.section(section_id))

    def wait_for_text(
        self, section_id: str, text: str, timeout: Optional[int] = None
    ) -> None:
        waits.wait_for(
            self.driver,
            lambda d: text in self.section_text(section_id),
            timeout,
            message=f"#{section_id} never said {text!r}",
        )

    # -- controls ---------------------------------------------------------

    def is_on(self, checkbox_id: str) -> bool:
        return waits.present(self.driver, (By.ID, checkbox_id)).is_selected()

    def set_toggle(self, checkbox_id: str, on: bool) -> None:
        """Set a checkbox, and wait until the app has saved it.

        The box is disabled while its change is being saved and put back if the
        server refuses, so enabled *and* as asked means it was stored.
        """
        locator = (By.ID, checkbox_id)
        box = waits.clickable(self.driver, locator)
        if box.is_selected() != on:
            box.click()
        waits.wait_for(
            self.driver,
            lambda d: d.find_element(*locator).is_enabled()
            and d.find_element(*locator).is_selected() == on,
            message=f"#{checkbox_id} did not stay {'on' if on else 'off'}",
        )

    def choose(self, select_id: str, value: str) -> None:
        """Pick an option in a `<select>` that saves as it changes."""
        locator = (By.ID, select_id)
        Select(waits.clickable(self.driver, locator)).select_by_value(value)
        waits.wait_for(
            self.driver,
            lambda d: d.find_element(*locator).is_enabled()
            and self.chosen(select_id) == value,
            message=f"#{select_id} did not stay on {value!r}",
        )

    def chosen(self, select_id: str) -> str:
        select = Select(waits.present(self.driver, (By.ID, select_id)))
        return select.first_selected_option.get_attribute("value") or ""

    def segment(self, group: str, option: str) -> WebElement:
        """One choice of a row of segments, by the group's label and the choice's text."""
        name = L.css_string(group)
        return waits.clickable(
            self.driver,
            (
                By.CSS_SELECTOR,
                f"[role=radiogroup][aria-labelledby={name}] [role=radio][title="
                f"{L.css_string(option)}], [role=radiogroup][aria-label={name}] [role=radio][title="
                f"{L.css_string(option)}]",
            ),
        )

    def pick_segment(self, group: str, option: str) -> None:
        self.segment(group, option).click()
        waits.wait_for(
            self.driver,
            lambda d: self.segment(group, option).get_attribute("aria-checked") == "true",
            message=f"{option!r} was not picked in {group!r}",
        )

    def replace_text(self, field: waits.Locator, text: str) -> None:
        """Type over a field, waiting out a form that is still loading."""
        self.type_into(field, text)
        waits.wait_for(
            self.driver,
            lambda d: d.find_element(*field).get_attribute("value") == text,
            message=f"{field} did not take {text!r}",
        )

    def value_of(self, field_id: str) -> str:
        return waits.visible(self.driver, (By.ID, field_id)).get_attribute("value") or ""

    def confirm(self, key: str = "common.confirm", **values) -> None:
        """Agree to the open confirmation dialog, by the label of its button."""
        dialog = waits.visible(self.driver, self.DIALOG)
        dialog.find_element(*L.button(key, **values)).click()
        waits.gone(self.driver, self.DIALOG)

    # -- the sidebar's log out --------------------------------------------

    def logout(self) -> None:
        """Log out via the sidebar control and wait for the login screen."""
        self.click(self.LOGOUT)
        waits.visible(self.driver, (By.ID, "login-username"))


class PeoplePage(SettingsPage):
    """Settings > People: the roster, and the editor a row opens."""

    path = "/settings/people"

    @staticmethod
    def row_locator(username: str) -> waits.Locator:
        return (
            By.XPATH,
            f"//section[@id='users']//tr[.//*[normalize-space(text())="
            f"{L.xpath_string(username)}]]",
        )

    def open(self) -> "PeoplePage":
        self.open_area("people")
        return self

    def row(self, username: str) -> WebElement:
        return waits.visible(self.driver, self.row_locator(username))

    def edit(self, username: str) -> WebElement:
        """Open a person's editor, and return it."""
        editor = L.aria("a11y.settingsAccess.userEditor", name=username)
        if not self.has(editor):
            self.click(L.aria("a11y.settingsAccess.editUser", tag="button", name=username))
        return waits.visible(self.driver, editor)


#: The name the page had when the area was called Users.
UsersTab = PeoplePage
