"""Armies (/armies): the list, and one army with its units, progress and source books."""
from __future__ import annotations

import pathlib

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .library import SPINNER


class WargamePage(BasePage):
    """What the armies and leagues pages share: forms whose labels wrap their fields."""

    FORM = "//main//form"
    ALERT = (By.CSS_SELECTOR, 'main [role="alert"]')

    def wait_settled(self) -> None:
        """The page itself, rather than its loading spinner."""
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(By.CSS_SELECTOR, "main h1")
            and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
            message="the page never finished loading",
        )
        self.wait_for_fade_in()

    def field(self, key: str, within: str = "") -> waits.Locator:
        """The box under one label, in a form or in the part of the page `within` names."""
        label = L.xpath_string(t(key))
        return (
            By.XPATH,
            f"{within or self.FORM}//label[text()[normalize-space(.)={label}]]"
            "//*[self::input or self::select or self::textarea]",
        )

    def fill(self, key: str, value: str, within: str = "") -> None:
        self.overwrite(self.field(key, within), value)

    def overwrite(self, locator: waits.Locator, value: str) -> None:
        """Type over what a box holds. `clear()` alone is not a key press, and React misses it."""
        box = waits.visible(self.driver, locator)
        self.driver.execute_script("arguments[0].select()", box)
        box.send_keys(value or Keys.DELETE)
        waits.wait_for(
            self.driver,
            lambda d: box.get_attribute("value") == value,
            message=f"{locator} never held {value!r}",
        )

    def value(self, key: str, within: str = "") -> str:
        return self.find(self.field(key, within)).get_attribute("value") or ""

    def options(self, key: str, within: str = "") -> list[str]:
        """What a list offers. Sub-factions come indented; the indent is left off."""
        return [o.text.strip() for o in Select(self.find(self.field(key, within))).options]

    def choose(self, key: str, text: str, within: str = "") -> None:
        self.choose_in(self.field(key, within), text)

    def choose_in(self, locator: waits.Locator, text: str) -> None:
        """Pick an option by its words, once the server has sent the list."""

        def option(driver) -> WebElement | None:
            for select in driver.find_elements(*locator):
                for item in select.find_elements(By.TAG_NAME, "option"):
                    if (item.get_attribute("textContent") or "").strip() == text:
                        return item
            return None

        waits.wait_for(self.driver, option, message=f"{locator} never offered {text!r}").click()

    def submit(self, key: str) -> None:
        self.click((By.XPATH, f"{self.FORM}{L.button(key)[1].removeprefix('.')}"))

    def wait_for_text(self, text: str) -> None:
        waits.wait_for(
            self.driver, lambda d: self.has_text(text), message=f"{text!r} never showed"
        )

    def wait_for_no_text(self, text: str) -> None:
        waits.wait_for(
            self.driver, lambda d: not self.has_text(text), message=f"{text!r} never went away"
        )

    def error(self) -> str:
        return self.text_of(self.ALERT)


class ArmiesPage(WargamePage):
    path = "/armies"

    NEW = L.button("armies.new")
    IMPORT = L.button("armies.import")
    ROSTER = (By.CSS_SELECTOR, '[data-testid="roster-input"]')

    def open_list(self) -> "ArmiesPage":
        self.driver.get(self.settings.url(self.path))
        self.wait_settled()
        return self

    def card(self, army: dict) -> str:
        """The words on an army's card."""
        return self.text_of((By.CSS_SELECTOR, f'main a[href="/armies/{army["id"]}"]'))

    def card_names(self) -> list[str]:
        cards = self.driver.find_elements(By.CSS_SELECTOR, 'main a[href^="/armies/"] strong')
        return [waits.safe_text(c) for c in cards]

    def upload(self, roster: pathlib.Path) -> None:
        """Hand the page a roster, as its file picker would."""
        waits.present(self.driver, self.ROSTER).send_keys(str(roster))


class ArmyPage(WargamePage):
    UNIT_NAME = L.aria("armies.unitName", tag="input")
    MODELS = L.aria("armies.models", tag="input")
    POINTS = L.aria("armies.unitPoints", tag="input")
    CATEGORY = L.aria("armies.category", tag="input")
    REMOVE_UNIT = L.aria("armies.removeUnit", tag="button")
    PROGRESS = "//main//fieldset"
    SOURCES = (
        By.XPATH,
        f"//main//section[h3[normalize-space(.)={L.xpath_string(t('armies.links.title'))}]]",
    )

    def open_army(self, army: dict) -> "ArmyPage":
        self.driver.get(self.settings.url(f"/armies/{army['id']}"))
        self.wait_loaded(army["name"])
        return self

    def wait_loaded(self, name: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.name() == name,
            timeout=self.settings.slow_timeout,
            message=f"the army {name!r} never opened",
        )
        self.wait_settled()

    def name(self) -> str:
        headings = self.driver.find_elements(By.CSS_SELECTOR, "main h1")
        return waits.safe_text(headings[0]).strip() if headings else ""

    def army_id(self) -> str:
        return self.current_path.rsplit("/", 1)[-1]

    # -- the unit editor --------------------------------------------------

    def fill_unit(
        self, row: int, name: str, models: int, points: int, category: str = ""
    ) -> None:
        """Fill in one line of the editor, counting from 0."""
        wanted = (
            (self.UNIT_NAME, name),
            (self.MODELS, str(models)),
            (self.POINTS, str(points)),
            (self.CATEGORY, category),
        )
        for locator, value in wanted:
            waits.wait_for(
                self.driver,
                lambda d: len(d.find_elements(*locator)) > row,
                message=f"the editor has no line {row}",
            )
            box = self.driver.find_elements(*locator)[row]
            self.driver.execute_script("arguments[0].select()", box)
            box.send_keys(value or Keys.DELETE)
            assert box.get_attribute("value") == value

    # -- the units --------------------------------------------------------

    def unit_button(self, name: str) -> waits.Locator:
        """A unit's (or an upgrade's) own line, which opens it."""
        return (
            By.XPATH,
            f"//main//button[span[contains(normalize-space(.), {L.xpath_string(name)})]]",
        )

    def open_unit(self, name: str) -> None:
        button = self.find(self.unit_button(name))
        if button.get_attribute("aria-expanded") != "true":
            button.click()
        waits.wait_for(
            self.driver,
            lambda d: self.find(self.unit_button(name)).get_attribute("aria-expanded") == "true",
            message=f"{name!r} never opened",
        )

    def units(self) -> list[str]:
        """Each unit's line: its count, name, categories and points."""
        rows = self.driver.find_elements(By.CSS_SELECTOR, "main section button[aria-expanded]")
        return [" ".join(waits.safe_text(row).split()) for row in rows]

    def stat_line(self) -> list[list[str]]:
        """Every row of the stat tables on show, the name of the profile first."""
        rows = self.driver.find_elements(By.CSS_SELECTOR, "main table tbody tr")
        return [[c.text for c in r.find_elements(By.CSS_SELECTOR, "th, td")] for r in rows]

    # -- source books -----------------------------------------------------

    def source(self, publication: str) -> str:
        """Where one cited publication's row is, in the source books panel."""
        return (
            f"{self.SOURCES[1]}//li[strong[normalize-space(.)={L.xpath_string(publication)}]]"
        )

    def source_control(self, publication: str, key: str, tag: str) -> waits.Locator:
        """A row's box or list, by its accessible name."""
        return (
            By.XPATH,
            f"{self.source(publication)}//{tag}[@aria-label={L.xpath_string(t(key))}]",
        )

    def source_button(self, publication: str, key: str) -> waits.Locator:
        return (By.XPATH, self.source(publication) + L.button(key)[1].removeprefix("."))
