"""The tags page (/tags).

A fixture tags a few items through the API (one tag shared across maps and a
book, one on a single token) and deletes both afterwards; the tags that come
from the mock library's `tags.json` files stand beside them. Covers the empty
state, categories and folding them, filtering, selecting a tag and its items,
tagged folders, sorting by use count, favoriting and the favorites-only toggle,
renaming, merging one tag into another, the download-all dialog, deleting, and
what a player may do.
"""
from __future__ import annotations

import uuid
from typing import Callable, Iterator
from urllib.parse import parse_qs, urlparse

import pytest
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC

from grimoire_e2e import ApiClient, admin_client, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.tags import TagsPage
from grimoire_e2e.server import GrimoireServer
from grimoire_e2e.session import authenticate

pytestmark = pytest.mark.tags


@pytest.fixture
def tagged(api: ApiClient, destructive: None) -> Iterator[dict]:
    """Two fresh tags: `shared` on two maps and a book, `token` on one token."""
    suffix = uuid.uuid4().hex[:6]
    shared, single = f"e2eshared{suffix}", f"e2etoken{suffix}"
    maps = api.get("/maps", params={"limit": 2})["maps"]
    book = api.list_books(limit=1)[0]
    token = api.get("/tokens", params={"limit": 1})["tokens"][0]
    for m in maps:
        api.patch(f"/maps/{m['id']}", json={"tags": [*(m.get("tags") or []), shared]})
    book_tags = api.get(f"/books/{book['id']}").get("tags") or []
    api.patch(f"/books/{book['id']}", json={"tags": [*book_tags, shared]})
    api.patch(f"/tokens/{token['id']}", json={"tags": [*(token.get("tags") or []), single]})
    yield {
        "shared": shared,
        "single": single,
        "maps": [m["id"] for m in maps],
        "book": book["id"],
        "token": token["id"],
    }
    # Renaming can re-key a tag ("e2etoken1a2b3c" -> "e2e token 1a2b3c"), so
    # clean up by the unique suffix rather than by the keys handed out.
    for tag in api.list_tags():
        if suffix in tag["internal"]:
            api.remove_favorite("tag", tag["internal"])
            api.delete_tag(tag["internal"])


def _open(driver: WebDriver, settings: Settings) -> TagsPage:
    page = TagsPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


def test_no_tags_shows_the_empty_state(
    launch: Callable[..., GrimoireServer], driver: WebDriver
) -> None:
    server = launch(empty=True)
    settings = server.settings()
    admin_client(settings).wait_for_scan()
    authenticate(
        driver, settings, (settings.admin_username, settings.admin_password), landing="/tags"
    )
    page = TagsPage(driver, settings)
    page.wait_loaded()
    assert page.has_text(t("tags.empty")) and page.has_text(t("tags.emptyHint"))


def test_tags_are_listed_under_their_category(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    assert tagged["shared"] in page.tags_in("shared")
    assert tagged["single"] in page.tags_in("token")
    # On maps only, by way of the folder it was written for.
    assert "harbour" in page.tags_in("map")


def test_a_folded_category_stays_folded(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    page.category("token").click()
    page.wait_listed(lambda tags: tagged["single"] not in tags and tagged["shared"] in tags)
    driver.refresh()
    page.wait_loaded()
    page.wait_listed(lambda tags: tagged["shared"] in tags)
    assert page.category("token").get_attribute("aria-expanded") == "false"
    assert tagged["single"] not in page.listed()


def test_search_narrows_the_list(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    page.search(tagged["single"])
    page.wait_listed(lambda tags: tags == [tagged["single"]])
    page.search("zzqx-no-such-tag")
    page.wait_listed(lambda tags: tags == [])
    waits.wait_for(driver, lambda d: page.has_text(t("tags.noMatches")))


def test_selecting_a_tag_shows_its_items(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    page.select(tagged["shared"])
    waits.wait_for(
        driver,
        lambda d: set(page.detail_links("/maps/")) >= set(tagged["maps"])
        and tagged["book"] in page.detail_links("/library/book/"),
        timeout=settings.slow_timeout,
        message="tag detail did not list every tagged item",
    )
    assert page.has_text(t("tags.count", count=3))


def test_a_tagged_folder_counts_what_is_in_it(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    """ "Harbour" is on a folder of maps, not on any map in it."""
    in_folder = {
        m["id"]
        for m in api.get("/maps", params={"limit": 500})["maps"]
        if "harbour" in m["relative_path"].casefold()
    }
    page = TagsPage(driver, settings).open_tag("harbour")
    page.wait_loaded()
    waits.wait_for(
        driver,
        lambda d: set(page.detail_links("/maps/")) == in_folder,
        timeout=settings.slow_timeout,
        message="the tag did not list the maps of its folder",
    )
    assert page.has_text(t("tags.count", count=len(in_folder)))


@pytest.mark.xfail(
    strict=True,
    reason="Library cleanup forgets how a folder's tag was written: prune_orphan_tags"
    " (services/tag_service/_admin.py) looks for item links only, so it deletes the name"
    " of a tag that is just on folders, and 'Harbour' is shown as 'harbour'.",
)
def test_a_folders_tag_keeps_its_capitals_after_a_cleanup(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient, destructive: None
) -> None:
    assert "Harbour" in _open(driver, settings).list_item("harbour").text
    api.post("/maintenance/cleanup-missing")
    try:
        assert "Harbour" in _open(driver, settings).list_item("harbour").text
    finally:
        api.rescan()
        api.wait_for_scan()


def test_a_deep_link_opens_the_tag(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["single"])
    page.wait_loaded()
    waits.wait_for(
        driver,
        lambda d: page.detail_links("/tokens/") == [tagged["token"]],
        timeout=settings.slow_timeout,
    )


def test_sorting_by_use_count(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    page.sort_by("count")
    page.set_order("desc")
    page.wait_listed(
        lambda tags: tagged["shared"] in tags
        and tagged["single"] in tags
        and tags.index(tagged["shared"]) < tags.index(tagged["single"]),
        "the 3-item tag did not sort above the 1-item tag",
    )


def test_favoriting_a_tag_and_showing_only_favorites(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    page.toggle_list_favorite(tagged["single"])
    page.click(TagsPage.FAVORITES_ONLY)
    page.wait_listed(lambda tags: tags == [tagged["single"]])
    page.click(TagsPage.FAVORITES_ONLY)
    page.wait_listed(lambda tags: tagged["shared"] in tags)


def test_renaming_a_tag(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["single"])
    page.wait_loaded()
    new_display = tagged["single"].replace("e2etoken", "E2E Token ")
    page.rename_to(new_display)
    # A new display can re-key the tag; the page follows it to the new key.
    new_key = new_display.casefold()
    waits.wait_for(
        driver,
        lambda d: parse_qs(urlparse(d.current_url).query).get("tag") == [new_key],
        message="the page did not follow the tag to its new key",
    )
    waits.wait_for(
        driver,
        lambda d: new_display in page.display_names() and page.detail_title() == new_display,
        message="renamed display never showed",
    )


def test_renaming_a_tag_to_an_existing_one_merges_them(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["single"])
    page.wait_loaded()
    page.rename_to(tagged["shared"])
    page.wait_listed(
        lambda tags: tagged["single"] not in tags and tagged["shared"] in tags,
        "the merged tag stayed in the list",
    )
    # The token joins the two maps and the book.
    waits.wait_for(
        driver,
        lambda d: page.detail_title() == tagged["shared"]
        and page.has_text(t("tags.count", count=4))
        and page.detail_links("/tokens/") == [tagged["token"]],
        timeout=settings.slow_timeout,
        message="the merged tag did not take over the other's items",
    )
    assert tagged["shared"] in api.get(f"/tokens/{tagged['token']}")["tags"]


def test_download_all_opens_the_archive_dialog(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["shared"])
    page.wait_loaded()
    label = t("tags.downloadAll", tag=tagged["shared"])
    page.click(("css selector", f'button[aria-label="{label}"]'))
    dialog = page.wait_for_dialog_titled("download.zip.label")
    dialog.find_element(*TagsPage.CLOSE).click()


def test_declining_the_confirmation_keeps_the_tag(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["single"])
    page.wait_loaded()
    page.click(TagsPage.DELETE)
    waits.wait_for(driver, EC.alert_is_present()).dismiss()
    driver.refresh()
    page.wait_loaded()
    page.wait_listed(lambda tags: tagged["single"] in tags)


def test_deleting_a_tag_removes_it(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["single"])
    page.wait_loaded()
    page.click(TagsPage.DELETE)
    alert = waits.wait_for(driver, EC.alert_is_present())
    assert tagged["single"] in alert.text
    alert.accept()
    page.wait_listed(lambda tags: tagged["single"] not in tags)
    assert tagged["single"] not in (api.get(f"/tokens/{tagged['token']}").get("tags") or [])


def test_a_player_may_favorite_a_tag_but_not_change_it(
    tagged: dict, driver: WebDriver, settings: Settings, temp_user: dict, as_user
) -> None:
    as_user(temp_user["username"], temp_user["password"], landing="/tags")
    page = TagsPage(driver, settings)
    page.wait_loaded()
    page.toggle_list_favorite(tagged["single"])
    page.select(tagged["single"])
    assert not page.has(TagsPage.RENAME)
    assert not page.has(TagsPage.DELETE)


def test_a_gm_may_change_tags(
    tagged: dict, driver: WebDriver, settings: Settings, temp_gm: dict, as_user
) -> None:
    as_user(temp_gm["username"], temp_gm["password"], landing="/tags")
    page = TagsPage(driver, settings)
    page.wait_loaded()
    page.select(tagged["single"])
    renamed = f"{tagged['single']} gm"
    page.rename_to(renamed)
    waits.wait_for(driver, lambda d: renamed in page.display_names())
