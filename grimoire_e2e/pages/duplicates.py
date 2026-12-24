"""Duplicate detection: a scan's groups, the page that reviews one, and the merge dialogs."""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage


def _labelled(root: WebElement, key: str, tag: str) -> WebElement:
    """The control of a label that wraps it, by the string the label starts with."""
    label = L.xpath_string(t(key))
    return root.find_element(
        By.XPATH, f".//label[starts-with(normalize-space(.), {label})]//{tag}"
    )


class DuplicatesPage(BasePage):
    """/settings/duplicates."""

    path = "/settings/duplicates"

    ACCURACY = (By.ID, "dupes-accuracy")
    COLLECTIONS = (By.CSS_SELECTOR, '[role="group"][aria-labelledby="dupes-collections"]')
    SCAN = L.button("maintenance.dupes.scan")
    TYPE_FILTER = L.aria("maintenance.dupes.filterType", tag="select")
    MATCH_FILTER = L.aria("maintenance.dupes.filterMatch", tag="select")
    NOTICE = (By.CSS_SELECTOR, 'main [role="status"]')

    def open(self) -> "DuplicatesPage":
        self.driver.get(self.settings.url(self.path))
        self.wait_for_app_shell()
        return self

    # -- scanning ---------------------------------------------------------------

    def scan(self, accuracy: str, *collections: str) -> None:
        """Set a scan up and start it. `collections` are keys of maintenance.dupes.collection."""
        Select(waits.visible(self.driver, self.ACCURACY)).select_by_value(accuracy)
        wanted = {t(f"maintenance.dupes.collection.{c}") for c in collections}
        for label in self.find(self.COLLECTIONS).find_elements(By.TAG_NAME, "label"):
            ticked = label.find_element(By.TAG_NAME, "input").is_selected()
            if ticked != (waits.safe_text(label) in wanted):
                label.click()
        self.click(self.SCAN)

    # -- the groups found ---------------------------------------------------------

    def _named(self, key: str) -> dict[frozenset[str], WebElement]:
        """The buttons named "<action>: a, b", by the files they are about."""
        prefix = t("a11y.settingsAdmin.actionOn", action=t(key), name="")
        found = {}
        for button in self.driver.find_elements(
            By.CSS_SELECTOR, f"main button[aria-label^={L.css_string(prefix)}]"
        ):
            label = button.get_attribute("aria-label") or ""
            found[frozenset(label[len(prefix) :].split(", "))] = button
        return found

    def _button(self, key: str, names: tuple[str, ...]) -> WebElement:
        return waits.wait_for(
            self.driver,
            lambda d: self._named(key).get(frozenset(names)),
            timeout=self.settings.slow_timeout,
            message=f"no row for {names}",
        )

    def groups(self) -> set[frozenset[str]]:
        """The groups on the page, each as the names of its files."""
        return set(self._named("maintenance.dupes.review.open"))

    def row_text(self, *names: str) -> str:
        button = self._button("maintenance.dupes.review.open", names)
        return waits.safe_text(button.find_element(By.XPATH, "./ancestor::div[2]"))

    def review(self, *names: str) -> "ReviewPage":
        self._button("maintenance.dupes.review.open", names).click()
        return ReviewPage(self.driver, self.settings)

    def merge(self, *names: str) -> "MergeDialog":
        self._button("merge.action", names).click()
        return MergeDialog(self.driver, self.settings)

    def filter_by(self, kind: str = "", match: str = "") -> None:
        Select(waits.visible(self.driver, self.TYPE_FILTER)).select_by_value(kind)
        Select(waits.visible(self.driver, self.MATCH_FILTER)).select_by_value(match)

    # -- the groups marked as not duplicates --------------------------------------

    def show_dismissed(self) -> None:
        self.click(L.button("maintenance.dupes.showDismissed"))

    def dismissed(self) -> set[frozenset[str]]:
        return set(self._named("maintenance.dupes.undismiss"))

    def restore(self, *names: str) -> None:
        self._button("maintenance.dupes.undismiss", names).click()


class ReviewPage(BasePage):
    """/settings/duplicates/compare/<type>: a group's copies side by side."""

    KEEPERS = (By.CSS_SELECTOR, 'main input[type="radio"][name="keeper"]')
    SHORTCUTS = L.aria("maintenance.dupes.review.shortcutsTitle")
    ALERT = (By.CSS_SELECTOR, 'main [role="alert"]')

    def open_ids(self, kind: str, *ids: str) -> "ReviewPage":
        self.driver.get(
            self.settings.url(f"/settings/duplicates/compare/{kind}?ids={','.join(ids)}")
        )
        return self

    def wait_loaded(self, copies: int) -> None:
        waits.wait_for(
            self.driver,
            lambda d: len(d.find_elements(*self.KEEPERS)) == copies
            and self.has_text(t("maintenance.dupes.review.title", count=copies)),
            timeout=self.settings.slow_timeout,
            message=f"the review never showed {copies} copies",
        )

    def column(self, name: str) -> WebElement:
        """One copy's panel, by something it says: its name, or where it is."""

        def find(driver) -> Optional[WebElement]:
            panels = (
                r.find_element(By.XPATH, "./ancestor::div[2]")
                for r in driver.find_elements(*self.KEEPERS)
            )
            return next((p for p in panels if name in waits.safe_text(p)), None)

        return waits.wait_for(self.driver, find, message=f"no copy called {name!r}")

    def kept(self) -> list[bool]:
        """Which copy is chosen, from the first on the page to the last."""
        return [k.is_selected() for k in self.driver.find_elements(*self.KEEPERS)]

    def is_kept(self, name: str) -> bool:
        return self.column(name).find_element(By.NAME, "keeper").is_selected()

    def keep(self, name: str) -> None:
        self.column(name).find_element(By.NAME, "keeper").click()
        waits.wait_for(self.driver, lambda d: self.is_kept(name))

    def toggle_included(self, name: str) -> None:
        _labelled(self.column(name), "maintenance.dupes.review.include", "input").click()

    def describe(self, name: str, kind: str, label: str) -> None:
        """Say what a copy is, for linking it as a version."""
        column = self.column(name)
        Select(_labelled(column, "maintenance.dupes.kindLabel", "select")).select_by_value(kind)
        box = _labelled(column, "maintenance.dupes.labelLabel", "input")
        box.send_keys(Keys.BACKSPACE * len(box.get_attribute("value") or ""), label)

    def delete_files_too(self) -> None:
        main = self.driver.find_element(By.TAG_NAME, "main")
        _labelled(main, "merge.deleteFiles", "input").click()

    def copy_field(self, field: str) -> None:
        """Copy one field from the other copy onto the one being kept."""
        main = self.driver.find_element(By.TAG_NAME, "main")
        box = _labelled(main, f"maintenance.dupes.field.{field}", "input")
        if not box.is_selected():
            box.click()
        self.click(L.button("maintenance.dupes.copySelected", count=1))

    # The buttons that settle a group also show the key that does the same, so
    # their text is more than their label.

    def _action(self, key: str, **values) -> waits.Locator:
        label = L.xpath_string(t(key, **values))
        return (By.XPATH, f"//main//button[starts-with(normalize-space(.), {label})]")

    def can_merge(self, count: int) -> bool:
        return self.find(self._action("maintenance.dupes.review.merge", count=count)).is_enabled()

    def merge(self, count: int) -> None:
        self.click(self._action("maintenance.dupes.review.merge", count=count))

    def link(self) -> None:
        self.click(self._action("maintenance.dupes.linkAs"))

    def dismiss(self) -> None:
        self.click(self._action("maintenance.dupes.dismiss"))

    def press(self, key: str) -> None:
        """Dispatch a key to the window (see BookReaderPage.press for why)."""
        self.driver.execute_script(
            "document.activeElement && document.activeElement.blur();"
            "document.body.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: arguments[0], bubbles: true, cancelable: true}));",
            key,
        )

    def wait_for_counter(self, current: int, total: int) -> None:
        text = t("maintenance.dupes.review.counter", current=current, total=total)
        waits.wait_for(
            self.driver, lambda d: self.has_text(text), message=f"the queue never read {text!r}"
        )


class _Dialog(BasePage):
    ROOT: waits.Locator

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def wait_for_text(self, text: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: text in waits.safe_text(self.root),
            message=f"the dialog never said {text!r}",
        )

    def delete_files_too(self) -> None:
        _labelled(self.root, "merge.deleteFiles", "input").click()

    def _confirm(self, key: str, **values) -> None:
        """Press a button once the dialog has worked out what it would do."""
        button = L.button(key, **values)
        waits.wait_for(self.driver, lambda d: self.root.find_element(*button).is_enabled())
        self.root.find_element(*button).click()
        waits.gone(self.driver, self.ROOT)


class MergeDialog(_Dialog):
    """Merge…, from a group's row or from the items selected in a gallery."""

    ROOT = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="merge-dialog-title"]')

    def keep(self, name: str) -> None:
        def choice(driver) -> Optional[WebElement]:
            labels = self.root.find_elements(By.CSS_SELECTOR, '[role="radiogroup"] label')
            return next((c for c in labels if name in waits.safe_text(c)), None)

        waits.wait_for(self.driver, choice, message=f"no copy called {name!r}").click()

    def confirm(self, count: int) -> None:
        self._confirm("merge.confirm", count=count)

    def link(self) -> None:
        self._confirm("merge.linkAsVersions")


class MergeExactDialog(_Dialog):
    """Merge all exact matches."""

    ROOT = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="merge-exact-title"]')

    def confirm(self, groups: int) -> None:
        self._confirm("maintenance.dupes.mergeExact.confirm", count=groups)
