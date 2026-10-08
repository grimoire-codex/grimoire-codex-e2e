"""The library home page (/library).

Covers the special-collection chips, the system grid and its container
grouping, the shared sort/filter bar (sorting, filters, saved filters, view
modes), bulk selection, and the recently-opened strip.

Expected grid contents are derived from `/api/systems` — the API is the oracle
for *what* should be listed, while every assertion is made against what the
browser shows. Content-dependent tests skip on a library that lacks the shape
they need (no containers, fewer than two systems, …).
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.pages import BookReaderPage, LibraryPage, LoginPage

pytestmark = pytest.mark.library


# --------------------------------------------------------------------------
# What the grid should contain, mirrored from LibraryView.jsx
# --------------------------------------------------------------------------


def _visible(s: dict) -> bool:
    return s["book_count"] > 0 or bool(s.get("container_kind") and s.get("child_count"))


def _special(s: dict) -> bool:
    return bool(s.get("is_system_agnostic") or s.get("is_one_page"))


def _in_grid(s: dict, by_id: dict[str, dict], grouped: bool) -> bool:
    parent = by_id.get(s.get("parent_id") or "")
    if not _visible(s) or _special(s) or (parent and parent.get("is_one_page")):
        return False
    return not s.get("parent_id") if grouped else not s.get("container_kind")


@pytest.fixture(scope="module")
def systems(api: ApiClient) -> list[dict]:
    rows = api.list_systems(include_children=True)
    if not rows:
        pytest.skip("library has no game systems indexed")
    return rows


def expected_grid(systems: list[dict], grouped: bool = True) -> set[str]:
    by_id = {s["id"]: s for s in systems}
    return {s["id"] for s in systems if _in_grid(s, by_id, grouped)}


@pytest.fixture
def library(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> LibraryPage:
    page = LibraryPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


def _two_plain_systems(systems: list[dict]) -> list[dict]:
    """Two ordinary (selectable, top-level) systems, or skip."""
    plain = [
        s
        for s in systems
        if s["id"] in expected_grid(systems) and not s.get("container_kind")
    ]
    if len(plain) < 2:
        pytest.skip("need at least two ordinary game systems")
    return sorted(plain, key=lambda s: s["name"])[:2]


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------


def test_library_route_renders(library: LibraryPage) -> None:
    assert library.current_path.startswith("/library")


def test_sidebar_navigation(library: LibraryPage) -> None:
    """Each primary nav destination routes without dropping the app shell."""
    for route in ("/maps", "/tokens", "/audio", "/models", "/search", "/library"):
        if not library.has(library.nav_locator(route)):
            continue  # destination hidden by instance settings (hide_maps, etc.)
        library.goto_via_nav(route)
        library.wait_for_app_shell()


def test_special_collections_are_chips_not_grid_cards(
    library: LibraryPage, systems: list[dict]
) -> None:
    special = {s["id"] for s in systems if _visible(s) and _special(s)}
    if not special:
        pytest.skip("library has no system-agnostic or one-page collection")

    assert set(library.special_chip_ids()) == special
    assert not special & set(library.grid_ids())


def test_grid_lists_every_top_level_system(library: LibraryPage, systems: list[dict]) -> None:
    expected = expected_grid(systems, grouped=True)
    if not expected:
        pytest.skip("library has no regular game systems")

    assert set(library.grid_ids()) == expected
    assert library.has_subtitle("library.subtitle", count=len(expected))


def test_opening_a_special_collection(library: LibraryPage, systems: list[dict]) -> None:
    chips = library.special_chip_ids()
    if not chips:
        pytest.skip("library has no special collections")
    library.open_system(chips[0])
    library.wait_for_app_shell()
    assert library.current_path == f"/library/system/{chips[0]}"


def test_opening_a_system_card(library: LibraryPage, systems: list[dict]) -> None:
    target = _two_plain_systems(systems)[0]
    library.open_system(target["id"])
    assert library.current_path == f"/library/system/{target['id']}"


# --------------------------------------------------------------------------
# Container grouping
# --------------------------------------------------------------------------


def test_flattening_swaps_containers_for_their_children(
    library: LibraryPage, systems: list[dict]
) -> None:
    if not library.has_group_toggle():
        pytest.skip("library has no container folders to flatten")
    grouped, flat = expected_grid(systems, True), expected_grid(systems, False)
    containers = {s["id"] for s in systems if s.get("container_kind") and s["id"] in grouped}

    assert library.is_grouped()
    assert containers <= set(library.grid_ids())

    library.set_grouped(False)
    library.wait_for_grid(lambda ids: set(ids) == flat, "flattened grid never matched")
    assert not containers & set(library.grid_ids())

    library.set_grouped(True)
    library.wait_for_grid(lambda ids: set(ids) == grouped, "regrouped grid never matched")


def test_grouping_preference_survives_a_reload(library: LibraryPage, systems: list[dict]) -> None:
    if not library.has_group_toggle():
        pytest.skip("library has no container folders to flatten")
    library.set_grouped(False)
    library.driver.refresh()
    library.wait_loaded()
    assert not library.is_grouped()
    assert set(library.grid_ids()) == expected_grid(systems, grouped=False)


# --------------------------------------------------------------------------
# Sorting
# --------------------------------------------------------------------------


def test_sort_by_name_in_both_directions(library: LibraryPage) -> None:
    library.bar.sort_by("name")
    library.bar.set_order("asc")
    ascending = library.grid_names()
    if len(ascending) < 2:
        pytest.skip("need at least two systems to sort")
    assert ascending[0].casefold() <= ascending[-1].casefold()

    library.bar.set_order("desc")
    library.wait_for_grid(lambda ids: library.grid_names() == list(reversed(ascending)))


def test_sort_by_book_count_puts_the_largest_first(
    library: LibraryPage, systems: list[dict]
) -> None:
    # Flattened, so every card is a real system with its own book count
    # rather than a container whose count is its children's.
    if library.has_group_toggle():
        library.set_grouped(False)
    counts = {s["id"]: s["book_count"] for s in systems}

    library.bar.sort_by("book_count")
    library.bar.set_order("desc")
    library.wait_for_grid(
        lambda ids: [counts[i] for i in ids] == sorted((counts[i] for i in ids), reverse=True),
        "grid was not in descending book-count order",
    )


# --------------------------------------------------------------------------
# Filters
# --------------------------------------------------------------------------


@pytest.fixture
def genre_on_one_system(
    api: ApiClient, systems: list[dict], destructive: None
) -> Iterator[tuple[dict, str]]:
    """Give one system a unique genre for the duration of a test.

    The mirrored library carries files but no curated metadata, so a filter
    test has to create the value it filters on — and put things back after.
    """
    target = _two_plain_systems(systems)[0]
    genre = f"E2E Genre {uuid.uuid4().hex[:6]}"
    original = api.get_system(target["id"]).get("genres") or []
    api.update_system(target["id"], genres=[*original, genre])
    try:
        yield target, genre
    finally:
        api.update_system(target["id"], genres=original)


def test_genre_filter_narrows_the_grid_and_clears(
    genre_on_one_system: tuple[dict, str],
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    systems: list[dict],
) -> None:
    target, genre = genre_on_one_system
    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()
    total = len(library.grid_ids())

    modal = library.bar.open_filters()
    assert genre in modal.options("sortFilter.filterGenre")
    modal.select("sortFilter.filterGenre", genre)
    modal.close()

    library.wait_for_grid(lambda ids: ids == [target["id"]], "genre filter did not narrow grid")
    assert library.bar.active_filter_count() == 1
    assert library.has_subtitle("library.subtitleFiltered", count=1, total=total)

    library.bar.clear_filters()
    library.wait_for_grid(lambda ids: len(ids) == total, "clearing filters did not restore grid")
    assert library.bar.active_filter_count() == 0


@pytest.fixture
def favorite_system(api: ApiClient, systems: list[dict], destructive: None) -> Iterator[dict]:
    target = _two_plain_systems(systems)[1]
    api.add_favorite("system", target["id"])
    try:
        yield target
    finally:
        api.remove_favorite("system", target["id"])


def test_favorites_only_filter(
    favorite_system: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()

    modal = library.bar.open_filters()
    modal.set_toggle("sortFilter.filterFavorites", True)
    modal.close()

    library.wait_for_grid(
        lambda ids: ids == [favorite_system["id"]], "favorites filter did not narrow grid"
    )


# --------------------------------------------------------------------------
# Saved filters
# --------------------------------------------------------------------------


@pytest.fixture
def preset_name(api: ApiClient, destructive: None) -> Iterator[str]:
    name = f"e2e preset {uuid.uuid4().hex[:6]}"
    yield name
    for preset in api.list_saved_filters("systems"):
        if preset.get("name") == name:
            api.delete_saved_filter(preset["id"])


def test_saved_filter_save_apply_delete(library: LibraryPage, preset_name: str) -> None:
    library.bar.sort_by("book_count")
    library.bar.set_order("desc")
    library.bar.open_filters().save_preset(preset_name)

    # Move away from the saved state so applying it is observable.
    library.bar.sort_by("name")
    library.bar.set_order("asc")

    library.bar.toggle_saved_menu()
    waits.wait_for(library.driver, lambda d: preset_name in library.bar.saved_names())
    library.bar.apply_saved(preset_name)
    waits.wait_for(
        library.driver,
        lambda d: library.bar.sort_value() == "book_count" and library.bar.order() == "desc",
        message="applying the preset did not restore its sort",
    )

    library.bar.toggle_saved_menu()
    library.bar.delete_saved(preset_name)


# --------------------------------------------------------------------------
# View modes
# --------------------------------------------------------------------------


def test_view_mode_cycles_card_compact_list(library: LibraryPage) -> None:
    count = len(library.grid_ids())
    assert library.bar.view_mode() == "card"
    for expected in ("compact", "list", "card"):
        assert library.bar.cycle_view_mode() == expected
        # Every layout still shows every system.
        assert len(library.grid_ids()) == count


# --------------------------------------------------------------------------
# Bulk selection
# --------------------------------------------------------------------------


def test_bulk_selection_counts_and_exits(library: LibraryPage, systems: list[dict]) -> None:
    first, second = _two_plain_systems(systems)
    bar = library.bar.enter_select_mode()
    bar.wait_for_count(0)

    library.toggle_card(first["name"])
    bar.wait_for_count(1)
    library.toggle_card(second["name"])
    bar.wait_for_count(2)
    library.toggle_card(first["name"])
    bar.wait_for_count(1)

    bar.done()
    # Out of select mode the cards are links again.
    assert library.is_link(first["id"])


def test_containers_stay_links_in_select_mode(library: LibraryPage, systems: list[dict]) -> None:
    containers = [
        s for s in systems if s.get("container_kind") and s["id"] in expected_grid(systems)
    ]
    if not containers:
        pytest.skip("library has no container cards")
    plain = _two_plain_systems(systems)[0]

    library.bar.enter_select_mode()
    assert library.is_link(containers[0]["id"])
    assert not library.is_link(plain["id"])
    library.bar.exit_select_mode()


@pytest.fixture
def new_tag(api: ApiClient, destructive: None) -> Iterator[str]:
    """A unique tag name, deleted from the vocabulary afterwards.

    Deleting the tag also strips it from everything it was applied to, so no
    per-item cleanup is needed.
    """
    tag = f"e2etag{uuid.uuid4().hex[:6]}"
    yield tag
    api.delete_tag(tag)


def test_bulk_tagging_adds_a_tag_to_each_selected_card(
    library: LibraryPage, systems: list[dict], new_tag: str
) -> None:
    tag = new_tag
    targets = _two_plain_systems(systems)
    bar = library.bar.enter_select_mode()
    for system in targets:
        library.toggle_card(system["name"])
    bar.wait_for_count(len(targets))

    bar.add_tags(tag)
    bar.done()
    for system in targets:
        waits.wait_for(
            library.driver,
            lambda d, sid=system["id"]: tag in library.card_text(sid).casefold(),
            message=f"tag never appeared on {system['name']}",
        )


def test_bulk_edit_opens_for_the_selection(library: LibraryPage, systems: list[dict]) -> None:
    first, second = _two_plain_systems(systems)
    bar = library.bar.enter_select_mode()
    library.toggle_card(first["name"])
    library.toggle_card(second["name"])
    bar.wait_for_count(2)

    bar.open_bulk_edit()
    dialog = library.wait_for_dialog_titled("bulkEdit.title", count=2)
    dialog.find_element(*LibraryPage.CLOSE).click()
    waits.gone(library.driver, LibraryPage.DIALOG)


def test_player_cannot_enter_select_mode(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()
    assert not library.bar.has_select_mode()


# --------------------------------------------------------------------------
# Recently opened
# --------------------------------------------------------------------------


def test_opened_book_appears_in_recent_and_can_be_removed(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    book = next(
        (b for b in api.list_books(limit=200) if b.get("mime_type") == "application/pdf"), None
    )
    if book is None:
        pytest.skip("library has no PDF books")

    reader = BookReaderPage(driver, settings)
    reader.open_book(book["id"])
    reader.wait_for_page_render()

    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()
    assert library.has_recent()
    assert book["title"] in library.recent_titles()

    library.toggle_recent()
    assert not library.recent_expanded()
    assert book["title"] not in library.recent_titles()
    library.toggle_recent()
    assert book["title"] in library.recent_titles()

    library.remove_recent(book["title"])
    waits.wait_for(driver, lambda d: book["title"] not in library.recent_titles())
