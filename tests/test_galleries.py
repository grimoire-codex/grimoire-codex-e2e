"""The media galleries: /maps, /tokens, /audio and /models.

The four are one component driven by a per-kind config, so every test here
runs once per gallery. Covers the collection-size header, folder grouping
(everything starts collapsed; opening a folder loads exactly its items),
collapse/expand all, the flat layout and its detail links, search, sorting,
the favorites filter, view modes, bulk selection, the per-folder archive
download, and what players don't get.

Folder contents are checked against the list endpoint's `folder` filter —
the API is the oracle for what a folder holds; the assertions are on the
browser.
"""
from __future__ import annotations

from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.gallery import KINDS, GalleryPage, card_label

pytestmark = pytest.mark.gallery

KIND_NAMES = list(KINDS)


@pytest.fixture(params=KIND_NAMES)
def kind(request: pytest.FixtureRequest) -> str:
    return request.param


# --------------------------------------------------------------------------
# What the server holds
# --------------------------------------------------------------------------


def _items_key(kind: str) -> str:
    return kind  # the list endpoint wraps rows under the collection's name


def _list(api: ApiClient, kind: str, **params) -> dict:
    return api.get(f"/{kind}", params={"limit": 500, **params})


def _groups(api: ApiClient, kind: str) -> list[dict]:
    return api.get(f"/{kind}/groups")["groups"]


def _top_folders(api: ApiClient, kind: str) -> dict[str, int]:
    """Top-level folder -> how many items sit anywhere beneath it."""
    out: dict[str, int] = {}
    for group in _groups(api, kind):
        top = group["path"].split("/", 1)[0]
        out[top] = out.get(top, 0) + group["count"]
    return out


def _small_folder(api: ApiClient, kind: str) -> tuple[str, list[dict]]:
    """A leaf folder (no subfolders of its own) holding a screenful of items.

    Galleries show two levels: a top folder, and beneath it one header per
    remaining sub-path. Opening the leaf means opening each in turn.
    """
    groups = _groups(api, kind)
    for group in sorted(groups, key=lambda g: (g["path"].count("/"), g["count"])):
        path = group["path"]
        if not 2 <= group["count"] <= 30:
            continue
        if any(g["path"].startswith(path + "/") for g in groups):
            continue
        return path, _list(api, kind, folder=path)[_items_key(kind)]
    pytest.skip(f"{kind}: no small leaf folder")


def _gallery(driver: WebDriver, settings: Settings, kind: str) -> GalleryPage:
    page = GalleryPage(driver, settings, kind)
    page.open()
    page.wait_loaded()
    return page


@pytest.fixture
def gallery(as_admin: LoginPage, driver: WebDriver, settings: Settings, kind: str, api: ApiClient):
    if not _list(api, kind, limit=1)["total"]:
        pytest.skip(f"{kind}: the collection is empty")
    return _gallery(driver, settings, kind)


# --------------------------------------------------------------------------
# Header and folders
# --------------------------------------------------------------------------


def test_subtitle_reports_the_collection_size(
    gallery: GalleryPage, api: ApiClient, kind: str
) -> None:
    total = _list(api, kind, limit=1)["total"]
    gallery.wait_for_subtitle("subtitle", count=total)


def test_every_top_folder_is_listed_collapsed(
    gallery: GalleryPage, api: ApiClient, kind: str
) -> None:
    for folder, count in _top_folders(api, kind).items():
        header = gallery.folder_header(folder)
        assert header.get_attribute("aria-expanded") == "false", f"{folder} started expanded"
        row = gallery.folder_row(folder)
        expected = t(f"{gallery.kind.i18n}.{gallery.kind.count_key}", count=count)
        assert expected in waits.safe_text(row)
    assert not gallery.cards(), "collapsed folders still rendered cards"


def test_opening_a_folder_shows_its_items(gallery: GalleryPage, api: ApiClient, kind: str) -> None:
    path, items = _small_folder(api, kind)
    top, _, sub = path.partition("/")
    expected = {i["id"] for i in items}

    gallery.toggle_folder(top)
    if sub:
        # The leaf's items stay hidden until its own header is opened too.
        assert not expected & set(gallery.card_ids())
        gallery.toggle_folder(sub)
    waits.wait_for(
        gallery.driver,
        lambda d: expected <= set(gallery.card_ids()),
        timeout=gallery.settings.slow_timeout,
        message=f"{path} did not show its {len(expected)} items",
    )
    if not sub:
        assert set(gallery.card_ids()) == expected

    gallery.toggle_folder(top)
    waits.wait_for(gallery.driver, lambda d: not gallery.cards())


def test_expand_all_then_collapse_all(gallery: GalleryPage, api: ApiClient, kind: str) -> None:
    folders = list(_top_folders(api, kind))
    gallery.expand_all()
    waits.wait_for(gallery.driver, lambda d: all(gallery.folder_expanded(f) for f in folders))
    gallery.collapse_all()
    waits.wait_for(gallery.driver, lambda d: not any(gallery.folder_expanded(f) for f in folders))


def test_folder_download_opens_the_archive_dialog(
    gallery: GalleryPage, api: ApiClient, kind: str
) -> None:
    folder = next(iter(_top_folders(api, kind)))
    row = gallery.folder_row(folder)
    row.find_element(
        By.CSS_SELECTOR,
        f'button[title="{t(f"{gallery.kind.i18n}.downloadAllInFolder", folder=folder)}"]',
    ).click()
    waits.wait_for(gallery.driver, lambda d: gallery.dialog())
    gallery.close_dialog()


# --------------------------------------------------------------------------
# Flat layout
# --------------------------------------------------------------------------


@pytest.fixture
def flat(gallery: GalleryPage) -> GalleryPage:
    gallery.set_grouped(False)
    waits.wait_for(gallery.driver, lambda d: gallery.cards(), message="flat grid rendered nothing")
    gallery.wait_settled()
    return gallery


def test_a_card_opens_its_detail_page(flat: GalleryPage) -> None:
    item_id = flat.card_ids()[0]
    flat.cards()[0].click()
    waits.url_contains(flat.driver, f"{flat.kind.route}/{item_id}")


def test_searching_finds_an_item_and_clears(flat: GalleryPage, api: ApiClient, kind: str) -> None:
    total = _list(api, kind, limit=1)["total"]
    _, items = _small_folder(api, kind)
    target = items[0]["filename"]

    flat.search(target)
    flat.wait_for_card(card_label(kind, items[0]))
    waits.wait_for(
        flat.driver,
        lambda d: flat.subtitle() != t(f"{flat.kind.i18n}.subtitle", count=total),
        message="the header did not switch to the filtered count",
    )
    flat.clear_search()
    flat.wait_for_subtitle("subtitle", count=total)


def test_a_search_with_no_match_says_so(flat: GalleryPage) -> None:
    flat.search("zzqx-no-such-file-e2e")
    waits.wait_for(
        flat.driver,
        lambda d: flat.empty_text() == t(f"{flat.kind.i18n}.{flat.kind.empty_key}Filter"),
        message="no-match empty state never showed",
    )


def test_sorting_by_name_reverses(flat: GalleryPage) -> None:
    flat.bar.sort_by("name")
    flat.bar.set_order("asc")
    flat.wait_settled()
    first_asc = flat.card_names()[0]
    flat.bar.set_order("desc")
    flat.wait_settled()
    waits.wait_for(
        flat.driver,
        lambda d: flat.card_names() and flat.card_names()[0] != first_asc,
        message="descending sort did not change the first card",
    )
    assert flat.card_names()[0].casefold() >= first_asc.casefold()


def test_view_modes_keep_rendering_cards(flat: GalleryPage) -> None:
    start = flat.bar.view_mode()
    for _ in range(3):
        flat.bar.cycle_view_mode()
        waits.wait_for(flat.driver, lambda d: flat.cards())
    assert flat.bar.view_mode() == start


def _apply_favorites_filter(page: GalleryPage, attempts: int = 5) -> None:
    """Tick "Favorites only" and confirm it took.

    A gallery refetch that lands while the dialog is open re-mounts the page
    and swallows the click (the bug recorded by the xfail below), so the badge
    on the Filters button is the confirmation, with a retry.
    """
    def tick() -> None:
        modal = page.bar.open_filters()
        modal.set_toggle("sortFilter.filterFavorites", True)
        modal.close()

    for _ in range(attempts):
        page.wait_settled()
        waits.retrying(tick)
        try:
            waits.wait_for(page.driver, lambda d: page.bar.active_filter_count() == 1, timeout=5)
            return
        except waits.TimeoutException:
            continue
    raise AssertionError("the favorites filter never applied")


@pytest.fixture
def favorite_item(api: ApiClient, kind: str, destructive: None) -> Iterator[dict]:
    _, items = _small_folder(api, kind)
    item = items[0]
    item_type = KINDS[kind].item_type
    api.add_favorite(item_type, item["id"])
    yield item
    api.remove_favorite(item_type, item["id"])


def test_favorites_filter_shows_only_favorites(
    favorite_item: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, kind: str
) -> None:
    page = _gallery(driver, settings, kind)
    page.set_grouped(False)
    _apply_favorites_filter(page)
    waits.wait_for(
        driver,
        lambda d: page.card_ids() == [favorite_item["id"]],
        timeout=settings.slow_timeout,
        message="favorites filter did not narrow to the favorite",
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: changing a filter makes the gallery refetch through its full-page "
        "loading spinner (`if (!gallery.data) return <Spinner/>`), which unmounts the "
        "Filters dialog - so only one filter can be set per opening, and the save-preset "
        "field is lost. The library page keeps the dialog open."
    ),
)
def test_filters_dialog_stays_open_while_filtering(flat: GalleryPage) -> None:
    modal = flat.bar.open_filters()
    modal.set_toggle("sortFilter.filterFavorites", True)
    waits.wait_for(flat.driver, lambda d: flat.cards() or flat.empty_text())
    assert modal.is_open()


def test_bulk_selecting_cards(flat: GalleryPage) -> None:
    names = flat.card_names()[:2]
    if len(names) < 2:
        pytest.skip("need two items")
    bar = flat.bar.enter_select_mode()
    bar.wait_for_count(0)
    for name in names:
        toggle = flat.card_toggle(name)
        toggle.click()
        waits.wait_for(flat.driver, lambda d, el=toggle: el.get_attribute("aria-pressed") == "true")
    bar.wait_for_count(2)
    bar.done()
    assert flat.cards(), "cards did not become links again after select mode"


def test_players_get_no_select_mode(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user, kind: str
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = _gallery(driver, settings, kind)
    assert not page.bar.has_select_mode()


# --------------------------------------------------------------------------
# Features only one gallery has
# --------------------------------------------------------------------------


@pytest.fixture
def maps_gallery(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> GalleryPage:
    return _gallery(driver, settings, "maps")


def test_maps_header_opens_the_standalone_vtt_editor(maps_gallery: GalleryPage) -> None:
    maps_gallery.click(L.button("maps.vtt.title"))
    waits.url_contains(maps_gallery.driver, "/maps/editor")


def test_token_frame_folders_are_badged(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    frames = [
        f["path"] if isinstance(f, dict) else f
        for f in (api.get("/token-folders").get("frame_folders") or [])
    ]
    if not frames:
        pytest.skip("no token folder is marked as a frames folder")
    page = _gallery(driver, settings, "tokens")
    top = frames[0].split("/", 1)[0]
    assert t("tokens.framesFolder") in waits.safe_text(page.folder_header(top))


def test_playing_an_audio_folder_starts_the_global_player(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    if not _list(api, "audio", limit=1)["total"]:
        pytest.skip("no audio")
    page = _gallery(driver, settings, "audio")
    folder = next(iter(_top_folders(api, "audio")))
    page.folder_row(folder).find_element(
        By.CSS_SELECTOR, f'button[title="{t("audio.playFolder", folder=folder)}"]'
    ).click()

    waits.visible(driver, L.aria("audio.player.close", tag="button"))
    assert page.has(L.aria("audio.player.next", tag="button"))
    # The player follows you around the app.
    page.goto_via_nav("/library")
    assert page.has(L.aria("audio.player.close", tag="button"))
    waits.clickable(driver, L.aria("audio.player.close", tag="button")).click()
    waits.gone(driver, L.aria("audio.player.close", tag="button"))
