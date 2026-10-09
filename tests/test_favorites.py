"""The favorites page (/favorites).

Covers the empty state, one section per favorited type with its count and
links to each item, unfavoriting from the page, collapsing a section (a
remembered preference), and favorited tags as a chip row. Favorites are
created through the API for setup and removed afterwards.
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
from grimoire_e2e.pages import BasePage, LoginPage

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


class FavoritesPage(BasePage):
    path = "/favorites"

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: self.has_text(t("favorites.title")) or self.has_text(t("favorites.empty")),
            timeout=self.settings.slow_timeout,
        )

    def section(self, title_key: str, count: int):
        """A section's header button, matched on its rendered (uppercased) title."""
        expected = t(title_key, count=count).casefold()
        return waits.wait_for(
            self.driver,
            lambda d: next(
                (
                    b
                    for b in d.find_elements(
                        By.CSS_SELECTOR, "main section > button[aria-expanded]"
                    )
                    if waits.safe_text(b).strip().casefold() == expected
                ),
                None,
            ),
            message=f"no section titled {expected!r}",
        )

    def link(self, href: str):
        return self.driver.find_elements(By.CSS_SELECTOR, f'main a[href="{href}"]')


@pytest.fixture
def favorites_page(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> FavoritesPage:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    return page


def _one_of_each(api: ApiClient) -> dict[str, str]:
    """An item id per favoritable type, from whatever the library holds."""
    picks: dict[str, str] = {}
    systems = [s for s in api.list_systems() if not s.get("container_kind")]
    if systems:
        picks["system"] = systems[0]["id"]
    books = api.list_books(limit=1)
    if books:
        picks["book"] = books[0]["id"]
    media = (("map", "maps"), ("token", "tokens"), ("audio", "audio"), ("model", "models"))
    for item_type, collection in media:
        rows = api.get(f"/{collection}", params={"limit": 1})[collection]
        if rows:
            picks[item_type] = rows[0]["id"]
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
        header = page.section(title_key, 1)
        if header.get_attribute("aria-expanded") != "true":
            header.click()
        waits.wait_for(driver, lambda d, h=f"{prefix}{item_id}": page.link(h), message=item_type)


def test_a_favorite_card_opens_its_item(
    favorites: dict[str, str], as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    href = f"/maps/{favorites['map']}" if "map" in favorites else None
    if href is None:
        pytest.skip("no map to favorite")
    header = page.section("favorites.maps", 1)
    if header.get_attribute("aria-expanded") != "true":
        header.click()
    waits.wait_for(driver, lambda d: page.link(href))[0].click()
    waits.url_contains(driver, href)


def test_unfavoriting_from_the_page_removes_the_card(
    favorites: dict[str, str], as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    href = f"/library/book/{favorites['book']}"
    header = page.section("favorites.books", 1)
    if header.get_attribute("aria-expanded") != "true":
        header.click()
    card = waits.wait_for(driver, lambda d: page.link(href))[0].find_element(By.XPATH, "..")
    card.find_element(*L.aria("common.removeFromFavorites", tag="button")).click()
    waits.wait_for(driver, lambda d: not page.link(href), message="card stayed after unfavoriting")


def test_collapsing_a_section_is_remembered(
    favorites: dict[str, str], as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = FavoritesPage(driver, settings)
    page.open()
    page.wait_loaded()
    href = f"/maps/{favorites['map']}"
    header = page.section("favorites.maps", 1)
    if header.get_attribute("aria-expanded") != "true":
        header.click()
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
