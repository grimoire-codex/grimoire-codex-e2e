"""The file manager (/settings/files): the library's folders on disk.

Finding a way round the tree by mouse and keyboard, one pane or two; creating
folders of every sort and marking them; uploading, previewing, renaming,
moving, removing and deleting; what survives a move, what happens to a name
already taken, and what a read-only library or somebody who is not an admin
is offered. Everything is done to folders these tests make themselves, except
on the read-only library, which is a server of its own.
"""
from __future__ import annotations

import os
import pathlib
import zipfile
from typing import Iterator

import pytest
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import book_named
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import find_system, remove_folder, scan, unique
from grimoire_e2e.media_setup import temporary_media, upload
from grimoire_e2e.mockdata import documents as doc
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.file_manager import FileManagerPage, by_test_id
from grimoire_e2e.pages.gallery import ArchiveDialog, MediaBulkEditDialog
from grimoire_e2e.session import authenticate

pytestmark = pytest.mark.files

#: Part of what the server says of a name it cannot use, shown as it is.
TAKEN = "already exists"


@pytest.fixture
def scratch(api: ApiClient, destructive: None) -> Iterator[str]:
    """An empty folder under maps/, deleted with everything in it afterwards."""
    name = unique("scratch")
    api.create_folder("maps", name)
    yield name
    remove_folder(api, f"maps/{name}")


@pytest.fixture
def manager(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> FileManagerPage:
    page = FileManagerPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


@pytest.fixture
def picture(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "e2e-upload.png"
    media.map_image(path)
    return path


def _names(api: ApiClient, path: str) -> list[str]:
    return sorted(e["name"] for e in api.browse(path)["entries"])


def _maps_in(api: ApiClient, folder: str) -> dict[str, dict]:
    """The maps Grimoire knows of in a folder under maps/, by file name."""
    items = api.get("/maps", params={"folder": folder, "limit": 500})["maps"]
    return {i["filename"]: i for i in items}


# --------------------------------------------------------------------------
# Finding a way round
# --------------------------------------------------------------------------


def test_the_root_holds_the_collections(manager: FileManagerPage) -> None:
    for collection in ("armory", "books", "maps", "tokens", "audio", "models"):
        manager.entry(collection)


def test_entering_a_folder_and_coming_back_up(manager: FileManagerPage) -> None:
    manager.enter("maps", "Harbour District")
    manager.wait_for_chip("Bell Tower.jpg", "files.indexed")
    manager.up()
    manager.entry("Harbour District")
    manager.click(L.title("files.libraryRoot", tag="button"))
    manager.entry("books")


def test_expanding_a_folder_in_place(manager: FileManagerPage) -> None:
    manager.expand("tokens")
    manager.wait_for_chip("Ring Frames", "files.framesContainer")
    manager.expand("Creatures")
    manager.entry("Brine Hound.png")
    # The rest of the tree is still there beside it.
    assert manager.has_entry("books")
    manager.expand("tokens")
    manager.wait_gone("Brine Hound.png")


def test_driving_the_tree_from_the_keyboard(manager: FileManagerPage) -> None:
    manager.entry("maps").click()
    manager.press(Keys.ARROW_RIGHT)
    manager.entry("Wild Places")
    manager.press(Keys.ARROW_RIGHT)
    waits.wait_for(manager.driver, lambda d: manager.is_selected("Harbour District"))
    manager.press(Keys.ARROW_DOWN)
    waits.wait_for(manager.driver, lambda d: manager.is_selected("Wild Places"))
    manager.press(Keys.SHIFT, Keys.ARROW_UP, Keys.NULL)
    waits.wait_for(
        manager.driver,
        lambda d: manager.is_selected("Wild Places") and manager.is_selected("Harbour District"),
    )
    manager.press(Keys.ESCAPE)
    waits.wait_for(manager.driver, lambda d: not manager.is_selected("Wild Places"))


def test_the_keyboard_opens_the_same_dialogs(manager: FileManagerPage) -> None:
    manager.enter("maps", "Harbour District")
    manager.entry("Bell Tower.jpg").click()
    for key, name in ((Keys.ENTER, "files.rename"), (Keys.DELETE, "files.removeTitle")):
        manager.press(key)
        manager.dialog(name).find_element(*L.button("common.cancel")).click()
        manager.wait_dialog_closed()
    manager.press(Keys.SPACE)
    waits.visible(manager.driver, by_test_id("preview-image"))


def test_the_list_of_shortcuts(manager: FileManagerPage) -> None:
    manager.click(by_test_id("shortcuts-button"))
    listed = manager.dialog("files.keyboardShortcuts")
    assert t("files.shortcutSwitchPane") in listed.text
    listed.find_element(*L.button("common.close")).click()
    manager.wait_dialog_closed()


@pytest.mark.parametrize("edge", ["right", "left", "top", "bottom"])
def test_pinning_a_folder_open_in_a_second_pane(manager: FileManagerPage, edge: str) -> None:
    manager.context("maps", "pin-submenu", f"pin-{edge}")
    waits.visible(manager.driver, by_test_id(f"split-{edge}"))
    manager.entry("Harbour District", side="secondary")
    manager.click(by_test_id("close-pane-secondary"))
    waits.visible(manager.driver, by_test_id("split-none"))


# --------------------------------------------------------------------------
# Looking at what is there
# --------------------------------------------------------------------------


def test_previewing_a_picture_a_book_and_a_track(
    manager: FileManagerPage, api: ApiClient
) -> None:
    book = api.get(f"/books/{book_named(api, 'Tidewrack Core Rules')['id']}")
    _, *folders, filename = book["relative_path"].split("/")
    manager.enter("maps", "Harbour District")
    manager.context("Bell Tower.jpg", "preview-entry")
    image = waits.visible(manager.driver, by_test_id("preview-image"))
    waits.wait_for(
        manager.driver,
        lambda d: d.execute_script("return arguments[0].naturalWidth > 0;", image),
    )
    manager.click(by_test_id("close-preview"))

    manager.up()
    manager.up()
    manager.enter("books", *folders)
    manager.context(filename, "preview-entry")
    waits.visible(manager.driver, by_test_id("preview-page"), manager.settings.slow_timeout)
    manager.click(by_test_id("preview-next"))
    second = t("files.previewPageOf", page=2, total=book["page_count"])
    waits.wait_for(manager.driver, lambda d: manager.has_text_anywhere(second))
    manager.click(by_test_id("close-preview"))

    manager.click(L.title("files.libraryRoot", tag="button"))
    manager.enter("audio", "Sound Effects")
    manager.context("Splash.wav", "preview-entry")
    waits.visible(manager.driver, by_test_id("preview-audio"))


def test_downloading_a_folder_brings_everything_in_it(
    manager: FileManagerPage, tmp_path: pathlib.Path
) -> None:
    allow_downloads(manager.driver, tmp_path / "out")
    manager.enter("maps")
    manager.context("Harbour District", "download-folder")
    ArchiveDialog(manager.driver).download("zip")
    with zipfile.ZipFile(downloaded(manager.driver, tmp_path / "out", "*.zip")) as archive:
        inside = {pathlib.PurePosixPath(n).name for n in archive.namelist()}
    # The folder as it is on disk, so with a file Grimoire never lists.
    assert {"Bell Tower.jpg", "Sluice Room.png", "tags.json"} <= inside


# --------------------------------------------------------------------------
# Folders
# --------------------------------------------------------------------------


def test_creating_a_folder(manager: FileManagerPage, scratch: str, api: ApiClient) -> None:
    manager.enter("maps", scratch)
    waits.wait_for(manager.driver, lambda d: manager.has_text(t("files.emptyFolder")))
    manager.create_folder("Sub Folder")
    manager.entry("Sub Folder")
    assert _names(api, f"maps/{scratch}") == ["Sub Folder"]


def test_a_name_already_taken_is_refused(
    manager: FileManagerPage, scratch: str, api: ApiClient
) -> None:
    api.create_folder(f"maps/{scratch}", "Taken")
    manager.enter("maps", scratch)
    manager.click(by_test_id("new-folder-primary"))
    dialog = manager.dialog("files.newFolder")
    dialog.find_element(*L.aria("files.folderName", tag="input")).send_keys("Taken")
    dialog.find_element(*L.button("files.create")).click()
    waits.wait_for(manager.driver, lambda d: TAKEN in dialog.text)
    assert _names(api, f"maps/{scratch}") == ["Taken"]


@pytest.fixture
def shelf(api: ApiClient, destructive: None) -> Iterator[str]:
    """An empty folder under books/, where a game system would stand."""
    name = unique("shelf")
    api.create_folder("books", name)
    yield name
    remove_folder(api, f"books/{name}")


def test_setting_a_system_up_with_the_standard_categories(
    manager: FileManagerPage, shelf: str, api: ApiClient
) -> None:
    manager.enter("books")
    manager.context(shelf, "scaffold-categories")
    waits.wait_for(manager.driver, lambda d: len(_names(api, f"books/{shelf}")) > 5)
    made = _names(api, f"books/{shelf}")
    assert {"Core", "Supplements", "Adventures", "Homebrew"} <= set(made)
    # Doing it again, from the button for the folder being looked at, adds nothing.
    manager.enter(shelf)
    manager.entry("Core")
    manager.click(by_test_id("scaffold-primary"))
    manager.wait_for_flash(t("files.scaffoldNothingToDo"))
    assert _names(api, f"books/{shelf}") == made


def test_making_a_folder_a_container_of_systems(
    manager: FileManagerPage, shelf: str, api: ApiClient
) -> None:
    manager.enter("books")
    manager.context(shelf, "container-submenu", "kind-parent")
    manager.wait_for_chip(shelf, "files.kind.parent")
    # A container holds systems, so it is offered no categories of its own, but
    # a folder made inside it can be one.
    menu = manager.open_menu(shelf)
    assert not manager.menu_offers(menu, "scaffold-categories")
    manager.close_menu()
    manager.enter(shelf)
    manager.create_folder("Inner", kind="publisher")
    manager.wait_for_chip("Inner", "files.kind.publisher")

    manager.up()
    manager.context(shelf, "container-submenu", "kind-none")
    manager.wait_for_chip(shelf, "files.kind.parent", shown=False)


def test_containers_and_frames_are_only_offered_where_they_mean_something(
    manager: FileManagerPage,
) -> None:
    manager.enter("maps")
    menu = manager.open_menu("Wild Places")
    assert not manager.menu_offers(menu, "container-submenu")
    assert not manager.menu_offers(menu, "toggle-frames")
    manager.close_menu()
    manager.up()
    manager.enter("tokens")
    menu = manager.open_menu("Creatures")
    assert manager.menu_offers(menu, "toggle-frames")
    assert not manager.menu_offers(menu, "container-submenu")


def test_marking_a_folder_of_frames(
    manager: FileManagerPage, api: ApiClient, destructive: None
) -> None:
    def marked(name: str) -> bool:
        return next(e for e in api.browse("tokens")["entries"] if e["name"] == name)[
            "frames_container"
        ]

    with temporary_media(api, "tokens", "frames", {"E2E Ring.png": media.frame}) as (name, _):
        manager.click(L.button("files.refresh"))
        manager.enter("tokens")
        manager.context(name, "toggle-frames")
        manager.wait_for_chip(name, "files.framesContainer")
        assert marked(name)
        manager.context(name, "toggle-frames")
        manager.wait_for_chip(name, "files.framesContainer", shown=False)
        assert not marked(name)


def test_marking_a_folder_nsfw_and_sfw(manager: FileManagerPage, scratch: str) -> None:
    manager.enter("maps")
    manager.open_menu(scratch).find_element(*L.button("files.markNsfw")).click()
    manager.wait_for_chip(scratch, "files.nsfw")
    manager.open_menu(scratch).find_element(*L.button("files.markSfw")).click()
    manager.wait_for_chip(scratch, "files.nsfw", shown=False)


# --------------------------------------------------------------------------
# Uploading
# --------------------------------------------------------------------------


def test_uploading_files(
    manager: FileManagerPage,
    scratch: str,
    api: ApiClient,
    picture: pathlib.Path,
    tmp_path: pathlib.Path,
) -> None:
    second = tmp_path / "e2e-second.png"
    media.map_image(second)
    manager.enter("maps", scratch)
    manager.upload(picture, second)
    manager.entry(picture.name)
    manager.entry(second.name)
    finished = t("files.uploadFinished", done=2, total=2)
    waits.wait_for(manager.driver, lambda d: finished in manager.upload_panel())
    waits.wait_for(
        manager.driver,
        lambda d: set(_maps_in(api, scratch)) == {picture.name, second.name},
        timeout=manager.settings.slow_timeout,
        message="what was uploaded never reached the maps",
    )


def test_uploading_a_name_already_there_keeps_both(
    manager: FileManagerPage, scratch: str, api: ApiClient, picture: pathlib.Path
) -> None:
    api.upload_file(f"maps/{scratch}", picture)
    manager.enter("maps", scratch)
    manager.entry(picture.name)
    manager.upload(picture)
    waits.wait_for(manager.driver, lambda d: len(_names(api, f"maps/{scratch}")) == 2)
    copy = next(n for n in _names(api, f"maps/{scratch}") if n != picture.name)
    manager.entry(copy)
    assert copy.startswith(picture.stem) and copy.endswith(".png")


def test_a_file_the_folder_does_not_take_is_reported(
    manager: FileManagerPage, scratch: str, api: ApiClient, tmp_path: pathlib.Path
) -> None:
    wrong = tmp_path / "e2e-wrong.exe"
    wrong.write_bytes(b"MZ")
    manager.enter("maps", scratch)
    manager.upload(wrong)
    failed = t("files.uploadFailedCount", count=1)
    waits.wait_for(manager.driver, lambda d: failed in manager.upload_panel())
    assert wrong.name in manager.upload_panel()
    assert manager.has(by_test_id("retry-all"))
    assert _names(api, f"maps/{scratch}") == []


# --------------------------------------------------------------------------
# Renaming and moving
# --------------------------------------------------------------------------


@pytest.fixture
def filed(api: ApiClient, scratch: str) -> dict[str, dict]:
    """Two maps in the scratch folder, and a folder to move them to."""
    upload(api, f"maps/{scratch}", {"One.png": media.map_image, "Two.png": media.map_image})
    api.create_folder(f"maps/{scratch}", "Destination")
    scan(api)
    return _maps_in(api, scratch)


def test_a_file_renamed_and_moved_keeps_its_details(
    manager: FileManagerPage, scratch: str, api: ApiClient, filed: dict[str, dict]
) -> None:
    item = filed["One.png"]
    tag = f"e2etag{scratch[-6:]}"
    api.patch(f"/maps/{item['id']}", json={"tags": [tag]})
    try:
        manager.enter("maps", scratch)
        manager.context("One.png", "rename-entry")
        # The extension stands beside the field, out of reach.
        assert manager.find(by_test_id("rename-extension")).text == ".png"
        manager.rename_to("Renamed")
        manager.wait_dialog_closed()
        manager.entry("Renamed.png")

        manager.context("Renamed.png", "move-entry")
        manager.move_to(f"maps/{scratch}/Destination")
        manager.wait_gone("Renamed.png")
        assert _names(api, f"maps/{scratch}/Destination") == ["Renamed.png"]
        moved = api.get(f"/maps/{item['id']}")
        assert moved["relative_path"] == f"maps/{scratch}/Destination/Renamed.png"
        assert moved["tags"] == [tag]
    finally:
        api.delete_tag(tag)


def test_renaming_to_a_name_already_taken_is_refused(
    manager: FileManagerPage, scratch: str, api: ApiClient, filed: dict[str, dict]
) -> None:
    manager.enter("maps", scratch)
    manager.context("One.png", "rename-entry")
    dialog = manager.rename_to("Two")
    waits.wait_for(manager.driver, lambda d: TAKEN in dialog.text)
    assert _names(api, f"maps/{scratch}") == ["Destination", "One.png", "Two.png"]


def test_moving_several_to_the_other_pane(
    manager: FileManagerPage, scratch: str, api: ApiClient, filed: dict[str, dict]
) -> None:
    manager.enter("maps", scratch)
    manager.context("Destination", "pin-submenu", "pin-right")
    waits.visible(manager.driver, by_test_id("file-pane-secondary"))
    manager.select("One.png", "Two.png")
    manager.click(L.button("files.moveAcross", count=2))
    manager.entry("One.png", side="secondary")
    manager.entry("Two.png", side="secondary")
    manager.wait_gone("One.png")
    assert _names(api, f"maps/{scratch}/Destination") == ["One.png", "Two.png"]


def test_editing_an_items_details_from_the_tree(
    manager: FileManagerPage, scratch: str, api: ApiClient, filed: dict[str, dict]
) -> None:
    tag = f"e2etag{scratch[-6:]}"
    try:
        manager.enter("maps", scratch)
        manager.context("One.png", "edit-metadata")
        editor = MediaBulkEditDialog(manager.driver)
        editor.wait_showing("One.png")
        editor.set_field("tags", tag)
        # Saving an unchanged form says "saved" too, so be sure the typing landed.
        waits.wait_for(manager.driver, lambda d: editor.field_value("tags") == tag)
        editor.save()
        assert api.get(f"/maps/{filed['One.png']['id']}")["tags"] == [tag]
    finally:
        api.delete_tag(tag)


def test_rescanning_one_folder_finds_what_was_put_there(
    manager: FileManagerPage,
    managed_server,
    shelf: str,
    api: ApiClient,
) -> None:
    # Straight onto the disk, as somebody copying files in would.
    doc.pdf(managed_server.library / "books" / shelf / "Core" / "Copied In.pdf", "Copied In")
    manager.click(L.button("files.refresh"))
    manager.enter("books")
    manager.context(shelf, "rescan-entry")
    waits.wait_for(
        manager.driver,
        lambda d: any(b["title"] == "Copied In" for b in api.list_books(limit=500)),
        timeout=manager.settings.slow_timeout,
        message="the rescan never found the new book",
    )
    assert find_system(api, shelf)


# --------------------------------------------------------------------------
# Removing and deleting
# --------------------------------------------------------------------------


def test_removing_from_the_library_leaves_the_file(
    manager: FileManagerPage, scratch: str, api: ApiClient, filed: dict[str, dict]
) -> None:
    manager.enter("maps", scratch)
    manager.context("One.png", "delete-entry")
    # Nothing is deleted from the disk unless it is asked for each time.
    dialog = manager.dialog("files.removeTitle")
    assert dialog.find_element(*L.button("files.removeFromLibrary")).is_displayed()
    assert not manager.find(by_test_id("delete-files-toggle")).is_selected()
    manager.confirm_delete()
    manager.wait_for_chip("One.png", "files.indexed", shown=False)
    assert "One.png" in _names(api, f"maps/{scratch}")
    assert "One.png" not in _maps_in(api, scratch)
    # So a scan brings it back.
    scan(api, f"maps/{scratch}")
    assert "One.png" in _maps_in(api, scratch)


def test_deleting_a_file_for_good(
    manager: FileManagerPage, scratch: str, api: ApiClient, filed: dict[str, dict]
) -> None:
    manager.enter("maps", scratch)
    manager.context("One.png", "delete-entry")
    manager.set_delete_files(True)
    manager.dialog("files.deleteTitle")
    manager.confirm_delete()
    manager.wait_gone("One.png")
    assert _names(api, f"maps/{scratch}") == ["Destination", "Two.png"]
    assert "One.png" not in _maps_in(api, scratch)


def test_deleting_a_folder_with_files_wants_its_name_typed(
    manager: FileManagerPage, scratch: str, api: ApiClient, filed: dict[str, dict]
) -> None:
    api.create_folder(f"maps/{scratch}", "Full")
    api.post(
        "/files/move",
        json={"sources": [f"maps/{scratch}/One.png"], "destination": f"maps/{scratch}/Full"},
    )
    manager.enter("maps", scratch)
    manager.context("Full", "delete-entry")
    manager.set_delete_files(True)
    typed = ("id", "delete-confirm-name")
    assert manager.find(by_test_id("delete-confirm-target")).text == "Full"
    assert not manager.can_delete()
    manager.type_into(typed, "Ful")
    assert not manager.can_delete()
    manager.type_into(typed, "Full")
    manager.confirm_delete()
    manager.wait_gone("Full")

    # One with nothing in it only needs saying yes to.
    manager.context("Destination", "delete-entry")
    manager.set_delete_files(True)
    assert not manager.has(typed)
    manager.confirm_delete()
    manager.wait_gone("Destination")
    assert _names(api, f"maps/{scratch}") == ["Two.png"]


# --------------------------------------------------------------------------
# Who and where it is not for
# --------------------------------------------------------------------------


def test_only_admins_manage_files(
    as_user, driver: WebDriver, settings: Settings, temp_gm: dict
) -> None:
    as_user(temp_gm["username"], temp_gm["password"])
    page = FileManagerPage(driver, settings)
    page.open()
    page.wait_for_app_shell()
    waits.wait_for(driver, lambda d: page.has_text(t("files.adminOnly")))
    assert not page.has(by_test_id("file-list-primary"))


def test_a_read_only_library_can_be_looked_at_but_not_changed(launch, driver: WebDriver) -> None:
    server = launch()
    server.admin().wait_for_scan()
    folders = [server.library, *(p for p in server.library.rglob("*") if p.is_dir())]
    for folder in folders:
        folder.chmod(0o555)
    try:
        assert not os.access(server.library, os.W_OK)
        settings = server.settings()
        credentials = (settings.admin_username, settings.admin_password)
        authenticate(driver, settings, credentials, landing="/settings/files")
        page = FileManagerPage(driver, settings)
        page.wait_loaded()
        page.enter("maps", "Harbour District")
        page.entry("Bell Tower.jpg")
        assert page.has_text(t("files.readOnly"))
        for button in ("new-folder-primary", "upload-files-primary", "scaffold-primary"):
            assert not page.has(by_test_id(button))
        menu = page.open_menu("Bell Tower.jpg")
        assert page.menu_offers(menu, "preview-entry")
        for action in ("move-entry", "rename-entry"):
            assert not page.menu_offers(menu, action)
        page.close_menu()
        page.entry("Bell Tower.jpg").click()
        assert page.entry("Bell Tower.jpg").get_attribute("draggable") == "false"
        page.press(Keys.F2)
        waits.wait_for(driver, lambda d: page.has_text(t("files.readOnlyHint")))
        assert not page.has(page.DIALOG)

        # It can still be taken out of Grimoire, though never off the disk.
        page.context("Bell Tower.jpg", "delete-entry")
        page.dialog("files.removeTitle")
        assert not page.has(by_test_id("delete-files-toggle"))
        page.confirm_delete()
        page.wait_for_chip("Bell Tower.jpg", "files.indexed", shown=False)
        assert (server.library / "maps/Harbour District/Bell Tower.jpg").is_file()
    finally:
        for folder in folders:
            folder.chmod(0o755)
