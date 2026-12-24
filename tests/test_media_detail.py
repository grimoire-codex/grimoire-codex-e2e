"""Media item pages: /maps/:id, /tokens/:id, /audio/:id, /models/:id.

The shared surface runs once per kind: arriving from the gallery and going
back, previous/next within the folder (buttons and arrow keys) with its
position counter, favoriting, tagging the item and its folder, the download
link, and what a player is offered. Then what one kind has alone: a map's many
formats, its grid, versions and OTFBM setup, a token's adult-content mark, and
a track's cover. The editors, the audio player, 3D models and share links have
modules of their own.
"""
from __future__ import annotations

import json
import pathlib
import uuid
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.media_setup import media_named, temporary_media
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.gallery import KINDS, GalleryPage
from grimoire_e2e.pages.media_detail import ITEM_TAGS_KEY, MapDetailPage, MediaDetailPage
from grimoire_e2e.pages.system_editor import ImagePicker

pytestmark = pytest.mark.media_detail


@pytest.fixture(params=list(KINDS))
def kind(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture
def folder_items(api: ApiClient, kind: str) -> list[dict]:
    """The items of a leaf folder with at least three, in the gallery's name order."""
    groups = api.get(f"/{kind}/groups")["groups"]
    for group in sorted(groups, key=lambda g: g["count"]):
        if group["count"] < 3 or any(g["path"].startswith(group["path"] + "/") for g in groups):
            continue
        rows = api.get(f"/{kind}", params={"folder": group["path"], "limit": 500})[kind]
        return rows
    pytest.skip(f"{kind}: no folder of three or more items")


def display_name(item: dict) -> str:
    """What the page heads the item with: an audio track's own title, if it has one."""
    return item.get("title") or item["filename"]


@pytest.fixture
def detail(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, kind: str, folder_items: list[dict]
) -> tuple[MediaDetailPage, dict]:
    item = folder_items[1]
    page = MediaDetailPage(driver, settings, kind).open_item(item["id"])
    page.wait_loaded(display_name(item))
    return page, item


# --------------------------------------------------------------------------
# Navigation
# --------------------------------------------------------------------------


def test_arriving_from_the_gallery_and_going_back(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, kind: str
) -> None:
    gallery = GalleryPage(driver, settings, kind)
    gallery.open()
    gallery.wait_loaded()
    gallery.set_grouped(False)
    waits.wait_for(driver, lambda d: gallery.cards())
    item_id = gallery.card_ids()[0]
    gallery.cards()[0].click()

    page = MediaDetailPage(driver, settings, kind)
    waits.url_contains(driver, f"{KINDS[kind].route}/{item_id}")
    page.wait_for_app_shell()
    assert page.item_id() == item_id
    page.back()
    waits.wait_for(driver, lambda d: page.current_path == KINDS[kind].route)


def test_previous_and_next_walk_the_folder(
    detail: tuple[MediaDetailPage, dict], folder_items: list[dict]
) -> None:
    page, item = detail
    ids = [i["id"] for i in folder_items]
    page.wait_for_position(2, len(ids))
    page.next()
    page.wait_for_position(3, len(ids))
    assert page.item_id() == ids[2]
    page.previous()
    page.wait_for_position(2, len(ids))
    page.previous()
    page.wait_for_position(1, len(ids))
    assert page.item_id() == ids[0]
    assert not page.has_previous(), "the first item still offers one before it"


def test_arrow_keys_walk_the_folder(
    detail: tuple[MediaDetailPage, dict], folder_items: list[dict]
) -> None:
    page, _ = detail
    total = len(folder_items)
    page.wait_for_position(2, total)
    page.press("ArrowRight")
    page.wait_for_position(3, total)
    page.press("ArrowLeft")
    page.wait_for_position(2, total)


# --------------------------------------------------------------------------
# Favorites, tags, download
# --------------------------------------------------------------------------


@pytest.fixture
def unfavorite(
    api: ApiClient, kind: str, folder_items: list[dict], destructive: None
) -> Iterator[None]:
    item_type = KINDS[kind].item_type
    api.remove_favorite(item_type, folder_items[1]["id"])
    yield
    api.remove_favorite(item_type, folder_items[1]["id"])


def test_favoriting_survives_a_reload(
    detail: tuple[MediaDetailPage, dict], unfavorite: None
) -> None:
    page, item = detail
    assert not page.is_favorite()
    page.toggle_favorite()
    page.driver.refresh()
    page.wait_loaded(display_name(item))
    assert page.is_favorite()
    page.toggle_favorite()
    assert not page.is_favorite()


@pytest.fixture
def new_tag(api: ApiClient, destructive: None) -> Iterator[str]:
    tag = f"e2etag{uuid.uuid4().hex[:6]}"
    yield tag
    api.delete_tag(tag)


def test_tagging_an_item(detail: tuple[MediaDetailPage, dict], new_tag: str) -> None:
    page, item = detail
    page.add_item_tag(new_tag)
    page.driver.refresh()
    page.wait_loaded(display_name(item))
    assert new_tag in page.item_tag_names()


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: each detail page's tag save handler (saveMapTags, saveTokenTags, ...) "
        "ends with setEditing...(false), so adding one tag closes the editor. "
        "InlineTagEditor is designed to stay open, saving each change, until Done."
    ),
)
def test_the_tag_editor_stays_open_for_several_tags(
    detail: tuple[MediaDetailPage, dict], new_tag: str
) -> None:
    page, _ = detail
    box = page.open_item_tag_editor()
    box.send_keys(new_tag, "\n")
    waits.wait_for(
        page.driver,
        lambda d: d.find_elements(*L.aria_text(t("tags.removeTag", tag=new_tag), tag="button")),
    )
    # The pill shows from the editor's draft before the save request returns,
    # and the editor closes when it does — so "still open" has to hold for a
    # while, not just at the instant the pill appears.
    try:
        waits.wait_for(page.driver, lambda d: not page.tag_editor_open(), timeout=5)
        closed = True
    except waits.TimeoutException:
        closed = False
    assert not closed, "adding a tag closed the editor"


def test_tagging_a_folder_tags_everything_in_it(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    kind: str,
    new_tag: str,
) -> None:
    suffix, draw = {
        "maps": (".png", media.map_image),
        "tokens": (".png", media.token),
        "audio": (".wav", media.audio),
        "models": (".stl", media.model),
    }[kind]
    files = {f"{name}{suffix}": draw for name in ("Ebb", "Flood")}
    page = MediaDetailPage(driver, settings, kind)
    with temporary_media(api, kind, "tagged", files) as (_, made):
        tagged, neighbour = made.values()
        page.open_item(tagged["id"])
        page.wait_loaded(display_name(tagged))
        page.add_folder_tag(new_tag)
        page.open_item(neighbour["id"])
        page.wait_loaded(display_name(neighbour))
        assert new_tag in page.tags(f"{KINDS[kind].i18n}.detail.folderTags")
        assert new_tag not in page.item_tag_names(), "the folder's tag was put on the item too"


def test_the_download_link_serves_the_file(detail: tuple[MediaDetailPage, dict]) -> None:
    page, item = detail
    link = waits.wait_for(page.driver, lambda d: page.download_link(), message="no download link")
    got = page.fetched(link)
    assert (got["status"], got["size"]) == (200, item["file_size"])


def test_an_item_that_is_gone_says_so(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, kind: str
) -> None:
    page = MediaDetailPage(driver, settings, kind).open_item(str(uuid.uuid4()))
    page.wait_for_app_shell()
    waits.wait_for(driver, lambda d: page.has_text(t("common.notFound")))


@pytest.fixture
def players_page(
    as_user, driver: WebDriver, settings: Settings, temp_user: dict, kind: str,
    folder_items: list[dict],
) -> MediaDetailPage:
    as_user(temp_user["username"], temp_user["password"])
    page = MediaDetailPage(driver, settings, kind).open_item(folder_items[1]["id"])
    page.wait_loaded(display_name(folder_items[1]))
    return page


def test_a_player_can_look_at_an_item(
    players_page: MediaDetailPage, folder_items: list[dict]
) -> None:
    page = players_page
    page.wait_for_position(2, len(folder_items))
    link = waits.wait_for(page.driver, lambda d: page.download_link(), message="no download link")
    assert page.fetched(link)["status"] == 200
    assert not page.driver.find_elements("css selector", "input[id$='-is-explicit']")


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: the detail pages offer players the tag editors (canEdit is hard-coded on "
        "both TagSections, e.g. MapDetailView.tsx), but saving tags needs a GM or admin "
        "(require_gm_or_admin in backend/routers/maps/core.py), so it always fails."
    ),
)
def test_a_player_is_not_offered_the_tag_editors(
    players_page: MediaDetailPage, kind: str
) -> None:
    section = players_page.item_tags()
    name = t(ITEM_TAGS_KEY[kind])
    assert not section.find_elements(*L.aria("a11y.mediaDetail.editNamed", name=name))


def test_the_page_names_its_section(detail: tuple[MediaDetailPage, dict], kind: str) -> None:
    page, _ = detail
    assert page.has_text(t(f"{KINDS[kind].i18n}.detail.title"))


# --------------------------------------------------------------------------
# Maps, one format at a time
# --------------------------------------------------------------------------


@pytest.fixture
def maps(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> MapDetailPage:
    return MapDetailPage(driver, settings)


def _open(page: MediaDetailPage, item: dict) -> None:
    page.open_item(item["id"])
    page.wait_loaded(display_name(item))


def _drawn(page: MediaDetailPage, element: WebElement) -> None:
    """Wait until a picture or clip has really arrived, rather than only its element."""
    waits.wait_for(
        page.driver,
        lambda d: d.execute_script(
            "const e = arguments[0]; return e.tagName === 'VIDEO'"
            " ? e.readyState >= 1 && e.videoWidth > 0 : e.complete && e.naturalWidth > 0;",
            element,
        ),
        timeout=page.settings.slow_timeout,
        message=f"{element.tag_name} never loaded",
    )


@pytest.mark.parametrize("filename", ["Bell Tower.jpg", "Stone Circle.webp", "Firefly Marsh.gif"])
def test_a_map_image_shows(maps: MapDetailPage, api: ApiClient, filename: str) -> None:
    item = media_named(api, "maps", filename)
    _open(maps, item)
    image = waits.visible(maps.driver, ("css selector", f'main img[src*="/maps/{item["id"]}"]'))
    _drawn(maps, image)


def test_an_animated_map_plays_as_video(maps: MapDetailPage, api: ApiClient) -> None:
    item = media_named(api, "maps", "Drifting Fog.webm")
    _open(maps, item)
    video = waits.visible(maps.driver, ("css selector", "main video"))
    _drawn(maps, video)
    assert not maps.has(maps.EDIT_GRID), "a clip has no grid to correct"


def test_a_universal_vtt_map_shows_its_image_and_what_it_holds(
    maps: MapDetailPage, api: ApiClient
) -> None:
    _open(maps, media_named(api, "maps", "Harbour Gate.uvtt"))
    _drawn(maps, waits.visible(maps.driver, ("css selector", "main img")))
    maps.wait_for_grid("16", "12")
    assert [maps.detail(k) for k in ("vttWalls", "vttPortals", "vttLights")] == ["2", "1", "1"]


def test_a_pdf_map_turns_its_pages(maps: MapDetailPage, api: ApiClient) -> None:
    _open(maps, media_named(api, "maps", "Hex Atlas.pdf"))
    maps.wait_for_page(1)
    maps.click(L.aria("reader.nextPage", tag="button"))
    maps.wait_for_page(2)
    maps.click(L.aria("reader.previousPage", tag="button"))
    maps.wait_for_page(1)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: MapDetailView.tsx always runs useImageGestures, whose arrow keys go to the "
        "next map (hooks/useArrowKeyNavigation.ts), and MapPdfViewer.tsx listens for the same "
        "keys to turn the page. Both act, so Right leaves a PDF map instead of turning it."
    ),
)
def test_the_arrow_keys_turn_the_pages_of_a_pdf_map(maps: MapDetailPage, api: ApiClient) -> None:
    item = media_named(api, "maps", "Hex Atlas.pdf")
    _open(maps, item)
    maps.wait_for_page(1)
    # The key does nothing at all until the maps beside this one are known.
    maps.wait_for_position(3, len(api.get("/maps", params={"folder": "Wild Places"})["maps"]))
    maps.press("ArrowRight")
    waits.wait_for(
        maps.driver, lambda d: maps.item_id() != item["id"] or maps.page_number() == 2
    )
    assert maps.item_id() == item["id"], "the key went on to the next map"


def test_a_pdf_map_opens_as_a_spread_and_remembers(maps: MapDetailPage, api: ApiClient) -> None:
    item = media_named(api, "maps", "Hex Atlas.pdf")
    _open(maps, item)
    maps.wait_for_page(1)
    spread = L.title("reader.spread", tag="button")
    maps.click(spread)
    waits.wait_for(maps.driver, lambda d: maps.find(spread).get_attribute("aria-pressed") == "true")
    maps.driver.refresh()
    maps.wait_loaded(display_name(item))
    assert maps.find(spread).get_attribute("aria-pressed") == "true"


def test_an_archive_can_only_be_downloaded(maps: MapDetailPage, api: ApiClient) -> None:
    item = media_named(api, "maps", "Layered Sources.zip")
    _open(maps, item)
    assert maps.has_text(t("common.archiveNotViewable"))
    got = maps.fetched(maps.download_link())
    assert (got["status"], got["size"]) == (200, item["file_size"])


def test_a_map_downloads_as_universal_vtt(maps: MapDetailPage, api: ApiClient) -> None:
    item = media_named(api, "maps", "Flooded Crypt (16x12).jpg")
    _open(maps, item)
    assert maps.download_link(), "the download menu never offered the file itself"
    link = maps.driver.find_element("css selector", '[role="menu"] a[href*="/export.uvtt"]')
    text = maps.driver.execute_async_script(
        "fetch(arguments[0]).then(r => r.text()).then(arguments[1]);", link.get_attribute("href")
    )
    made = json.loads(text)
    assert made["resolution"]["map_size"] == {"x": 16, "y": 12}
    assert made["resolution"]["pixels_per_grid"] == 50
    assert made["image"], "the picture was left out"


# --------------------------------------------------------------------------
# A map's grid
# --------------------------------------------------------------------------


def test_a_grid_is_read_from_the_file_name(maps: MapDetailPage, api: ApiClient) -> None:
    _open(maps, media_named(api, "maps", "Flooded Crypt (16x12).jpg"))
    maps.wait_for_grid("16", "12")
    assert maps.has_text(t("maps.detail.gridSourceFilename"))


@pytest.fixture
def ungridded(api: ApiClient, destructive: None) -> Iterator[dict]:
    item = media_named(api, "maps", "Kelp Garden.jpg")
    yield item
    api.patch(f"/maps/{item['id']}", json={"grid_width": 0, "grid_height": 0, "grid_px": 0})


def test_correcting_a_grid_and_resetting_it(maps: MapDetailPage, ungridded: dict) -> None:
    _open(maps, ungridded)
    guessed = maps.grid()
    maps.set_grid("16", "12", "50")
    maps.wait_for_grid("16", "12")
    maps.driver.refresh()
    maps.wait_loaded(ungridded["filename"])
    maps.wait_for_grid("16", "12")
    assert maps.has_text(t("maps.detail.gridSourceManual"))

    maps.reset_grid()
    waits.wait_for(maps.driver, lambda d: maps.grid() == guessed)


def test_a_grid_with_cells_that_are_not_square_is_questioned(
    maps: MapDetailPage, ungridded: dict
) -> None:
    _open(maps, ungridded)
    maps.set_grid("16", "3", "50")
    waits.visible(maps.driver, L.button("maps.detail.gridSaveAnyway")).click()
    maps.wait_for_grid("16", "3")


# --------------------------------------------------------------------------
# Versions of one map, and OTFBM
# --------------------------------------------------------------------------


def test_switching_between_versions(maps: MapDetailPage, api: ApiClient, destructive: None) -> None:
    files = {"Reef.png": media.map_image, "Reef night.png": media.map_image}
    with temporary_media(api, "maps", "versions", files) as (_, made):
        main, night = made["Reef.png"], made["Reef night.png"]
        api.post(
            "/duplicates/link",
            json={
                "resource_type": "map",
                "parent_id": main["id"],
                "children": [{"id": night["id"], "kind": "gridless", "label": "Night"}],
            },
        )
        _open(maps, main)
        assert len(maps.versions()) == 2
        maps.switch_to_version("Reef night.png")
        maps.wait_loaded("Reef night.png")
        assert maps.item_id() == night["id"]
        maps.switch_to_version("Reef.png")
        maps.wait_loaded("Reef.png")
        assert maps.item_id() == main["id"]


def test_setting_a_map_up_for_otfbm(maps: MapDetailPage, api: ApiClient, destructive: None) -> None:
    item = media_named(api, "maps", "Flooded Crypt (16x12).jpg")
    _open(maps, item)
    maps.more_menu_item("maps.otfbm.menuLabel").click()
    maps.wait_for_dialog_titled("maps.otfbm.title")
    waits.wait_for(maps.driver, lambda d: maps.find(maps.OTFBM_CELL).get_attribute("value"))
    try:
        maps.click(L.button("maps.otfbm.createLink"))
        command = maps.find(maps.OTFBM_COMMAND).get_attribute("value")
        assert command.startswith("!map ") and "16x12" in command
        link = api.get("/share-links", params={"resource_id": item["id"]})[0]
        assert link["file_url"] in command
        # The address in it is for a site with no account here.
        got = maps.driver.execute_async_script(
            "fetch(arguments[0], {credentials: 'omit'})"
            ".then(r => arguments[1]([r.status, r.headers.get('content-type')]));",
            link["file_url"],
        )
        assert got[0] == 200 and got[1].startswith("image/")
    finally:
        for link in api.get("/share-links", params={"resource_id": item["id"]}):
            api.delete(f"/share-links/{link['id']}")


# --------------------------------------------------------------------------
# Tokens and tracks
# --------------------------------------------------------------------------


def test_a_token_opens_in_the_token_editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    token = media_named(api, "tokens", "Net Mender.png")
    page = MediaDetailPage(driver, settings, "tokens")
    _open(page, token)
    page.click(L.aria("tokenEditor.title", tag="a"))
    waits.url_contains(driver, f"/tokens/{token['id']}/editor")


def test_marking_a_token_as_adult_content(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient, destructive: None
) -> None:
    token = media_named(api, "tokens", "Eel Knight.webp")
    page = MediaDetailPage(driver, settings, "tokens")
    box = ("id", "token-is-explicit")
    try:
        _open(page, token)
        assert not page.find(box).is_selected()
        page.click(box)
        waits.wait_for(driver, lambda d: api.get(f"/tokens/{token['id']}")["is_explicit"])
        driver.refresh()
        page.wait_loaded(token["filename"])
        assert page.find(box).is_selected()
    finally:
        api.patch(f"/tokens/{token['id']}", json={"is_explicit": False})


def test_giving_a_track_a_cover_and_taking_it_away(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    tmp_path: pathlib.Path,
    destructive: None,
) -> None:
    # Not in a folder with a cover.jpg, which would stand in for one.
    track = media_named(api, "audio", "Splash.wav")
    page = MediaDetailPage(driver, settings, "audio")
    picture = tmp_path / "wave.png"
    media.token(picture)
    try:
        _open(page, track)
        page.click(L.button("audio.detail.setCover"))
        picker = ImagePicker(driver, settings)
        picker.upload(picture)
        picker.save()
        artwork = f'main img[src*="/audio/{track["id"]}/artwork"]'
        _drawn(page, waits.visible(driver, ("css selector", artwork)))

        page.click(L.button("audio.detail.changeCover"))
        picker.root.find_element(*L.button("imagePicker.remove")).click()
        waits.visible(driver, L.button("audio.detail.setCover"))
        assert not driver.find_elements("css selector", artwork)
    finally:
        if api.get(f"/audio/{track['id']}")["has_cover"]:
            api.delete(f"/audio/{track['id']}/cover")
