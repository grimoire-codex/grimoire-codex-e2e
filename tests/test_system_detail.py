"""An ordinary game system's page (/library/system/:id).

Covers navigation back out, category shelves with their folders and collapse
state, the flat list and its paging, sorting, filters and saved filters, search
within the system, favorites, per-book actions, the download dialog, rescanning
one system, showing a book on another system's shelf, and bulk selection,
tagging and editing of books, with what a player and a GM may do.

Collections of systems, the metadata editor and the compendium tab have modules
of their own. The tests use named systems from the mock library: Tidewrack,
which has a shelf in every category, and Starfall Reaches, which has more books
than one page of the shelf.
"""
from __future__ import annotations

import re
import uuid
from typing import Iterator

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import remove_folder, temporary_system, unique, write_books
from grimoire_e2e.pages import LibraryPage, LoginPage
from grimoire_e2e.pages.book_links import BookLinksSection
from grimoire_e2e.pages.bulk_edit import BookBulkEditDialog
from grimoire_e2e.pages.system_detail import SystemDetailPage
from grimoire_e2e.server import GrimoireServer

pytestmark = pytest.mark.system


def _system(api: ApiClient, name: str) -> dict:
    """A mock system by name, with its books."""
    system = next(s for s in api.list_systems(include_children=True) if s["name"] == name)
    books = api.list_books(system_id=system["id"], limit=500)
    return {**system, "books": books}


@pytest.fixture(scope="module")
def shelf_system(api: ApiClient) -> dict:
    return _system(api, "Tidewrack")


@pytest.fixture(scope="module")
def big_system(api: ApiClient) -> dict:
    """A system with more books than the shelf's first page (60)."""
    return _system(api, "Starfall Reaches")


def _open(driver: WebDriver, settings: Settings, system: dict) -> SystemDetailPage:
    page = SystemDetailPage(driver, settings).open_system(system["id"])
    page.wait_loaded(system["name"])
    return page


@pytest.fixture
def shelf(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, shelf_system: dict
) -> SystemDetailPage:
    return _open(driver, settings, shelf_system)


def _book(system: dict, title: str) -> dict:
    return next(b for b in system["books"] if b["title"] == title)


@pytest.fixture(scope="module")
def core_book(shelf_system: dict) -> dict:
    return _book(shelf_system, "Tidewrack Core Rules")


# --------------------------------------------------------------------------
# Navigation
# --------------------------------------------------------------------------


def test_top_level_system_backs_out_to_the_library(
    shelf: SystemDetailPage, shelf_system: dict
) -> None:
    assert shelf_system["name"] in shelf.heading()
    shelf.back_button("systemDetail.backToLibrary").click()
    LibraryPage(shelf.driver, shelf.settings).wait_loaded()
    assert shelf.current_path == "/library"


# --------------------------------------------------------------------------
# Shelves
# --------------------------------------------------------------------------


def test_grouped_shelf_has_a_section_per_category_adding_up(
    shelf: SystemDetailPage, shelf_system: dict
) -> None:
    assert shelf.is_grouped()
    counts = shelf.section_counts()
    categories = {b["category"] for b in shelf_system["books"]}
    assert len(counts) == len(categories)
    assert sum(counts.values()) == shelf_system["book_count"]


def test_collapsing_sections_individually_and_all_at_once(shelf: SystemDetailPage) -> None:
    sections = shelf.sections()
    first_label = re.sub(r"\(\d+\)\s*$", "", waits.safe_text(sections[0])).strip()

    if not shelf.is_expanded(sections[0]):
        sections[0].click()
    sections[0].click()
    waits.wait_for(shelf.driver, lambda d: not shelf.is_expanded(shelf.section(first_label)))

    shelf.driver.find_element(*SystemDetailPage.EXPAND_ALL).click()
    waits.wait_for(shelf.driver, lambda d: all(shelf.is_expanded(s) for s in shelf.sections()))

    shelf.driver.find_element(*SystemDetailPage.COLLAPSE_ALL).click()
    waits.wait_for(shelf.driver, lambda d: not any(shelf.is_expanded(s) for s in shelf.sections()))
    assert not shelf.book_ids(), "collapsed sections still showed books"

    # What was folded stays folded on the next visit.
    shelf.section(first_label).click()
    waits.wait_for(shelf.driver, lambda d: shelf.is_expanded(shelf.section(first_label)))
    shelf.driver.refresh()
    shelf.wait_loaded("Tidewrack")
    waits.wait_for(shelf.driver, lambda d: shelf.sections())
    assert [shelf.is_expanded(s) for s in shelf.sections()].count(True) == 1
    assert shelf.is_expanded(shelf.section(first_label))


def test_a_folder_inside_a_category_is_a_group_of_its_own(shelf: SystemDetailPage) -> None:
    """Adventures/The Long Descent holds two books, shown under the folder's name."""
    adventures = shelf.section(t("categories.adventure"))
    if not shelf.is_expanded(adventures):
        adventures.click()
    folder = shelf.folder("The Long Descent")
    assert waits.safe_text(folder).endswith("(2)")
    if shelf.is_expanded(folder):
        folder.click()
    waits.wait_for(shelf.driver, lambda d: "Part One" not in shelf.book_titles())
    assert "Nine Fathoms" in shelf.book_titles()
    shelf.folder("The Long Descent").click()
    waits.wait_for(
        shelf.driver, lambda d: {"Part One", "Part Two"} <= set(shelf.book_titles())
    )


def test_ungrouped_shelf_lists_every_book_once(shelf: SystemDetailPage, shelf_system: dict) -> None:
    shelf.set_grouped(False)
    waits.wait_for(shelf.driver, lambda d: not shelf.sections())
    shelf.wait_for_book_count(shelf_system["book_count"])
    assert sorted(shelf.book_ids()) == sorted(b["id"] for b in shelf_system["books"])


def test_flat_list_loads_more_on_scroll(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, big_system: dict
) -> None:
    page = _open(driver, settings, big_system)
    page.set_grouped(False)
    page.wait_for_book_count(60, "the first page was not 60 books")

    def scrolled_to_all(_d) -> bool:
        page.scroll_to_bottom()
        return len(set(page.book_ids())) == big_system["book_count"]

    waits.wait_for(
        driver, scrolled_to_all, timeout=settings.slow_timeout, message="later pages never loaded"
    )


def test_sorting_the_flat_list_by_title(shelf: SystemDetailPage, shelf_system: dict) -> None:
    shelf.set_grouped(False)
    shelf.wait_for_book_count(shelf_system["book_count"])
    shelf.bar.sort_by("title")
    shelf.bar.set_order("asc")
    waits.wait_for(
        shelf.driver,
        lambda d: shelf.book_titles() == sorted(shelf.book_titles(), key=str.casefold),
        message="ascending order was not alphabetical",
    )
    ascending = shelf.book_titles()
    shelf.bar.set_order("desc")
    waits.wait_for(
        shelf.driver,
        lambda d: shelf.book_titles() == list(reversed(ascending)),
        message="descending order was not the reverse of ascending",
    )


def test_view_modes_keep_every_book(shelf: SystemDetailPage, shelf_system: dict) -> None:
    shelf.set_grouped(False)
    shelf.wait_for_book_count(shelf_system["book_count"])
    start = shelf.bar.view_mode()
    seen = {start}
    for _ in range(3):
        seen.add(shelf.bar.cycle_view_mode())
        shelf.wait_for_book_count(shelf_system["book_count"])
    assert seen == {"card", "compact", "list"}
    assert shelf.bar.view_mode() == start


def test_filtering_the_shelf_by_tag(shelf: SystemDetailPage, core_book: dict) -> None:
    """Only the core rules carry the "salvage" subject, from their sidecar file."""
    modal = shelf.bar.open_filters()
    modal.pick_tags("salvage")
    modal.close()
    shelf.wait_for_book_count(1, "the tag filter did not narrow the shelf")
    assert shelf.book_ids() == [core_book["id"]]
    assert shelf.section_labels() == [t("categories.core")]

    shelf.bar.clear_filters()
    waits.wait_for(shelf.driver, lambda d: len(shelf.section_labels()) > 1)


@pytest.fixture
def book_preset(api: ApiClient, destructive: None) -> Iterator[str]:
    name = unique("shelf preset")
    yield name
    for preset in api.list_saved_filters("books"):
        if preset["name"] == name:
            api.delete_saved_filter(preset["id"])


def test_a_saved_shelf_filter_is_offered_on_every_system(
    shelf: SystemDetailPage, book_preset: str, driver: WebDriver, settings: Settings, big_system
) -> None:
    shelf.bar.sort_by("title")
    shelf.bar.set_order("desc")
    shelf.bar.open_filters().save_preset(book_preset)
    waits.wait_for(driver, lambda d: not shelf.dialog())

    other = _open(driver, settings, big_system)
    other.bar.toggle_saved_menu()
    waits.wait_for(driver, lambda d: book_preset in other.bar.saved_names())
    other.bar.apply_saved(book_preset)
    waits.wait_for(
        driver, lambda d: (other.bar.sort_value(), other.bar.order()) == ("title", "desc")
    )

    # It is about books, so it is no use to the systems on the library page.
    library = LibraryPage(driver, settings)
    library.open()
    library.wait_loaded()
    library.bar.toggle_saved_menu()
    waits.visible(driver, L.text("sortFilter.noSaved"))


# --------------------------------------------------------------------------
# Books
# --------------------------------------------------------------------------


def test_book_card_opens_the_reader(shelf: SystemDetailPage, core_book: dict) -> None:
    shelf.book_link(core_book["title"]).click()
    waits.url_contains(shelf.driver, f"/library/book/{core_book['id']}")


def test_archive_books_are_download_links(shelf: SystemDetailPage, shelf_system: dict) -> None:
    archive = _book(shelf_system, "Handout Pack")
    shelf.set_grouped(False)
    link = shelf.book_link(archive["title"])
    assert link.get_attribute("download") is not None
    assert link.get_attribute("href").split("?")[0].endswith(f"/books/{archive['id']}/file")


def test_book_details_dialog(shelf: SystemDetailPage, core_book: dict) -> None:
    shelf.set_grouped(False)
    shelf.details_button(core_book["title"]).click()
    dialog = shelf.wait_for_dialog()
    text = waits.safe_text(dialog)
    # The year comes from the file's sidecar; the card does not show it.
    assert core_book["title"] in text and "2021" in text
    shelf.close_dialog()


def test_book_actions_menu_in_list_view(shelf: SystemDetailPage, core_book: dict) -> None:
    shelf.set_grouped(False)
    shelf.set_view_mode("list")

    items = shelf.open_actions_menu(core_book["title"])
    for key in ("bookActions.details", "bookActions.edit", "bookActions.download"):
        assert any(i.startswith(t(key)) for i in items), f"menu lacks {key}"
    # The menu closes on an outside click (it does not handle Escape).
    shelf.driver.find_element(*SystemDetailPage.HEADING).click()
    waits.wait_for(shelf.driver, lambda d: not d.find_elements(*SystemDetailPage.MENU_ITEMS))


def test_right_click_on_a_book_opens_its_actions_menu(
    shelf: SystemDetailPage, core_book: dict
) -> None:
    shelf.set_grouped(False)
    shelf.set_view_mode("list")
    ActionChains(shelf.driver).context_click(shelf.book_card(core_book["title"])).perform()
    waits.wait_for(
        shelf.driver,
        lambda d: any(
            waits.safe_text(i).startswith(t("bookActions.details"))
            for i in d.find_elements(*SystemDetailPage.MENU_ITEMS)
        ),
        message="right-click did not open the book's actions menu",
    )


def test_inline_book_editor_opens_from_the_menu(
    shelf: SystemDetailPage, core_book: dict
) -> None:
    shelf.edit_book(core_book["title"])
    # The editor carries the book's current title in its title field.
    waits.wait_for(
        shelf.driver,
        lambda d: any(
            (i.get_attribute("value") or "") == core_book["title"]
            for i in d.find_elements(By.CSS_SELECTOR, "input[type='text']")
        ),
        message="inline book editor never showed the book's title",
    )


@pytest.fixture
def favorite_cleanup(api: ApiClient, destructive: None) -> Iterator[list[tuple[str, str]]]:
    created: list[tuple[str, str]] = []
    yield created
    for item_type, item_id in created:
        api.remove_favorite(item_type, item_id)


def test_favoriting_a_book_and_filtering_to_favorites(
    shelf: SystemDetailPage, core_book: dict, favorite_cleanup: list
) -> None:
    title = core_book["title"]
    favorite_cleanup.append(("book", core_book["id"]))
    shelf.set_grouped(False)
    shelf.set_view_mode("list")
    assert not shelf.book_is_favorite(title)
    shelf.book_heart(title).click()
    waits.wait_for(shelf.driver, lambda d: shelf.book_is_favorite(title))

    modal = shelf.bar.open_filters()
    modal.set_toggle("sortFilter.filterFavorites", True)
    modal.close()
    shelf.wait_for_book_count(1, "favorites filter did not narrow to the one book")
    assert shelf.book_ids() == [core_book["id"]]


def test_favoriting_the_system(
    shelf: SystemDetailPage, shelf_system: dict, favorite_cleanup: list
) -> None:
    favorite_cleanup.append(("system", shelf_system["id"]))
    assert not shelf.system_is_favorite()
    shelf.toggle_system_favorite()
    shelf.driver.refresh()
    shelf.wait_loaded(shelf_system["name"])
    waits.wait_for(shelf.driver, lambda d: shelf.system_is_favorite())
    shelf.toggle_system_favorite()
    assert not shelf.system_is_favorite()


# --------------------------------------------------------------------------
# Search within the system
# --------------------------------------------------------------------------


def test_search_finds_pages_inside_the_systems_books(
    shelf: SystemDetailPage, core_book: dict
) -> None:
    """ "brinewarden" is on pages of two Tidewrack books, and in Emberfall's."""
    shelf.search("brinewarden")
    waits.wait_for(
        shelf.driver,
        lambda d: d.find_elements(
            By.CSS_SELECTOR, f'a[href^="/library/book/{core_book["id"]}?page="]'
        ),
        timeout=shelf.settings.slow_timeout,
        message="no page hit for a word the core rules use",
    )
    assert "Emberfall" not in shelf.page_text()
    shelf.clear_search()
    waits.wait_for(shelf.driver, lambda d: shelf.sections(), message="shelves did not return")


def test_search_finds_a_book_by_its_title_too(shelf: SystemDetailPage) -> None:
    shelf.search("fathoms")
    shelf.wait_for_search_text("systemDetail.matchingBooks", count=1)
    assert "Nine Fathoms" in shelf.book_titles()


def test_search_with_no_match_says_so(shelf: SystemDetailPage) -> None:
    shelf.search(f"zzqx{uuid.uuid4().hex[:8]}")
    shelf.wait_for_search_text("systemDetail.noResultsFound")


# --------------------------------------------------------------------------
# Downloading and rescanning
# --------------------------------------------------------------------------


def test_download_all_opens_the_archive_dialog(shelf: SystemDetailPage) -> None:
    shelf.driver.find_element(*SystemDetailPage.DOWNLOAD_ALL).click()
    dialog = shelf.wait_for_dialog()
    # Every archive format is offered.
    for key in ("download.zip.label", "download.tarGz.label"):
        assert t(key) in waits.safe_text(dialog)
    shelf.close_dialog()


def test_category_download_is_named_after_its_shelf(
    shelf: SystemDetailPage, shelf_system: dict
) -> None:
    label = t("categories.adventure")
    shelf.click(L.aria("a11y.downloadNamed", tag="button", name=label))
    dialog = shelf.wait_for_dialog()
    assert label in waits.safe_text(dialog) and shelf_system["name"] in waits.safe_text(dialog)
    shelf.close_dialog()


@pytest.fixture
def unwatched(api: ApiClient, destructive: None) -> Iterator[None]:
    """The folder watcher held off, or it could find a new file before a rescan does."""
    before = api.get("/settings")["library_watch_enabled"]
    api.patch("/settings", json={"library_watch_enabled": False})
    yield
    api.patch("/settings", json={"library_watch_enabled": before})


def test_rescanning_one_system_leaves_the_rest_of_the_library_alone(
    unwatched: None,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    managed_server: GrimoireServer,
    destructive: None,
) -> None:
    name, elsewhere = unique("Rescanned"), unique("Elsewhere")
    with temporary_system(api, managed_server, name) as system:
        page = _open(driver, settings, system)
        page.set_grouped(False)
        page.wait_for_book_count(1)
        write_books(managed_server, f"books/{name}", {"Core/Found.txt": "Found by the rescan."})
        write_books(managed_server, f"books/{elsewhere}", {"Core/Unseen.txt": "Not scanned."})
        try:
            dialog = page.open_rescan()
            assert t("rescan.modal.scopeLabel", scope=f"books/{name}") in waits.safe_text(dialog)
            modes = {
                r.get_attribute("value"): r.is_selected()
                for r in dialog.find_elements(*SystemDetailPage.RESCAN_MODES)
            }
            assert modes == {"new": True, "missing": False, "replace": False}
            dialog.find_element(*L.button("rescan.modal.confirm")).click()

            waits.wait_for(
                driver,
                lambda d: d.find_elements(*SystemDetailPage.SHOW_CHANGES),
                timeout=settings.slow_timeout,
                message="the rescan found nothing new",
            )
            page.click(SystemDetailPage.SHOW_CHANGES)
            page.wait_for_book_count(2)
            assert "Found" in page.book_titles()
            assert elsewhere not in {s["name"] for s in api.list_systems()}
        finally:
            remove_folder(api, f"books/{elsewhere}")


# --------------------------------------------------------------------------
# A book on another system's shelf
# --------------------------------------------------------------------------


@pytest.fixture
def unlink_after(api: ApiClient, core_book: dict, destructive: None) -> Iterator[None]:
    yield
    for link in api.get(f"/books/{core_book['id']}/systems"):
        api.delete(f"/books/{core_book['id']}/systems/{link['id']}")


def test_showing_a_book_on_another_systems_shelf(
    shelf: SystemDetailPage,
    core_book: dict,
    unlink_after: None,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
) -> None:
    other = _system(api, "Moth & Marrow")
    shelf.edit_book(core_book["title"])
    links = BookLinksSection(driver)
    assert links.linked() == []
    links.add(other["name"])

    page = _open(driver, settings, other)
    page.set_grouped(False)
    page.wait_for_book_count(other["book_count"] + 1)
    card = page.book_card(core_book["title"])
    # Marked as a visitor, and saying whose book it is.
    badge = card.find_element(*L.title("bookLinks.linkedFrom", name="Tidewrack"))
    assert t("bookLinks.badge") in waits.safe_text(badge)

    home = _open(driver, settings, _system(api, "Tidewrack"))
    home.edit_book(core_book["title"])
    BookLinksSection(driver).remove(other["name"])
    page = _open(driver, settings, other)
    page.set_grouped(False)
    page.wait_for_book_count(other["book_count"])
    assert core_book["title"] not in page.book_titles()


# --------------------------------------------------------------------------
# Bulk selection
# --------------------------------------------------------------------------


PAIR = ("Nine Fathoms", "The Drowned Belfry")


@pytest.fixture
def restored_books(
    api: ApiClient, shelf_system: dict, managed_server: GrimoireServer
) -> Iterator[list[dict]]:
    """Two adventures whose year, publisher and tags are put back afterwards."""
    books = [api.get(f"/books/{_book(shelf_system, title)['id']}") for title in PAIR]
    try:
        yield books
    finally:
        for book in books:
            api.patch(
                f"/books/{book['id']}",
                json={
                    "publisher": book.get("publisher") or "",
                    "tags": book.get("tags") or [],
                },
            )
            managed_server.put_back("books", book["id"], year=book.get("year"))


def _select_pair(shelf: SystemDetailPage):
    shelf.set_grouped(False)
    bar = shelf.bar.enter_select_mode()
    bar.wait_for_count(0)
    for title in PAIR:
        shelf.toggle_book(title)
    bar.wait_for_count(len(PAIR))
    return bar


def test_bulk_tagging_books(
    shelf: SystemDetailPage, restored_books: list[dict], api: ApiClient
) -> None:
    tag = f"e2ebook{uuid.uuid4().hex[:6]}"
    bar = _select_pair(shelf)
    try:
        bar.add_tags(tag)
        bar.done()
        for title in PAIR:
            waits.wait_for(
                shelf.driver,
                lambda d, name=title: tag in waits.safe_text(shelf.book_card(name)).casefold(),
                message=f"the tag never showed on {title}",
            )
    finally:
        api.delete_tag(tag)


def test_bulk_editing_books(
    shelf: SystemDetailPage, restored_books: list[dict], api: ApiClient
) -> None:
    bar = _select_pair(shelf)
    bar.open_bulk_edit()
    dialog = BookBulkEditDialog(shelf.driver)
    dialog.set_field("publisher", "E2E Press")
    dialog.apply_to_all(2, "bookEditor.publisherLabel")
    dialog.next()
    assert dialog.field_value("publisher") == "E2E Press"
    dialog.set_field("year", "1999")
    dialog.save()

    saved = [api.get(f"/books/{b['id']}") for b in restored_books]
    assert [b["publisher"] for b in saved] == ["E2E Press"] * 2
    assert sorted(b["year"] == 1999 for b in saved) == [False, True]


# --------------------------------------------------------------------------
# Who may do what
# --------------------------------------------------------------------------


def test_player_sees_no_editing_controls(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user, shelf_system: dict
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = _open(driver, settings, shelf_system)
    assert not page.has(SystemDetailPage.EDIT)
    assert not page.has(SystemDetailPage.RESCAN)
    assert not page.bar.has_select_mode()
    # Reading, downloading and pinning stay available to everyone.
    assert page.has(SystemDetailPage.DOWNLOAD_ALL)
    assert page.pin_button(shelf_system["name"])


def test_a_gm_edits_and_selects(
    driver: WebDriver, settings: Settings, temp_gm: dict, as_user, shelf_system: dict
) -> None:
    as_user(temp_gm["username"], temp_gm["password"])
    page = _open(driver, settings, shelf_system)
    assert page.has(SystemDetailPage.EDIT)
    assert page.bar.has_select_mode()


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason="A GM is shown Rescan on a system's page (isEditor in SystemDetailView.tsx), but"
    " POST /rescan is for admins (routers/library/core.py) and RescanButton.tsx swallows the"
    " 403, so choosing it does nothing and says nothing. If the button goes away for GMs,"
    " assert that instead.",
)
def test_a_gm_can_rescan_a_system(
    unwatched: None,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    managed_server: GrimoireServer,
    temp_gm: dict,
    as_user,
    destructive: None,
) -> None:
    name = unique("GM rescan")
    with temporary_system(api, managed_server, name) as system:
        as_user(temp_gm["username"], temp_gm["password"])
        page = _open(driver, settings, system)
        write_books(managed_server, f"books/{name}", {"Core/Found.txt": "Found by the rescan."})
        dialog = page.open_rescan()
        dialog.find_element(*L.button("rescan.modal.confirm")).click()
        waits.wait_for(
            driver,
            lambda d: d.find_elements(*SystemDetailPage.SHOW_CHANGES),
            message="the rescan found nothing new",
        )


def test_a_system_that_is_not_there(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    SystemDetailPage(driver, settings).open_system(str(uuid.uuid4()))
    waits.visible(driver, L.text("common.notFound", tag="p"))
