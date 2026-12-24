"""Pages that hold other systems: editions, publishers and the special shelves.

Covers a collection of editions with a shelf of its own (Emberfall), a
publisher holding its games (Hollow Lantern Press), a collection of one-page
games, and the system-agnostic shelf, whose folders are categories rather than
systems: what each lists, moving in and back out, finding and sorting the
systems inside, selecting them apart from the shared books, pinning, a cover
for the collection, and what a player is offered.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LibraryPage, LoginPage, SystemDetailPage

pytestmark = pytest.mark.system


@pytest.fixture(scope="module")
def by_name(api: ApiClient) -> dict[str, dict]:
    return {s["name"]: s for s in api.list_systems(include_children=True)}


@pytest.fixture
def container(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, by_name: dict[str, dict]
):
    """Open a collection by name, as an admin."""

    def _open(name: str) -> SystemDetailPage:
        page = SystemDetailPage(driver, settings).open_system(by_name[name]["id"])
        page.wait_loaded(name.replace("-", " "))
        return page

    return _open


EDITIONS = ["Emberfall 1st Edition", "Emberfall 2nd Edition"]


def test_a_collection_lists_its_systems_and_opens_one(
    container, driver: WebDriver, by_name: dict[str, dict]
) -> None:
    page = container("Emberfall")
    assert [c["name"] for c in page.child_cards()] == EDITIONS
    assert page.has_text(t("systemContainer.subtitle", count=2))

    child = by_name[EDITIONS[0]]
    driver.find_element(By.CSS_SELECTOR, f'main a[href="/library/system/{child["id"]}"]').click()
    page.wait_loaded(child["name"])

    # A child's way back leads to its collection, not the library.
    page.back_button("systemDetail.backTo", name="Emberfall").click()
    waits.wait_for(driver, lambda d: page.child_cards())
    page.back_button("systemDetail.backToLibrary").click()
    LibraryPage(driver, page.settings).wait_loaded()


def test_a_collections_shared_books_are_listed_under_its_systems(container) -> None:
    page = container("Emberfall")
    heading = waits.visible(page.driver, SystemDetailPage.SHARED_BOOKS)
    assert waits.safe_text(heading) == t("systemContainer.sharedBooks")
    page.set_grouped(False)
    waits.wait_for(page.driver, lambda d: page.book_titles() == ["Emberfall Atlas"])


def test_a_publisher_without_shared_books_has_no_shelf(container) -> None:
    page = container("Hollow Lantern Press")
    assert [c["name"] for c in page.child_cards()] == ["Glasshouse Rules", "Quiet Engines"]
    assert not page.has(SystemDetailPage.SHARED_BOOKS)


def test_finding_and_sorting_the_systems_of_a_collection(container) -> None:
    page = container("Emberfall")
    page.bar.set_order("desc")
    waits.wait_for(
        page.driver, lambda d: [c["name"] for c in page.child_cards()] == EDITIONS[::-1]
    )

    # The name search is in the filter dialog here; the page has no box of its own.
    modal = page.bar.open_filters()
    modal.search("2nd")
    waits.wait_for(page.driver, lambda d: [c["name"] for c in page.child_cards()] == EDITIONS[1:])
    modal.search("zzqx")
    waits.visible(page.driver, L.text("systemContainer.noMatch", tag="p"))
    modal.close()
    # Narrowing the systems leaves the shared books alone.
    assert page.has(SystemDetailPage.SHARED_BOOKS)


@pytest.fixture
def new_tag(api: ApiClient, destructive: None) -> Iterator[str]:
    tag = f"e2etag{uuid.uuid4().hex[:6]}"
    yield tag
    api.delete_tag(tag)


def test_tagging_the_editions_of_a_collection_together(
    container, api: ApiClient, by_name: dict[str, dict], new_tag: str
) -> None:
    page = container("Emberfall")
    bar = page.bar.enter_select_mode()
    grid = LibraryPage(page.driver, page.settings)
    for name in EDITIONS:
        grid.toggle_card(name)
    bar.wait_for_count(2)
    bar.add_tags(new_tag)
    bar.done()
    for name in EDITIONS:
        waits.wait_for(
            page.driver,
            lambda d, sid=by_name[name]["id"]: new_tag in grid.card_text(sid).casefold(),
            message=f"the tag never showed on {name}",
        )
        assert new_tag in api.get_system(by_name[name]["id"])["tags"]


def test_selecting_shared_books_ends_a_selection_of_systems(container) -> None:
    """The two lists have a Select button each, and one selection bar between them."""
    page = container("Emberfall")
    page.set_grouped(False)
    systems, books = page.driver.find_elements(*L.aria("common.select", tag="button"))
    systems.click()
    grid = LibraryPage(page.driver, page.settings)
    grid.toggle_card(EDITIONS[0])

    books.click()
    page.toggle_book("Emberfall Atlas")
    page.bulk_bar().wait_for_count(1)
    # The editions are links again: their selection was given up.
    assert not grid.is_selectable(EDITIONS[0])


@pytest.fixture
def no_pins(api: ApiClient, destructive: None) -> Iterator[None]:
    yield
    for pin in api.get("/pins", params={"collection": "systems"})["pins"]:
        api.delete(f"/pins/{pin['id']}")


def test_pinning_a_collection(container, no_pins: None) -> None:
    page = container("Hollow Lantern Press")
    page.set_pinned("Hollow Lantern Press", True)
    library = LibraryPage(page.driver, page.settings)
    library.open()
    library.wait_loaded()
    waits.wait_for(page.driver, lambda d: library.pinned() == ["Hollow Lantern Press"])


# --------------------------------------------------------------------------
# Special collections
# --------------------------------------------------------------------------


def test_the_one_page_collection_lists_its_games(container, by_name: dict[str, dict]) -> None:
    page = container("One-Page RPGs")
    assert [c["name"] for c in page.child_cards()] == ["Goose Parliament", "Three Ghosts One Coat"]


def test_the_system_agnostic_shelf_is_sorted_by_folder(container) -> None:
    """Its folders are categories named after themselves, and it is not a system to edit."""
    page = container("System Agnostic")
    assert page.section_counts() == {"Tables": 1, "Zines": 1}
    page.set_grouped(False)
    page.wait_for_book_count(2)
    assert set(page.book_titles()) == {"Doors and Dread", "One Hundred Rumours"}
    assert not page.has(SystemDetailPage.EDIT)


# --------------------------------------------------------------------------
# Who may do what
# --------------------------------------------------------------------------


def test_a_player_browses_a_collection_but_cannot_change_it(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user, by_name: dict[str, dict]
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = SystemDetailPage(driver, settings).open_system(by_name["Emberfall"]["id"])
    page.wait_loaded("Emberfall")
    assert [c["name"] for c in page.child_cards()] == EDITIONS
    assert page.pin_button("Emberfall")
    assert not page.has(L.title("systemEditor.uploadCover", tag="button"))
    assert not page.bar.has_select_mode()
