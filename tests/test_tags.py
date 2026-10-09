"""The tags page (/tags).

The seeded library carries no tags, so a fixture tags a few items through the
API (one tag shared across maps and a book, one on a single token) and
deletes both afterwards. Covers the empty state, categories, search,
selecting a tag and its items, sorting by use count, favoriting and the
favorites-only toggle, renaming, the download-all dialog, and deleting.
"""
from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlparse
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.tags import TagsPage

pytestmark = pytest.mark.tags


@pytest.fixture
def tagged(api: ApiClient, destructive: None) -> Iterator[dict]:
    """Two fresh tags: `shared` on two maps and a book, `token` on one token."""
    suffix = uuid.uuid4().hex[:6]
    shared, single = f"e2eshared{suffix}", f"e2etoken{suffix}"
    maps = api.get("/maps", params={"limit": 2})["maps"]
    book = api.list_books(limit=1)[0]
    token = api.get("/tokens", params={"limit": 1})["tokens"][0]
    if len(maps) < 2:
        pytest.skip("need two maps")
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
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    if api.list_tags():
        pytest.skip("the library already has tags")
    page = _open(driver, settings)
    assert page.has_text(t("tags.empty"))


def test_tags_are_listed_under_their_category(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    shared_group = page.category("shared")
    token_group = page.category("token")
    assert tagged["shared"] in waits.safe_text(shared_group)
    assert tagged["single"] in waits.safe_text(token_group)


def test_search_narrows_the_list(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _open(driver, settings)
    page.search(tagged["single"])
    page.wait_listed(lambda tags: tags == [tagged["single"]])
    page.search("zzqx-no-such-tag")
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
    page.click(TagsPage.RENAME)
    box = waits.visible(driver, TagsPage.RENAME_INPUT)
    new_display = tagged["single"].replace("e2etoken", "E2E Token ")
    box.clear()
    box.send_keys(new_display)
    page.click(TagsPage.SAVE_RENAME)
    # A new display can re-key the tag; the page follows it to the new key.
    new_key = new_display.casefold()
    waits.wait_for(
        driver,
        lambda d: parse_qs(urlparse(d.current_url).query).get("tag") == [new_key],
        message="the page did not follow the tag to its new key",
    )
    waits.wait_for(
        driver,
        lambda d: any(new_display in waits.safe_text(i) for i in d.find_elements(
            "css selector", '[role="listitem"]'
        )),
        message="renamed display never showed in the list",
    )


def test_download_all_opens_the_archive_dialog(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["shared"])
    page.wait_loaded()
    label = t("tags.downloadAll", tag=tagged["shared"])
    page.click(("css selector", f'button[aria-label="{label}"]'))
    dialog = page.wait_for_dialog_titled("download.zip.label")
    dialog.find_element(*TagsPage.CLOSE).click()


def test_deleting_a_tag_removes_it(
    tagged: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    page = TagsPage(driver, settings).open_tag(tagged["single"])
    page.wait_loaded()
    page.click(TagsPage.DELETE)
    alert = waits.wait_for(driver, lambda d: d.switch_to.alert)
    assert tagged["single"] in alert.text
    alert.accept()
    page.wait_listed(lambda tags: tagged["single"] not in tags)
    assert tagged["single"] not in (api.get(f"/tokens/{tagged['token']}").get("tags") or [])
