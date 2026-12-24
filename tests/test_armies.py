"""The army builder (/armies): lists built by hand, imported rosters, and who sees them.

Covers a player's empty list; starting an army for a wargame, with and without
a faction; writing its units, their points against the limit, and its details;
a unit's progress; saving the list as text; deleting. For imported rosters:
what a BattleScribe or New Recruit file brings with it, zipped or not, its game
and faction being matched to the library, one for a game the library does not
hold, getting the file back, and files that are refused. A GM linking the book
a roster cites, and what a player then gets. An army being private to its owner
and admins, and readable, but no more, to whoever shares a league with it.
"""
from __future__ import annotations

import pathlib
import zipfile
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import book_named, client_for
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.pages import BookReaderPage, LoginPage
from grimoire_e2e.pages.armies import ArmiesPage, ArmyPage
from grimoire_e2e.wargame_setup import (
    FACTION,
    GAME,
    PLAIN_GAME,
    PUBLICATION,
    SUB_FACTION,
    add_army,
    army_book,
    clear_armies,
    faction,
    register,
    temporary_league,
    wargame,
    write_roster,
)

pytestmark = pytest.mark.armies


@pytest.fixture
def owner(settings: Settings, temp_user: dict) -> Iterator[ApiClient]:
    """The throwaway player's own client; their armies go when the test does."""
    client = client_for(settings, temp_user)
    yield client
    clear_armies(client)


@pytest.fixture
def armies(
    owner: ApiClient,
    temp_user: dict,
    as_user: Callable[..., LoginPage],
    driver: WebDriver,
    settings: Settings,
) -> ArmiesPage:
    """The Armies page, open in the player's browser."""
    as_user(temp_user["username"], temp_user["password"], landing="/armies")
    page = ArmiesPage(driver, settings)
    page.wait_settled()
    return page


@pytest.fixture
def army(owner: ApiClient, api: ApiClient) -> dict:
    """The player's army: 95 of its 100 points spent, on one unit."""
    return add_army(
        owner, points=95, points_limit=100, game_system_id=wargame(api)["id"],
        faction_id=faction(api)["id"],
    )


@pytest.fixture
def page(armies: ArmiesPage, army: dict, driver: WebDriver, settings: Settings) -> ArmyPage:
    """That army, open in the player's browser."""
    return ArmyPage(driver, settings).open_army(army)


def _saved(client: ApiClient, army_id: str) -> dict:
    return client.get(f"/armies/{army_id}")


def _units(army: dict) -> list[tuple]:
    return [
        (u["name"], u["number"], u["costs"][0]["value"], u.get("primary_category") or "")
        for force in army["data"]["forces"]
        for u in force["units"]
    ]


def _points(points: int, limit: object) -> str:
    return t("armies.points", points=points, limit=limit, cost="pts")


# --------------------------------------------------------------------------
# Building one by hand
# --------------------------------------------------------------------------


def test_a_player_with_no_armies_is_told_how_to_start(armies: ArmiesPage) -> None:
    armies.wait_for_text(t("armies.empty"))
    assert armies.card_names() == []


def test_starting_an_army_for_a_wargame(
    armies: ArmiesPage, owner: ApiClient, driver: WebDriver, settings: Settings
) -> None:
    name = unique("army new")
    armies.click(ArmiesPage.NEW)
    armies.fill("armies.name", name)
    armies.choose("armies.game", GAME)
    armies.choose("armies.faction", FACTION)
    # A part of a faction is offered under it.
    offered = armies.options("armies.faction")
    assert offered.index(SUB_FACTION) == offered.index(FACTION) + 1
    armies.fill("armies.pointsLimit", "500")
    armies.submit("armies.create")

    page = ArmyPage(driver, settings)
    page.wait_loaded(name)
    assert page.has_text(f"{GAME} · {FACTION}")
    assert page.has_text(_points(0, 500))
    assert page.has_text(t("armies.noUnits"))
    saved = _saved(owner, page.army_id())
    assert (saved["game_system_name"], saved["faction"]["name"]) == (GAME, FACTION)

    page.click((By.XPATH, "//main" + L.text("armies.back", tag="a")[1].removeprefix(".")))
    armies.wait_settled()
    card = armies.card(saved)
    assert name in card and f"{GAME} · {FACTION}" in card and _points(0, 500) in card


def test_the_factions_offered_are_the_chosen_games(armies: ArmiesPage, driver: WebDriver) -> None:
    armies.click(ArmiesPage.NEW)
    armies.find(armies.field("armies.name"))
    # Only wargames: a role-playing system is not a game to build an army for.
    armies.choose("armies.game", GAME)
    assert set(armies.options("armies.game")) == {
        t("armies.noGame"), "Iron Meridian", GAME, PLAIN_GAME,
    }
    armies.choose("armies.faction", FACTION)

    armies.choose("armies.game", PLAIN_GAME)
    waits.gone(driver, armies.field("armies.faction"))
    # Back at the first game, the faction is there to choose again, not kept.
    armies.choose("armies.game", GAME)
    assert armies.value("armies.faction") == ""


def test_writing_the_units_and_going_over_the_limit(
    page: ArmyPage, army: dict, owner: ApiClient, driver: WebDriver
) -> None:
    assert page.has_text(_points(95, 100))
    assert not page.has_text(t("armies.overLimit"))

    page.click(L.button("armies.editUnits"))
    page.click(L.button("armies.addUnit"))
    page.fill_unit(1, "Tide Captain", 1, 60, "Leaders")
    page.click(L.button("common.save"))
    page.wait_for_text(_points(155, 100))
    assert page.has_text(t("armies.overLimit"))
    units = page.units()
    assert len(units) == 2
    assert units[0].startswith("5× Gearmarshal Warband") and units[0].endswith("95 pts")
    assert units[1].startswith("Tide Captain") and units[1].endswith("60 pts")
    assert "leaders" in units[1].casefold()

    page.click(L.button("armies.editUnits"))
    waits.wait_for(driver, lambda d: len(d.find_elements(*ArmyPage.REMOVE_UNIT)) == 2)
    driver.find_elements(*ArmyPage.REMOVE_UNIT)[0].click()
    page.click(L.button("common.save"))
    page.wait_for_text(_points(60, 100))
    assert not page.has_text(t("armies.overLimit"))
    assert _units(_saved(owner, army["id"])) == [("Tide Captain", 1, 60, "Leaders")]


def test_leaving_the_unit_editor_keeps_the_list(
    page: ArmyPage, army: dict, owner: ApiClient
) -> None:
    page.click(L.button("armies.editUnits"))
    page.fill_unit(0, "Mistake", 1, 1)
    page.click(L.button("common.cancel"))
    page.find(page.unit_button("Gearmarshal Warband"))
    assert page.has_text(_points(95, 100))
    assert _units(_saved(owner, army["id"])) == [("Gearmarshal Warband", 5, 95, "")]


def test_changing_an_armys_details(page: ArmyPage, army: dict, owner: ApiClient) -> None:
    renamed = unique("army renamed")
    page.click(L.button("armies.edit"))
    assert page.value("armies.name") == army["name"]
    page.fill("armies.name", renamed)
    page.choose("armies.faction", SUB_FACTION)
    page.fill("armies.pointsLimit", "")
    page.fill("armies.notes", "Two coats, no more.")
    page.submit("common.save")

    page.wait_loaded(renamed)
    page.wait_for_text(f"{GAME} · {SUB_FACTION}")
    # With no limit there is nothing to be over.
    assert page.has_text(_points(95, "-"))
    assert page.has_text("Two coats, no more.")
    saved = _saved(owner, army["id"])
    assert (saved["name"], saved["points_limit"], saved["notes"]) == (
        renamed, None, "Two coats, no more.",
    )
    assert _units(saved) == [("Gearmarshal Warband", 5, 95, "")]


def test_a_units_progress_stays_with_it(
    page: ArmyPage, army: dict, owner: ApiClient, driver: WebDriver
) -> None:
    page.open_unit("Gearmarshal Warband")
    page.fill("armies.progress.experience", "12", within=page.PROGRESS)
    page.fill("armies.progress.honours", "Bridge Holder, Unsunk", within=page.PROGRESS)
    page.fill("armies.progress.notes", "Lost the drum", within=page.PROGRESS)
    page.click((By.CSS_SELECTOR, "main fieldset button"))
    waits.wait_for(
        driver,
        lambda d: [p["honours"] for p in _saved(owner, army["id"])["progress"].values()]
        == [["Bridge Holder", "Unsunk"]],
        message="the progress was never saved",
    )

    # Renaming the unit and adding another keep it, since it is the same unit.
    page.click(L.button("armies.editUnits"))
    page.fill_unit(0, "Gearmarshal Veterans", 5, 95)
    page.click(L.button("armies.addUnit"))
    page.fill_unit(1, "Tide Captain", 1, 5)
    page.click(L.button("common.save"))
    page.wait_for_text(_points(100, 100))
    page.open_army(army)
    page.open_unit("Gearmarshal Veterans")
    assert page.value("armies.progress.experience", within=page.PROGRESS) == "12"
    assert page.value("armies.progress.honours", within=page.PROGRESS) == "Bridge Holder, Unsunk"
    assert page.value("armies.progress.notes", within=page.PROGRESS) == "Lost the drum"


def test_saving_the_list_as_text(
    page: ArmyPage, army: dict, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    allow_downloads(driver, tmp_path)
    page.click(L.button("armies.exportText"))
    saved = downloaded(driver, tmp_path, "*.txt")
    assert saved.name == f"{army['name']}.txt"
    lines = saved.read_text(encoding="utf-8").splitlines()
    assert lines[0] == f"{army['name']} (95/100 pts)"
    assert "5x Gearmarshal Warband [95 pts]" in lines
    # There is no roster to give back for a list written here.
    assert not page.has(L.button("armies.exportRoster"))


def test_deleting_an_army_asks_first(
    page: ArmyPage, army: dict, owner: ApiClient, driver: WebDriver, settings: Settings
) -> None:
    page.click(L.button("armies.delete"))
    page.click(L.button("common.cancel"))
    page.find(L.button("armies.delete"))
    assert [a["id"] for a in owner.get("/armies")] == [army["id"]]

    page.click(L.button("armies.delete"))
    page.click(L.button("armies.confirmDelete"))
    waits.wait_for(driver, lambda d: page.current_path == "/armies")
    page.wait_for_text(t("armies.empty"))
    assert owner.get("/armies") == []


# --------------------------------------------------------------------------
# Rosters
# --------------------------------------------------------------------------


@pytest.mark.parametrize("suffix", [".ros", ".rosz"])
def test_importing_a_roster(
    suffix: str, armies: ArmiesPage, owner: ApiClient, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    name = unique("army roster")
    roster = write_roster(tmp_path / f"warband{suffix}", name)
    armies.upload(roster)

    page = ArmyPage(driver, settings)
    page.wait_loaded(name)
    # The catalogue names a faction and a part of it: the longer match wins.
    assert page.has_text(f"{GAME} · {SUB_FACTION}")
    assert page.has_text(_points(155, 200))
    assert page.has_text(f"Patrol · Meridian - {FACTION}: {SUB_FACTION}")
    # A unit's points count what it carries.
    units = page.units()
    assert units[0].startswith("5× Gearmarshal Warband") and units[0].endswith("95 pts")
    assert "battleline" in units[0].casefold()
    assert units[1].startswith("Tide Captain") and units[1].endswith("60 pts")
    # Its list is the roster's, so there is nothing to edit here.
    assert not page.has(L.button("armies.editUnits"))

    page.open_unit("Gearmarshal Warband")
    assert page.stat_line() == [["Gearmarshal", '6"', "3+"]]
    assert page.has_text("Slow and Certain")
    assert page.has_text("May not run, and need not.")
    assert page.has(page.unit_button("Rivet Cannon"))
    assert page.has_text(t("armies.sourcePage", publication=PUBLICATION, page="2"))

    # Whatever Grimoire read from it, the file comes back as it was.
    folder = tmp_path / "back"
    allow_downloads(driver, folder)
    page.click(L.button("armies.exportRoster"))
    back = downloaded(driver, folder, f"*{suffix}")
    assert back.name == roster.name
    assert back.read_bytes() == roster.read_bytes()

    armies.open_list()
    card = armies.card(_saved(owner, _army_id(owner, name)))
    assert t("armies.fromRoster").casefold() in card.casefold()


def _army_id(client: ApiClient, name: str) -> str:
    return next(a["id"] for a in client.get("/armies") if a["name"] == name)


def test_a_roster_for_a_game_the_library_does_not_hold(
    armies: ArmiesPage, owner: ApiClient, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    """It imports all the same under its own game's name, and can be set right by hand."""
    name = unique("army elsewhere")
    armies.upload(write_roster(tmp_path / "far.ros", name, game="Far Away Wars"))
    page = ArmyPage(driver, settings)
    page.wait_loaded(name)
    assert page.has_text("Far Away Wars")
    assert _saved(owner, page.army_id())["game_system_id"] is None

    page.click(L.button("armies.edit"))
    page.choose("armies.game", GAME)
    page.choose("armies.faction", FACTION)
    page.submit("common.save")
    page.wait_for_text(f"{GAME} · {FACTION}")
    # The list itself is untouched.
    assert page.has_text(_points(155, 200))


@pytest.mark.parametrize(
    "kind, reason",
    [
        ("not a roster", "That file is not a BattleScribe roster"),
        ("empty archive", "That .rosz file holds no roster"),
        ("damaged archive", "That .rosz file is damaged"),
    ],
)
def test_a_file_that_is_no_roster_is_refused(
    kind: str, reason: str, armies: ArmiesPage, owner: ApiClient, tmp_path: pathlib.Path
) -> None:
    if kind == "not a roster":
        bad = tmp_path / "list.ros"
        bad.write_text("<shopping><milk/></shopping>", encoding="utf-8")
    elif kind == "empty archive":
        bad = tmp_path / "list.rosz"
        with zipfile.ZipFile(bad, "w") as archive:
            archive.writestr("readme.txt", "nothing here")
    else:
        bad = tmp_path / "list.rosz"
        bad.write_bytes(b"PK\x03\x04 and then nothing of use")
    armies.upload(bad)
    assert armies.error() == reason
    assert armies.current_path == "/armies"
    assert owner.get("/armies") == []


# --------------------------------------------------------------------------
# The books a roster cites
# --------------------------------------------------------------------------


@pytest.fixture
def imported(owner: ApiClient, tmp_path: pathlib.Path) -> dict:
    """The player's army, from a roster citing a book the armory holds."""
    roster = write_roster(tmp_path / "cited.ros", unique("army cited"))
    with roster.open("rb") as handle:
        return owner.post("/armies/import", files={"file": (roster.name, handle)})


@pytest.fixture
def no_links(api: ApiClient) -> Iterator[None]:
    """Links are shared by every army citing a publication: leave none behind."""
    yield
    api.delete(
        "/armies/publication-links",
        params={"system_name": GAME, "publication": PUBLICATION},
    )


def test_linking_a_cited_book_opens_it_at_the_page(
    imported: dict, no_links: None, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    book = army_book(api)
    page = ArmyPage(driver, settings).open_army(imported)
    page.open_unit("Gearmarshal Warband")
    cited = t("armies.sourcePage", publication=PUBLICATION, page="2")
    assert not driver.find_elements(By.LINK_TEXT, cited)

    # The book named like the publication is suggested, and picked already.
    chosen = page.source_control(PUBLICATION, "armies.links.book", "select")
    assert page.find(chosen).get_attribute("value") == book["id"]
    page.overwrite(page.source_control(PUBLICATION, "armies.links.offset", "input"), "1")
    page.click(page.source_button(PUBLICATION, "armies.links.link"))
    link = waits.clickable(driver, (By.PARTIAL_LINK_TEXT, cited))
    assert link.get_attribute("title") == t("armies.openSource", title=book["title"])
    link.click()

    reader = BookReaderPage(driver, settings)
    waits.url_contains(driver, f"/library/book/{book['id']}")
    # Page 2 as printed is page 3 of the file.
    waits.wait_for(driver, lambda d: reader.page_number() == 3, message="not on page 3")


def test_unlinking_a_book_and_searching_for_another(
    imported: dict, no_links: None, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    page = ArmyPage(driver, settings).open_army(imported)
    search = page.source_control(PUBLICATION, "armies.links.searchPlaceholder", "input")
    page.overwrite(search, "dataslate")
    page.click(page.source_button(PUBLICATION, "armies.links.search"))
    page.choose_in(
        page.source_control(PUBLICATION, "armies.links.book", "select"), "Balance Dataslate"
    )
    page.click(page.source_button(PUBLICATION, "armies.links.link"))
    page.find(page.source_button(PUBLICATION, "armies.links.unlink"))
    linked = _saved(api, imported["id"])["publication_links"][PUBLICATION]
    assert linked["book_id"] == book_named(api, "Balance Dataslate")["id"]

    page.click(page.source_button(PUBLICATION, "armies.links.unlink"))
    waits.gone(driver, page.source_button(PUBLICATION, "armies.links.unlink"))
    assert _saved(api, imported["id"])["publication_links"] == {}


def test_a_player_follows_links_but_sets_none(
    armies: ArmiesPage, imported: dict, no_links: None, api: ApiClient, driver: WebDriver,
    settings: Settings,
) -> None:
    book = army_book(api)
    api.put(
        "/armies/publication-links",
        json={"system_name": GAME, "publication": PUBLICATION, "book_id": book["id"]},
    )
    page = ArmyPage(driver, settings).open_army(imported)
    page.open_unit("Gearmarshal Warband")
    link = page.find((By.PARTIAL_LINK_TEXT, PUBLICATION))
    assert (link.get_attribute("href") or "").endswith(f"/library/book/{book['id']}?page=2")
    assert not page.has(ArmyPage.SOURCES)


# --------------------------------------------------------------------------
# Who sees an army
# --------------------------------------------------------------------------


def test_an_army_is_private_to_its_owner(
    army: dict, temp_gm: dict, as_user: Callable[..., LoginPage], driver: WebDriver,
    settings: Settings,
) -> None:
    """A GM is no exception until the army is in one of their leagues."""
    as_user(temp_gm["username"], temp_gm["password"], landing="/armies")
    armies = ArmiesPage(driver, settings)
    armies.wait_settled()
    armies.wait_for_text(t("armies.empty"))

    driver.get(settings.url(f"/armies/{army['id']}"))
    armies.wait_for_text("Army not found")
    assert not armies.has_text(army["name"])


def test_an_admin_can_put_a_players_army_right(
    army: dict, owner: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = ArmyPage(driver, settings).open_army(army)
    page.click(L.button("armies.edit"))
    page.fill("armies.pointsLimit", "250")
    page.submit("common.save")
    page.wait_for_text(_points(95, 250))
    assert _saved(owner, army["id"])["points_limit"] == 250
    # It is still the player's: the admin's own list does not take it in.
    armies = ArmiesPage(driver, settings).open_list()
    assert army["name"] not in armies.card_names()


def test_an_opponent_in_a_league_reads_the_army_only(
    army: dict, owner: ApiClient, temp_user: dict, temp_gm: dict, api: ApiClient,
    as_user: Callable[..., LoginPage], driver: WebDriver, settings: Settings,
) -> None:
    unit = _saved(owner, army["id"])["data"]["forces"][0]["units"][0]
    owner.put(
        f"/armies/{army['id']}/units/{unit['id']}/progress",
        json={"experience": 7, "honours": ["Unsunk"], "notes": ""},
    )
    with temporary_league(api, "opponents", players=(temp_user, temp_gm)) as league:
        register(owner, league, temp_user, army)
        as_user(temp_gm["username"], temp_gm["password"], landing=f"/armies/{army['id']}")
        page = ArmyPage(driver, settings)
        page.wait_loaded(army["name"])
        page.open_unit("Gearmarshal Warband")
        assert page.has_text(f"{t('armies.progress.summary', experience=7)} · Unsunk")
        assert page.has(L.button("armies.exportText"))
        for key in ("armies.edit", "armies.delete", "armies.editUnits"):
            assert not page.has(L.button(key))
        assert not driver.find_elements(By.CSS_SELECTOR, "main fieldset")

        # Out of the league, it is private again.
        register(owner, league, temp_user, None)
        driver.refresh()
        page.wait_for_text("Army not found")
