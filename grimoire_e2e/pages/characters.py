"""Characters: the list, a character's sheet, and the dialogs opened from them."""
from __future__ import annotations

import pathlib
from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .library import SPINNER


def titled_dialog(key: str, **values) -> waits.Locator:
    """A dialog by the heading it is labelled with."""
    title = L.xpath_string(t(key, **values))
    return (By.XPATH, f"//*[@role='dialog'][.//h2[normalize-space(.)={title}]]")


def accept_alert(driver) -> str:
    """Read and close a window.alert() that comes once the server has answered."""
    alert = waits.wait_for(driver, EC.alert_is_present(), message="no message ever came")
    text = alert.text
    alert.accept()
    return text


def _header_button(key: str) -> waits.Locator:
    label = L.xpath_string(t(key))
    return (By.XPATH, f"//main//header//button[normalize-space(.)={label}]")


class CharactersPage(BasePage):
    path = "/characters"

    NEW = _header_button("characters.newCharacter")
    MANAGE = _header_button("characters.manageSheets")
    IMPORT = _header_button("characters.importCharacter")
    SORT = (By.CSS_SELECTOR, "main label select")
    UPDATE_SHEETS = (
        By.XPATH,
        f"//main//button[normalize-space(.)={L.xpath_string(t('characters.updateSheets'))}]",
    )
    PARTY = (By.CSS_SELECTOR, 'section[aria-labelledby="party-characters"]')
    ALERT = (By.CSS_SELECTOR, 'main [role="alert"]')

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: self.has_text(t("characters.title")) and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
        )
        self.wait_for_fade_in()

    def open_list(self, query: str = "") -> "CharactersPage":
        self.driver.get(self.settings.url(self.path + query))
        self.wait_loaded()
        return self

    # -- cards ------------------------------------------------------------

    def _links(self) -> list[WebElement]:
        return self.driver.find_elements(By.CSS_SELECTOR, 'main a[href^="/characters/"]')

    def card_ids(self) -> list[str]:
        return [
            (a.get_attribute("href") or "").rstrip("/").rsplit("/", 1)[-1] for a in self._links()
        ]

    def card(self, character: dict) -> WebElement:
        """A character's card: the list item, once it is there."""
        return waits.visible(
            self.driver,
            (By.XPATH, f"//main//li[.//a[@href='/characters/{character['id']}']]"),
        )

    def card_label(self, character: dict) -> str:
        """What the card's link is called: the name, sheet, campaign, status and player."""
        link = self.card(character).find_element(By.TAG_NAME, "a")
        return link.get_attribute("aria-label") or ""

    def open_card(self, character: dict) -> None:
        self.card(character)
        self.click((By.CSS_SELECTOR, f"main a[href='/characters/{character['id']}']"))

    def delete_button(self, name: str) -> waits.Locator:
        return L.aria("characters.deleteNamed", tag="button", name=name)

    def sort_by(self, value: str) -> None:
        Select(self.find(self.SORT)).select_by_value(value)

    def group_headings(self) -> list[str]:
        """The headings a sort by system or by campaign puts over the player's own cards."""
        return [waits.safe_text(h) for h in self.driver.find_elements(By.CSS_SELECTOR, "main h3")]

    # -- party members ----------------------------------------------------

    def party_group(self, campaign: str) -> WebElement:
        """The button that folds away one campaign's party."""
        name = L.xpath_string(campaign)
        return waits.clickable(
            self.driver,
            (By.XPATH, f"//section[@aria-labelledby='party-characters']//h3"
                       f"/button[contains(normalize-space(.), {name})]"),
        )

    # -- dialogs ----------------------------------------------------------

    def new_character(self) -> "NewCharacterDialog":
        self.click(self.NEW)
        return NewCharacterDialog(self.driver)

    def manage_sheets(self) -> "SheetManager":
        self.click(self.MANAGE)
        return SheetManager(self.driver)

    def import_character(self) -> "ImportDialog":
        self.click(self.IMPORT)
        return ImportDialog(self.driver)


class _Dialog:
    """One open dialog. `root` is looked up afresh, since most re-render as they save."""

    ROOT: waits.Locator

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    @property
    def root(self) -> WebElement:
        return self.driver.find_element(*self.ROOT)

    def text(self) -> str:
        return waits.retrying(lambda: self.root.text)

    def wait_for_text(self, text: str, timeout: Optional[int] = None) -> None:
        waits.wait_for(
            self.driver,
            lambda d: text in self.text(),
            timeout=timeout,
            message=f"the dialog never said {text!r}",
        )

    def find(self, locator: waits.Locator) -> WebElement:
        """Something in this dialog, once it is shown."""

        def shown(driver) -> Optional[WebElement]:
            return next((e for e in self.root.find_elements(*locator) if e.is_displayed()), None)

        return waits.wait_for(
            self.driver, shown, message=f"{locator[1]} never appeared in the dialog"
        )

    def has(self, locator: waits.Locator) -> bool:
        return bool(self.root.find_elements(*locator))

    def press(self, locator: waits.Locator) -> None:
        """Press a button in this dialog once it can be pressed."""

        def ready(driver) -> Optional[WebElement]:
            return next(
                (
                    b
                    for b in self.root.find_elements(*locator)
                    if b.is_displayed() and b.is_enabled()
                ),
                None,
            )

        waits.retrying(
            lambda: waits.wait_for(
                self.driver, ready, message=f"{locator[1]} never became ready"
            ).click()
        )

    def close(self) -> None:
        self.root.find_element(*L.aria("common.close", tag="button")).click()
        waits.gone(self.driver, self.ROOT)


class NewCharacterDialog(_Dialog):
    ROOT = titled_dialog("characters.newCharacter")
    NAME = (By.ID, "new-character-name")
    CAMPAIGN = (By.ID, "new-character-campaign")

    def set_name(self, name: str) -> None:
        self.find(self.NAME).send_keys(name)

    def _radio(self, schema_id: str) -> WebElement:
        return waits.present(
            self.driver,
            (By.CSS_SELECTOR, f"input[name='new-character-sheet'][value='{schema_id}']"),
        )

    def pick_sheet(self, schema_id: str) -> None:
        self._radio(schema_id).find_element(By.XPATH, "ancestor::label[1]").click()

    def picked(self, schema_id: str) -> bool:
        return self._radio(schema_id).is_selected()

    def pick_campaign(self, campaign: dict) -> None:
        waits.present(
            self.driver,
            (By.CSS_SELECTOR, f"#new-character-campaign option[value='{campaign['id']}']"),
        )
        Select(self.find(self.CAMPAIGN)).select_by_value(campaign["id"])

    def create(self) -> None:
        self.press(L.button("characters.create"))


class SheetManager(_Dialog):
    """Manage sheets: the sheets installed, and the content behind them."""

    ROOT = titled_dialog("characters.manageSheets")
    BROWSE = L.button("characters.browseSheets")
    PASTE = L.button("characters.pasteSheet")
    ALERT = (By.CSS_SELECTOR, '[role="alert"]')
    FOR_EVERYONE = (
        By.XPATH,
        f".//label[contains(., {L.xpath_string(t('characters.pasteForEveryone'))})]/input",
    )

    def open_tab(self, key: str) -> None:
        self.find(
            (By.XPATH, f".//*[@role='tab'][normalize-space(.)={L.xpath_string(t(key))}]")
        ).click()

    def browse(self) -> "SheetCatalogue":
        self.press(self.BROWSE)
        return SheetCatalogue(self.driver)

    def fill_paste(self, document: str, layout: str = "", styles: str = "", **mobile: str) -> None:
        """Open the paste form and fill it, setting long text without typing each letter."""
        self.press(self.PASTE)
        self.fill_box("sheet-document", document)
        if layout:
            self.fill_box("sheet-layout", layout)
        if styles:
            self.fill_box("sheet-styles", styles)
        if mobile.get("mobile_layout"):
            self.fill_box("sheet-mobile-layout", mobile["mobile_layout"])

    def fill_box(self, box_id: str, text: str) -> None:
        # As one insertion, the way a paste arrives: typed key by key, a page
        # of YAML takes many seconds and a tab or bracket may trigger something.
        self.find((By.ID, box_id)).click()
        self.driver.execute_cdp_cmd("Input.insertText", {"text": text})

    def install_pasted(self) -> None:
        self.press(L.button("characters.install"))

    def error(self) -> str:
        return waits.safe_text(self.find(self.ALERT))

    def sheet_row(self, name: str) -> WebElement:
        return self.find(
            (By.XPATH, f".//li[.//div[normalize-space(text())={L.xpath_string(name)}]]")
        )

    def uninstall_button(self, name: str, for_everyone: bool = False) -> waits.Locator:
        key = "characters.uninstallForEveryone" if for_everyone else "characters.uninstallSheet"
        return L.aria(key, tag="button", name=name)


class SheetCatalogue(_Dialog):
    ROOT = L.dialog("characters.browseSheets")
    SEARCH = L.aria("characters.searchSheets", tag="input")

    def search(self, text: str) -> None:
        self.find(self.SEARCH).send_keys(text)

    def install_button(self, name: str, for_everyone: bool = False) -> waits.Locator:
        key = (
            "a11y.characters.installForEveryoneNamed"
            if for_everyone
            else "a11y.characters.installNamed"
        )
        return L.aria(key, tag="button", name=name)


class ImportDialog(_Dialog):
    ROOT = titled_dialog("characters.importCharacter")
    FILE = L.aria("characters.importChooseFile", tag="input")
    IMPORTERS = (By.ID, "character-importers-heading")
    READ_AS = (By.ID, "character-import-as")
    URL = (By.ID, "character-import-url")
    ALERT = (By.CSS_SELECTOR, '[role="alert"]')

    def __init__(self, driver) -> None:
        super().__init__(driver)
        # The dialog decides how to read a file from its list of importers. A
        # file chosen before that list lands is sent to the importers rather
        # than read as Grimoire's own, so wait for the list first.
        self.find(self.IMPORTERS)

    def choose(self, path: pathlib.Path) -> None:
        waits.present(self.driver, self.FILE).send_keys(str(path))

    def wait_importers(self, count: int) -> None:
        """Wait for this many importers to be installed, and unfold them."""
        toggle = (By.CSS_SELECTOR, "#character-importers-heading button")
        waits.wait_for(
            self.driver,
            lambda d: f"({count})" in waits.safe_text(self.find(toggle)),
            message=f"the dialog never had {count} importers",
        )
        if self.find(toggle).get_attribute("aria-expanded") == "false":
            self.press(toggle)

    def error(self) -> str:
        return waits.safe_text(self.find(self.ALERT))


class CharacterSheetPage(BasePage):
    """A character: the header with its controls, and the sheet below."""

    NAME = L.aria("characters.name", tag="input")
    TITLE = (By.CSS_SELECTOR, "main header h1")
    STATUS = L.aria("characters.status", tag="select")
    CAMPAIGN = L.aria("characters.campaign", tag="select")
    SAVE_STATE = (By.CSS_SELECTOR, 'main header [role="status"]')
    EXPORT = L.aria("characters.export", tag="button")
    ALL_VALUES = L.aria("characters.allValues", tag="button")
    WARNINGS = (By.CSS_SELECTOR, "main ul.gc-validators li")
    ALERT = (By.CSS_SELECTOR, 'main [role="alert"]')
    GM_CAN_EDIT = (
        By.XPATH,
        f"//main//label[contains(., {L.xpath_string(t('characters.gmCanEdit'))})]/input",
    )
    GIVE = L.aria("characters.giveToPlayer", tag="select")

    def open_character(self, character_id: str) -> "CharacterSheetPage":
        self.driver.get(self.settings.url(f"/characters/{character_id}"))
        self.wait_loaded()
        return self

    def wait_loaded(self) -> None:
        """Loaded, whether the character can be edited or only read."""
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: d.find_elements(*self.NAME) or d.find_elements(*self.TITLE),
            timeout=self.settings.slow_timeout,
            message="the character never opened",
        )
        self.wait_for_fade_in()

    def reload(self) -> None:
        self.driver.refresh()
        self.wait_loaded()

    def character_id(self) -> str:
        return self.current_path.split("?")[0].rstrip("/").rsplit("/", 1)[-1]

    def name(self) -> str:
        return self.driver.find_element(*self.NAME).get_attribute("value") or ""

    def rename(self, name: str) -> None:
        """Type a new name. It is saved when the box is left."""
        box = self.find(self.NAME)
        self._replace(box, name)
        box.send_keys(Keys.TAB)

    def wait_saved(self) -> None:
        """Wait for the edits just made to be saved.

        Sheet edits save on a short delay, and "Saved" stays up from the last
        save until the next begins. The app warns before leaving while an edit
        is unsaved, but says so nowhere on screen, so callers that edit twice
        check the value after a reload rather than trusting this alone.
        """
        waits.wait_for(
            self.driver,
            lambda d: t("characters.saved") in waits.safe_text(d.find_element(*self.SAVE_STATE)),
            message="the sheet never said it was saved",
        )

    def _replace(self, box: WebElement, text: str) -> None:
        box.click()
        box.send_keys(Keys.COMMAND if self._mac() else Keys.CONTROL, "a")
        box.send_keys(Keys.BACKSPACE)
        if text:
            box.send_keys(text)

    def _mac(self) -> bool:
        return "Mac" in (self.driver.execute_script("return navigator.platform") or "")

    # -- fields -----------------------------------------------------------

    def box(self, label: str) -> WebElement:
        """The control of a field, by the field's label."""

        def find(driver) -> Optional[WebElement]:
            for tag in driver.find_elements(
                By.XPATH, f"//main//label[@for][normalize-space(.)={L.xpath_string(label)}]"
            ):
                target = tag.get_attribute("for")
                return next(iter(driver.find_elements(By.ID, target)), None) if target else None
            return None

        return waits.wait_for(self.driver, find, message=f"the sheet has no {label!r} field")

    def fill(self, label: str, text: str) -> None:
        self._replace(self.box(label), text)

    def value(self, label: str) -> str:
        """What a field holds, or shows when the sheet is read only."""
        box = self.box(label)
        if box.tag_name in ("input", "textarea", "select"):
            return box.get_attribute("value") or ""
        return waits.safe_text(box)

    def tick(self, label: str) -> None:
        self.box(label).click()

    def ticked(self, label: str) -> bool:
        return self.box(label).is_selected()

    def select(self, label: str, option: str) -> None:
        Select(self.box(label)).select_by_visible_text(option)

    def computed(self, label: str) -> str:
        """A calculated value, as shown."""
        return self.value(label).strip()

    def wait_computed(self, label: str, expected: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.computed(label) == expected,
            message=f"{label} never became {expected}",
        )

    def override(self, label: str, value: str) -> None:
        """Click a calculated value and set another."""
        self.click(L.aria("characters.overrideValue", tag="button", label=label))
        box = self.find(L.aria("characters.overrideValue", tag="input", label=label))
        self._replace(box, value)
        box.send_keys(Keys.ENTER)

    def warnings(self) -> list[str]:
        return [waits.safe_text(w) for w in self.driver.find_elements(*self.WARNINGS)]

    # -- lists ------------------------------------------------------------

    def add_row(self, label: str) -> None:
        """Press a list's own add button, named by the sheet."""
        self.click((By.XPATH, f"//main//button[normalize-space(.)={L.xpath_string(label)}]"))

    def row_boxes(self, row: int) -> list[WebElement]:
        """The inputs of one row of the sheet's list, in column order."""
        remove = self.driver.find_elements(*L.aria("characters.removeRow", tag="button"))[row]
        # The button sits in its row's own cell for buttons.
        return remove.find_elements(By.XPATH, "../..//input")

    def rows(self) -> list[list[str]]:
        count = len(self.driver.find_elements(*L.aria("characters.removeRow", tag="button")))
        return [
            [box.get_attribute("value") or "" for box in self.row_boxes(i)] for i in range(count)
        ]

    def fill_row(self, row: int, *values: str) -> None:
        for column, value in enumerate(values):
            self._replace(self.row_boxes(row)[column], value)

    def row_button(self, key: str, row: int) -> WebElement:
        return self.driver.find_elements(*L.aria(key, tag="button"))[row]

    # -- content ----------------------------------------------------------

    def choose_entry(self, label: str) -> None:
        self.click(L.aria("characters.chooseEntry", tag="button", label=label))

    def browse_content(self) -> None:
        self.click(L.button("characters.browseCatalog"))

    def entry_toggle(self, name: str, shown: bool = False) -> waits.Locator:
        key = "characters.hideEntry" if shown else "characters.showEntry"
        return L.aria(key, tag="button", name=name)

    def content_names(self) -> list[str]:
        """The names on the sheet's content list, in order."""
        # The name has an element to itself, after the fold's arrow.
        name = "main .gc-content-list td button[aria-expanded] span > span:nth-of-type(2)"
        return [waits.safe_text(n) for n in self.driver.find_elements(By.CSS_SELECTOR, name)]

    def wait_content(self, expected: list[str]) -> None:
        """Wait for the content list to hold exactly these.

        A pick shows by its id for a moment, until the app has read its entry.
        """
        waits.wait_for(
            self.driver,
            lambda d: self.content_names() == expected,
            message=f"the sheet's content never became {expected}",
        )

    def has_field(self, label: str) -> bool:
        return bool(
            self.driver.find_elements(
                By.XPATH, f"//main//label[@for][normalize-space(.)={L.xpath_string(label)}]"
            )
        )

    def chosen(self, label: str) -> str:
        """The entry a field has picked, as its button names it."""
        return self.text_of(L.aria("characters.chooseEntry", tag="button", label=label))

    # -- what a sheet that draws itself can hold --------------------------

    def tab(self, title: str) -> WebElement:
        return self.find(
            (By.XPATH, "//main//*[contains(@class, 'gc-tablist')]"
                       f"//*[@role='tab'][normalize-space(.)={L.xpath_string(title)}]")
        )

    def pips(self, label: str) -> list[bool]:
        """A row of boxes, by whether each is ticked."""
        boxes = self.driver.find_elements(
            By.CSS_SELECTOR, f"main .gc-pips input[aria-label^={L.css_string(label + ' ')}]"
        )
        return [box.is_selected() for box in boxes]

    def tick_pip(self, label: str, number: int) -> None:
        self.click(L.aria_text(f"{label} {number}", tag="input"))

    def tier(self, label: str) -> Select:
        return Select(self.find(L.aria_text(label, tag="main .gc-tier select")))

    def action(self, label: str) -> None:
        """Press one of the sheet's own buttons."""
        self.click(
            (By.XPATH, "//main//button[contains(@class, 'gc-action')]"
                       f"[normalize-space(.)={L.xpath_string(label)}]")
        )

    # -- header -----------------------------------------------------------

    def set_status(self, value: str) -> None:
        Select(self.find(self.STATUS)).select_by_value(value)

    def set_campaign(self, campaign_id: str) -> None:
        waits.present(
            self.driver,
            (By.CSS_SELECTOR,
             f"select[aria-label={L.css_string(t('characters.campaign'))}]"
             f" option[value='{campaign_id}']"),
        )
        Select(self.find(self.CAMPAIGN)).select_by_value(campaign_id)

    def all_values(self) -> "AllValuesDialog":
        self.click(self.ALL_VALUES)
        return AllValuesDialog(self.driver)


class ContentBrowser(_Dialog):
    """The catalogue of one kind of content, opened from a field that holds it."""

    SEARCH = L.aria("characters.searchCatalog", tag="input")
    ADD = L.aria("characters.addEntry", tag="button")
    ADDED = L.aria("characters.alreadyAdded", tag="button")

    def __init__(self, driver, label: str) -> None:
        self.ROOT = L.aria("characters.browseLabel", tag='[role="dialog"]', label=label)
        super().__init__(driver)

    def search(self, text: str) -> None:
        self.find(self.SEARCH).send_keys(text)

    def names(self) -> list[str]:
        """The entries offered, in order."""
        return waits.retrying(
            lambda: [
                li.text.split("\n")[0] for li in self.root.find_elements(By.CSS_SELECTOR, "ul li")
            ]
        )

    def wait_names(self, expected: list[str]) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.names() == expected,
            message=f"the catalogue never listed {expected}",
        )

    def facet(self, name: str, value: str) -> None:
        Select(self.find((By.ID, f"facet-{name}"))).select_by_value(value)

    def _row(self, name: str) -> WebElement:
        text = L.xpath_string(name)
        return self.find((By.XPATH, f".//li[.//button/div[1][normalize-space(.)={text}]]"))

    def show(self, name: str) -> None:
        """Unfold an entry to read all of it."""
        self._row(name).find_element(By.TAG_NAME, "button").click()

    def add(self, name: str) -> None:
        self._row(name).find_element(*self.ADD).click()

    def added(self, name: str) -> bool:
        return bool(self._row(name).find_elements(*self.ADDED))


class PromptDialog(_Dialog):
    """The window a sheet opens to ask the player for a choice, titled by the sheet."""

    LATER = L.button("characters.chooseLater")
    CONFIRM = L.button("characters.promptConfirm")

    def __init__(self, driver, title: str) -> None:
        self.ROOT = L.aria_text(title, tag='[role="dialog"]')
        super().__init__(driver)

    def choose(self, option: str) -> None:
        self.find(
            (By.XPATH, f".//label[contains(normalize-space(.), {L.xpath_string(option)})]")
        ).click()


class PortraitDialog(_Dialog):
    """A character's art, large, with how it is framed."""

    ZOOM = (By.CSS_SELECTOR, 'input[type="range"]')
    REMOVE = L.button("characters.removePortrait")
    SAVE = L.button("characters.framingSave")
    SHARE = L.aria("characters.sharePortrait", tag="button")

    def __init__(self, driver, name: str) -> None:
        self.ROOT = titled_dialog("characters.portraitTitle", name=name)
        super().__init__(driver)


class AllValuesDialog(_Dialog):
    ROOT = L.dialog("characters.allValues")
    SEARCH = L.aria("characters.searchValues", tag="input")

    def search(self, text: str) -> None:
        box = self.find(self.SEARCH)
        box.clear()
        box.send_keys(text)


class SheetTemplateDialog(_Dialog):
    """Start a campaign member's PDF sheet from a blank one in the library."""

    ROOT = titled_dialog("members.chooseTemplate")

    def pick(self, title: str) -> None:
        self.press(L.literal_text(title, tag="button"))


class PdfSheetEditor(_Dialog):
    """A fillable PDF, drawn page by page with its form fields to type into."""

    ROOT = titled_dialog("members.editSheetTitle")

    def field(self, name: str) -> WebElement:
        """One of the PDF's own form fields, by the name it has in the file."""
        return waits.visible(
            self.driver,
            (By.CSS_SELECTOR,
             f'[data-testid="pdf-pages"] .annotationLayer input[name={L.css_string(name)}]'),
            timeout=30,
        )

    def save(self) -> None:
        self.press(L.button("members.saveCopy"))
        waits.gone(self.driver, self.ROOT)


class ContentTab:
    """The Content tab of Manage sheets: the packs installed, and rulesets."""

    PACKS = (By.CSS_SELECTOR, 'section[aria-labelledby="installed-packs-heading"]')
    BROWSE = L.button("contentPacks.browse")
    NEW_RULESET = (By.CSS_SELECTOR, 'section[aria-labelledby="rulesets-heading"]'
                                    ' > div button[aria-expanded]:last-of-type')
    IMPORT_DOCUMENT = L.button("rulesets.importDocument")
    TYPE = L.aria("rulesets.contentType", tag="select")
    NEW_ENTRY = L.button("rulesets.newEntry")

    def __init__(self, manager: SheetManager) -> None:
        self.manager = manager
        self.driver = manager.driver

    def packs_text(self) -> str:
        return waits.retrying(lambda: self.manager.find(self.PACKS).text)

    def wait_for_pack(self, text: str) -> None:
        waits.wait_for(
            self.driver, lambda d: text in self.packs_text(),
            message=f"the installed packs never said {text!r}",
        )

    def browse_packs(self) -> "PackCatalogue":
        self.manager.press(self.BROWSE)
        return PackCatalogue(self.driver)

    def new_ruleset(self, name: str, schema_id: str, campaign: Optional[dict] = None) -> None:
        self.manager.press(self.NEW_RULESET)
        self.manager.find((By.ID, "rs-name")).send_keys(name)
        Select(self.manager.find((By.ID, "rs-schema"))).select_by_value(schema_id)
        if campaign:
            waits.present(
                self.driver,
                (By.CSS_SELECTOR, f"#rs-campaign option[value='{campaign['id']}']"),
            )
            Select(self.manager.find((By.ID, "rs-campaign"))).select_by_value(campaign["id"])
        self.manager.find((By.CSS_SELECTOR, 'form button[type="submit"]')).click()

    def _ruleset(self, name: str) -> waits.Locator:
        text = L.xpath_string(name)
        return (By.XPATH, "//section[@aria-labelledby='rulesets-heading']"
                          f"//li/button[.//*[normalize-space(.)={text}]]")

    def open_ruleset(self, name: str) -> None:
        self.manager.press(self._ruleset(name))
        self.manager.find(L.aria("common.back", tag="button"))

    def ruleset_text(self, name: str) -> str:
        return waits.safe_text(self.manager.find(self._ruleset(name)))

    def has_ruleset(self, name: str) -> bool:
        return self.manager.has(self._ruleset(name))

    # -- inside one ruleset -----------------------------------------------

    def entries(self) -> list[str]:
        """The entries listed, by name."""
        return waits.retrying(
            lambda: [
                li.text.split("\n")[0]
                for li in self.manager.root.find_elements(By.CSS_SELECTOR, "ul li")
            ]
        )

    def wait_entries(self, expected: list[str]) -> None:
        waits.wait_for(
            self.driver, lambda d: self.entries() == expected,
            message=f"the ruleset never held {expected}",
        )

    def new_entry(self, type_label: str) -> "RulesetEntryDialog":
        chooser = self.manager.find(self.TYPE)
        waits.wait_for(
            self.driver, lambda d: type_label in [o.text for o in Select(chooser).options],
            message=f"no {type_label!r} to add",
        )
        Select(chooser).select_by_visible_text(type_label)
        self.manager.press(self.NEW_ENTRY)
        return RulesetEntryDialog(self.driver, "rulesets.newEntry")

    def edit_entry(self, name: str) -> "RulesetEntryDialog":
        self.manager.press(L.aria("a11y.mediaDetail.editNamed", tag="button", name=name))
        return RulesetEntryDialog(self.driver, "rulesets.editEntry")

    def delete_entry_button(self, name: str) -> waits.Locator:
        return L.aria("a11y.characters.deleteNamed", tag="button", name=name)


class RulesetEntryDialog(_Dialog):
    def __init__(self, driver, key: str) -> None:
        self.ROOT = L.dialog(key)
        super().__init__(driver)

    def box(self, label: str) -> WebElement:
        text = L.xpath_string(label)
        tag = self.find((By.XPATH, f".//label[@for][normalize-space(.)={text}]"))
        return self.driver.find_element(By.ID, tag.get_attribute("for") or "")

    def save(self) -> None:
        self.press(L.button("common.save"))


class PackCatalogue(_Dialog):
    ROOT = L.dialog("contentPacks.browse")
    SEARCH = L.aria("contentPacks.search", tag="input")
    INSTALL = L.button("characters.install")

    def search(self, text: str) -> None:
        self.find(self.SEARCH).send_keys(text)
