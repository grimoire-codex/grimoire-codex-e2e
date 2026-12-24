"""Several files of one book, and what can be done to a book's file.

Covers the versions of a book: one row on the shelf, switching between them
while reading, downloading one, and an admin renaming, re-sorting, promoting,
separating and deleting them. Then the file itself: replaced on disk and read
again, moved, renamed and deleted from the reader's menu. Finding and linking
versions in the first place is in test_duplicates.py.
"""
from __future__ import annotations

import pathlib
from typing import Callable, Iterator

import pytest
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.api import ApiError
from grimoire_e2e.book_setup import Shelf, get_book, temporary_shelf, wait_for_book
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.mockdata import documents as doc
from grimoire_e2e.pages import BookReaderPage, LoginPage
from grimoire_e2e.pages.book_editor import BookFileDialogs, BookVersions, kind
from grimoire_e2e.server import GrimoireServer

pytestmark = pytest.mark.duplicates

MAIN, PRINT, OLD = "Bell Hymnal", "Bell Hymnal Print", "Bell Hymnal Old"


def _hymnal(path: pathlib.Path) -> None:
    doc.pdf(path, path.stem, [("Hymns", 4)], f"Sung from {path.stem.replace(' ', '')}.")


@pytest.fixture
def shelf(
    api: ApiClient, managed_server: GrimoireServer, destructive: None
) -> Iterator[Shelf]:
    files = {f"Core/{name}.pdf": _hymnal for name in (MAIN, PRINT, OLD)}
    files["Supplements/Bell Notes.pdf"] = _hymnal
    with temporary_shelf(api, managed_server, unique("versions"), files) as made:
        yield made


@pytest.fixture
def family(api: ApiClient, shelf: Shelf) -> dict[str, str]:
    """Three files made one book, the first of them its main version. Title -> id."""
    ids = {title: book["id"] for title, book in shelf.books().items()}
    api.post(
        "/duplicates/link",
        json={
            "resource_type": "book",
            "parent_id": ids[MAIN],
            "children": [
                {"id": ids[PRINT], "kind": "printer-friendly", "label": ""},
                {"id": ids[OLD], "kind": "version", "label": "v1.0"},
            ],
        },
    )
    return ids


@pytest.fixture
def versions(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    shelf: Shelf,
    family: dict[str, str],
) -> BookVersions:
    """The versions listed in the book's editor."""
    page = BookVersions(driver, settings)
    page.open_for(shelf.system, MAIN)
    page.wait_for_count(3)
    return page


# --------------------------------------------------------------------------
# Reading and downloading a version
# --------------------------------------------------------------------------


def test_versions_share_one_row_on_the_shelf(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    shelf: Shelf,
    family: dict[str, str],
) -> None:
    page = BookVersions(driver, settings)
    page.open_shelf(shelf.system)
    page.wait_for_book_count(2)
    assert set(page.book_titles()) == {MAIN, "Bell Notes"}
    assert t("variants.badge", count=3) in page.book_card(MAIN).text
    assert t("variants.badge", count=3) not in page.book_card("Bell Notes").text


def test_switching_version_while_reading_keeps_the_page(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, family: dict[str, str]
) -> None:
    reader = BookReaderPage(driver, settings)
    reader.open_book(family[MAIN], page=3)
    reader.wait_for_page(3)
    labels = reader.menu_labels()
    assert t("variants.mainVersion") in labels
    assert kind("printer-friendly") in labels

    reader.menu_item("variants.kind.printer-friendly").click()
    waits.url_contains(driver, f"/library/book/{family[PRINT]}")
    reader.wait_for_page(3)
    reader.menu_item("variants.mainVersion").click()
    waits.url_contains(driver, f"/library/book/{family[MAIN]}")


def test_a_version_can_be_opened_and_downloaded_from_the_shelf(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    shelf: Shelf,
    family: dict[str, str],
    tmp_path: pathlib.Path,
) -> None:
    allow_downloads(driver, tmp_path / "downloads")
    page = BookVersions(driver, settings)
    page.open_shelf(shelf.system)
    page.open_actions_menu(MAIN)
    page.menu_item("variants.downloadVersion").click()
    chosen = (By.CSS_SELECTOR, f'[role="menu"] a[href*="/books/{family[PRINT]}/file"]')
    page.click(chosen)
    copy = downloaded(driver, tmp_path / "downloads", "*.pdf")
    assert copy.read_bytes() == (shelf.path / "Core" / f"{PRINT}.pdf").read_bytes()

    page.open_actions_menu(MAIN)
    page.menu_item("variants.switchLabel").click()
    page.click(
        (
            By.XPATH,
            "//*[@role='menuitemradio']"
            f"[starts-with(normalize-space(.), '{kind('printer-friendly')}')]",
        )
    )
    waits.url_contains(driver, f"/library/book/{family[PRINT]}")


# --------------------------------------------------------------------------
# Looking after the versions
# --------------------------------------------------------------------------


def test_a_version_can_be_relabelled_and_given_another_kind(versions: BookVersions) -> None:
    old = f"{OLD}.pdf"
    assert versions.described_as(old) == f"{kind('version')} · v1.0"
    versions.rename(old, "first printing")
    versions.wait_for_description(old, f"{kind('version')} · first printing")
    versions.set_kind(old, "spreads")
    # The label is its own and stays.
    versions.wait_for_description(old, f"{kind('spreads')} · first printing")

    versions.driver.refresh()
    versions.wait_for_book_count(2)
    versions.edit_book(MAIN)
    versions.wait_for_description(old, f"{kind('spreads')} · first printing")


def test_another_version_can_become_the_main_one(
    versions: BookVersions, shelf: Shelf, family: dict[str, str], api: ApiClient
) -> None:
    versions.press(f"{PRINT}.pdf", "variants.makeMain")
    waits.wait_for(
        versions.driver,
        lambda d: PRINT in versions.book_titles() and MAIN not in versions.book_titles(),
        message="the shelf never showed the new main version",
    )
    # Every file is still there, under the new one.
    book = get_book(api, family[PRINT])
    assert {v["id"] for v in book["variants"]} == {family[MAIN], family[OLD]}
    versions.open_for(shelf.system, PRINT)
    versions.wait_for_count(3)


def test_a_version_can_be_a_book_of_its_own_again(versions: BookVersions) -> None:
    versions.press(f"{OLD}.pdf", "variants.unlink")
    waits.wait_for(
        versions.driver,
        lambda d: OLD in versions.book_titles(),
        message="the separated version never reached the shelf",
    )
    assert t("variants.badge", count=2) in versions.book_card(MAIN).text


@pytest.mark.parametrize("erase", [True, False], ids=["with its file", "entry only"])
def test_a_version_can_be_deleted(
    versions: BookVersions, shelf: Shelf, family: dict[str, str], api: ApiClient, erase: bool
) -> None:
    file = shelf.path / "Core" / f"{OLD}.pdf"
    versions.ask_to_delete(f"{OLD}.pdf")
    waits.visible(versions.driver, BookVersions.DELETE_FILE)
    # Nothing goes until one of the two answers is given.
    assert get_book(api, family[OLD])["id"] == family[OLD]
    versions.click(BookVersions.DELETE_FILE if erase else BookVersions.DELETE_ENTRY)
    versions.wait_for_count(2)
    with pytest.raises(ApiError) as gone:
        get_book(api, family[OLD])
    assert gone.value.status == 404
    assert file.exists() is not erase


def test_a_player_sees_the_versions_and_cannot_touch_them(
    driver: WebDriver,
    settings: Settings,
    as_user: Callable[..., LoginPage],
    temp_user: dict,
    shelf: Shelf,
    family: dict[str, str],
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = BookVersions(driver, settings)
    page.open_shelf(shelf.system)
    page.details(MAIN)
    page.wait_for_count(3)
    row = page.row(f"{PRINT}.pdf")
    assert row.find_element(By.CSS_SELECTOR, f'a[href*="{family[PRINT]}"]').is_displayed()
    for control in ("button", "select"):
        with pytest.raises(NoSuchElementException):
            row.find_element(By.TAG_NAME, control)


@pytest.mark.xfail(
    strict=True,
    raises=TimeoutException,
    reason=(
        "App bug: a book's menu cannot be used from the keyboard. useMenuKeyboard focuses its "
        "first item while useAnchoredMenu still hides the menu to measure it, so the focus "
        "stays on the button and neither the arrows nor Escape reach the menu."
    ),
)
def test_a_books_menu_takes_the_keyboard(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, shelf: Shelf
) -> None:
    page = BookVersions(driver, settings)
    page.open_shelf(shelf.system)
    page.open_actions_menu(MAIN)
    waits.wait_for(
        driver,
        lambda d: d.switch_to.active_element.get_attribute("role") == "menuitem",
        message="the open menu never took the focus",
    )
    driver.switch_to.active_element.send_keys(Keys.ESCAPE)
    waits.gone(driver, BookVersions.MENU_ITEMS)


# --------------------------------------------------------------------------
# The file behind a book
# --------------------------------------------------------------------------


def test_a_file_replaced_on_disk_is_read_again(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient, shelf: Shelf
) -> None:
    """Replacing a file keeps the book: its id, and the bookmarks made in it."""
    book = shelf.book(MAIN)
    assert book["page_count"] == 5
    api.post("/bookmarks", json={"book_id": book["id"], "page_number": 2, "label": "Mine"})
    doc.pdf(shelf.path / "Core" / f"{MAIN}.pdf", MAIN, [("Hymns", 7)], "A quillwhistle.")

    page = BookVersions(driver, settings)
    page.open_shelf(shelf.system)
    page.open_actions_menu(MAIN)
    page.menu_item("bookActions.rescan").click()
    wait_for_book(driver, api, book["id"], lambda b: b["page_count"] == 8)

    reader = BookReaderPage(driver, settings)
    reader.open_book(book["id"], page=8)
    reader.wait_for_page(8)
    reader.press("s")
    waits.visible(driver, BookReaderPage.SEARCH_INPUT).send_keys("quillwhistle")
    waits.wait_for(
        driver,
        lambda d: reader.search_hits() == [2],
        timeout=settings.slow_timeout,
        message="the new file's words cannot be found",
    )
    marks = api.get("/bookmarks", params={"book_id": book["id"]})
    assert [m["label"] for m in marks] == ["Mine"]


@pytest.fixture
def files(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, shelf: Shelf
) -> BookFileDialogs:
    page = BookFileDialogs(driver, settings)
    page.open_book(shelf.book(MAIN)["id"])
    page.wait_for_page(1)
    return page


def test_moving_the_file_from_the_reader(files: BookFileDialogs, shelf: Shelf) -> None:
    book = shelf.book(MAIN)
    files.open_item(BookFileDialogs.MOVE_ITEM)
    files.move_to(f"{shelf.folder}/Supplements")
    # Its place on the shelf changed, so the reader gives way to it.
    waits.wait_for(files.driver, lambda d: "/library/book/" not in d.current_url)
    assert (shelf.path / "Supplements" / f"{MAIN}.pdf").is_file()
    assert not (shelf.path / "Core" / f"{MAIN}.pdf").exists()
    moved = shelf.book(MAIN)
    assert moved["id"] == book["id"]
    assert moved["category"] == shelf.book("Bell Notes")["category"]


def test_renaming_the_file_from_the_reader(files: BookFileDialogs, shelf: Shelf) -> None:
    book = shelf.book(MAIN)
    files.open_item(BookFileDialogs.RENAME_ITEM)
    files.rename_to("Bell Hymnal 2nd Printing")
    assert (shelf.path / "Core" / "Bell Hymnal 2nd Printing.pdf").is_file()
    assert not (shelf.path / "Core" / f"{MAIN}.pdf").exists()
    # The reader stays, on the same book.
    assert files.current_path.startswith(f"/library/book/{book['id']}")
    assert get_book(shelf.api, book["id"])["filename"] == "Bell Hymnal 2nd Printing.pdf"
    files.driver.refresh()
    files.wait_for_page(1)
    files.wait_for_page_image()


def test_deleting_the_book_from_the_reader(files: BookFileDialogs, shelf: Shelf) -> None:
    files.open_item(BookFileDialogs.DELETE_ITEM)
    erase = waits.present(files.driver, BookFileDialogs.ERASE)
    # Erasing the file is a second, deliberate choice.
    assert not erase.is_selected()
    erase.click()
    files.click(BookFileDialogs.DELETE)
    waits.wait_for(files.driver, lambda d: "/library/book/" not in d.current_url)
    assert MAIN not in shelf.books()
    assert not (shelf.path / "Core" / f"{MAIN}.pdf").exists()


def test_a_gm_is_not_offered_the_file_actions(
    driver: WebDriver,
    settings: Settings,
    as_user: Callable[..., LoginPage],
    temp_gm: dict,
    shelf: Shelf,
) -> None:
    as_user(temp_gm["username"], temp_gm["password"])
    page = BookFileDialogs(driver, settings)
    page.open_book(shelf.book(MAIN)["id"])
    page.wait_for_page(1)
    assert not page.offers_file_actions()
