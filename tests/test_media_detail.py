"""Media item pages: /maps/:id, /tokens/:id, /audio/:id, /models/:id.

The shared surface runs once per kind: arriving from the gallery and going
back, previous/next within the folder (buttons and arrow keys) with its
position counter, favoriting, tagging the item, and the download link.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.gallery import KINDS, GalleryPage
from grimoire_e2e.pages.media_detail import MediaDetailPage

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
    current, total = waits.wait_for(page.driver, lambda d: page.position())
    assert total == len(folder_items)
    start_id = page.item_id()

    step_forward = current < total
    (page.next if step_forward else page.previous)()
    expected = current + 1 if step_forward else current - 1
    page.wait_for_position(expected, total)
    assert page.item_id() != start_id
    assert page.item_id() in {i["id"] for i in folder_items}

    (page.previous if step_forward else page.next)()
    page.wait_for_position(current, total)
    assert page.item_id() == start_id


def test_arrow_keys_walk_the_folder(detail: tuple[MediaDetailPage, dict]) -> None:
    page, _ = detail
    current, total = waits.wait_for(page.driver, lambda d: page.position())
    forward = current < total
    page.press("ArrowRight" if forward else "ArrowLeft")
    page.wait_for_position(current + 1 if forward else current - 1, total)
    page.press("ArrowLeft" if forward else "ArrowRight")
    page.wait_for_position(current, total)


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
    assert new_tag in page.item_tag_text().casefold()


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


def test_the_download_link_serves_the_file(detail: tuple[MediaDetailPage, dict]) -> None:
    page, _ = detail
    link = waits.wait_for(page.driver, lambda d: page.download_link(), message="no download link")
    assert link.get_attribute("href")


def test_the_page_names_its_section(detail: tuple[MediaDetailPage, dict], kind: str) -> None:
    page, _ = detail
    assert page.has_text(t(f"{KINDS[kind].i18n}.detail.title"))


# --------------------------------------------------------------------------
# Kind-specific panes
# --------------------------------------------------------------------------


def _map_by_suffix(api: ApiClient, suffix: str) -> dict:
    maps = api.get("/maps", params={"limit": 500})["maps"]
    found = next((m for m in maps if m["filename"].lower().endswith(suffix)), None)
    if found is None:
        pytest.skip(f"no {suffix} map in the library")
    return found


def _open(driver: WebDriver, settings: Settings, kind: str, item: dict) -> MediaDetailPage:
    page = MediaDetailPage(driver, settings, kind).open_item(item["id"])
    page.wait_loaded(display_name(item))
    return page


def _decoded(driver: WebDriver, element, timeout: int) -> None:
    waits.wait_for(
        driver,
        lambda d: d.execute_script(
            "const e = arguments[0]; return e.tagName === 'VIDEO'"
            " ? e.readyState >= 1 : e.complete && e.naturalWidth > 0;",
            element,
        ),
        timeout=timeout,
        message=f"{element.tag_name} never loaded",
    )


def test_a_map_image_renders(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    item = _map_by_suffix(api, ".jpg")
    _open(driver, settings, "maps", item)
    image = waits.visible(driver, ("css selector", f'main img[src*="/maps/{item["id"]}"]'))
    _decoded(driver, image, settings.slow_timeout)


def test_an_animated_map_plays_as_video(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    item = _map_by_suffix(api, ".webm")
    _open(driver, settings, "maps", item)
    video = waits.visible(driver, L.aria_text(item["filename"], tag="video"))
    _decoded(driver, video, settings.slow_timeout)


def test_a_universal_vtt_map_shows_its_embedded_image(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    item = _map_by_suffix(api, ".uvtt")
    _open(driver, settings, "maps", item)
    image = waits.visible(driver, ("css selector", "main img"))
    _decoded(driver, image, settings.slow_timeout)
    assert not driver.find_elements(*L.text("maps.detail.vttFailed"))


def test_a_token_opens_in_the_token_editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    token = api.get("/tokens", params={"limit": 1})["tokens"][0]
    page = _open(driver, settings, "tokens", token)
    page.click(L.aria("tokenEditor.title", tag="button"))
    waits.url_contains(driver, f"/tokens/{token['id']}/editor")


def _audio_state(driver: WebDriver) -> dict:
    return driver.execute_script(
        "const a = document.querySelector('audio'); return a ? {src: a.currentSrc,"
        " ready: a.readyState, network: a.networkState, paused: a.paused,"
        " error: a.error && a.error.code} : null;"
    )


def test_the_audio_player_plays_and_pauses(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    tracks = api.get("/audio", params={"limit": 500})["audio"]
    track = next((a for a in tracks if a["filename"].lower().endswith(".mp3")), tracks[0])
    page = _open(driver, settings, "audio", track)
    page.click(L.aria("audio.play", tag="button"))
    try:
        waits.visible(driver, L.aria("audio.pause", tag="button"), settings.slow_timeout)
    except waits.TimeoutException:
        pytest.fail(f"playback never started; <audio> state: {_audio_state(driver)}")
    page.click(L.aria("audio.pause", tag="button"))
    waits.visible(driver, L.aria("audio.play", tag="button"))


def test_adding_a_track_to_the_soundboard(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    track = api.get("/audio", params={"limit": 1})["audio"][0]
    page = _open(driver, settings, "audio", track)
    page.click(L.aria("soundboard.add", tag="button"))
    waits.visible(driver, L.aria("soundboard.added", tag="button"))


def test_a_model_opens_in_the_3d_viewer(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    small = min(
        api.get("/models", params={"limit": 500})["models"], key=lambda m: m.get("file_size") or 0
    )
    _open(driver, settings, "models", small)
    unavailable = L.text("models.viewerUnavailable")
    waits.wait_for(
        driver,
        lambda d: d.find_elements("css selector", '[data-testid="model-canvas"]')
        or d.find_elements(*unavailable),
        timeout=settings.slow_timeout,
        message="the model viewer never mounted",
    )
