"""The library home page (/library).

Covers the special-collection chips, the system grid and its container
grouping, finding a system by name, the shared sort/filter bar (sorting,
filters and their address, saved filters and defaults), view modes, favoriting
from a card, pins, the letter rail, bulk selection, tagging and editing, the
grid following a scan while it is open, the recently-opened strip, and what a
player and a guest may see.

Expected grid contents are derived from `/api/systems` — the API is the oracle
for *what* should be listed, while every assertion is made against what the
browser shows. The armory, which is the same page over the wargames, has its
own module.
"""
from __future__ import annotations

import uuid
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, admin_client, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import (
    expected_grid,
    is_special,
    is_visible,
    scan,
    temporary_system,
    unique,
    write_books,
)
from grimoire_e2e.pages import BookReaderPage, LibraryPage, LoginPage, SystemDetailPage
from grimoire_e2e.pages.bulk_edit import SystemBulkEditDialog
from grimoire_e2e.server import GrimoireServer
from grimoire_e2e.session import authenticate, clear_session

pytestmark = pytest.mark.library


@pytest.fixture(scope="module")
def systems(api: ApiClient) -> list[dict]:
    """Everything the library should show; the wargames belong to the armory."""
    rows = api.get("/systems", params={"include_children": "true", "game_type": "ttrpg"})
    assert rows, "the mock library has no game systems"
    return rows


def _open(driver: WebDriver, settings: Settings) -> LibraryPage:
    page = LibraryPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


@pytest.fixture
def library(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> LibraryPage:
    return _open(driver, settings)


def _two_plain_systems(systems: list[dict]) -> list[dict]:
    """Two ordinary (selectable, top-level) systems."""
    plain = [
        s for s in systems if s["id"] in expected_grid(systems) and not s.get("container_kind")
    ]
    return sorted(plain, key=lambda s: s["name"])[:2]


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------


def test_sidebar_navigation(library: LibraryPage) -> None:
    """Each primary nav destination routes without dropping the app shell."""
    for route in ("/armory", "/maps", "/tokens", "/audio", "/models", "/search", "/library"):
        library.goto_via_nav(route)
        library.wait_for_app_shell()


def test_special_collections_are_chips_not_grid_cards(
    library: LibraryPage, systems: list[dict]
) -> None:
    special = {s["id"] for s in systems if is_visible(s) and is_special(s)}
    assert set(library.special_chip_ids()) == special
    assert not special & set(library.grid_ids())


def test_grid_lists_every_top_level_system(library: LibraryPage, systems: list[dict]) -> None:
    expected = expected_grid(systems)
    assert set(library.grid_ids()) == expected
    assert library.has_subtitle("subtitle", count=len(expected))


def test_a_card_says_what_kind_of_thing_it_is_and_how_much_it_holds(
    library: LibraryPage, systems: list[dict]
) -> None:
    by_name = {s["name"]: s for s in systems}
    publisher = by_name["Hollow Lantern Press"]
    system = by_name["Tidewrack"]

    assert library.card_label(publisher["id"]) == ", ".join(
        (
            t("systemContainer.publisherBadge"),
            publisher["name"],
            t("systemContainer.count", count=publisher["child_count"]),
        )
    )
    books = t("library.bookCount", count=system["book_count"])
    assert library.card_label(system["id"]) == f"{system['name']}, {books}"
    assert books in library.card_text(system["id"])


def test_opening_a_special_collection(library: LibraryPage) -> None:
    chip = library.special_chip_ids()[0]
    library.open_system(chip)
    library.wait_for_app_shell()
    assert library.current_path == f"/library/system/{chip}"


def test_opening_a_system_card(library: LibraryPage, systems: list[dict]) -> None:
    target = _two_plain_systems(systems)[0]
    library.open_system(target["id"])
    SystemDetailPage(library.driver, library.settings).wait_loaded(target["name"])


# --------------------------------------------------------------------------
# Container grouping
# --------------------------------------------------------------------------


def test_flattening_swaps_containers_for_their_children(
    library: LibraryPage, systems: list[dict]
) -> None:
    grouped, flat = expected_grid(systems, True), expected_grid(systems, False)
    by_name = {s["name"]: s["id"] for s in systems}
    assert library.is_grouped()
    assert by_name["Glasshouse Rules"] not in library.grid_ids()

    library.set_grouped(False)
    library.wait_for_grid(lambda ids: set(ids) == flat, "flattened grid never matched")
    shown = library.grid_ids()
    assert by_name["Glasshouse Rules"] in shown and by_name["Hollow Lantern Press"] not in shown
    # Emberfall keeps its card: its shared shelf belongs to neither edition.
    assert by_name["Emberfall"] in shown and by_name["Emberfall 1st Edition"] in shown

    library.set_grouped(True)
    library.wait_for_grid(lambda ids: set(ids) == grouped, "regrouped grid never matched")


def test_grouping_preference_survives_a_reload(library: LibraryPage, systems: list[dict]) -> None:
    library.set_grouped(False)
    library.driver.refresh()
    library.wait_loaded()
    assert not library.is_grouped()
    assert set(library.grid_ids()) == expected_grid(systems, grouped=False)


# --------------------------------------------------------------------------
# Finding a system by name
# --------------------------------------------------------------------------


def test_finding_a_system_by_name(library: LibraryPage, systems: list[dict]) -> None:
    total = len(expected_grid(systems))
    target = next(s for s in systems if s["name"] == "Moth & Marrow")

    # "/" jumps to the box from anywhere on the page.
    library.press_slash()
    assert library.search_has_focus()
    library.search("marrow")
    library.wait_for_grid(lambda ids: ids == [target["id"]], "the search did not narrow the grid")
    assert library.has_subtitle("subtitleFiltered", count=1, total=total)

    library.clear_search()
    library.wait_for_grid(lambda ids: len(ids) == total)


def test_a_name_nothing_matches_leaves_an_empty_grid(
    library: LibraryPage, systems: list[dict]
) -> None:
    library.search("zzqx-no-such-system")
    library.wait_for_grid(lambda ids: ids == [])
    assert library.has_subtitle("subtitleFiltered", count=0, total=len(expected_grid(systems)))


# --------------------------------------------------------------------------
# Sorting
# --------------------------------------------------------------------------


def test_sort_by_name_in_both_directions(library: LibraryPage) -> None:
    library.bar.sort_by("name")
    library.bar.set_order("asc")
    ascending = library.grid_names()
    assert ascending == sorted(ascending, key=str.casefold)

    library.bar.set_order("desc")
    library.wait_for_grid(lambda ids: library.grid_names() == list(reversed(ascending)))


def test_sort_by_book_count_puts_the_largest_first(
    library: LibraryPage, systems: list[dict]
) -> None:
    # Flattened, so a card ranks by its own books rather than by those of the
    # whole collection it stands for.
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
    """Give one system a unique genre for the duration of a test."""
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
) -> None:
    target, genre = genre_on_one_system
    library = _open(driver, settings)
    total = len(library.grid_ids())

    modal = library.bar.open_filters()
    assert genre in modal.options("sortFilter.filterGenre")
    modal.select("sortFilter.filterGenre", genre)
    modal.close()

    library.wait_for_grid(lambda ids: ids == [target["id"]], "genre filter did not narrow grid")
    assert library.bar.active_filter_count() == 1
    assert library.has_subtitle("subtitleFiltered", count=1, total=total)

    # The view lives in the address, so a filtered library can be shared.
    address = driver.current_url
    driver.get(settings.url("/favorites"))
    # Leaving a page before its session has resumed signs the browser out.
    library.wait_for_app_shell()
    driver.get(address)
    library.wait_loaded()
    assert library.grid_ids() == [target["id"]]

    library.bar.clear_filters()
    library.wait_for_grid(lambda ids: len(ids) == total, "clearing filters did not restore grid")
    assert library.bar.active_filter_count() == 0


def test_explicit_filter_shows_only_or_none_of_the_explicit_systems(
    library: LibraryPage, systems: list[dict]
) -> None:
    explicit = next(s for s in systems if s["name"] == "Velvet Thorns")
    assert "18+" in library.card_text(explicit["id"])

    modal = library.bar.open_filters()
    modal.select("sortFilter.filterExplicit", "true")
    library.wait_for_grid(lambda ids: ids == [explicit["id"]])
    modal.select("sortFilter.filterExplicit", "false")
    library.wait_for_grid(lambda ids: set(ids) == expected_grid(systems) - {explicit["id"]})
    modal.close()


def test_favoriting_from_a_card_and_filtering_to_favorites(
    library: LibraryPage, systems: list[dict], api: ApiClient, destructive: None
) -> None:
    target = _two_plain_systems(systems)[1]
    modal = library.bar.open_filters()
    modal.set_toggle("sortFilter.filterFavorites", True)
    modal.close()
    # Nothing is a favorite yet, and the page says so rather than going blank.
    waits.wait_for(library.driver, lambda d: library.has_text(t("favorites.noFavoritesInView")))
    library.bar.clear_filters()

    try:
        library.toggle_favorite(target["id"])
        modal = library.bar.open_filters()
        modal.set_toggle("sortFilter.filterFavorites", True)
        modal.close()
        library.wait_for_grid(
            lambda ids: ids == [target["id"]], "favorites filter did not narrow grid"
        )
    finally:
        api.remove_favorite("system", target["id"])


# --------------------------------------------------------------------------
# Saved filters
# --------------------------------------------------------------------------


@pytest.fixture
def preset_name(api: ApiClient, destructive: None) -> Iterator[str]:
    name = unique("preset")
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


def test_a_default_filter_opens_the_library_that_way_on_a_new_visit(
    library: LibraryPage,
    preset_name: str,
    driver: WebDriver,
    settings: Settings,
    admin_credentials: tuple[str, str],
) -> None:
    library.bar.sort_by("page_count")
    library.bar.open_filters().save_preset(preset_name, as_default=True)
    waits.wait_for(
        driver,
        lambda d: any(p["name"] == preset_name for p in _presets(settings)),
        message="the preset was never saved",
    )

    # A new visit: nothing this browser remembered about the page is left.
    clear_session(driver, settings)
    authenticate(driver, settings, admin_credentials, landing="/library")
    library.wait_loaded()
    waits.wait_for(
        driver,
        lambda d: library.bar.sort_value() == "page_count",
        message="the default preset was not applied",
    )


def _presets(settings: Settings) -> list[dict]:
    return admin_client(settings).list_saved_filters("systems")


# --------------------------------------------------------------------------
# View modes
# --------------------------------------------------------------------------


def test_view_mode_cycles_card_compact_list(library: LibraryPage) -> None:
    count = len(library.grid_ids())
    assert library.bar.view_mode() == "card"
    for expected in ("compact", "list", "card"):
        assert library.bar.cycle_view_mode() == expected
        # Every layout still shows every system.
        library.wait_for_grid(lambda ids: len(ids) == count)


# --------------------------------------------------------------------------
# Pins and the letter rail
# --------------------------------------------------------------------------


@pytest.fixture
def no_pins(api: ApiClient, destructive: None) -> Iterator[None]:
    yield
    for pin in api.get("/pins", params={"collection": "systems"})["pins"]:
        api.delete(f"/pins/{pin['id']}")


def test_a_pinned_system_sits_at_the_top_of_the_library(
    library: LibraryPage, systems: list[dict], no_pins: None
) -> None:
    target = _two_plain_systems(systems)[0]
    assert library.pinned() == []

    library.open_system(target["id"])
    page = SystemDetailPage(library.driver, library.settings)
    page.wait_loaded(target["name"])
    page.set_pinned(target["name"], True)

    library.open()
    library.wait_loaded()
    waits.wait_for(library.driver, lambda d: library.pinned() == [target["name"]])
    library.open_pinned(target["name"])
    page.wait_loaded(target["name"])

    library.open()
    library.wait_loaded()
    waits.wait_for(library.driver, lambda d: library.pinned())
    library.unpin(target["name"])
    library.driver.refresh()
    library.wait_loaded()
    assert library.pinned() == []


def test_the_letter_rail_jumps_through_a_long_library(
    launch: Callable[..., GrimoireServer], driver: WebDriver
) -> None:
    """The rail is only offered once there are enough systems to need it."""
    server = launch()
    client = server.admin()
    client.wait_for_scan()
    names = [f"{letter}orridor {n}" for letter in "ABCDEFGHIJ" for n in range(1, 7)]
    for name in names:
        write_books(server, f"books/{name}", {"Core/Rules.txt": name})
    scan(client)

    settings = server.settings()
    authenticate(driver, settings, _admin(settings), landing="/library")
    library = LibraryPage(driver, settings)
    library.wait_loaded()
    rail = waits.visible(driver, L.aria("thumbIndex.jumpSystems", tag="nav"))
    last = "Jorridor 6"
    assert last not in library.grid_names(), "the grid is too short for a jump to show"

    rail.find_element(By.XPATH, ".//a[normalize-space(.)='J']").click()
    waits.wait_for(
        driver,
        lambda d: last in library.grid_names(),
        message="the rail did not bring the J systems into view",
    )
    assert rail.find_element(By.XPATH, ".//a[normalize-space(.)='J']").get_attribute(
        "aria-current"
    )


def _admin(settings: Settings) -> tuple[str, str]:
    return settings.admin_username, settings.admin_password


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
    container = next(s for s in systems if s["name"] == "Emberfall")
    plain = _two_plain_systems(systems)[0]

    library.bar.enter_select_mode()
    assert library.is_link(container["id"])
    assert not library.is_selectable(container["name"])
    assert library.is_selectable(plain["name"]) and not library.is_link(plain["id"])
    library.bar.exit_select_mode()


def test_shift_click_selects_the_run_between_two_cards(
    library: LibraryPage, systems: list[dict]
) -> None:
    plain = sorted(
        (
            s["name"]
            for s in systems
            if s["id"] in expected_grid(systems) and not s.get("container_kind")
        ),
        key=str.casefold,
    )
    library.bar.sort_by("name")
    library.bar.set_order("asc")
    bar = library.bar.enter_select_mode()
    library.toggle_card(plain[0])
    library.shift_click_card(plain[-1])
    # The collections between them are not part of a selection.
    bar.wait_for_count(len(plain))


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
    targets = _two_plain_systems(systems)
    bar = library.bar.enter_select_mode()
    for system in targets:
        library.toggle_card(system["name"])
    bar.wait_for_count(len(targets))

    bar.add_tags(new_tag)
    bar.done()
    for system in targets:
        waits.wait_for(
            library.driver,
            lambda d, sid=system["id"]: new_tag in library.card_text(sid).casefold(),
            message=f"tag never appeared on {system['name']}",
        )


@pytest.fixture
def restored_pair(
    api: ApiClient, systems: list[dict], destructive: None
) -> Iterator[list[dict]]:
    """Two systems whose edition, license and year are put back afterwards."""
    pair = _two_plain_systems(systems)
    before = {s["id"]: api.get_system(s["id"]) for s in pair}
    try:
        yield pair
    finally:
        for system_id, original in before.items():
            api.update_system(
                system_id,
                edition=original.get("edition") or "",
                license=original.get("license") or "",
                year=original.get("year"),
            )


def _open_bulk_edit(library: LibraryPage, pair: list[dict]) -> SystemBulkEditDialog:
    bar = library.bar.enter_select_mode()
    for system in pair:
        library.toggle_card(system["name"])
    bar.wait_for_count(len(pair))
    bar.open_bulk_edit()
    return SystemBulkEditDialog(library.driver)


def test_bulk_edit_steps_through_the_selection_and_applies_one_value_to_all(
    library: LibraryPage, restored_pair: list[dict], api: ApiClient
) -> None:
    first, second = restored_pair
    dialog = _open_bulk_edit(library, restored_pair)
    dialog.wait_showing(first["name"])
    dialog.set_field("edition", "First of two")
    dialog.next()
    dialog.wait_showing(second["name"])
    dialog.set_field("edition", "Second of two")

    # One value for the whole selection: only the ticked field goes across.
    dialog.set_field("license", "E2E Shared License")
    dialog.apply_to_all(2, "systemEditor.license")
    dialog.save()

    saved = [api.get_system(s["id"]) for s in restored_pair]
    assert [s["edition"] for s in saved] == ["First of two", "Second of two"]
    assert [s["license"] for s in saved] == ["E2E Shared License"] * 2


def test_closing_bulk_edit_with_unsaved_changes_asks_first(
    library: LibraryPage, restored_pair: list[dict], api: ApiClient
) -> None:
    first, _ = restored_pair
    before = api.get_system(first["id"]).get("edition")
    dialog = _open_bulk_edit(library, restored_pair)
    dialog.wait_showing(first["name"])
    dialog.set_field("edition", "Never saved")

    dialog.request_close()
    dialog.keep_editing()
    assert dialog.field_value("edition") == "Never saved"
    dialog.request_close()
    dialog.discard()
    assert api.get_system(first["id"]).get("edition") == before


# --------------------------------------------------------------------------
# A library that changes while it is open
# --------------------------------------------------------------------------


def test_new_systems_appear_in_an_open_library(
    library: LibraryPage, api: ApiClient, managed_server: GrimoireServer, destructive: None
) -> None:
    name = unique("Arrival")
    with temporary_system(api, managed_server, name):
        # Nobody touches the page: the scan's end is pushed to it.
        library.wait_for_grid(
            lambda ids: name in library.grid_names(), "the new system never appeared"
        )
        assert library.has_subtitle("subtitle", count=len(library.grid_ids()))


def test_an_open_system_page_offers_the_books_a_scan_found(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    managed_server: GrimoireServer,
    destructive: None,
) -> None:
    name = unique("Growing")
    with temporary_system(api, managed_server, name) as system:
        page = SystemDetailPage(driver, settings).open_system(system["id"])
        page.wait_loaded(name)
        page.set_grouped(False)
        page.wait_for_book_count(1)

        write_books(managed_server, f"books/{name}", {"Core/Sequel.txt": "A second book."})
        scan(api)
        # The shelf does not move under the reader until they ask for it.
        waits.visible(driver, SystemDetailPage.SHOW_CHANGES)
        assert page.book_titles() == ["Primer"]
        page.click(SystemDetailPage.SHOW_CHANGES)
        page.wait_for_book_count(2)
        assert sorted(page.book_titles()) == ["Primer", "Sequel"]
        waits.gone(driver, SystemDetailPage.SHOW_CHANGES)


# --------------------------------------------------------------------------
# Recently opened
# --------------------------------------------------------------------------


@pytest.fixture
def read_book(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> dict:
    """A book this browser has just had open."""
    book = next(b for b in api.list_books(limit=500) if b["title"] == "Tidewrack Core Rules")
    reader = BookReaderPage(driver, settings)
    reader.open_book(book["id"])
    reader.wait_for_page_render()
    return book


def test_opened_book_appears_in_recent_and_can_be_removed(
    read_book: dict, driver: WebDriver, settings: Settings
) -> None:
    title = read_book["title"]
    library = _open(driver, settings)
    assert title in library.recent_titles()

    library.toggle_recent()
    assert not library.recent_expanded()
    assert title not in library.recent_titles()
    # Folded away stays folded away.
    driver.refresh()
    library.wait_loaded()
    assert not library.recent_expanded()
    library.toggle_recent()
    assert title in library.recent_titles()

    library.remove_recent(title)
    waits.wait_for(driver, lambda d: title not in library.recent_titles())


def test_a_recent_book_opens_the_reader(
    read_book: dict, driver: WebDriver, settings: Settings
) -> None:
    library = _open(driver, settings)
    library.open_recent(read_book["title"])
    assert library.current_path.startswith(f"/library/book/{read_book['id']}")


# --------------------------------------------------------------------------
# Who may see and do what
# --------------------------------------------------------------------------


def test_player_browses_but_cannot_select(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user, systems: list[dict]
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    library = _open(driver, settings)
    assert set(library.grid_ids()) == expected_grid(systems)
    assert not library.bar.has_select_mode()


def test_explicit_systems_are_hidden_from_an_account_that_may_not_see_them(
    driver: WebDriver,
    settings: Settings,
    temp_user: dict,
    as_user,
    api: ApiClient,
    systems: list[dict],
) -> None:
    explicit = next(s for s in systems if s["name"] == "Velvet Thorns")
    api.patch(f"/users/{temp_user['id']}", json={"allow_explicit": False})
    as_user(temp_user["username"], temp_user["password"])
    library = _open(driver, settings)
    assert set(library.grid_ids()) == expected_grid(systems) - {explicit["id"]}

    # Its own address is no way round that.
    SystemDetailPage(driver, settings).open_system(explicit["id"])
    waits.visible(driver, L.text("common.notFound", tag="p"))


def test_a_library_with_nothing_in_it_says_so(
    launch: Callable[..., GrimoireServer], driver: WebDriver
) -> None:
    server = launch(empty=True)
    settings = server.settings()
    admin_client(settings).wait_for_scan()
    authenticate(driver, settings, _admin(settings), landing="/library")
    library = LibraryPage(driver, settings)
    library.wait_loaded()
    assert library.has_subtitle("subtitle", count=0)
    assert library.grid_ids() == []
    assert not library.has(LibraryPage.SORT_FILTER_BAR)

