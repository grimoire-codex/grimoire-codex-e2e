"""Global search (/search).

Covers the empty and no-result states, typing a query (debounce, `?q=` in
the URL, the results header), deep links, book page hits grouped per book
and their reader links, media results linking to their detail pages, the
per-system filter, sorting, and the syntax help popover. `/api/search` is the
oracle for what a query should find.

Records an app bug: the results count leaves model matches out, so a query
that matches only models says "No results" above the models it found.
"""
from __future__ import annotations

import re
import uuid
from typing import Optional

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.search import SearchPage

pytestmark = pytest.mark.search


@pytest.fixture
def search(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> SearchPage:
    page = SearchPage(driver, settings)
    page.open()
    page.wait_ready()
    return page


def _api(api: ApiClient, query: str) -> dict:
    return api.get("/search", params={"q": query})


def _expected_count(result: dict) -> int:
    """Every hit the API returned, across all sections."""
    return sum(
        len(result.get(k) or [])
        for k in ("results", "book_matches", "maps", "tokens", "audio", "models")
    )


def _page_word(api: ApiClient) -> Optional[tuple[str, dict]]:
    """A distinctive word from an indexed PDF's text, with the book it's in."""
    books = [
        b
        for b in api.list_books(limit=500)
        if b.get("indexed") and b.get("mime_type") == "application/pdf"
    ]
    for book in books[:30]:
        text = (api.get(f"/books/{book['id']}/page/2/text") or {}).get("text") or ""
        for word in sorted(set(re.findall(r"[A-Za-z]{10,}", text)), key=len, reverse=True):
            hits = _api(api, word)
            if 1 <= len(hits.get("results") or []) <= 5:
                return word, book
    return None


def _expand_section(page: SearchPage, key: str) -> None:
    header = waits.wait_for(page.driver, lambda d: page.section_header(key))
    prefix = {"books": "/library/book/", "maps": "/maps/", "tokens": "/tokens/",
              "audio": "/audio/", "models": "/models/"}[key]
    if not page.links_to(prefix):
        header.click()
        waits.wait_for(page.driver, lambda d: page.links_to(prefix))


# --------------------------------------------------------------------------
# States
# --------------------------------------------------------------------------


def test_empty_page_explains_what_to_search(search: SearchPage) -> None:
    assert t("search.emptyHint") in search.main_text()


def test_one_character_does_not_search(search: SearchPage) -> None:
    search.type_query("d")
    assert search.results_header() is None
    assert t("search.emptyHint") in search.main_text()


def test_a_query_with_no_matches_says_so(search: SearchPage) -> None:
    search.type_query(f"zzqx{uuid.uuid4().hex[:8]}")
    waits.wait_for(
        search.driver,
        lambda d: t("search.noResults") in search.main_text(),
        timeout=search.settings.slow_timeout,
    )


# --------------------------------------------------------------------------
# Querying
# --------------------------------------------------------------------------


def test_typing_searches_and_mirrors_the_query_into_the_url(
    search: SearchPage, api: ApiClient
) -> None:
    query = "dungeon"
    search.type_query(query)
    search.wait_for_results()
    assert f"q={query}" in search.driver.current_url
    assert search.results_header() == t(
        "search.results", count=search.result_count(), query=query
    )


def test_a_deep_link_runs_the_search_on_load(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = SearchPage(driver, settings).open_query("dungeon")
    page.wait_ready()
    assert page.query_value() == "dungeon"
    page.wait_for_results()


def test_page_hits_are_grouped_per_book_and_open_the_reader(
    search: SearchPage, api: ApiClient
) -> None:
    found = _page_word(api)
    if not found:
        pytest.skip("no indexed word with a handful of hits")
    word, _ = found
    hits = _api(api, word)["results"]
    hit = hits[0]

    search.type_query(word)
    search.wait_for_results()
    _expand_section(search, "books")
    search.expand_book(hit["title"])
    link = f'/library/book/{hit["id"]}?page={hit["page_number"]}'
    waits.wait_for(search.driver, lambda d: d.find_elements(By.CSS_SELECTOR, f'a[href="{link}"]'))
    search.driver.find_element(By.CSS_SELECTOR, f'a[href="{link}"]').click()
    waits.url_contains(search.driver, link)


def test_map_results_link_to_the_map(search: SearchPage, api: ApiClient) -> None:
    maps = api.get("/maps", params={"limit": 500})["maps"]
    if not maps:
        pytest.skip("no maps")
    query = maps[0]["filename"].rsplit(".", 1)[0]
    expected = {m["id"] for m in _api(api, query).get("maps") or []}
    if not expected:
        pytest.skip("map filenames are not searchable here")

    search.type_query(query)
    search.wait_for_results()
    _expand_section(search, "maps")
    shown = {href.rstrip("/").rsplit("/", 1)[-1] for href in search.links_to("/maps/")}
    assert expected <= shown
    assert search.section_count("maps") == len(expected)


def test_the_system_filter_narrows_page_hits(search: SearchPage, api: ApiClient) -> None:
    query = "dungeon"
    result = _api(api, query)
    systems = {r["game_system_id"] for r in result.get("results") or []}
    if len(systems) < 2:
        pytest.skip("query does not span two systems")
    chosen = sorted(systems)[0]
    expected = {r["id"] for r in result["results"] if r["game_system_id"] == chosen}

    search.type_query(query)
    search.wait_for_results()
    before = search.result_count()
    search.filter_system(chosen)
    waits.wait_for(search.driver, lambda d: search.result_count() < before)
    _expand_section(search, "books")
    groups = search.driver.find_elements(
        By.CSS_SELECTOR, f'main button[aria-label^="{t("search.expandBook", title="")}"],'
        f' main button[aria-label^="{t("search.collapseBook", title="")}"]'
    )
    assert len(groups) == len(expected)


def test_sorting_book_groups_by_title(search: SearchPage, api: ApiClient) -> None:
    search.type_query("dungeon")
    search.wait_for_results()
    _expand_section(search, "books")
    search.sort_by("title")
    prefixes = (t("search.expandBook", title=""), t("search.collapseBook", title=""))

    def titles() -> list[str]:
        out = []
        for b in search.driver.find_elements(By.CSS_SELECTOR, "main button[aria-label]"):
            label = b.get_attribute("aria-label") or ""
            for prefix in prefixes:
                if label.startswith(prefix):
                    out.append(label[len(prefix):])
        return out

    waits.wait_for(search.driver, lambda d: len(titles()) >= 2)
    names = titles()
    assert names == sorted(names, key=str.casefold) or names == sorted(names)


def test_help_examples_fill_the_box_and_search(search: SearchPage) -> None:
    dialog = search.open_help()
    example = dialog.find_element(By.CSS_SELECTOR, "button code")
    text = waits.safe_text(example)
    example.click()
    waits.gone(search.driver, SearchPage.HELP_DIALOG)
    assert search.query_value() == text


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: SearchView's totalFiltered sums book, map, token and audio hits but "
        "not models, so the results header undercounts and a models-only query shows "
        "'No results' above the models it found."
    ),
)
def test_model_matches_count_toward_the_results(search: SearchPage, api: ApiClient) -> None:
    models = api.get("/models", params={"limit": 500})["models"]
    query = next(
        (
            word
            for m in models
            for word in re.findall(r"[A-Za-z]{6,}", m["filename"])
            if (r := _api(api, word)) and r.get("models") and _expected_count(r) == len(r["models"])
        ),
        None,
    )
    if query is None:
        pytest.skip("no query matches only models")
    search.type_query(query)
    waits.wait_for(search.driver, lambda d: search.section_header("models"))
    assert t("search.noResults") not in search.main_text()
