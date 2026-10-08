"""A game system's page (/library/system/:id).

Covers the three shapes the route renders (an ordinary system, a container of
systems, the system-agnostic collection), navigation back out, category
shelves and their collapse state, the flat list and its paging, sorting,
search within the system, favorites, the system editor, the download and
rescan dialogs, per-book actions, and bulk selection.

Which system each test uses is chosen from `/api/systems` by shape, so the
suite adapts to whatever library the target holds and skips when a shape is
missing.
"""
from __future__ import annotations

import re
import uuid
from typing import Iterator, Optional

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LibraryPage, LoginPage
from grimoire_e2e.pages.system_detail import SystemDetailPage

pytestmark = pytest.mark.system


# --------------------------------------------------------------------------
# Picking systems by shape
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def all_systems(api: ApiClient) -> list[dict]:
    rows = api.list_systems(include_children=True)
    if not rows:
        pytest.skip("library has no game systems indexed")
    return rows


def _books(api: ApiClient, system_id: str) -> list[dict]:
    return api.get("/books", params={"system_id": system_id, "limit": 500})["books"]


@pytest.fixture(scope="module")
def shelf_system(api: ApiClient, all_systems: list[dict]) -> dict:
    """An ordinary system with several categories and a handful of books."""
    candidates = sorted(
        (
            s
            for s in all_systems
            if not s.get("container_kind")
            and not s.get("parent_id")
            and not s.get("is_one_page")
            and 5 <= s["book_count"] <= 60
        ),
        key=lambda s: s["book_count"],
    )
    for system in candidates:
        books = _books(api, system["id"])
        if len({b["category"] for b in books}) >= 3:
            return {**system, "books": books}
    pytest.skip("no ordinary system with three or more categories")


@pytest.fixture(scope="module")
def container(all_systems: list[dict]) -> dict:
    found = next(
        (
            s
            for s in all_systems
            if s.get("container_kind")
            and not s.get("is_system_agnostic")
            and not s.get("is_one_page")
            and s.get("child_count")
        ),
        None,
    )
    if found is None:
        pytest.skip("library has no container system")
    return found


@pytest.fixture(scope="module")
def big_system(all_systems: list[dict]) -> dict:
    """A system with more books than the shelf's first page (60)."""
    found = max(
        (s for s in all_systems if not s.get("container_kind") or s.get("is_system_agnostic")),
        key=lambda s: s["book_count"],
        default=None,
    )
    if found is None or found["book_count"] <= 60:
        pytest.skip("no system with more than one page of books")
    return found


def _open(driver: WebDriver, settings: Settings, system: dict) -> SystemDetailPage:
    page = SystemDetailPage(driver, settings).open_system(system["id"])
    page.wait_loaded(system["name"])
    return page


@pytest.fixture
def shelf(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, shelf_system: dict
) -> SystemDetailPage:
    return _open(driver, settings, shelf_system)


def _pdf(books: list[dict]) -> dict:
    book = next((b for b in books if b.get("mime_type") == "application/pdf"), None)
    if book is None:
        pytest.skip("system has no PDF books")
    return book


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


def test_container_lists_its_children_and_opens_one(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient, container: dict
) -> None:
    children = api.get_system(container["id"]).get("children") or []
    page = _open(driver, settings, container)
    waits.wait_for(
        driver,
        lambda d: set(page.child_system_ids()) >= {c["id"] for c in children},
        message="container did not list all of its child systems",
    )

    child = children[0]
    driver.find_element(By.CSS_SELECTOR, f'a[href="/library/system/{child["id"]}"]').click()
    page.wait_loaded(child["name"])
    assert page.current_path == f"/library/system/{child['id']}"

    # A child's back button returns to its container, not the library.
    page.back_button("systemDetail.backTo", name=container["name"]).click()
    waits.url_contains(driver, f"/library/system/{container['id']}")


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
    if len(sections) < 2:
        pytest.skip("need two category sections")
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


# --------------------------------------------------------------------------
# Books
# --------------------------------------------------------------------------


def test_book_card_opens_the_reader(shelf: SystemDetailPage, shelf_system: dict) -> None:
    book = _pdf(shelf_system["books"])
    shelf.book_link(book["title"]).click()
    waits.url_contains(shelf.driver, f"/library/book/{book['id']}")


def test_archive_books_are_download_links(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    all_systems: list[dict],
) -> None:
    for system in all_systems:
        if system.get("container_kind") and not system.get("is_system_agnostic"):
            continue
        archive = next(
            (b for b in _books(api, system["id"]) if b.get("mime_type") in ("application/zip",)),
            None,
        )
        if archive:
            break
    else:
        pytest.skip("library has no archive indexed as a book")

    page = _open(driver, settings, system)
    page.set_grouped(False)
    link = page.book_link(archive["title"])
    assert link.get_attribute("download") is not None
    assert link.get_attribute("href").split("?")[0].endswith(f"/books/{archive['id']}/file")


def test_book_details_dialog(shelf: SystemDetailPage, shelf_system: dict) -> None:
    book = _pdf(shelf_system["books"])
    shelf.set_grouped(False)
    card = shelf.book_card(book["title"])
    card.find_element(*SystemDetailPage.DETAILS).click()
    dialog = waits.wait_for(shelf.driver, lambda d: shelf.dialog())
    assert book["title"] in waits.safe_text(dialog)
    shelf.close_dialog()


def test_book_actions_menu_in_list_view(shelf: SystemDetailPage, shelf_system: dict) -> None:
    book = _pdf(shelf_system["books"])
    shelf.set_grouped(False)
    while shelf.bar.view_mode() != "list":
        shelf.bar.cycle_view_mode()

    items = shelf.open_actions_menu(book["title"])
    for key in ("bookActions.details", "bookActions.edit", "bookActions.download"):
        assert any(i.startswith(t(key)) for i in items), f"menu lacks {key}"
    # The menu closes on an outside click (it does not handle Escape).
    shelf.driver.find_element(*SystemDetailPage.HEADING).click()
    waits.wait_for(shelf.driver, lambda d: not d.find_elements(*SystemDetailPage.MENU_ITEMS))


def test_right_click_on_a_book_opens_its_actions_menu(
    shelf: SystemDetailPage, shelf_system: dict
) -> None:
    book = _pdf(shelf_system["books"])
    shelf.set_grouped(False)
    while shelf.bar.view_mode() != "list":
        shelf.bar.cycle_view_mode()
    ActionChains(shelf.driver).context_click(shelf.book_card(book["title"])).perform()
    waits.wait_for(
        shelf.driver,
        lambda d: any(
            waits.safe_text(i).startswith(t("bookActions.details"))
            for i in d.find_elements(*SystemDetailPage.MENU_ITEMS)
        ),
        message="right-click did not open the book's actions menu",
    )


def test_inline_book_editor_opens_from_the_menu(
    shelf: SystemDetailPage, shelf_system: dict
) -> None:
    book = _pdf(shelf_system["books"])
    shelf.set_grouped(False)
    while shelf.bar.view_mode() != "list":
        shelf.bar.cycle_view_mode()
    shelf.open_actions_menu(book["title"])
    shelf.menu_item("bookActions.edit").click()
    # The editor carries the book's current title in its title field.
    waits.wait_for(
        shelf.driver,
        lambda d: any(
            (i.get_attribute("value") or "") == book["title"]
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
    shelf: SystemDetailPage, shelf_system: dict, favorite_cleanup: list
) -> None:
    book = _pdf(shelf_system["books"])
    favorite_cleanup.append(("book", book["id"]))
    shelf.set_grouped(False)
    while shelf.bar.view_mode() != "list":
        shelf.bar.cycle_view_mode()

    heart = shelf.book_card(book["title"]).find_element(
        By.CSS_SELECTOR, f'button[aria-label="{t("common.addToFavorites")}"]'
    )
    heart.click()
    waits.wait_for(
        shelf.driver,
        lambda d: shelf.book_card(book["title"]).find_elements(
            By.CSS_SELECTOR, f'button[aria-label="{t("common.removeFromFavorites")}"]'
        ),
    )

    modal = shelf.bar.open_filters()
    modal.set_toggle("sortFilter.filterFavorites", True)
    modal.close()
    shelf.wait_for_book_count(1, "favorites filter did not narrow to the one book")
    assert shelf.book_ids() == [book["id"]]


def test_favoriting_the_system(
    shelf: SystemDetailPage, shelf_system: dict, favorite_cleanup: list
) -> None:
    favorite_cleanup.append(("system", shelf_system["id"]))
    assert not shelf.system_is_favorite()
    shelf.toggle_system_favorite()
    shelf.driver.refresh()
    shelf.wait_loaded(shelf_system["name"])
    assert shelf.system_is_favorite()
    shelf.toggle_system_favorite()
    assert not shelf.system_is_favorite()


# --------------------------------------------------------------------------
# Search within the system
# --------------------------------------------------------------------------


def _distinctive_word(api: ApiClient, book: dict) -> Optional[str]:
    for page in range(1, min(book.get("page_count") or 1, 3) + 1):
        text = (api.get(f"/books/{book['id']}/page/{page}/text") or {}).get("text") or ""
        words = sorted(set(re.findall(r"[A-Za-z]{8,}", text)), key=len, reverse=True)
        if words:
            return words[0]
    return None


def test_search_finds_pages_inside_the_systems_books(
    shelf: SystemDetailPage, shelf_system: dict, api: ApiClient
) -> None:
    book = next((b for b in shelf_system["books"] if b.get("indexed")), None)
    word = _distinctive_word(api, book) if book else None
    if not word:
        pytest.skip("no indexed text to search for")

    shelf.search(word)
    waits.wait_for(
        shelf.driver,
        lambda d: d.find_elements(By.CSS_SELECTOR, f'a[href^="/library/book/{book["id"]}?page="]'),
        timeout=shelf.settings.slow_timeout,
        message=f"no page hit in {book['title']!r} for {word!r}",
    )
    shelf.clear_search()
    waits.wait_for(shelf.driver, lambda d: shelf.sections(), message="shelves did not return")


def test_search_with_no_match_says_so(shelf: SystemDetailPage) -> None:
    shelf.search(f"zzqx{uuid.uuid4().hex[:8]}")
    shelf.wait_for_search_text("systemDetail.noResultsFound")


# --------------------------------------------------------------------------
# Editing, downloading, rescanning
# --------------------------------------------------------------------------


@pytest.fixture
def restore_system(api: ApiClient, shelf_system: dict, destructive: None) -> Iterator[dict]:
    original = api.get_system(shelf_system["id"])
    yield original
    api.update_system(
        shelf_system["id"],
        license=original.get("license") or "",
        year=original.get("year"),
        description=original.get("description") or "",
    )


def test_editing_system_metadata(
    shelf: SystemDetailPage, shelf_system: dict, restore_system: dict
) -> None:
    license_text = f"E2E License {uuid.uuid4().hex[:6]}"
    description = f"Edited by the e2e suite {uuid.uuid4().hex[:6]}"
    shelf.driver.find_element(*SystemDetailPage.EDIT).click()
    shelf.set_field("system-license", license_text)
    shelf.set_field("system-field-description", description)
    shelf.save_editor()

    waits.wait_for(
        shelf.driver,
        lambda d: license_text in shelf.page_text() and description in shelf.page_text(),
        message="saved metadata never showed in the header",
    )
    shelf.driver.refresh()
    shelf.wait_loaded(shelf_system["name"])
    assert license_text in shelf.page_text()


def test_download_all_opens_the_archive_dialog(shelf: SystemDetailPage) -> None:
    shelf.driver.find_element(*SystemDetailPage.DOWNLOAD_ALL).click()
    dialog = waits.wait_for(shelf.driver, lambda d: shelf.dialog())
    # Every archive format is offered.
    for key in ("download.zip.label", "download.tarGz.label"):
        assert t(key) in waits.safe_text(dialog)
    shelf.close_dialog()


def test_category_download_opens_the_archive_dialog(shelf: SystemDetailPage) -> None:
    shelf.driver.find_elements(*SystemDetailPage.CATEGORY_DOWNLOAD)[0].click()
    waits.wait_for(shelf.driver, lambda d: shelf.dialog())
    shelf.close_dialog()


def test_rescan_dialog_opens_for_admins(shelf: SystemDetailPage, api: ApiClient) -> None:
    if api.scan_status().get("running"):
        pytest.skip("a scan is running, so rescan buttons are disabled")
    shelf.driver.find_elements(*SystemDetailPage.RESCAN)[0].click()
    waits.wait_for(shelf.driver, lambda d: shelf.dialog())
    shelf.close_dialog()


# --------------------------------------------------------------------------
# Bulk selection
# --------------------------------------------------------------------------


def test_bulk_selecting_books(shelf: SystemDetailPage, shelf_system: dict) -> None:
    books = shelf_system["books"][:2]
    shelf.set_grouped(False)
    bar = shelf.bar.enter_select_mode()
    bar.wait_for_count(0)
    for book in books:
        toggle = shelf.book_toggle(book["title"])
        toggle.click()
        waits.wait_for(
            shelf.driver, lambda d, el=toggle: el.get_attribute("aria-pressed") == "true"
        )
    bar.wait_for_count(len(books))

    bar.open_bulk_edit()
    shelf.wait_for_dialog_titled("bulkEdit.title", count=len(books))
    shelf.close_dialog()
    bar.done()


def test_player_sees_no_editing_controls(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user, shelf_system: dict
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = _open(driver, settings, shelf_system)
    assert not page.has(SystemDetailPage.EDIT)
    assert not page.has(SystemDetailPage.RESCAN)
    assert not page.bar.has_select_mode()
    # Reading and downloading stay available to everyone.
    assert page.has(SystemDetailPage.DOWNLOAD_ALL)
