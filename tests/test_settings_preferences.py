"""Settings > Preferences: language, theme, your sidebar stats, and how things open.

As the throwaway player. Each choice is checked where it takes effect - the
sidebar's language and stats, the colours on <html>, the reader's mode, the
library's cards - rather than only in the form that set it.
"""
from __future__ import annotations

import json

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.mocks import MockServices
from grimoire_e2e.pages import BookReaderPage, LibraryPage, SettingsPage

pytestmark = pytest.mark.settings


@pytest.fixture
def preferences(driver: WebDriver, settings: Settings, temp_user: dict, as_user) -> SettingsPage:
    as_user(temp_user["username"], temp_user["password"], landing="/settings/preferences")
    page = SettingsPage(driver, settings)
    page.wait_for_area("preferences")
    return page


@pytest.fixture
def book(api: ApiClient) -> dict:
    return next(
        b
        for b in api.list_books(limit=200)
        if b.get("mime_type") == "application/pdf" and (b.get("page_count") or 0) >= 4
    )


# --------------------------------------------------------------------------
# Language and theme
# --------------------------------------------------------------------------


def test_switching_the_language(preferences: SettingsPage) -> None:
    driver = preferences.driver
    # Not nav_locator: the menu it looks in is named in the language too.
    library = (By.CSS_SELECTOR, "[data-testid='sidebar-scroll'] a[href='/library']")
    english = t("nav.library")
    waits.text_in(driver, library, english)

    Select(waits.visible(driver, (By.ID, "language-select"))).select_by_value("de-DE")
    waits.text_in(driver, library, "Bibliothek")
    driver.refresh()
    waits.text_in(driver, library, "Bibliothek")

    Select(waits.visible(driver, (By.ID, "language-select"))).select_by_value("en-US")
    waits.text_in(driver, library, english)


def _html(driver: WebDriver, attribute: str) -> str:
    return driver.find_element(By.TAG_NAME, "html").get_attribute(attribute) or ""


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="<html lang> is fixed to 'en' in frontend/index.html:2 and nothing changes it, so "
    "a screen reader pronounces every other language as English",
)
def test_the_page_says_which_language_it_is_in(preferences: SettingsPage) -> None:
    Select(waits.visible(preferences.driver, (By.ID, "language-select"))).select_by_value("de-DE")
    waits.text_in(
        preferences.driver,
        (By.CSS_SELECTOR, "[data-testid='sidebar-scroll'] a[href='/library']"),
        "Bibliothek",
    )
    assert _html(preferences.driver, "lang").startswith("de")


def _colour_mode(page: SettingsPage, mode: str) -> None:
    page.click((By.CSS_SELECTOR, f"input[name='theme-mode'][value='{mode}']"))
    waits.wait_for(
        page.driver,
        lambda d: _html(d, "data-theme") == mode,
        message=f"the app did not turn {mode}",
    )


def test_light_and_dark(preferences: SettingsPage, settings: Settings, temp_user: dict) -> None:
    def background() -> str:
        return preferences.driver.execute_script(
            "return getComputedStyle(document.body).backgroundColor"
        )

    _colour_mode(preferences, "dark")
    dark = background()
    _colour_mode(preferences, "light")
    assert background() != dark
    # Kept with the account, not only in this browser.
    client = ApiClient(settings)
    client.login(temp_user["username"], temp_user["password"])
    waits.wait_for(preferences.driver, lambda d: client.get("/themes")["mode"] == "light")
    preferences.driver.refresh()
    preferences.wait_for_area("preferences")
    assert _html(preferences.driver, "data-theme") == "light"


def _theme_radio(name: str) -> waits.Locator:
    return (By.XPATH, f"//label[contains(., {L.xpath_string(name)})]//input[@name='theme']")


def _accent(driver: WebDriver) -> str:
    return driver.execute_script(
        "return document.documentElement.style.getPropertyValue('--p-accent').trim()"
    )


@pytest.mark.addons
def test_installing_a_community_theme(
    preferences: SettingsPage, managed_server, mocks: MockServices
) -> None:
    driver = preferences.driver
    _colour_mode(preferences, "dark")
    assert _accent(driver) == ""
    preferences.click_within("theme", L.button("appearance.browse"))
    preferences.click(L.aria("a11y.settings.installNamed", tag="button", name="Brass Lamp"))
    preferences.wait_for_text("theme", t("appearance.installed"))
    assert mocks.received("/addons/themes/brass-lamp")

    preferences.click(_theme_radio("Brass Lamp"))
    waits.wait_for(
        driver, lambda d: _accent(d) == "#d9a441", message="the theme's colours were not applied"
    )
    driver.refresh()
    waits.visible(driver, _theme_radio("Brass Lamp"))
    assert _accent(driver) == "#d9a441"

    # Removing the theme in use puts the built-in colours back.
    preferences.click(L.aria("appearance.remove", tag="button", name="Brass Lamp"))
    waits.gone(driver, _theme_radio("Brass Lamp"))
    waits.wait_for(
        driver, lambda d: _accent(d) == "", message="a removed theme's colours stayed"
    )


@pytest.mark.addons
def test_a_pasted_theme(preferences: SettingsPage, mocks: MockServices) -> None:
    preferences.click_within("theme", L.button("appearance.import"))
    box = L.aria("appearance.pasteLabel", tag="textarea")
    preferences.type_into(box, "not a theme")
    preferences.click_within("theme", L.button("appearance.importAction"))
    preferences.wait_for_text("theme", t("appearance.notJson"))

    row = next(r for r in mocks.addons._themes()["themes"] if r["id"] == "deep-water")
    theme = json.loads(mocks.addons.handle(None, "/" + row["path"]))
    theme.update(id="pasted-water", name="Pasted Water")
    # Typing a page of JSON key by key is slow and proves nothing more.
    preferences.driver.execute_script(
        "const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;"
        "set.call(arguments[0], arguments[1]);"
        "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));",
        preferences.find(box),
        json.dumps(theme),
    )
    preferences.click_within("theme", L.button("appearance.importAction"))
    waits.visible(preferences.driver, _theme_radio("Pasted Water"))
    preferences.click(L.aria("appearance.remove", tag="button", name="Pasted Water"))
    waits.gone(preferences.driver, _theme_radio("Pasted Water"))


# --------------------------------------------------------------------------
# Your sidebar stats
# --------------------------------------------------------------------------


def _chosen_stats(page: SettingsPage) -> list[str]:
    grips = page.section("my-sidebar-stats").find_elements(By.CSS_SELECTOR, "ol li button")
    prefix = t("stats.reorder", name="")
    return [(g.get_attribute("aria-label") or "").removeprefix(prefix) for g in grips]


def test_choosing_your_own_sidebar_stats(preferences: SettingsPage) -> None:
    page = preferences
    page.wait_for_text("my-sidebar-stats", t("stats.yourSidebarDefault"))
    default = _chosen_stats(page)
    extra = t("stats.tokenVariants")
    assert extra not in default

    def stat(label: str) -> waits.Locator:
        return (By.XPATH, f".//label[normalize-space(.)={L.xpath_string(label)}]/input")

    page.click_within("my-sidebar-stats", stat(default[0]))
    page.click_within("my-sidebar-stats", stat(extra))
    # The new one is last; the arrow keys move it up a place.
    grip = page.within(
        "my-sidebar-stats", L.aria("stats.reorder", tag="button", name=extra)
    )
    grip.send_keys(Keys.ARROW_UP)
    expected = [*default[1:-1], extra, default[-1]]
    waits.wait_for(page.driver, lambda d: _chosen_stats(page) == expected)
    page.click_within("my-sidebar-stats", L.button("stats.save"))
    page.wait_for_text("my-sidebar-stats", t("stats.yourSidebarOwn"))

    sidebar = page.SIDEBAR
    waits.text_in(page.driver, sidebar, extra)
    page.driver.refresh()
    waits.text_in(page.driver, sidebar, extra)
    waits.wait_for(page.driver, lambda d: _chosen_stats(page) == expected)

    page.click_within("my-sidebar-stats", L.button("stats.useDefault"))
    page.wait_for_text("my-sidebar-stats", t("stats.yourSidebarDefault"))
    assert _chosen_stats(page) == default


# --------------------------------------------------------------------------
# Reading and browsing
# --------------------------------------------------------------------------


def test_the_default_reader_mode_applies_in_the_reader(
    preferences: SettingsPage, book: dict
) -> None:
    preferences.pick_segment("reader-default-view-label", t("userSettings.reader.spread"))
    reader = BookReaderPage(preferences.driver, preferences.settings)
    reader.open_book(book["id"])
    reader.wait_for_page_render()
    # In a spread the cover stands alone, so step to page 2 to see a pair.
    reader.go_to_page(2)
    waits.wait_for(
        preferences.driver,
        lambda d: reader.shown_pages() == [2, 3],
        timeout=preferences.settings.slow_timeout,
        message=f"the reader did not open in spread mode ({reader.shown_pages()})",
    )


def test_a_recent_limit_of_zero_hides_the_recent_strip(
    preferences: SettingsPage, book: dict
) -> None:
    driver, settings = preferences.driver, preferences.settings
    reader = BookReaderPage(driver, settings)
    library = LibraryPage(driver, settings)
    reader.open_book(book["id"])
    reader.wait_for_page_render()
    library.open()
    library.wait_loaded()
    waits.wait_for(driver, lambda d: library.has_recent())

    preferences.open_area("preferences")
    # Emptying the field and leaving it puts the default back, so type over it.
    box = waits.visible(driver, (By.ID, "recent-limit"))
    driver.execute_script("arguments[0].select()", box)
    box.send_keys("0")
    assert box.get_attribute("value") == "0"
    library.open()
    library.wait_loaded()
    assert not library.has_recent()


def _saved_view(page: SettingsPage, section: str) -> str:
    return f"{t('userSettings.library.viewMode')}: {t(f'userSettings.library.{section}')}"


def test_the_default_view_applies_to_the_library(preferences: SettingsPage) -> None:
    library = LibraryPage(preferences.driver, preferences.settings)
    preferences.pick_segment(
        _saved_view(preferences, "viewModeSystems"), t("library.viewMode.list")
    )
    library.open()
    library.wait_loaded()
    assert library.bar.view_mode() == "list"


@pytest.mark.xfail(
    strict=True,
    reason="Settings > Preferences > Sort order is saved as `librarySort` "
    "(LibrarySection.tsx:61) but nothing reads it, so the library stays A to Z",
)
def test_the_sort_order_applies_to_the_library(preferences: SettingsPage) -> None:
    library = LibraryPage(preferences.driver, preferences.settings)
    preferences.pick_segment("library-sort-label", "Z → A")
    library.open()
    library.wait_loaded()
    waits.wait_for(preferences.driver, lambda d: len(library.grid_names()) > 2)
    assert library.bar.order() == "desc"


def test_hiding_explicit_content_from_yourself(
    preferences: SettingsPage, temp_user: dict, settings: Settings
) -> None:
    client = ApiClient(settings)
    client.login(temp_user["username"], temp_user["password"])

    def names() -> list[str]:
        return [s["name"] for s in client.list_systems()]

    if not preferences.is_on("explicit-content-allowed"):
        preferences.set_toggle("explicit-content-allowed", True)
    assert "Velvet Thorns" in names()
    preferences.set_toggle("explicit-content-allowed", False)
    assert "Velvet Thorns" not in names()

    library = LibraryPage(preferences.driver, preferences.settings)
    library.open()
    library.wait_loaded()
    waits.wait_for(preferences.driver, lambda d: "Tidewrack" in library.grid_names())
    assert "Velvet Thorns" not in library.grid_names()


def test_explicit_content_an_admin_turned_off_cannot_be_turned_on(
    preferences: SettingsPage, temp_user: dict, api: ApiClient
) -> None:
    api.patch(f"/users/{temp_user['id']}", json={"allow_explicit": False})
    preferences.driver.refresh()
    preferences.wait_for_text(
        "content-preferences", t("userSettings.contentPreferences.lockedHint")
    )
    assert not preferences.driver.find_element(By.ID, "explicit-content-allowed").is_enabled()
