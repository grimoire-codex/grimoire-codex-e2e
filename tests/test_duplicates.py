"""Duplicate detection: /settings/duplicates, its review page and the merge dialogs.

Scanning for identical and for similarly named files, and filtering what was
found. Reviewing a group side by side: marking it as not duplicates and taking
that back, filing copies as versions, merging them with and without deleting
the files, leaving a copy out, carrying a description over, and working through
the queue with the keyboard. Then the shorter ways to the same end: merging from
a row, merging every identical group at once, and merging from a gallery.

Every test that scans has a server of its own and plants its files there: a scan
replaces the groups the last one found, and leaves them for whoever looks next.
"""
from __future__ import annotations

import random
from typing import Callable, Iterator

import pytest
from PIL import Image
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.media_setup import Draw, scan_for_duplicates, temporary_media
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.duplicates import (
    DuplicatesPage,
    MergeDialog,
    MergeExactDialog,
    ReviewPage,
)
from grimoire_e2e.pages.gallery import GalleryPage
from grimoire_e2e.pages.media_detail import MediaDetailPage
from grimoire_e2e.server import GrimoireServer
from grimoire_e2e.session import authenticate

pytestmark = pytest.mark.duplicates

ONE, TWO, THREE = "Gull.png", "Harpooner.png", "Mooring.png"


def picture() -> Draw:
    """Draws one new picture, the same bytes wherever it is put."""
    colour = tuple(random.randrange(256) for _ in range(3))
    return lambda path: Image.new("RGB", (280, 280), colour).save(path)


@pytest.fixture
def server(launch: Callable[..., GrimoireServer]) -> GrimoireServer:
    return launch()


@pytest.fixture
def own_api(server: GrimoireServer) -> ApiClient:
    return server.admin()


@pytest.fixture
def page(server: GrimoireServer, driver: WebDriver) -> DuplicatesPage:
    """The page on the test's own server, signed in as its admin."""
    settings = server.settings()
    authenticate(driver, settings, (settings.admin_username, settings.admin_password))
    return DuplicatesPage(driver, settings)


@pytest.fixture
def copies(
    own_api: ApiClient, request: pytest.FixtureRequest
) -> Iterator[tuple[str, dict[str, dict]]]:
    """A folder with the same picture in it three times, or as often as the test says."""
    same = picture()
    names = (ONE, TWO, THREE)[: getattr(request, "param", 3)]
    with temporary_media(own_api, "tokens", "dupes", dict.fromkeys(names, same)) as made:
        yield made


pair = pytest.mark.parametrize("copies", [2], indirect=True, ids=["pair"])


def files_in(api: ApiClient, folder: str) -> set[str]:
    return {f["name"] for f in api.browse(f"tokens/{folder}")["entries"]}


def tokens_in(api: ApiClient, folder: str) -> set[str]:
    tokens = api.get("/tokens", params={"limit": 500})["tokens"]
    return {i["filename"] for i in tokens if i["relative_path"].startswith(f"tokens/{folder}/")}


def wait_for_groups(page: DuplicatesPage, *groups: tuple[str, ...]) -> None:
    wanted = {frozenset(g) for g in groups}
    waits.wait_for(
        page.driver,
        lambda d: page.groups() == wanted,
        timeout=page.settings.slow_timeout,
        message=f"the page never listed just {wanted}",
    )


# --------------------------------------------------------------------------
# Scanning and filtering
# --------------------------------------------------------------------------


@pair
def test_a_scan_finds_identical_files(page: DuplicatesPage, copies: tuple) -> None:
    page.open().scan("exact", "token")
    wait_for_groups(page, (ONE, TWO))
    row = page.row_text(ONE, TWO)
    assert t("maintenance.dupes.match.exact") in row
    assert t("maintenance.dupes.collection.token") in row
    assert row.count(t("maintenance.dupes.review.keeps")) == 1, "one copy is suggested to keep"


def test_a_wider_scan_finds_files_with_similar_names(
    page: DuplicatesPage, own_api: ApiClient
) -> None:
    names = ("Lighthouse Keeper Osmund.png", "Lighthouse Keeper Osmund (1).png")
    with temporary_media(own_api, "tokens", "alike", {n: picture() for n in names}):
        page.open().scan("exact", "token")
        waits.wait_for(page.driver, lambda d: page.has_text(t("maintenance.dupes.noResults")))
        page.scan("high", "token")
        wait_for_groups(page, names)
        assert t("maintenance.dupes.match.exact") not in page.row_text(*names)


@pair
def test_filtering_the_groups(page: DuplicatesPage, own_api: ApiClient, copies: tuple) -> None:
    alike = ("Smugglers Stair Lower.png", "Smugglers Stair Lower copy.png")
    with temporary_media(own_api, "maps", "alike", dict.fromkeys(alike, media.map_image)):
        scan_for_duplicates(own_api, ["token", "map"], "high")
        page.open()
        waits.wait_for(page.driver, lambda d: page.groups() >= {frozenset((ONE, TWO))})
        page.filter_by(kind="token", match="exact")
        wait_for_groups(page, (ONE, TWO))
        page.filter_by(kind="map", match="metadata")
        waits.wait_for(page.driver, lambda d: frozenset((ONE, TWO)) not in page.groups())
        assert frozenset(alike) in page.groups()

        # The filters are part of the address, so a review comes back to them.
        page.review(*alike).wait_loaded(2)
        page.click(L.button("maintenance.dupes.backToList"))
        waits.wait_for(page.driver, lambda d: frozenset(alike) in page.groups())
        assert frozenset((ONE, TWO)) not in page.groups()

        page.filter_by(kind="map", match="text")
        waits.wait_for(
            page.driver, lambda d: page.has_text(t("maintenance.dupes.noneMatchFilters"))
        )


# --------------------------------------------------------------------------
# Reviewing a group
# --------------------------------------------------------------------------


@pytest.fixture
def review(page: DuplicatesPage, own_api: ApiClient, copies: tuple[str, dict]) -> ReviewPage:
    """The planted group, opened from the list."""
    names = tuple(copies[1])
    scan_for_duplicates(own_api, ["token"])
    review = page.open().review(*names)
    review.wait_loaded(len(names))
    return review


def test_books_turn_their_pages_together(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    parts = ("Part One.pdf", "Part Two.pdf")
    books = [b for b in api.list_books(limit=500) if b["filename"] in parts]
    review = ReviewPage(driver, settings).open_ids("book", *(b["id"] for b in books))
    review.wait_loaded(2)

    def both_show(number: int) -> None:
        def drawn(_driver) -> bool:
            shown = [
                review.column(b["filename"]).find_element(By.TAG_NAME, "img") for b in books
            ]
            return all(
                f"/{b['id']}/page/{number}" in img.get_attribute("src")
                and img.get_property("naturalWidth")
                for b, img in zip(books, shown)
            )

        waits.wait_for(
            driver, drawn, timeout=settings.slow_timeout, message=f"page {number} never showed"
        )

    both_show(1)
    review.click(L.aria("maintenance.dupes.nextPage", tag="button"))
    both_show(2)


@pair
def test_marking_a_pair_as_not_duplicates_and_taking_it_back(
    review: ReviewPage, page: DuplicatesPage, own_api: ApiClient, copies: tuple[str, dict]
) -> None:
    ids = {i["id"] for i in copies[1].values()}
    try:
        review.dismiss()
        waits.wait_for(page.driver, lambda d: page.has_text(t("maintenance.dupes.review.finished")))

        # It stays out of later scans, and is listed where it can be put back.
        page.open().scan("exact", "token")
        waits.wait_for(page.driver, lambda d: page.has_text(t("maintenance.dupes.noResults")))
        page.show_dismissed()
        waits.wait_for(page.driver, lambda d: frozenset((ONE, TWO)) in page.dismissed())
        page.restore(ONE, TWO)
        waits.wait_for(page.driver, lambda d: frozenset((ONE, TWO)) not in page.dismissed())
        page.scan("exact", "token")
        wait_for_groups(page, (ONE, TWO))
    finally:
        for dismissal in own_api.get("/duplicates/dismissals")["dismissals"]:
            if ids & set(dismissal["member_ids"]):
                own_api.delete(f"/duplicates/dismissals/{dismissal['id']}")


@pair
def test_filing_a_copy_as_a_version(
    review: ReviewPage, copies: tuple[str, dict]
) -> None:
    folder, made = copies
    review.keep(TWO)
    review.describe(ONE, "color-variation", "Moonlit")
    review.link()
    waits.wait_for(review.driver, lambda d: review.has_text(t("maintenance.dupes.review.finished")))

    # One entry in the gallery now, which leads to both files.
    gallery = GalleryPage(review.driver, review.settings, "tokens")
    gallery.open()
    gallery.wait_loaded()
    gallery.set_grouped(False)
    gallery.search(folder)
    gallery.wait_for_cards([made[TWO]["id"]])
    detail = MediaDetailPage(review.driver, review.settings, "tokens").open_item(made[TWO]["id"])
    detail.wait_loaded(TWO)
    versions = [waits.safe_text(v) for v in detail.versions()]
    assert len(versions) == 2
    assert any("Moonlit" in v and t("variants.kind.color-variation") in v for v in versions)


@pair
def test_a_merge_moves_everything_to_the_copy_that_is_kept(
    review: ReviewPage, own_api: ApiClient, copies: tuple[str, dict]
) -> None:
    folder, made = copies
    own_api.add_favorite("token", made[ONE]["id"])
    own_api.patch(f"/tokens/{made[ONE]['id']}", json={"tags": [f"{folder} tag"]})
    try:
        review.driver.refresh()
        review.wait_loaded(2)
        review.keep(TWO)
        waits.wait_for(
            review.driver,
            lambda d: review.has_text(t("merge.summary.ref.favorites", count=1)),
            message="the preview never said the favorite would move",
        )
        assert review.has_text(t("merge.summary.filesKeep", count=1))
        review.merge(1)
        waits.wait_for(
            review.driver, lambda d: review.has_text(t("maintenance.dupes.review.finished"))
        )

        assert tokens_in(own_api, folder) == {TWO}
        kept = own_api.get(f"/tokens/{made[TWO]['id']}")
        assert kept["tags"] == [f"{folder} tag"]
        favorites = {f["item_id"] for f in own_api.get("/favorites")["favorites"]}
        assert made[TWO]["id"] in favorites
        assert files_in(own_api, folder) == {ONE, TWO}, "it was not asked to delete anything"
    finally:
        own_api.remove_favorite("token", made[TWO]["id"])
        for tag in own_api.list_tags():
            if tag["display"] == f"{folder} tag":
                own_api.delete_tag(tag["internal"])


def test_a_merge_can_delete_files_and_leave_a_copy_out(
    review: ReviewPage, own_api: ApiClient, copies: tuple[str, dict]
) -> None:
    folder, _ = copies
    review.keep(TWO)
    review.toggle_included(ONE)
    review.toggle_included(THREE)
    waits.wait_for(
        review.driver,
        lambda d: review.has_text(t("maintenance.dupes.review.nothingIncluded")),
    )
    assert not review.can_merge(0)
    review.toggle_included(THREE)
    review.delete_files_too()
    waits.wait_for(
        review.driver, lambda d: review.has_text(t("merge.summary.filesDelete", count=1))
    )
    review.merge(1)
    waits.wait_for(
        review.driver, lambda d: review.has_text(t("maintenance.dupes.review.finished"))
    )
    assert files_in(own_api, folder) == {ONE, TWO}
    assert tokens_in(own_api, folder) == {ONE, TWO}


@pair
def test_carrying_a_description_over(
    review: ReviewPage, own_api: ApiClient, copies: tuple[str, dict]
) -> None:
    made = copies[1]
    own_api.patch(f"/tokens/{made[ONE]['id']}", json={"description": "Drawn from life"})
    own_api.patch(f"/tokens/{made[TWO]['id']}", json={"description": "A gull"})
    review.driver.refresh()
    review.wait_loaded(2)
    review.keep(TWO)
    review.copy_field("description")
    waits.wait_for(
        review.driver,
        lambda d: own_api.get(f"/tokens/{made[TWO]['id']}")["description"] == "Drawn from life",
        message="the description never reached the kept copy",
    )
    assert own_api.get(f"/tokens/{made[ONE]['id']}")["description"] == "Drawn from life"


def test_working_through_the_queue_with_the_keyboard(
    page: DuplicatesPage, own_api: ApiClient
) -> None:
    first, second = picture(), picture()
    files = {"Anchor.png": first, "Buoy.png": first, "Cleat.png": second, "Davit.png": second}
    groups = {frozenset(("Anchor.png", "Buoy.png")), frozenset(("Cleat.png", "Davit.png"))}
    with temporary_media(own_api, "tokens", "queue", files) as (folder, _):
        scan_for_duplicates(own_api, ["token"])
        page.open()
        wait_for_groups(page, *map(tuple, groups))
        page.click(L.button("maintenance.dupes.review.start"))
        review = ReviewPage(page.driver, page.settings)
        review.wait_loaded(2)
        review.wait_for_counter(1, 2)

        def wait_for(group: frozenset[str]) -> None:
            waits.wait_for(
                page.driver,
                lambda d: len(d.find_elements(*review.KEEPERS)) == 2
                and all(review.has_text(name) for name in group),
                message=f"the queue never came to {set(group)}",
            )

        started_on = next(g for g in groups if review.has_text(min(g)))
        other = next(iter(groups - {started_on}))
        review.press("s")
        review.wait_for_counter(2, 2)
        wait_for(other)
        review.press("ArrowLeft")
        review.wait_for_counter(1, 2)
        wait_for(started_on)

        # 1 and 2 choose the copy to keep, counting across the page.
        for key, picked in (("1", [True, False]), ("2", [False, True])):
            review.press(key)
            waits.wait_for(page.driver, lambda d: review.kept() == picked)
        kept = next(n for n in started_on if review.is_kept(n))
        review.press("m")
        wait_for(other)
        assert tokens_in(own_api, folder) == {kept, *other}
        review.press("l")
        waits.wait_for(
            page.driver, lambda d: review.has_text(t("maintenance.dupes.review.finished"))
        )
        tokens = own_api.get("/tokens", params={"limit": 500})["tokens"]
        linked = [i for i in tokens if i["filename"] in other]
        assert [i["variant_count"] for i in linked] == [1]


@pair
def test_the_shortcuts_can_be_looked_up(review: ReviewPage) -> None:
    assert not review.has(review.SHORTCUTS)
    review.click(L.title("maintenance.dupes.review.shortcutsTitle", tag="button"))
    listed = waits.safe_text(waits.visible(review.driver, review.SHORTCUTS))
    for action in ("keeper", "merge", "link", "dismiss", "skip", "back", "help"):
        assert t(f"maintenance.dupes.review.shortcut.{action}") in listed


# --------------------------------------------------------------------------
# The shorter ways
# --------------------------------------------------------------------------


@pair
def test_merging_from_the_list(
    page: DuplicatesPage, own_api: ApiClient, copies: tuple[str, dict]
) -> None:
    folder, _ = copies
    scan_for_duplicates(own_api, ["token"])
    dialog = page.open().merge(ONE, TWO)
    # Whichever is suggested, the other one can be kept instead.
    dialog.keep(ONE)
    dialog.keep(TWO)
    dialog.delete_files_too()
    dialog.wait_for_text(f"{folder}/{ONE}")
    dialog.wait_for_text(t("merge.summary.filesDelete", count=1))
    dialog.confirm(1)
    waits.wait_for(page.driver, lambda d: not page.groups())
    assert files_in(own_api, folder) == {TWO}


def test_merging_every_identical_group_at_once(
    page: DuplicatesPage, own_api: ApiClient
) -> None:
    first, second = picture(), picture()
    files = {
        "Anchor.png": first,
        "Buoy.png": first,
        "Cleat.png": second,
        "Davit.png": second,
        "Lighthouse Keeper Osmund.png": picture(),
        "Lighthouse Keeper Osmund (1).png": picture(),
    }
    alike = tuple(n for n in files if n.startswith("Lighthouse"))
    with temporary_media(own_api, "tokens", "batch", files) as (folder, _):
        scan_for_duplicates(own_api, ["token"], "high")
        page.open()
        # Nothing but this test's files is about to be merged.
        wait_for_groups(page, ("Anchor.png", "Buoy.png"), ("Cleat.png", "Davit.png"), alike)
        page.click(L.button("maintenance.dupes.mergeExact.button", count=2))
        dialog = MergeExactDialog(page.driver, page.settings)
        dialog.wait_for_text(t("merge.summary.filesKeep", count=2))
        dialog.confirm(2)
        wait_for_groups(page, alike)
        assert page.text_of(page.NOTICE) == t(
            "maintenance.dupes.mergeExact.done", count=2, failed=0
        )
        left = tokens_in(own_api, folder)
        assert len(left) == 4 and left > set(alike)


@pair
def test_merging_from_a_gallery(
    page: DuplicatesPage, own_api: ApiClient, copies: tuple[str, dict]
) -> None:
    folder, made = copies
    gallery = GalleryPage(page.driver, page.settings, "tokens")
    gallery.open()
    gallery.wait_loaded()
    gallery.set_grouped(False)
    gallery.search(folder)
    gallery.wait_for_cards([i["id"] for i in made.values()])
    bar = gallery.bar.enter_select_mode()
    gallery.select_cards(ONE)
    bar.wait_for_count(1)
    merge = L.button("merge.action")
    assert not bar.root.find_element(*merge).is_enabled(), "one token has nothing to merge with"
    gallery.select_cards(TWO)
    bar.wait_for_count(2)
    bar.root.find_element(*merge).click()
    dialog = MergeDialog(page.driver, page.settings)
    dialog.keep(TWO)
    dialog.confirm(1)
    bar.wait_for_count(1)
    bar.done()
    gallery.wait_for_cards([made[TWO]["id"]])
    assert tokens_in(own_api, folder) == {TWO}


@pytest.mark.parametrize("path", ["", "/compare/token?ids=one,two"], ids=["list", "review"])
def test_only_admins_can_look_for_duplicates(
    temp_gm: dict, as_user, driver: WebDriver, settings: Settings, path: str
) -> None:
    as_user(temp_gm["username"], temp_gm["password"])
    page = DuplicatesPage(driver, settings)
    driver.get(settings.url(f"{page.path}{path}"))
    page.wait_for_app_shell()
    waits.wait_for(driver, lambda d: page.has_text(t("maintenance.dupes.adminOnly")))
    assert not page.has(page.SCAN)
