"""A campaign's notes (/campaigns/:id/notes): a wiki of markdown pages.

The left pane is the page tree (with search and filters); the right pane
shows the selected page (`?note=<id>`), rendered from markdown, or the editor.
`||text||` marks a GM secret and `[[Page Title]]` links another page.
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import parse_qs, urlparse

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .campaigns import headed_dialog, pick_menu_item
from .library import SPINNER


class WikiPage(BasePage):
    TREE = (By.CSS_SELECTOR, '[data-testid="wiki-page-tree"]')
    # The tree's search box has no accessible name; its placeholder is the handle.
    SEARCH = (
        By.CSS_SELECTOR,
        f"input[placeholder={L.css_string(t('wiki.searchPlaceholder'))}]",
    )
    TITLE = L.aria("wiki.titleLabel", tag="input")
    BODY = L.aria("wiki.markdown", tag="textarea")
    VISIBILITY = L.aria("wiki.visibilityLabel", tag="select")
    # Its accessible name goes on to name the page; the tooltip is the action.
    DELETE = L.title("common.delete", tag="button")

    def open_notes(self, campaign_id: str, note: Optional[str] = None) -> "WikiPage":
        query = f"?note={note}" if note else ""
        self.driver.get(self.settings.url(f"/campaigns/{campaign_id}/notes{query}"))
        return self

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: not d.find_elements(*SPINNER)
            and (d.find_elements(*self.TREE) or self.has_text(t("wiki.noPages"))),
            timeout=self.settings.slow_timeout,
            message="notes never loaded",
        )

    def selected_note(self) -> Optional[str]:
        values = parse_qs(urlparse(self.driver.current_url).query).get("note")
        return values[0] if values else None

    # -- tree -------------------------------------------------------------

    def tree_titles(self) -> list[str]:
        trees = self.driver.find_elements(*self.TREE)
        if not trees:
            return []
        return [line.strip() for line in waits.safe_text(trees[0]).splitlines() if line.strip()]

    def select(self, title: str) -> None:
        tree = waits.visible(self.driver, self.TREE)
        name = L.xpath_string(title)
        tree.find_element(By.XPATH, f".//*[normalize-space(text())={name}]").click()

    def search(self, text: str) -> None:
        box = waits.visible(self.driver, self.SEARCH)
        box.clear()
        box.send_keys(text)

    def row_link(self, title: str) -> waits.Locator:
        """A page's own link in the tree."""
        return (
            By.XPATH,
            f"//a[@data-wiki-page-link][normalize-space(.)={L.xpath_string(title)}]",
        )

    def lists(self, title: str) -> bool:
        return waits.is_present(self.driver, self.row_link(title))

    def filter(self, key: str) -> None:
        """Toggle `filterMine` or `filterHidden`."""
        waits.clickable(self.driver, L.button(f"wiki.{key}")).click()

    def hide(self, title: str, on: bool = True) -> None:
        """Hide a page from one's own tree, or show it again.

        The row's button is drawn only on hover, and is there for the keyboard.
        """
        label = f"{t('wiki.hide' if on else 'wiki.unhide')}: {title}"
        button = waits.present(self.driver, L.aria_text(label, tag="button"))
        self.driver.execute_script("arguments[0].click()", button)

    def footer(self, key: str) -> None:
        """Press `import`, `templates` or `trash.open` under the tree."""
        waits.clickable(self.driver, L.button(f"wiki.{key}")).click()

    def export(self, key: str) -> None:
        """Export as `exportMd`, `exportMdFile` or `exportJson`."""
        pick_menu_item(self.driver, L.title("wiki.exportTitle", tag="button"), t(f"wiki.{key}"))

    # -- viewing ----------------------------------------------------------

    def article(self) -> WebElement:
        """The rendered page body (everything right of the tree)."""
        main = self.driver.find_element(By.TAG_NAME, "main")
        return main

    def rendered_text(self) -> str:
        return waits.safe_text(self.article())

    def secrets(self, hint: str = "wiki.secretHint") -> list[str]:
        """Text of every secret highlight (inline span or block) on the page.

        `wiki.secretHint` marks the reader's own, `wiki.gmsSecretHint` one shared
        by all the GMs. Leaves out the mark that says so, and what tells a screen
        reader in words where a secret starts and ends.
        """
        marked = self.driver.find_elements(By.CSS_SELECTOR, f"main [title={L.css_string(t(hint))}]")
        return self.driver.execute_script(
            """return arguments[0].map((el) => {
                 const copy = el.cloneNode(true)
                 for (const mark of copy.querySelectorAll('.sr-only, [aria-hidden="true"]')) {
                   mark.remove()
                 }
                 return copy.textContent.trim()
               })""",
            marked,
        )

    def can_edit(self) -> bool:
        return waits.is_present(self.driver, L.button("common.edit"))

    CHANGE_VISIBILITY = L.aria("wiki.changeVisibility", tag="button")

    def set_visibility(self, level_key: str) -> None:
        """Choose who sees the open page, by the label of the level."""
        waits.clickable(self.driver, self.CHANGE_VISIBILITY).click()
        waits.clickable(
            self.driver,
            (
                By.XPATH,
                "//*[@role='radio'][normalize-space(.)="
                f"{L.xpath_string(t(f'wiki.{level_key}'))}]",
            ),
        ).click()
        waits.wait_for(
            self.driver,
            lambda d: t(f"wiki.{level_key}")
            in waits.safe_text(d.find_element(*self.CHANGE_VISIBILITY)),
        )

    def visibility_levels(self) -> list[str]:
        """The levels offered for the open page."""
        button = waits.clickable(self.driver, self.CHANGE_VISIBILITY)
        button.click()
        radios = waits.wait_for(
            self.driver, lambda d: d.find_elements(By.CSS_SELECTOR, '[role="radio"]')
        )
        labels = [waits.safe_text(r).strip() for r in radios]
        button.click()
        waits.gone(self.driver, (By.CSS_SELECTOR, '[role="radio"]'))
        return labels

    def share_box(self, kind: str, name: str) -> waits.Locator:
        """The `Read` or `Write` box for one member, in the sharing table."""
        return L.aria(f"wiki.share{kind}For", tag="input", name=name)

    def open_history(self) -> "HistoryDialog":
        waits.clickable(self.driver, L.aria("wiki.history.open", tag="button")).click()
        return HistoryDialog(self.driver)

    def backlinks(self) -> list[str]:
        """The pages under "Linked from"."""
        heading = self.driver.find_elements(*L.text("wiki.backlinks", tag="h3"))
        if not heading:
            return []
        links = heading[0].find_elements(By.XPATH, "following-sibling::ul//a")
        return [waits.safe_text(a).strip() for a in links]

    # -- editing ----------------------------------------------------------

    def new_page(self) -> None:
        waits.clickable(
            self.driver,
            (By.XPATH, f"//main//button[contains(., {L.xpath_string(t('wiki.newPage'))})]"),
        ).click()
        waits.visible(self.driver, self.TITLE)

    def edit(self) -> None:
        waits.clickable(self.driver, L.button("common.edit")).click()
        waits.visible(self.driver, self.TITLE)

    def fill(self, title: Optional[str] = None, body: Optional[str] = None,
             visibility: Optional[str] = None) -> None:
        if title is not None:
            box = waits.visible(self.driver, self.TITLE)
            box.clear()
            box.send_keys(title)
        if body is not None:
            area = waits.visible(self.driver, self.BODY)
            area.clear()
            area.send_keys(body)
        if visibility is not None:
            Select(waits.visible(self.driver, self.VISIBILITY)).select_by_value(visibility)

    def save(self) -> None:
        waits.clickable(self.driver, L.button("common.save")).click()
        waits.gone(self.driver, self.TITLE)

    def set_parent(self, title: str) -> None:
        Select(
            waits.visible(self.driver, L.aria("wiki.parentLabel", tag="select"))
        ).select_by_visible_text(title)

    def press(self, key: str) -> None:
        """Press one of the editor's buttons, by its label."""
        waits.clickable(self.driver, L.button(f"wiki.{key}")).click()

    def insert(self, key: str, text: str) -> None:
        """Press `insertLink`, `insertGmsSecret`, ... and type between its marks."""
        before = self.driver.find_element(*self.BODY).get_attribute("value")
        self.press(key)
        # The caret goes back into the text a frame later. Until then the button has
        # the focus, and every space typed would press it again.
        waits.wait_for(
            self.driver,
            lambda d: d.find_element(*self.BODY).get_attribute("value") != before
            and d.switch_to.active_element == d.find_element(*self.BODY),
        )
        self.driver.switch_to.active_element.send_keys(text)

    def insert_embed(self, name: str, page: Optional[int] = None) -> None:
        """Embed one of the campaign's resources, a book at `page` if given."""
        self.press("insertEmbed")
        dialog = headed_dialog("wiki-embed-picker-title")
        waits.visible(self.driver, dialog)
        search = waits.visible(self.driver, L.aria("wiki.embedSearchPlaceholder", tag="input"))
        search.send_keys(name)
        if page is not None:
            waits.clickable(
                self.driver, L.aria_text(f"{t('wiki.withPage')} {name}", tag="button")
            ).click()
            waits.visible(
                self.driver, L.aria_text(f"{t('wiki.pageNum')}: {name}", tag="input")
            ).send_keys(str(page))
        waits.clickable(
            self.driver, L.aria_text(f"{t('wiki.insert')} {name}", tag="button")
        ).click()
        waits.gone(self.driver, dialog)

    def draft_text(self) -> str:
        """The unsaved text the app offers to bring back."""
        return waits.visible(self.driver, L.aria("wiki.draft.text", tag="pre")).text


class HistoryDialog:
    ROOT = headed_dialog("wiki-history-title")
    VERSIONS = (
        By.CSS_SELECTOR, f"ul[aria-label={L.css_string(t('wiki.history.versions'))}] button"
    )
    DIFF = (By.CSS_SELECTOR, '[data-testid="wiki-history-diff"]')

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def versions(self) -> list[str]:
        """Each version's date and editor, newest first."""
        found = waits.wait_for(self.driver, lambda d: d.find_elements(*self.VERSIONS))
        return [waits.safe_text(b) for b in found]

    def choose(self, number: int) -> None:
        self.driver.find_elements(*self.VERSIONS)[number].click()

    def text(self) -> str:
        return waits.safe_text(self.driver.find_element(*self.ROOT))

    def press(self, key: str) -> None:
        waits.clickable(self.driver, L.button(f"wiki.history.{key}")).click()

    def close(self) -> None:
        self.driver.find_element(*self.ROOT).find_element(*L.aria("common.close")).click()
        waits.gone(self.driver, self.ROOT)


class TrashDialog:
    ROOT = headed_dialog("wiki-trash-title")

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def text(self) -> str:
        return waits.safe_text(self.driver.find_element(*self.ROOT))

    def button(self, key: str, title: str) -> waits.Locator:
        """`restore` or `purge`, for one page."""
        return L.aria_text(f"{t(f'wiki.trash.{key}')}: {title}", tag="button")

    def press(self, key: str, title: str) -> None:
        waits.clickable(self.driver, self.button(key, title)).click()

    def close(self) -> None:
        self.driver.find_element(*self.ROOT).find_element(*L.aria("common.close")).click()
        waits.gone(self.driver, self.ROOT)


class ImportDialog:
    ROOT = headed_dialog("wiki-import-title")
    FILE = (
        By.CSS_SELECTOR,
        '[aria-labelledby="wiki-import-title"] input[type="file"]:not([data-testid])',
    )
    FOLDER = (By.CSS_SELECTOR, '[data-testid="wiki-folder-input"]')

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def text(self) -> str:
        return waits.safe_text(self.driver.find_element(*self.ROOT))

    def give(self, path: str, folder: bool = False) -> None:
        self.driver.find_element(*(self.FOLDER if folder else self.FILE)).send_keys(path)

    def error(self) -> str:
        return waits.visible(
            self.driver, (By.CSS_SELECTOR, '[aria-labelledby="wiki-import-title"] [role="alert"]')
        ).text

    def close(self) -> None:
        self.driver.find_element(*self.ROOT).find_element(*L.aria("common.close")).click()
        waits.gone(self.driver, self.ROOT)


class TemplatesDialog:
    """Note templates: one's own, the community's, and a form to write one."""

    ROOT = headed_dialog("wiki-templates-title")
    UPLOAD = (
        By.CSS_SELECTOR, '[aria-labelledby="wiki-templates-title"] input[type="file"]'
    )

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)

    def text(self) -> str:
        return waits.safe_text(self.driver.find_element(*self.ROOT))

    def show(self, tab: str) -> None:
        """`mine`, `browse` or `create`."""
        waits.clickable(self.driver, (By.ID, f"wiki-template-tab-{tab}")).click()

    def control(self, key: str, name: str) -> waits.Locator:
        """A template's own button, such as `common.edit` or `wiki.templateDownload`."""
        return L.aria_text(f"{t(key)} {name}", tag="button")

    def press(self, key: str, name: str) -> None:
        waits.clickable(self.driver, self.control(key, name)).click()

    def use(self, name: str) -> None:
        waits.clickable(
            self.driver,
            (
                By.XPATH,
                f"//button[@title={L.xpath_string(t('wiki.templateUse'))}]"
                f"[starts-with(normalize-space(.), {L.xpath_string(name)})]",
            ),
        ).click()
        waits.gone(self.driver, self.ROOT)

    def fill(self, key: str, value: str) -> None:
        """A field of the form, by its label: `templateName`, `templateBody`, ..."""
        label = L.xpath_string(t(f"wiki.{key}"))
        box = waits.visible(
            self.driver,
            (
                By.XPATH,
                f"//label[starts-with(normalize-space(.), {label})]"
                "//*[self::input or self::textarea]",
            ),
        )
        box.clear()
        box.send_keys(value)

    def submit(self, key: str) -> None:
        dialog = self.driver.find_element(*self.ROOT)
        dialog.find_element(*L.button(key)).click()

    def error(self) -> str:
        return waits.visible(
            self.driver,
            (By.CSS_SELECTOR, '[aria-labelledby="wiki-templates-title"] [role="alert"]'),
        ).text
