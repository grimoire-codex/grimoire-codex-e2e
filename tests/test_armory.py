"""The armory (/armory): the wargames' own library page and their system pages.

It is the library page over a different list, so this covers what sets it apart:
its place in the sidebar, listing only wargames (and the library not listing
them), its wording, addresses that lead to the right side, wargame categories
with armies grouped by faction, and pins and saved filters that are its own.
What the two pages share is covered in test_library.py.

Records an app bug: the armory's page heading, which only a screen reader
meets, says "Library".
"""
from __future__ import annotations

from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, admin_client, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import expected_grid, unique
from grimoire_e2e.pages import ArmoryPage, LibraryPage, LoginPage, SystemDetailPage
from grimoire_e2e.server import GrimoireServer
from grimoire_e2e.session import authenticate, clear_session

pytestmark = [pytest.mark.library, pytest.mark.armory]


@pytest.fixture(scope="module")
def wargames(api: ApiClient) -> dict[str, dict]:
    """The mock library's wargames by name."""
    rows = api.get("/systems", params={"include_children": "true", "game_type": "wargame"})
    return {s["name"]: s for s in rows}


@pytest.fixture
def armory(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> ArmoryPage:
    page = ArmoryPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


def _open_library(driver: WebDriver, settings: Settings) -> LibraryPage:
    page = LibraryPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


def _open_edition(
    driver: WebDriver, settings: Settings, wargames: dict[str, dict]
) -> SystemDetailPage:
    edition = wargames["Iron Meridian 3rd Edition"]
    page = SystemDetailPage(driver, settings).open_system(edition["id"], base="/armory")
    page.wait_loaded(edition["name"])
    return page


# --------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------


def test_the_armory_lists_the_wargames_and_the_library_does_not(
    armory: ArmoryPage, wargames: dict[str, dict], driver: WebDriver, settings: Settings
) -> None:
    grid = expected_grid(list(wargames.values()))
    assert set(armory.grid_ids()) == grid
    assert armory.grid_names() == ["Iron Meridian", "Skiff Skirmish"]
    assert armory.has_subtitle("subtitle", count=len(grid))
    # Books just read are the library's business; it has no strip of them here.
    assert not armory.has_recent()

    library = _open_library(driver, settings)
    assert not {s["id"] for s in wargames.values()} & set(library.grid_ids())


def test_flattening_the_armory_shows_the_editions(
    armory: ArmoryPage, wargames: dict[str, dict]
) -> None:
    armory.set_grouped(False)
    armory.wait_for_grid(
        lambda ids: set(ids) == expected_grid(list(wargames.values()), grouped=False)
    )
    assert "Iron Meridian 3rd Edition" in armory.grid_names()


def test_finding_a_wargame_by_name(armory: ArmoryPage, wargames: dict[str, dict]) -> None:
    armory.search("skiff")
    armory.wait_for_grid(lambda ids: ids == [wargames["Skiff Skirmish"]["id"]])
    assert armory.has_subtitle("subtitleFiltered", count=1, total=2)


def test_the_sidebar_leads_to_the_armory(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user, wargames: dict[str, dict]
) -> None:
    """A player gets the entry too, once there are wargames to find behind it."""
    as_user(temp_user["username"], temp_user["password"])
    library = LibraryPage(driver, settings)
    library.goto_via_nav("/armory")
    armory = ArmoryPage(driver, settings)
    armory.wait_loaded()
    assert set(armory.grid_ids()) == expected_grid(list(wargames.values()))


def test_an_empty_armory_explains_itself_and_is_only_offered_to_an_admin(
    launch: Callable[..., GrimoireServer], driver: WebDriver
) -> None:
    server = launch(empty=True)
    settings = server.settings()
    client = admin_client(settings)
    client.wait_for_scan()
    authenticate(
        driver, settings, (settings.admin_username, settings.admin_password), landing="/library"
    )
    page = ArmoryPage(driver, settings)
    page.goto_via_nav("/armory")
    page.wait_loaded()
    assert page.has_subtitle("subtitle", count=0)
    assert page.has_text(t("armory.emptyHint"))

    client.create_user("e2e_empty_player", "e2e-temp-password-123")
    clear_session(driver, settings)
    authenticate(
        driver, settings, ("e2e_empty_player", "e2e-temp-password-123"), landing="/library"
    )
    page.wait_for_app_shell(timeout=settings.slow_timeout)
    waits.visible(driver, page.nav_locator("/maps"))
    assert not page.has(page.nav_locator("/armory"))


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: LibraryView's screen-reader h1 is always nav.library, so the armory "
        "page announces itself as 'Library'."
    ),
)
def test_the_page_heading_names_the_armory(armory: ArmoryPage) -> None:
    heading = armory.driver.find_element(By.CSS_SELECTOR, "main h1")
    assert heading.get_attribute("textContent") == t("nav.armory")


# --------------------------------------------------------------------------
# A wargame's page
# --------------------------------------------------------------------------


def test_opening_an_edition_and_coming_back(
    armory: ArmoryPage, wargames: dict[str, dict], driver: WebDriver, settings: Settings
) -> None:
    game, edition = wargames["Iron Meridian"], wargames["Iron Meridian 3rd Edition"]
    armory.open_system(game["id"])
    page = SystemDetailPage(driver, settings)
    page.wait_loaded(game["name"])
    assert page.child_system_ids("/armory") == [edition["id"]]

    driver.find_element(By.CSS_SELECTOR, f'main a[href="/armory/system/{edition["id"]}"]').click()
    page.wait_loaded(edition["name"])
    page.back_button("systemDetail.backTo", name=game["name"]).click()
    page.wait_loaded(game["name"])
    page.back_button("systemDetail.backToArmory").click()
    armory.wait_loaded()
    assert armory.current_path == "/armory"


def test_a_wargame_opened_under_the_library_moves_to_the_armory(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, wargames: dict[str, dict]
) -> None:
    skirmish = wargames["Skiff Skirmish"]
    page = SystemDetailPage(driver, settings).open_system(skirmish["id"], base="/library")
    page.wait_loaded(skirmish["name"])
    waits.wait_for(driver, lambda d: page.current_path == f"/armory/system/{skirmish['id']}")


def test_wargame_shelves_have_their_own_categories(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, wargames: dict[str, dict]
) -> None:
    page = _open_edition(driver, settings, wargames)
    assert page.section_counts() == {
        t("categories.core"): 1,
        t("categories.army-book"): 3,
        t("categories.mission-pack"): 1,
        t("categories.errata"): 1,
    }


def test_army_books_are_grouped_by_faction(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, wargames: dict[str, dict]
) -> None:
    """Factions/<Faction> folders, a sub-faction's own folder inside its parent's."""
    page = _open_edition(driver, settings, wargames)
    armies = page.section(t("categories.army-book"))
    if not page.is_expanded(armies):
        armies.click()
    assert waits.safe_text(page.folder("Copper Legion")).endswith("(2)")
    assert waits.safe_text(page.folder("Tallow Court")).endswith("(1)")

    legion = page.folder("Copper Legion")
    if page.is_expanded(legion):
        legion.click()
        waits.gone(driver, page.folder_locator("Verdigris Guard"))
    page.folder("Copper Legion").click()
    assert waits.safe_text(page.folder("Verdigris Guard")).endswith("(1)")


def test_searching_inside_a_wargame(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, wargames: dict[str, dict]
) -> None:
    page = _open_edition(driver, settings, wargames)
    page.search("gearmarshal")
    waits.wait_for(
        driver,
        lambda d: page.page_hits() and page.has_text("Iron Meridian Core Rules"),
        timeout=settings.slow_timeout,
        message="the word was not found in the core rules",
    )


# --------------------------------------------------------------------------
# Its own pins and saved filters
# --------------------------------------------------------------------------


@pytest.fixture
def pinned_wargame(
    api: ApiClient, wargames: dict[str, dict], destructive: None
) -> Iterator[dict]:
    target = wargames["Skiff Skirmish"]
    api.post("/pins", json={"collection": "systems", "target": target["id"]})
    yield target
    for pin in api.get("/pins", params={"collection": "systems"})["pins"]:
        api.delete(f"/pins/{pin['id']}")


def test_a_pinned_wargame_is_pinned_in_the_armory_only(
    pinned_wargame: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    armory = ArmoryPage(driver, settings)
    armory.open()
    armory.wait_loaded()
    waits.wait_for(driver, lambda d: armory.pinned() == [pinned_wargame["name"]])
    library = _open_library(driver, settings)
    assert library.pinned() == []


@pytest.fixture
def armory_preset(api: ApiClient, destructive: None) -> Iterator[str]:
    name = unique("armory preset")
    yield name
    for scope in ("armory-systems", "systems"):
        for preset in api.list_saved_filters(scope):
            if preset["name"] == name:
                api.delete_saved_filter(preset["id"])


def test_the_armorys_default_filter_leaves_the_library_alone(
    armory: ArmoryPage,
    armory_preset: str,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    admin_credentials: tuple[str, str],
) -> None:
    armory.bar.sort_by("year")
    armory.bar.set_order("desc")
    armory.bar.open_filters().save_preset(armory_preset, as_default=True)
    waits.wait_for(
        driver,
        lambda d: armory_preset in {p["name"] for p in api.list_saved_filters("armory-systems")},
        message="the preset was never saved",
    )

    # A new visit to each page, with nothing remembered from this one.
    clear_session(driver, settings)
    authenticate(driver, settings, admin_credentials, landing="/armory")
    armory.wait_loaded()
    waits.wait_for(
        driver, lambda d: (armory.bar.sort_value(), armory.bar.order()) == ("year", "desc")
    )

    library = _open_library(driver, settings)
    assert (library.bar.sort_value(), library.bar.order()) == ("name", "asc")
    library.bar.toggle_saved_menu()
    waits.visible(driver, L.text("sortFilter.noSaved"))
    assert library.bar.saved_names() == []
