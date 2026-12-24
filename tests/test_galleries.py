"""The media galleries: /maps, /tokens, /audio and /models.

The four are one component driven by a per-kind config, so the tests of what
the config changes run once per gallery: the collection-size header, folders
(everything starts collapsed; opening one loads its items), the flat layout and
its links to detail pages, search, the favorites filter, bulk selection and the
empty collection. What behaves the same everywhere runs on one of them: folder
pages and the path bar, pins, folder tags, filtering by tag, saved filters,
sorting, view modes, bulk tagging and bulk edit, downloads, and what players
don't get.

Folder contents are checked against the list endpoint's `folder` filter —
the API is the oracle for what a folder holds; the assertions are on the
browser.
"""
from __future__ import annotations

import pathlib
import tarfile
import uuid
import zipfile
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.media_setup import temporary_media
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.gallery import KINDS, GalleryPage, MediaBulkEditDialog, card_name
from grimoire_e2e.session import authenticate

pytestmark = pytest.mark.gallery


@pytest.fixture(params=list(KINDS))
def kind(request: pytest.FixtureRequest) -> str:
    return request.param


# --------------------------------------------------------------------------
# What the server holds
# --------------------------------------------------------------------------


def _items(api: ApiClient, kind: str, **params) -> list[dict]:
    return api.get(f"/{kind}", params={"limit": 500, **params})[kind]


def _ids(items: list[dict]) -> set[str]:
    return {i["id"] for i in items}


def _item(api: ApiClient, kind: str, filename: str) -> dict:
    return next(i for i in _items(api, kind) if i["filename"] == filename)


def _top_folders(api: ApiClient, kind: str) -> dict[str, int]:
    """Top-level folder -> how many items sit anywhere beneath it."""
    out: dict[str, int] = {}
    for group in api.get(f"/{kind}/groups")["groups"]:
        top = group["path"].split("/", 1)[0]
        out[top] = out.get(top, 0) + group["count"]
    return out


#: A folder of each collection in the mock library with nothing beneath it.
LEAF = {
    "maps": "Wild Places",
    "tokens": "Creatures",
    "audio": "Harbour Nights",
    "models": "Dockside Terrain",
}


def _gallery(driver: WebDriver, settings: Settings, kind: str, query: str = "") -> GalleryPage:
    page = GalleryPage(driver, settings, kind)
    page.path += query
    page.open()
    page.wait_loaded()
    return page


@pytest.fixture
def gallery(as_admin: LoginPage, driver: WebDriver, settings: Settings, kind: str) -> GalleryPage:
    return _gallery(driver, settings, kind)


@pytest.fixture
def maps(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> GalleryPage:
    return _gallery(driver, settings, "maps")


# --------------------------------------------------------------------------
# Header and folders, in every gallery
# --------------------------------------------------------------------------


def test_folders_are_listed_collapsed_with_their_counts(
    gallery: GalleryPage, api: ApiClient, kind: str
) -> None:
    gallery.wait_for_subtitle("subtitle", count=len(_items(api, kind)))
    for folder, count in _top_folders(api, kind).items():
        assert not gallery.folder_expanded(folder), f"{folder} started expanded"
        expected = t(f"{gallery.kind.i18n}.{gallery.kind.count_key}", count=count)
        assert expected in waits.safe_text(gallery.folder_row(folder))
    assert not gallery.cards(), "collapsed folders still rendered cards"


def test_opening_a_folder_shows_its_items(gallery: GalleryPage, api: ApiClient, kind: str) -> None:
    gallery.toggle_folder(LEAF[kind])
    gallery.wait_for_cards(_ids(_items(api, kind, folder=LEAF[kind])))
    gallery.toggle_folder(LEAF[kind])
    waits.wait_for(gallery.driver, lambda d: not gallery.cards())


def test_a_card_opens_its_detail_page(
    gallery: GalleryPage, api: ApiClient, kind: str
) -> None:
    gallery.set_grouped(False)
    gallery.wait_for_cards(_ids(_items(api, kind)))
    item_id = gallery.card_ids()[-1]
    gallery.card(item_id).click()
    waits.url_contains(gallery.driver, f"{gallery.kind.route}/{item_id}")


def test_searching_narrows_the_gallery_and_clears(
    gallery: GalleryPage, api: ApiClient, kind: str
) -> None:
    total = len(_items(api, kind))
    target = _items(api, kind, folder=LEAF[kind])[-1]
    gallery.set_grouped(False)
    gallery.search(target["filename"])
    gallery.wait_for_cards([target["id"]])
    # One match, said in the singular.
    gallery.wait_for_subtitle("subtitleFiltered", count=1, total=total)

    gallery.clear_search()
    gallery.wait_for_subtitle("subtitle", count=total)

    gallery.search("zzqx-no-such-file-e2e")
    waits.wait_for(
        gallery.driver,
        lambda d: gallery.empty_text()
        == t(f"{gallery.kind.i18n}.{gallery.kind.empty_key}Filter"),
        message="no-match empty state never showed",
    )


@pytest.fixture
def favorite_item(api: ApiClient, kind: str, destructive: None) -> Iterator[dict]:
    item = _items(api, kind, folder=LEAF[kind])[0]
    api.add_favorite(KINDS[kind].item_type, item["id"])
    try:
        yield item
    finally:
        api.remove_favorite(KINDS[kind].item_type, item["id"])


def test_favorites_filter_shows_only_favorites(favorite_item: dict, gallery: GalleryPage) -> None:
    gallery.set_grouped(False)
    modal = gallery.bar.open_filters()
    modal.set_toggle("sortFilter.filterFavorites", True)
    gallery.wait_for_cards([favorite_item["id"]])
    # The list reloads behind the dialog without taking it down.
    assert modal.is_open()
    modal.close()
    assert gallery.bar.active_filter_count() == 1


def test_bulk_tagging_items(
    gallery: GalleryPage, api: ApiClient, kind: str, new_tag: str
) -> None:
    items = _items(api, kind, folder=LEAF[kind])[:2]
    gallery.set_grouped(False)
    bar = gallery.bar.enter_select_mode()
    bar.wait_for_count(0)
    gallery.select_cards(*(card_name(kind, i) for i in items))
    bar.wait_for_count(2)
    bar.add_tags(new_tag)
    bar.done()

    # Saved: the tag filter finds just those two after a fresh load.
    page = _gallery(gallery.driver, gallery.settings, kind)
    page.set_grouped(False)
    modal = page.bar.open_filters()
    modal.pick_tags(new_tag)
    modal.close()
    page.wait_for_cards(_ids(items))


def test_empty_collections_say_where_to_put_files(launch, driver: WebDriver) -> None:
    server = launch(empty=True)
    api = server.admin()
    api.wait_for_scan()
    settings = server.settings()
    authenticate(
        driver, settings, (settings.admin_username, settings.admin_password), landing="/maps"
    )
    for kind, config in KINDS.items():
        page = _gallery(driver, settings, kind)
        assert page.empty_text() == t(f"{config.i18n}.{config.empty_key}")
        assert not page.folder_headers()


# --------------------------------------------------------------------------
# Folders: pages of their own, pins and tags
# --------------------------------------------------------------------------


def test_expand_all_then_collapse_all(maps: GalleryPage, api: ApiClient) -> None:
    folders = [*_top_folders(api, "maps"), "Under Tunnels"]
    maps.expand_all()
    waits.wait_for(maps.driver, lambda d: all(maps.folder_expanded(f) for f in folders))
    maps.wait_for_cards(_ids(_items(api, "maps")))
    maps.collapse_all()
    waits.wait_for(maps.driver, lambda d: not maps.cards())


def test_a_folder_opens_on_a_page_of_its_own(maps: GalleryPage, api: ApiClient) -> None:
    maps.open_folder_page("Harbour District")
    count = _top_folders(api, "maps")["Harbour District"]
    maps.wait_for_subtitle("mapCount", count=count)
    assert not maps.bar.can_clear(), "an open folder counted as a filter"
    maps.toggle_folder("Under Tunnels")
    inside = _ids(_items(api, "maps", folder="Harbour District/Under Tunnels"))
    waits.wait_for(maps.driver, lambda d: inside <= set(maps.card_ids()))

    # A folder inside is opened in turn, and the page keeps its own address.
    maps.open_folder_page("Under Tunnels")
    maps.wait_for_cards(inside)
    maps.driver.refresh()
    maps.wait_for_cards(inside)
    assert maps.heading() == "Under Tunnels"
    assert maps.path_links() == [t("maps.title"), "Harbour District"]

    maps.climb_to("Harbour District")
    waits.wait_for(maps.driver, lambda d: maps.heading() == "Harbour District")
    maps.step_sideways("Harbour District", "Wild Places")
    maps.expand_all()
    maps.wait_for_cards(_ids(_items(api, "maps", folder="Wild Places")))
    maps.climb_to(t("maps.title"))
    waits.wait_for(maps.driver, lambda d: maps.heading() == t("maps.title"))


@pytest.fixture
def no_pins(api: ApiClient, destructive: None) -> Iterator[None]:
    yield
    for pin in api.get("/pins", params={"collection": "maps"})["pins"]:
        api.delete(f"/pins/{pin['id']}")


def test_pinning_a_folder(maps: GalleryPage, no_pins: None) -> None:
    assert maps.pinned() == []
    maps.pin("Wild Places").click()
    waits.wait_for(maps.driver, lambda d: maps.pinned() == ["Wild Places"])
    maps.driver.refresh()
    maps.wait_loaded()
    waits.wait_for(maps.driver, lambda d: maps.pinned() == ["Wild Places"])
    assert maps.pin("Wild Places").get_attribute("aria-pressed") == "true"

    # A pin is a way straight to the folder's page.
    maps.click(L.title("pins.unpinTitle", tag="button", name="Wild Places"))
    waits.wait_for(maps.driver, lambda d: maps.pinned() == [])
    maps.pin("Wild Places").click()
    waits.wait_for(maps.driver, lambda d: maps.pinned() == ["Wild Places"])
    maps.driver.find_element("link text", "Wild Places").click()
    waits.wait_for(maps.driver, lambda d: maps.heading() == "Wild Places")

    maps.click(L.aria("pins.unpin", tag="button", name="Wild Places"))
    waits.wait_for(maps.driver, lambda d: maps.pinned() == [])


@pytest.fixture
def new_tag(api: ApiClient, destructive: None) -> Iterator[str]:
    tag = f"e2etag{uuid.uuid4().hex[:6]}"
    try:
        yield tag
    finally:
        api.delete_tag(tag)


def test_a_folders_tag_finds_everything_in_it(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient, new_tag: str
) -> None:
    files = {"Ebb.png": media.map_image, "Flood.png": media.map_image}
    with temporary_media(api, "maps", "tides", files) as (folder, made):
        maps = _gallery(driver, settings, "maps")
        maps.tag_folder(folder, new_tag)
        maps.driver.refresh()
        maps.wait_loaded()
        # Shown with a capital, whatever was typed.
        assert maps.folder_tags(folder) == [new_tag.capitalize()]

        modal = maps.bar.open_filters()
        modal.pick_tags(new_tag)
        modal.close()
        waits.wait_for(maps.driver, lambda d: len(maps.folder_headers()) == 1)
        maps.toggle_folder(folder)
        maps.wait_for_cards(_ids(made.values()))


# --------------------------------------------------------------------------
# Filters, sorting and layout
# --------------------------------------------------------------------------


def test_filtering_by_tag_is_kept_in_the_address(maps: GalleryPage, api: ApiClient) -> None:
    # Both tags come from the folder's tags.json in the mock library.
    maps.set_grouped(False)
    modal = maps.bar.open_filters()
    modal.pick_tags("Underground")
    modal.close()
    tagged = [_item(api, "maps", "Salt Mine.jpg")["id"]]
    maps.wait_for_cards(tagged)

    address = maps.driver.current_url
    maps.driver.get(maps.settings.url("/library"))
    maps.wait_for_app_shell()
    maps.driver.get(address)
    maps.wait_loaded()
    assert maps.bar.active_filter_count() == 1
    maps.bar.clear_filters()
    maps.wait_for_subtitle("subtitle", count=len(_items(api, "maps")))


@pytest.fixture
def filter_name(api: ApiClient, destructive: None) -> Iterator[str]:
    name = unique("filter")
    try:
        yield name
    finally:
        for saved in api.list_saved_filters("maps"):
            if saved["name"] == name:
                api.delete_saved_filter(saved["id"])


def test_a_saved_filter_applies_on_a_later_visit(
    maps: GalleryPage, api: ApiClient, filter_name: str
) -> None:
    modal = maps.bar.open_filters()
    modal.pick_tags("Underground")
    modal.save_preset(filter_name)
    modal.close()

    page = _gallery(maps.driver, maps.settings, "maps")
    page.set_grouped(False)
    page.bar.toggle_saved_menu()
    page.bar.apply_saved(filter_name)
    page.wait_for_cards([_item(api, "maps", "Salt Mine.jpg")["id"]])


def test_sorting_the_flat_list(maps: GalleryPage, api: ApiClient) -> None:
    maps.set_grouped(False)
    maps.bar.sort_by("name")
    names = sorted((i["filename"] for i in _items(api, "maps")), key=str.casefold)

    def shown() -> list[str]:
        # A card's label is its name, then its size.
        return [label.rsplit(", ", 1)[0] for label in maps.card_labels()]

    waits.wait_for(maps.driver, lambda d: shown() == names, message="not sorted by name")
    maps.bar.set_order("desc")
    waits.wait_for(maps.driver, lambda d: shown() == names[::-1], message="not reversed")

    maps.bar.sort_by("size")
    largest = max(_items(api, "maps"), key=lambda i: i["file_size"])["filename"]
    waits.wait_for(maps.driver, lambda d: shown() and shown()[0] == largest)


def test_the_view_mode_is_remembered(maps: GalleryPage) -> None:
    maps.set_grouped(False)
    start = maps.bar.view_mode()
    seen = [start]
    for _ in range(2):
        seen.append(maps.bar.cycle_view_mode())
        waits.wait_for(maps.driver, lambda d: maps.cards())
    assert len(set(seen)) == 3
    maps.driver.refresh()
    maps.wait_loaded()
    assert maps.bar.view_mode() == seen[-1]


def test_slash_jumps_to_the_search_box(maps: GalleryPage) -> None:
    maps.driver.execute_script(
        "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: '/', bubbles: true}));"
    )
    waits.wait_for(maps.driver, lambda d: d.switch_to.active_element == maps.search_box)


# --------------------------------------------------------------------------
# Bulk edit, downloads and roles
# --------------------------------------------------------------------------


@pytest.fixture
def original_maps(api: ApiClient, destructive: None) -> Iterator[None]:
    """Puts back what a bulk edit changes on two maps."""
    before = [
        api.get(f"/maps/{_item(api, 'maps', name)['id']}")
        for name in ("Bell Tower.jpg", "Kelp Garden.jpg")
    ]
    yield
    for item in before:
        fields = {"tags": item["tags"], "grid_size": item["grid_size"]}
        api.patch(f"/maps/{item['id']}", json=fields)


def _bulk_edit_two(page: GalleryPage) -> MediaBulkEditDialog:
    page.set_grouped(False)
    bar = page.bar.enter_select_mode()
    page.select_cards("Bell Tower.jpg", "Kelp Garden.jpg")
    bar.open_bulk_edit()
    dialog = MediaBulkEditDialog(page.driver)
    dialog.wait_showing("Bell Tower.jpg")
    return dialog


def test_bulk_editing_maps_together(
    maps: GalleryPage, api: ApiClient, new_tag: str, original_maps: None
) -> None:
    dialog = _bulk_edit_two(maps)
    dialog.set_field("tags", new_tag)
    dialog.apply_to_all(2, "bulkEdit.field_tags")
    dialog.next()
    dialog.wait_showing("Kelp Garden.jpg")
    assert dialog.field_value("tags") == new_tag
    dialog.save()

    page = _gallery(maps.driver, maps.settings, "maps")
    page.set_grouped(False)
    modal = page.bar.open_filters()
    modal.pick_tags(new_tag)
    modal.close()
    page.wait_for_cards(_item(api, "maps", n)["id"] for n in ("Bell Tower.jpg", "Kelp Garden.jpg"))


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: the bulk editor's Grid size is saved but never comes back. GET /maps lists no "
        "grid_size (MapOut in backend/routers/maps/_schemas.py), which is what the editor fills "
        "the field from, so it opens empty again; no page shows the value either."
    ),
)
def test_a_bulk_edited_grid_size_comes_back(maps: GalleryPage, original_maps: None) -> None:
    dialog = _bulk_edit_two(maps)
    dialog.set_field("gridSize", "24x18")
    dialog.save()
    page = _gallery(maps.driver, maps.settings, "maps")
    assert _bulk_edit_two(page).field_value("gridSize") == "24x18"


def test_closing_a_bulk_edit_asks_before_losing_changes(maps: GalleryPage) -> None:
    dialog = _bulk_edit_two(maps)
    dialog.set_field("tags", "e2e-not-saved")
    dialog.request_close()
    dialog.keep_editing()
    assert dialog.field_value("tags") == "e2e-not-saved"
    dialog.request_close()
    dialog.discard()


def test_ticking_a_folder_selects_what_is_in_it(maps: GalleryPage) -> None:
    bar = maps.bar.enter_select_mode()
    maps.toggle_folder("Wild Places")
    waits.visible(maps.driver, L.aria("bulk.selectItem", name="Windmill Hill.png"))
    maps.folder_select("Wild Places")
    waits.wait_for(
        maps.driver,
        lambda d: maps.card_toggle("Windmill Hill.png").get_attribute("aria-pressed") == "true",
    )
    assert t("common.nothingSelected") not in bar.status_text()
    maps.folder_select("Wild Places")
    bar.wait_for_count(0)


def test_downloading_a_folder(
    maps: GalleryPage, driver: WebDriver, api: ApiClient, tmp_path: pathlib.Path
) -> None:
    allow_downloads(driver, tmp_path / "zip")
    expected = {i["filename"] for i in _items(api, "maps", folder="Wild Places")}
    maps.download_folder("Wild Places").download()
    with zipfile.ZipFile(downloaded(driver, tmp_path / "zip", "*.zip")) as archive:
        assert {pathlib.PurePath(n).name for n in archive.namelist()} == expected
        assert archive.testzip() is None

    # A folder with folders in it brings them along.
    allow_downloads(driver, tmp_path / "tar")
    maps.download_folder("Harbour District").download("tar.gz")
    with tarfile.open(downloaded(driver, tmp_path / "tar", "*.tar.gz")) as archive:
        names = archive.getnames()
    assert any(n.endswith("Under Tunnels/Cistern.webp") for n in names), names


def test_players_can_look_but_not_organise(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user, kind: str
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = _gallery(driver, settings, kind)
    row = page.folder_row(LEAF[kind])
    assert t(f"{page.kind.i18n}.download") in row.text
    assert not page.bar.has_select_mode()
    assert t(f"{page.kind.i18n}.addTags") not in row.text
    assert t(f"{page.kind.i18n}.editTags") not in row.text


# --------------------------------------------------------------------------
# Features only one gallery has
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "button"), [("maps", "maps.vtt.title"), ("tokens", "tokenEditor.title")]
)
def test_the_header_opens_the_standalone_editor(gallery: GalleryPage, button: str) -> None:
    gallery.click(L.text(button, tag="a"))
    waits.url_contains(gallery.driver, f"{gallery.kind.route}/editor")


def test_token_frame_folders_are_badged(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _gallery(driver, settings, "tokens")
    assert t("tokens.framesFolder") in waits.safe_text(page.folder_header("Ring Frames"))
    assert t("tokens.framesFolder") not in waits.safe_text(page.folder_header("Creatures"))
