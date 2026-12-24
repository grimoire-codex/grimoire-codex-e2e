"""The favorites page (/favorites).

Covers the empty state, one section per favorited type with its count and
links to each item, unfavoriting from the page, collapsing a section (a
remembered preference), favorited tags as a chip row, and one account not
seeing another's. Favorites are created through the API for setup and removed
afterwards.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.favorites import FavoritesPage

pytestmark = pytest.mark.favorites

# item_type -> (where its card links, its section title key)
TYPES = {
    "system": ("/library/system/", "favorites.systems"),
    "book": ("/library/book/", "favorites.books"),
    "map": ("/maps/", "favorites.maps"),
    "token": ("/tokens/", "favorites.tokens"),
    "audio": ("/audio/", "favorites.audio"),
    "model": ("/models/", "favorites.models"),
}


def _one_of_each(api: ApiClient) -> dict[str, str]:
    """An item id per favoritable type."""
    picks = {
        "system": next(s["id"] for s in api.list_systems() if s["name"] == "Tidewrack"),
        "book": api.list_books(limit=1)[0]["id"],
    }
    media = (("map", "maps"), ("token", "tokens"), ("audio", "audio"), ("model", "models"))
    for item_type, collection in media:
        picks[item_type] = api.get(f"/{collection}", params={"limit": 1})[collection][0]["id"]
    return picks


@pytest.fixture
def favorites(api: ApiClient, destructive: None) -> Iterator[dict[str, str]]:
    picks = _one_of_each(api)
    for item_type, item_id in picks.items():
        api.add_favorite(item_type, item_id)
    yield picks
    for item_type, item_id in picks.items():
        api.remove_favorite(item_type, item_id)


def test_no_favorites_shows_the_empty_state(
    driver: WebDriver, settings: Settings, temp_user: dict, as_user
) -> None:
    # A fresh account has favorited nothing.
    as_user(temp_user["username"], temp_user["password"], landing="/favorites")
    page = FavoritesPage(driver, settings)
    page.wait_loaded()
    assert page.has_text(t("favorites.empty"))
    assert page.has_text(t("favorites.emptyHint"))


def test_each_favorited_type_gets_a_section_linking_to_it(
    favorites: dict[str, str], as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    for item_type, item_id in favorites.items():
        prefix, title_key = TYPES[item_type]
        page.open_section(title_key, 1)
        waits.wait_for(driver, lambda d, h=f"{prefix}{item_id}": page.link(h), message=item_type)


def test_a_favorite_card_opens_its_item(
    favorites: dict[str, str], as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    href = f"/maps/{favorites['map']}"
    page.open_section("favorites.maps", 1)
    waits.wait_for(driver, lambda d: page.link(href))[0].click()
    waits.url_contains(driver, href)


def test_unfavoriting_from_the_page_removes_the_card(
    favorites: dict[str, str],
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    href = f"/library/book/{favorites['book']}"
    page.open_section("favorites.books", 1)
    card = waits.wait_for(driver, lambda d: page.link(href))[0].find_element(By.XPATH, "..")
    title = api.get(f"/books/{favorites['book']}")["title"]
    card.find_element(*L.aria("a11y.removeFromFavorites", tag="button", name=title)).click()
    waits.wait_for(driver, lambda d: not page.link(href), message="card stayed after unfavoriting")
    # Gone from the server too, not only from the screen.
    driver.refresh()
    page.wait_loaded()
    page.section("favorites.maps", 1)
    assert not page.link(href)


def test_collapsing_a_section_is_remembered(
    favorites: dict[str, str], as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    href = f"/maps/{favorites['map']}"
    page.open_section("favorites.maps", 1)
    page.section("favorites.maps", 1).click()
    waits.wait_for(driver, lambda d: not page.link(href))

    driver.refresh()
    page.wait_loaded()
    assert page.section("favorites.maps", 1).get_attribute("aria-expanded") == "false"


@pytest.fixture
def favorite_tag(api: ApiClient, destructive: None) -> Iterator[str]:
    tag = f"e2etag{uuid.uuid4().hex[:6]}"
    item = api.get("/maps", params={"limit": 1})["maps"][0]
    api.patch(f"/maps/{item['id']}", json={"tags": [*(item.get("tags") or []), tag]})
    api.add_favorite("tag", tag)
    yield tag
    api.remove_favorite("tag", tag)
    api.delete_tag(tag)


def test_favorited_tags_show_as_chips(
    favorite_tag: str, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    assert page.has_text(t("favorites.tags", count=1).upper()) or page.has_text(
        t("favorites.tags", count=1)
    )
    chip = waits.wait_for(
        driver,
        lambda d: [a for a in d.find_elements(By.CSS_SELECTOR, 'main a[href^="/tags"]')
                   if favorite_tag in (a.get_attribute("href") or "")],
        message="favorited tag chip missing",
    )[0]
    chip.click()
    waits.url_contains(driver, "/tags")


def test_favorites_belong_to_one_account(
    favorites: dict[str, str], driver: WebDriver, settings: Settings, temp_user: dict, as_user
) -> None:
    """The admin has a favorite of every type; a player sees none of them."""
    as_user(temp_user["username"], temp_user["password"], landing="/favorites")
    page = FavoritesPage(driver, settings)
    page.wait_loaded()
    waits.wait_for(driver, lambda d: page.has_text(t("favorites.empty")))
    assert not page.link(f"/maps/{favorites['map']}")
