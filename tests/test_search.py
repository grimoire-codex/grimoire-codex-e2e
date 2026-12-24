"""Global search (/search).

Covers the empty and no-result states, typing a query (debounce, `?q=` in
the URL, the results header), deep links, book page hits grouped per book
and their reader links, books found by title, media results linking to their
detail pages, one query reaching the library and the armory alike, the
per-system filter, sorting, folding sections, field searches and the syntax
help, common words, and explicit and restricted books staying out of the
results of people who may not see them. Compendium entries among the results
are covered with the compendium (test_compendium.py).

`/api/search` is the oracle for what a query should find. The words searched
for ("brinewarden", "gearmarshal", …) are planted in the mock library.

Records two app bugs: the results count leaves model matches out, so a query
that matches only models says "No results" under the models it found; and the
books of a system marked explicit are still found by an account that may not
see explicit content.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.search import SearchPage

pytestmark = pytest.mark.search

#: On pages of two Tidewrack books and of both Emberfall editions.
PAGE_WORD = "brinewarden"


@pytest.fixture
def search(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> SearchPage:
    page = SearchPage(driver, settings)
    page.open()
    page.wait_ready()
    return page


def _api(api: ApiClient, query: str) -> dict:
    return api.get("/search", params={"q": query})


# --------------------------------------------------------------------------
# States
# --------------------------------------------------------------------------


def test_one_character_does_not_search(search: SearchPage) -> None:
    assert t("search.emptyHint") in search.main_text()
    search.type_query("d")
    waits.wait_for(search.driver, lambda d: "q=d" in d.current_url)
    assert search.results_header() is None
    assert t("search.emptyHint") in search.main_text()


def test_a_query_with_no_matches_says_so(search: SearchPage) -> None:
    query = f"zzqx{uuid.uuid4().hex[:8]}"
    search.search_for(query)
    assert search.result_count() == 0
    assert t("search.noResults") in search.main_text()
    assert search.sections_shown() == []


def test_common_words_are_only_matched_in_titles(search: SearchPage) -> None:
    search.search_for("the")
    assert t("search.commonWords") in search.main_text()
    search.set_expanded("books")
    # Titles with the word in them, and no list of every page in the library.
    assert "The Drowned Belfry" in search.main_text()
    assert search.book_groups() == []


# --------------------------------------------------------------------------
# Querying
# --------------------------------------------------------------------------


def test_typing_searches_and_mirrors_the_query_into_the_url(
    search: SearchPage, api: ApiClient
) -> None:
    search.search_for(PAGE_WORD)
    assert f"q={PAGE_WORD}" in search.driver.current_url
    total = _api(api, PAGE_WORD)["total"]
    assert search.results_header() == t("search.results", count=total, query=PAGE_WORD)


def test_a_deep_link_runs_the_search_on_load(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = SearchPage(driver, settings).open_query(PAGE_WORD)
    page.wait_ready()
    assert page.query_value() == PAGE_WORD
    page.wait_for_results()
    assert page.result_count()


def test_page_hits_are_grouped_per_book_and_open_the_reader(
    search: SearchPage, api: ApiClient
) -> None:
    hits = _api(api, PAGE_WORD)["results"]
    hit = next(h for h in hits if h["title"] == "Tidewrack Core Rules")
    search.search_for(PAGE_WORD)
    search.set_expanded("books")
    assert set(search.book_groups()) == {h["title"] for h in hits}
    assert search.section_count("books") == len({h["id"] for h in hits})

    search.expand_book(hit["title"])
    link = f'/library/book/{hit["id"]}?page={hit["page_number"]}'
    waits.clickable(search.driver, (By.CSS_SELECTOR, f'a[href="{link}"]')).click()
    waits.url_contains(search.driver, link)

    # Back from the reader, the search is as it was left.
    search.driver.back()
    search.wait_ready()
    search.wait_for_results()
    assert search.query_value() == PAGE_WORD


def test_a_book_is_found_by_its_title(search: SearchPage, api: ApiClient) -> None:
    search.search_for("moth handout")
    match = _api(api, "moth handout")["book_matches"][0]
    search.set_expanded("books")
    # An image has no pages of text: the book itself is what matched.
    assert search.section_ids("books") == [match["id"]]
    # The badge is uppercased by CSS, and .text reports rendered text.
    assert t("search.titleMatch").upper() in search.main_text().splitlines()


@pytest.mark.parametrize(
    "section, query", [("maps", "salt"), ("tokens", "eel knight"), ("audio", "low tide")]
)
def test_media_results_link_to_their_pages(
    search: SearchPage, api: ApiClient, section: str, query: str
) -> None:
    expected = {item["id"] for item in _api(api, query)[section]}
    assert expected, f"the mock library has no {section} for {query!r}"
    search.search_for(query)
    search.set_expanded(section)
    assert set(search.section_ids(section)) == expected
    assert search.section_count(section) == len(expected)

    target = search.links_to(f"/{section}/")[0]
    search.driver.find_element(
        By.CSS_SELECTOR, f'main a[href="{target.removeprefix(search.settings.base_url)}"]'
    ).click()
    waits.url_contains(search.driver, f"/{section}/")


def test_one_search_reaches_the_armory_too(search: SearchPage, api: ApiClient) -> None:
    """ "gearmarshal" is only in the rules of a wargame."""
    hits = _api(api, "gearmarshal")["results"]
    search.search_for("gearmarshal")
    search.set_expanded("books")
    assert search.book_groups() == ["Iron Meridian Core Rules"]
    search.expand_book("Iron Meridian Core Rules")
    assert search.section_ids("books") == [hits[0]["id"]]


# --------------------------------------------------------------------------
# Narrowing and ordering
# --------------------------------------------------------------------------


def test_the_system_filter_narrows_page_hits(search: SearchPage, api: ApiClient) -> None:
    results = _api(api, PAGE_WORD)["results"]
    chosen = next(r for r in results if r["title"] == "Tidewrack Core Rules")["game_system_id"]
    mine = [r for r in results if r["game_system_id"] == chosen]

    search.search_for(PAGE_WORD)
    search.set_expanded("books")
    search.filter_system(chosen)
    waits.wait_for(search.driver, lambda d: search.result_count() == len(mine))
    assert set(search.book_groups()) == {r["title"] for r in mine}

    search.filter_system("")
    waits.wait_for(search.driver, lambda d: search.result_count() == len(results))


def test_sorting_book_groups_by_title(search: SearchPage) -> None:
    search.search_for(PAGE_WORD)
    search.set_expanded("books")
    by_relevance = search.book_groups()
    by_title = sorted(by_relevance, key=str.casefold)
    assert by_relevance != by_title, "the two orders are the same, so this shows nothing"
    search.sort_by("title")
    waits.wait_for(search.driver, lambda d: search.book_groups() == by_title)
    search.sort_by("relevance")
    waits.wait_for(search.driver, lambda d: search.book_groups() == by_relevance)


def test_a_section_folds_and_unfolds(search: SearchPage) -> None:
    search.search_for("eel knight")
    search.set_expanded("tokens", False)
    assert search.section_ids("tokens") == []
    search.set_expanded("tokens", True)
    assert len(search.section_ids("tokens")) == 1


# --------------------------------------------------------------------------
# Searching one field
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query, titles",
    [
        ("title:fathoms", ["Nine Fathoms"]),
        ("year:2020-2022", ["Tidewrack Core Rules"]),
        ("tag:salvage", ["Tidewrack Core Rules"]),
        ('author:"Odalys Finch"', ["Tidewrack Core Rules"]),
        (
            "system:tidewrack category:core",
            ["Diver's Handbook", "Tidewrack Core Rules"],
        ),
    ],
)
def test_a_field_search_looks_in_just_that_field(
    search: SearchPage, api: ApiClient, query: str, titles: list[str]
) -> None:
    ids = {b["title"]: b["id"] for b in api.list_books(limit=500)}
    search.search_for(query)
    search.set_expanded("books")
    # Books only, and no pages that merely mention the word.
    assert search.sections_shown() == ["books"]
    assert set(search.section_ids("books")) == {ids[title] for title in titles}
    assert search.book_groups() == []


def test_a_text_search_leaves_titles_out(search: SearchPage) -> None:
    search.search_for("text:fathoms")
    search.set_expanded("books")
    assert search.book_groups() == ["Nine Fathoms"]
    assert t("search.titleMatch").upper() not in search.main_text().splitlines()


def test_help_examples_fill_the_box_and_search(search: SearchPage) -> None:
    dialog = search.open_help()
    example = dialog.find_element(By.CSS_SELECTOR, "button code")
    text = waits.safe_text(example)
    example.click()
    waits.gone(search.driver, SearchPage.HELP_DIALOG)
    assert search.query_value() == text
    search.wait_for_results()


# --------------------------------------------------------------------------
# What stays out
# --------------------------------------------------------------------------


@pytest.fixture
def explicit_free_player(
    driver: WebDriver, settings: Settings, api: ApiClient, temp_user: dict, as_user
) -> SearchPage:
    """The search page of an account that may not see explicit content."""
    api.patch(f"/users/{temp_user['id']}", json={"allow_explicit": False})
    as_user(temp_user["username"], temp_user["password"], landing="/search")
    page = SearchPage(driver, settings)
    page.wait_ready()
    return page


@pytest.fixture
def explicit_book(api: ApiClient, destructive: None) -> Iterator[dict]:
    book = next(b for b in api.list_books(limit=500) if b["title"] == "Nine Fathoms")
    api.patch(f"/books/{book['id']}", json={"is_explicit": True})
    yield book
    api.patch(f"/books/{book['id']}", json={"is_explicit": False})


def test_an_explicit_book_stays_out_of_a_restricted_accounts_results(
    explicit_book: dict, explicit_free_player: SearchPage
) -> None:
    explicit_free_player.search_for("fathoms")
    assert explicit_free_player.result_count() == 0


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: a folder marked .nsfw is documented to mark all its content explicit "
        "(docs/library-structure.md), but the scan only flags the system. Its books are "
        "still found, listed and readable by an account with explicit content off."
    ),
)
def test_books_of_an_explicit_system_stay_out_of_a_restricted_accounts_results(
    explicit_free_player: SearchPage,
) -> None:
    explicit_free_player.search_for("velvet")
    assert explicit_free_player.result_count() == 0


@pytest.fixture
def gm_only_system(api: ApiClient, destructive: None) -> Iterator[dict]:
    system = next(s for s in api.list_systems() if s["name"] == "Tidewrack")
    api.update_system(system["id"], access_level="gm")
    yield system
    api.update_system(system["id"], access_level=None)


def test_books_of_a_restricted_system_are_not_found_by_a_player(
    gm_only_system: dict, driver: WebDriver, settings: Settings, temp_user: dict, as_user
) -> None:
    as_user(temp_user["username"], temp_user["password"], landing="/search")
    page = SearchPage(driver, settings)
    page.wait_ready()
    page.search_for(PAGE_WORD)
    page.set_expanded("books")
    assert set(page.book_groups()) == {"Emberfall 1st Edition", "Emberfall 2nd Edition"}


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------


def test_model_results_link_to_the_model(search: SearchPage, api: ApiClient) -> None:
    expected = [m["id"] for m in _api(api, "crab trap")["models"]]
    assert len(expected) == 1
    search.type_query("crab trap")
    search.set_expanded("models")
    assert search.section_ids("models") == expected


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: SearchView's totalFiltered sums compendium, book, map, token and audio "
        "hits but not models, so the results header undercounts and a models-only query "
        "shows 'No results' under the models it found."
    ),
)
def test_model_matches_count_toward_the_results(search: SearchPage) -> None:
    search.type_query("crab trap")
    waits.wait_for(search.driver, lambda d: search.section_header("models"))
    assert t("search.noResults") not in search.main_text()
    assert search.result_count() == 1
