"""The panels of a campaign's page: linked resources, schedule and calendar.

Kept apart from `campaigns.py`, which has the page itself, its roster and the
editor. Each class here drives one panel or the dialog it opens.
"""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .campaigns import headed_dialog, pick_menu_item


def set_date(driver, locator: waits.Locator, value: str) -> None:
    """Fill a date or time field with an ISO value.

    What typing into one means depends on the browser's locale, so the value is
    set the way React hears it: through the native setter, then an input event.
    """
    field = waits.visible(driver, locator)
    driver.execute_script(
        """const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
           set.call(arguments[0], arguments[1])
           arguments[0].dispatchEvent(new Event('input', { bubbles: true }))""",
        field,
        value,
    )


class ResourcesPanel:
    """"Linked Resources" on the overview. Rows are named by the item's title."""

    UPLOAD = (By.CSS_SELECTOR, 'main input[type="file"]:not([accept])')
    SECTION = (
        By.XPATH,
        f"//main//h2[normalize-space(.)={L.xpath_string(t('resources.title'))}]/../..",
    )

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.SECTION)

    def text(self) -> str:
        return waits.safe_text(self.driver.find_element(*self.SECTION))

    def row_link(self, name: str) -> waits.Locator:
        label = L.css_string(t("bookRow.openBook", title=name))
        # A file opens in a new tab, and its label goes on to say so.
        return (By.CSS_SELECTOR, f"main a[aria-label^={label}]")

    def lists(self, name: str) -> bool:
        return waits.is_present(self.driver, self.row_link(name))

    def names(self) -> list[str]:
        """Every row's title, in the order shown."""
        prefix = t("bookRow.openBook", title="")
        section = self.driver.find_element(*self.SECTION)
        links = section.find_elements(By.CSS_SELECTOR, f"a[aria-label^={L.css_string(prefix)}]")
        suffix = t("a11y.opensInNewTab")
        labels = [(a.get_attribute("aria-label") or "")[len(prefix):] for a in links]
        return [label.removesuffix(suffix).strip() for label in labels]

    def groups(self) -> list[str]:
        """The groups' headings, without their counts."""
        section = self.driver.find_element(*self.SECTION)
        return [
            # Drawn in capitals; the text underneath is what the app wrote.
            (h.get_attribute("textContent") or "").rsplit("(", 1)[0].strip()
            for h in section.find_elements(By.TAG_NAME, "h3")
        ]

    def group_names(self, group: str) -> list[str]:
        """The rows filed under one group."""
        heading = self.driver.find_element(*self.SECTION).find_element(
            By.XPATH, f".//h3[starts-with(normalize-space(.), {L.xpath_string(group)})]"
        )
        section = heading.find_element(By.XPATH, "ancestor::section[1]")
        prefix = t("bookRow.openBook", title="")
        return [
            (a.get_attribute("aria-label") or "")[len(prefix):]
            for a in section.find_elements(
                By.CSS_SELECTOR, f"a[aria-label^={L.css_string(prefix)}]"
            )
        ]

    def _select(self, key: str, name: str) -> Select:
        return Select(waits.visible(self.driver, L.aria(key, tag="select", name=name)))

    def visibility(self, name: str) -> str:
        chosen = self._select("a11y.campaign.visibilityFor", name).first_selected_option
        return chosen.get_attribute("value") or ""

    def set_visibility(self, name: str, level: str) -> None:
        self._select("a11y.campaign.visibilityFor", name).select_by_value(level)

    def set_category(self, name: str, category: str) -> None:
        self._select("a11y.campaign.categoryFor", name).select_by_visible_text(category)

    def share_box(self, name: str, person: str) -> waits.Locator:
        group = L.css_string(t("a11y.campaign.shareWith", name=name))
        return (
            By.XPATH,
            f"//*[@role='group'][@aria-label={group}]"
            f"//label[contains(normalize-space(.), {L.xpath_string(person)})]//input",
        )

    def remove(self, name: str) -> None:
        waits.clickable(
            self.driver, L.aria("a11y.campaign.removeNamed", tag="button", name=name)
        ).click()

    def upload(self, path: str) -> None:
        waits.present(self.driver, self.UPLOAD).send_keys(path)

    def open_picker(self) -> "ResourcePicker":
        waits.clickable(self.driver, L.button("resources.linkResource")).click()
        return ResourcePicker(self.driver)

    def open_categories(self) -> "CategoryDialog":
        waits.clickable(self.driver, L.button("resources.manageCategories")).click()
        return CategoryDialog(self.driver)


class ResourcePicker:
    """"Link a Resource": tick library items by folder, search or tag."""

    SEARCH = L.aria("campaignEditor.resources.searchPlaceholder", tag="input")

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.SEARCH)

    def show(self, kind: str) -> None:
        """Switch to `book`, `map`, `token`, `audio` or `model`."""
        group = waits.visible(
            self.driver, L.aria("a11y.campaign.resourceType", tag="[role=group]")
        )
        group.find_element(
            By.XPATH,
            ".//button[starts-with(normalize-space(.), "
            f"{L.xpath_string(t(f'campaignEditor.resources.type_{kind}'))})]",
        ).click()

    def search(self, text: str) -> None:
        box = self.driver.find_element(*self.SEARCH)
        box.clear()
        box.send_keys(text)

    def item(self, name: str) -> waits.Locator:
        return (
            By.XPATH,
            f"//*[@role='dialog']//label[span[normalize-space(.)={L.xpath_string(name)}]]/input",
        )

    def tick(self, name: str) -> None:
        waits.clickable(self.driver, self.item(name)).click()

    def open_folder(self, name: str) -> None:
        waits.clickable(
            self.driver,
            (
                By.XPATH,
                "//*[@role='dialog']//button[@aria-expanded='false']"
                f"[span[normalize-space(.)={L.xpath_string(name)}]]",
            ),
        ).click()

    def folder(self, name: str) -> waits.Locator:
        """The box that ticks everything in a folder."""
        return L.aria("campaignEditor.resources.selectFolder", tag="input", name=name)

    def add(self, count: int) -> None:
        button = L.button("campaignEditor.resources.addSelected", count=count)
        waits.clickable(self.driver, button).click()
        waits.gone(self.driver, self.SEARCH)


class CategoryDialog:
    """"Resource Categories": the GM's own shelves for the campaign's resources."""

    ROOT = headed_dialog("category-manager-title")
    NEW = L.aria("campaignCategories.newPlaceholder", tag="input")

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def _button(self, key: str, name: str) -> waits.Locator:
        return L.aria_text(f"{t(key)}: {name}", tag="button")

    def add(self, name: str) -> None:
        self.driver.find_element(*self.NEW).send_keys(name)
        waits.clickable(self.driver, L.button("campaignCategories.add")).click()
        waits.visible(self.driver, self._button("common.edit", name))

    def rename(self, name: str, to: str) -> None:
        waits.clickable(self.driver, self._button("common.edit", name)).click()
        save = waits.visible(self.driver, self._button("common.save", name))
        box = save.find_element(By.XPATH, "../input|../..//input[not(@type='file')]")
        box.clear()
        box.send_keys(to)
        save.click()
        waits.visible(self.driver, self._button("common.edit", to))

    def move_up(self, name: str) -> None:
        waits.clickable(self.driver, self._button("campaignCategories.moveUp", name)).click()

    def delete(self, name: str, keep_items: bool = True) -> None:
        waits.clickable(self.driver, self._button("common.delete", name)).click()
        choice = "leaveUncategorized" if keep_items else "unlinkResources"
        waits.clickable(self.driver, L.button(f"campaignCategories.{choice}")).click()
        waits.gone(self.driver, self._button("common.edit", name))

    def close(self) -> None:
        self.driver.find_element(*self.ROOT).find_element(*L.aria("common.close")).click()
        waits.gone(self.driver, self.ROOT)


class ScheduleForm:
    """The session schedule inside the campaign editor."""

    ENABLED = (By.CSS_SELECTOR, 'label[for="schedule-enabled"]')
    EDIT = L.button("schedule.edit")

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ENABLED)

    def is_enabled(self) -> bool:
        return self.driver.find_element(By.ID, "schedule-enabled").is_selected()

    def toggle(self) -> None:
        before = self.is_enabled()
        self.driver.find_element(*self.ENABLED).click()
        waits.wait_for(self.driver, lambda d: self.is_enabled() != before)

    def frequency(self, key: str) -> None:
        waits.clickable(self.driver, L.button(f"schedule.frequency.{key}")).click()

    def day(self, key: str) -> None:
        waits.clickable(self.driver, L.aria(f"schedule.days.{key}", tag="button")).click()

    def add_date(self, iso: str) -> None:
        set_date(self.driver, (By.ID, "schedule-custom-date"), iso)
        waits.clickable(self.driver, L.aria("schedule.addDateAriaLabel", tag="button")).click()

    def save(self) -> None:
        waits.clickable(self.driver, L.button("schedule.saveSchedule")).click()


class AvailabilityTable:
    """Who can come to the coming sessions. One row a person, one column a date."""

    ROOT = (By.CSS_SELECTOR, "main table")

    def __init__(self, driver) -> None:
        self.driver = driver

    def row(self, username: str) -> WebElement:
        return waits.visible(
            self.driver,
            (
                By.XPATH,
                f"//main//table//tr[th[starts-with(normalize-space(.), "
                f"{L.xpath_string(username)})]]",
            ),
        )

    def cell_text(self, username: str, column: int = 0) -> str:
        """A cell in words: what its button is called, or what it says."""
        cell = self.row(username).find_elements(By.TAG_NAME, "td")[column]
        buttons = cell.find_elements(By.TAG_NAME, "button")
        if buttons:
            return buttons[0].get_attribute("aria-label") or ""
        return cell.get_attribute("textContent") or ""

    def can_answer(self, username: str) -> bool:
        return bool(self.row(username).find_elements(By.CSS_SELECTOR, "td button"))

    def choose(self, username: str, key: str, column: int = 0, role: str = "menuitemradio") -> None:
        """Pick an answer, or `cancelSession`, from one cell's menu."""
        cell = self.row(username).find_elements(By.TAG_NAME, "td")[column]
        cell.find_element(By.TAG_NAME, "button").click()
        waits.clickable(
            self.driver,
            (
                By.XPATH,
                f"//*[@role='menu']//*[@role='{role}'][normalize-space(.)="
                f"{L.xpath_string(t(f'schedule.availability.{key}'))}]",
            ),
        ).click()


class CalendarMenu:
    """The calendar button, on the list and on a campaign's page."""

    BUTTON = L.title("calendar.title", tag="button")
    DIALOG = headed_dialog("calendar-subscribe-title")

    def __init__(self, driver) -> None:
        self.driver = driver

    def download(self) -> None:
        pick_menu_item(self.driver, self.BUTTON, t("calendar.download"))

    def subscribe(self) -> None:
        pick_menu_item(self.driver, self.BUTTON, t("calendar.subscribe"))
        waits.visible(self.driver, self.DIALOG)

    def press(self, key: str) -> None:
        waits.clickable(self.driver, L.button(f"calendar.{key}")).click()

    def feed_url(self, key: str) -> Optional[str]:
        """The link for `campaignFeed` or `allFeed`; None when none is shown."""
        found = self.driver.find_elements(*L.aria(f"calendar.{key}", tag="input"))
        return found[0].get_attribute("value") if found else None
