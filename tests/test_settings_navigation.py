"""Finding your way round Settings, and its Overview page.

The areas an admin, a GM and a player are offered; the addresses the old tabs
used to have; the search box; links straight to one setting; being warned before
unsaved changes are lost; the quick actions; and the Overview's line on each part
of the server.
"""
from __future__ import annotations

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = pytest.mark.settings

#: Where each tab of the old settings page went.
LEGACY = {
    "users": "people",
    "authentication": "sign-in",
    "application": "access",
    "metadata": "catalogue",
    "maintenance": "library",
}


@pytest.fixture
def page(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> SettingsPage:
    return SettingsPage(driver, settings).open_area("overview")


def test_every_area_opens_from_the_menu(page: SettingsPage) -> None:
    assert page.areas() == [*page.YOUR_AREAS, *page.SERVER_AREAS]
    for area in page.areas():
        page.go_to_area(area)
        page.wait_for_area(area)
        current = page.driver.find_elements(
            By.CSS_SELECTOR, "nav.settings-nav a[aria-current=page]"
        )
        assert [a.get_attribute("href").rsplit("/", 1)[-1] for a in current] == [area]


def test_the_gear_opens_your_own_starting_point(page: SettingsPage) -> None:
    page.goto_via_nav("/library")
    page.click((By.CSS_SELECTOR, "[data-testid='sidebar-scroll'] a[href='/settings']"))
    page.wait_for_area("overview")


@pytest.mark.parametrize("old, new", LEGACY.items())
def test_an_old_tab_address_still_works(page: SettingsPage, old: str, new: str) -> None:
    page.driver.get(page.settings.url(f"/settings/{old}"))
    page.wait_for_area(new)


@pytest.mark.parametrize("role", ["player", "gm"])
def test_only_admins_are_offered_the_server_areas(
    role: str, driver: WebDriver, settings: Settings, as_user, request
) -> None:
    user = request.getfixturevalue("temp_user" if role == "player" else "temp_gm")
    as_user(user["username"], user["password"], landing="/settings")
    page = SettingsPage(driver, settings)
    page.wait_for_area("account")
    assert page.areas() == list(page.YOUR_AREAS)
    # Asking for a server area by address, old or new, comes back to their own.
    for area in ("people", "logs", "users", "maintenance"):
        driver.get(settings.url(f"/settings/{area}"))
        page.wait_for_area("account")
    # Nor does the search give them away.
    page.search_for("backup")
    waits.visible(driver, L.text("settings.search.noResults", tag="li", query="backup"))


def test_searching_by_the_words_people_use(page: SettingsPage) -> None:
    # "sso" is nowhere in the setting's own title.
    page.search_for("sso")
    waits.wait_for(page.driver, lambda d: page.search_results())
    assert any(t("authSettings.oidc.title") in r for r in page.search_results())

    page.search_for("cleanup")
    waits.wait_for(
        page.driver,
        lambda d: page.search_results()
        and t("maintenance.cleanup.title") in page.search_results()[0],
    )
    page.find(page.SEARCH).send_keys(Keys.ENTER)
    page.wait_for_area("library")
    waits.url_contains(page.driver, "#cleanup")
    waits.wait_for(
        page.driver,
        lambda d: d.switch_to.active_element.get_attribute("id") == "cleanup",
        message="the setting searched for was not focused",
    )


def test_a_search_that_finds_nothing(page: SettingsPage) -> None:
    page.search_for("zzqx")
    waits.visible(page.driver, L.text("settings.search.noResults", tag="li", query="zzqx"))
    page.click(L.aria("settings.search.clear", tag="button"))
    assert page.find(page.SEARCH).get_attribute("value") == ""


def test_slash_goes_to_the_search_box(page: SettingsPage) -> None:
    page.driver.execute_script("document.activeElement.blur()")
    # Named outright rather than typed: on a Mac, chromedriver works out which key
    # "/" is from the machine's keyboard layout, and on some it arrives as another.
    slash = {"key": "/", "code": "Slash", "windowsVirtualKeyCode": 191}
    page.driver.execute_cdp_cmd("Input.dispatchKeyEvent", {"type": "keyDown", "text": "/", **slash})
    page.driver.execute_cdp_cmd("Input.dispatchKeyEvent", {"type": "keyUp", **slash})
    waits.wait_for(
        page.driver,
        lambda d: d.switch_to.active_element == page.find(page.SEARCH),
        message="the search box was not focused",
    )
    # It is a shortcut, not something typed into the box.
    assert page.find(page.SEARCH).get_attribute("value") == ""


def test_a_link_to_one_setting_opens_its_group(page: SettingsPage) -> None:
    # The lists start closed...
    page.open_area("catalogue")
    heading = (By.ID, "genres-heading")
    assert waits.visible(page.driver, heading).get_attribute("aria-expanded") == "false"
    # ...unless you came for one of them.
    page.driver.get(page.settings.url("/settings/account"))
    page.wait_for_area("account")
    page.driver.get(page.settings.url("/settings/catalogue#genres"))
    page.wait_for_area("catalogue")
    waits.wait_for(
        page.driver,
        lambda d: d.find_element(*heading).get_attribute("aria-expanded") == "true",
        message="the linked group stayed closed",
    )


def test_a_group_stays_the_way_you_left_it(page: SettingsPage) -> None:
    page.open_area("catalogue")
    page.expand("licenses")
    page.driver.refresh()
    page.wait_for_area("catalogue")
    heading = waits.visible(page.driver, (By.ID, "licenses-heading"))
    assert heading.get_attribute("aria-expanded") == "true"
    assert page.driver.find_element(By.ID, "genres-heading").get_attribute(
        "aria-expanded"
    ) == "false"


def test_leaving_with_unsaved_changes_asks_first(page: SettingsPage, api: ApiClient) -> None:
    page.go_to_area("backups")
    page.wait_for_area("backups")
    page.section("backup-schedule")
    before = page.value_of("backup-retention-count")
    page.replace_text((By.ID, "backup-retention-count"), "17")

    page.go_to_area("logs")
    page.wait_for_dialog_titled("settings.unsaved.title")
    page.confirm("common.cancel")
    assert page.value_of("backup-retention-count") == "17"

    page.go_to_area("logs")
    page.wait_for_dialog_titled("settings.unsaved.title")
    page.confirm("settings.unsaved.leave")
    page.wait_for_area("logs")
    page.go_to_area("backups")
    page.wait_for_area("backups")
    assert page.value_of("backup-retention-count") == before


def test_the_file_manager_is_a_click_away(page: SettingsPage) -> None:
    page.click(L.text("settings.quickActions.fileManager", tag="a"))
    waits.url_contains(page.driver, "/settings/files")


# --------------------------------------------------------------------------
# Overview
# --------------------------------------------------------------------------


def _line(page: SettingsPage, label: str) -> str:
    row = waits.visible(
        page.driver,
        (By.XPATH, f"//*[contains(@class,'settings-ledger-row')][dt[.={L.xpath_string(label)}]]"),
    )
    return waits.safe_text(row)


def test_the_overview_reports_on_each_part_of_the_server(
    page: SettingsPage, api: ApiClient
) -> None:
    def says(area: str, text: str) -> None:
        label = t(f"settings.areas.{area}.title")
        waits.wait_for(
            page.driver,
            lambda d: text in _line(page, label),
            message=f"the overview's {label} line never said {text!r}",
        )

    says("people", t("settings.overview.people.users", count=len(api.list_users())))
    says("sign-in", t("settings.overview.signIn.passwordOnly"))
    says("library", t("settings.overview.library.noSchedule"))
    installed = len(api.get("/addons")["installed"])
    says("addons", t("settings.overview.addons.installed", count=installed))


def test_an_overview_line_leads_to_its_settings(page: SettingsPage) -> None:
    label = f"{t('settings.overview.open')}: {t('settings.areas.backups.title')}"
    page.click(L.aria_text(label, tag="a"))
    page.wait_for_area("backups")
