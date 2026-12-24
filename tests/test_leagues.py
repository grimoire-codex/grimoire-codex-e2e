"""Leagues (/leagues): wargame campaigns of players, their armies and their games.

Covers who may start one; adding players, removing them and leaving; a player
registering the army they play and their opponents reading it; logging games
from scores and without them, the ones that are refused, editing and deleting
them, and who may; the standings, by points, by score difference, and under a
league's own scoring; finishing, renaming and deleting a league; that nobody
else sees it; sharing books with every member, chosen ones, or nobody yet.

League guests, who sign in with a code and have no account: inviting one, the
message to send them, replacing their code, taking them out, what they reach
(their league, armies for its game, the books it shares) and what they do not.

Records an app bug: a new game is dated by UTC, not by the player's own day.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, ApiError, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import book_named, client_for
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.pages import BasePage, BookReaderPage, LoginPage
from grimoire_e2e.pages.armies import ArmiesPage, ArmyPage
from grimoire_e2e.pages.campaigns import accept_confirm, dismiss_confirm
from grimoire_e2e.pages.leagues import LeaguePage, LeaguesPage
from grimoire_e2e.wargame_setup import (
    GAME,
    PLAIN_GAME,
    PUBLICATION,
    add_army,
    army_book,
    clear_armies,
    register,
    temporary_league,
    wargame,
    write_roster,
)

pytestmark = pytest.mark.leagues

PLAYER = "e2e_temp_player"
GM = "e2e_temp_gm"
GUEST = "E2E League Guest"
GUEST_CODE = (By.ID, "guest-code")


@pytest.fixture
def gm(settings: Settings, temp_gm: dict) -> Iterator[ApiClient]:
    """The throwaway GM's client."""
    client = client_for(settings, temp_gm)
    yield client
    clear_armies(client)


@pytest.fixture
def player(settings: Settings, temp_user: dict) -> Iterator[ApiClient]:
    """The throwaway player's client."""
    client = client_for(settings, temp_user)
    yield client
    clear_armies(client)


@pytest.fixture
def league(gm: ApiClient, api: ApiClient, temp_gm: dict, temp_user: dict) -> Iterator[dict]:
    """A league the GM runs and plays in, against the player."""
    with temporary_league(
        gm, players=(temp_gm, temp_user), game_system_id=wargame(api)["id"], points_limit=1000,
    ) as created:
        yield created


@pytest.fixture
def as_gm(
    temp_gm: dict, as_user: Callable[..., LoginPage], driver: WebDriver, settings: Settings
) -> LeaguePage:
    """The GM's browser, with no league opened yet."""
    as_user(temp_gm["username"], temp_gm["password"], landing="/leagues")
    return LeaguePage(driver, settings)


@pytest.fixture
def as_player(
    temp_user: dict, as_user: Callable[..., LoginPage], driver: WebDriver, settings: Settings
) -> LeaguePage:
    """The player's browser, with no league opened yet."""
    as_user(temp_user["username"], temp_user["password"], landing="/leagues")
    return LeaguePage(driver, settings)


def _saved(client: ApiClient, league: dict) -> dict:
    return client.get(f"/leagues/{league['id']}")


def _log(client: ApiClient, league: dict, a: dict, b: dict, **fields: object) -> dict:
    """A game played, logged over the API."""
    return client.post(
        f"/leagues/{league['id']}/games",
        json={"player_a_id": a["id"], "player_b_id": b["id"]} | fields,
    )


def _line(a: str, score_a: object, score_b: object, b: str) -> str:
    return t("leagues.game.line", a=a, b=b, scoreA=score_a, scoreB=score_b)


# --------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------


def test_a_player_waits_to_be_added(
    as_player: LeaguePage, driver: WebDriver, settings: Settings
) -> None:
    page = LeaguesPage(driver, settings)
    page.wait_settled()
    page.wait_for_text(t("leagues.empty"))
    assert not page.has(LeaguesPage.NEW)


def test_starting_a_league(
    as_gm: LeaguePage, gm: ApiClient, driver: WebDriver, settings: Settings
) -> None:
    name = unique("league new")
    page = LeaguesPage(driver, settings)
    page.wait_settled()
    page.wait_for_text(t("leagues.emptyOrganiser"))
    page.click(LeaguesPage.NEW)
    page.fill("leagues.name", name)
    page.choose("armies.game", GAME)
    # A league is for a game, whichever armies turn up.
    assert not page.has(page.field("armies.faction"))
    page.fill("leagues.pointsLimit", "1500")
    page.fill("leagues.description", "Every other Thursday, on the pier.")
    page.submit("leagues.create")
    try:
        as_gm.wait_loaded(name)
        for text in (
            GAME,
            t("leagues.organiser", name=GM),
            t("leagues.limit", limit=1500),
            t("leagues.scoring", win=3, draw=1, loss=0),
            "Every other Thursday, on the pier.",
            # Whoever runs it is not playing in it until they add themselves.
            t("leagues.noMembers"),
            t("leagues.noGames"),
        ):
            assert as_gm.has_text(text), f"{text!r} is not on the page"
        card = page.open_list().card(gm.get("/leagues")[0])
        assert name in card
        for text in (GAME, t("leagues.memberCount", count=0), t("leagues.limit", limit=1500)):
            assert text in card
    finally:
        for created in gm.get("/leagues"):
            gm.delete(f"/leagues/{created['id']}")


def test_a_league_is_its_members_own(
    api: ApiClient, as_player: LeaguePage, driver: WebDriver, settings: Settings
) -> None:
    with temporary_league(api, "elsewhere") as other:
        page = LeaguesPage(driver, settings).open_list()
        page.wait_for_text(t("leagues.empty"))
        driver.get(settings.url(f"/leagues/{other['id']}"))
        page.wait_for_text("League not found")
        assert not page.has_text(other["name"])


# --------------------------------------------------------------------------
# Players and their armies
# --------------------------------------------------------------------------


def test_adding_and_removing_a_player(
    gm: ApiClient, as_gm: LeaguePage, temp_user: dict, driver: WebDriver
) -> None:
    with temporary_league(gm, "roster") as league:
        page = as_gm.open_league(league)
        page.choose_in(LeaguePage.CHOOSE_PLAYER, PLAYER)
        page.click(LeaguePage.ADD_PLAYER)
        page.wait_points([(PLAYER, 0)])
        page.find(page.member(PLAYER))
        # Nobody is offered twice.
        waits.wait_for(driver, lambda d: PLAYER not in page.players_on_offer())
        assert GM in page.players_on_offer()
        assert [m["user_id"] for m in _saved(gm, league)["members"]] == [temp_user["id"]]

        page.click(page.remove_member(PLAYER))
        page.wait_points([])
        waits.wait_for(driver, lambda d: PLAYER in page.players_on_offer())
        assert _saved(gm, league)["members"] == []


def test_leaving_a_league(
    league: dict, as_player: LeaguePage, gm: ApiClient, temp_gm: dict, driver: WebDriver,
    settings: Settings,
) -> None:
    page = as_player.open_league(league)
    # Players come and go by themselves only.
    assert not page.has(page.remove_member(GM))
    assert not page.has(LeaguePage.CHOOSE_PLAYER)
    page.click(LeaguePage.LEAVE)
    waits.wait_for(driver, lambda d: page.current_path == "/leagues")
    LeaguesPage(driver, settings).wait_for_text(t("leagues.empty"))
    assert [m["user_id"] for m in _saved(gm, league)["members"]] == [temp_gm["id"]]


def test_a_player_registers_the_army_they_play(
    league: dict, as_player: LeaguePage, player: ApiClient, gm: ApiClient, temp_user: dict,
    driver: WebDriver,
) -> None:
    army = add_army(player, points=450)
    theirs = add_army(gm, points=300)
    page = as_player.open_league(league)
    label = t("leagues.armyOption", name=army["name"], points=450, cost="pts")
    page.choose_in(LeaguePage.MY_ARMY, label)

    def registered(driver: WebDriver) -> bool:
        members = _saved(gm, league)["members"]
        return any(
            m["army"] and m["army"]["id"] == army["id"]
            for m in members if m["user_id"] == temp_user["id"]
        )

    waits.wait_for(driver, registered, message="the army was never registered")
    # Only their own armies are theirs to choose, and only for themselves.
    assert theirs["name"] not in page.find(LeaguePage.MY_ARMY).text
    assert len(driver.find_elements(*LeaguePage.MY_ARMY)) == 1


def test_an_opponents_army_is_a_click_away(
    league: dict, as_gm: LeaguePage, player: ApiClient, temp_user: dict, driver: WebDriver,
    settings: Settings,
) -> None:
    army = add_army(player, points=450)
    register(player, league, temp_user, army)
    page = as_gm.open_league(league)
    page.click(
        (By.LINK_TEXT, t("leagues.armyOption", name=army["name"], points=450, cost="pts"))
    )
    opened = ArmyPage(driver, settings)
    opened.wait_loaded(army["name"])
    assert opened.units()[0].startswith("5× Gearmarshal Warband")


# --------------------------------------------------------------------------
# Games and the standings
# --------------------------------------------------------------------------


def test_logging_a_game_from_its_scores(
    league: dict, as_player: LeaguePage, driver: WebDriver
) -> None:
    page = as_player.open_league(league)
    page.wait_for_text(t("leagues.noGames"))
    page.click(LeaguePage.LOG)
    # Whoever logs it is a player in it already.
    chosen = page.find(page.field("leagues.game.playerA"))
    assert waits.wait_for(
        driver, lambda d: chosen.find_element(By.CSS_SELECTOR, "option:checked").text == PLAYER
    )
    page.log_game(
        playerB=GM, scoreA="12", scoreB="7", mission="Hold the Pier", notes="Rained all day.",
    )
    page.submit("leagues.game.log")
    game = page.wait_games(1)[0]
    assert _line(PLAYER, 12, 7, GM) in game
    assert "Hold the Pier" in game and t("leagues.game.won", name=PLAYER) in game
    assert "Rained all day." in game
    assert page.standings() == [
        (PLAYER, dict(played=1, won=1, drawn=0, lost=0, score_for=12, score_against=7, points=3)),
        (GM, dict(played=1, won=0, drawn=0, lost=1, score_for=7, score_against=12, points=0)),
    ]


def test_logging_a_game_nobody_scored(league: dict, as_player: LeaguePage) -> None:
    page = as_player.open_league(league)
    page.click(LeaguePage.LOG)
    page.log_game(playerB=GM, result=t("leagues.game.bWon"))
    page.submit("leagues.game.log")
    game = page.wait_games(1)[0]
    assert _line(PLAYER, "-", "-", GM) in game
    assert t("leagues.game.won", name=GM) in game
    page.wait_points([(GM, 3), (PLAYER, 0)])


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({"playerB": PLAYER, "scoreA": "1", "scoreB": "2"}, "A game needs two different players"),
        ({"playerB": GM, "scoreA": "1"}, "Give both scores, or say who won"),
        (
            {"playerB": GM, "scoreA": "1", "scoreB": "2", "result": "Player won"},
            "The result does not match the scores",
        ),
    ],
    ids=["against oneself", "half a score", "the wrong winner"],
)
def test_a_game_that_cannot_be_is_refused(
    fields: dict, reason: str, league: dict, as_player: LeaguePage, gm: ApiClient
) -> None:
    page = as_player.open_league(league)
    page.click(LeaguePage.LOG)
    page.log_game(**fields)
    page.submit("leagues.game.log")
    assert page.error() == reason
    # What was typed is still there to put right.
    assert page.value("leagues.game.scoreA") == "1"
    assert _saved(gm, league)["games"] == []


def test_players_log_only_games_they_played(
    league: dict, as_player: LeaguePage, gm: ApiClient, api: ApiClient
) -> None:
    admin = api.me()
    gm.post(f"/leagues/{league['id']}/members", json={"user_id": admin["id"]})
    name = next(
        m["name"] for m in _saved(gm, league)["members"] if m["user_id"] == admin["id"]
    )
    page = as_player.open_league(league)
    page.click(LeaguePage.LOG)
    page.log_game(playerA=GM, playerB=name, scoreA="1", scoreB="2")
    page.submit("leagues.game.log")
    assert page.error() == "You can only log games you played in"

    _log(gm, league, _member(gm, league, GM), {"id": admin["id"]}, score_a=4, score_b=4)
    page.open_league(league)
    assert _line(GM, 4, 4, name) in page.wait_games(1)[0]
    # Somebody else's game is theirs to change.
    assert not page.has(LeaguePage.EDIT_GAME)
    assert not page.has(LeaguePage.DELETE_GAME)


def _member(client: ApiClient, league: dict, name: str) -> dict:
    row = next(m for m in _saved(client, league)["members"] if m["name"] == name)
    return {"id": row["user_id"]}


def test_correcting_and_deleting_a_game(
    league: dict, as_player: LeaguePage, gm: ApiClient, temp_gm: dict, temp_user: dict
) -> None:
    _log(gm, league, temp_gm, temp_user, score_a=10, score_b=3, mission="Low Tide",
         played_on="2026-03-14")
    page = as_player.open_league(league)
    assert "2026-03-14" in page.wait_games(1)[0]
    page.wait_points([(GM, 3), (PLAYER, 0)])

    # Its players may put it right, whoever logged it.
    page.click(LeaguePage.EDIT_GAME)
    assert page.value("leagues.game.scoreA") == "10"
    assert page.value("leagues.game.date") == "2026-03-14"
    page.log_game(scoreB="10")
    page.submit("common.save")
    page.wait_points([(GM, 1), (PLAYER, 1)])
    game = page.wait_games(1)[0]
    assert _line(GM, 10, 10, PLAYER) in game
    assert "Low Tide" in game and t("leagues.game.drawn") in game

    page.click(LeaguePage.DELETE_GAME)
    page.wait_for_text(t("leagues.noGames"))
    page.wait_points([(GM, 0), (PLAYER, 0)])
    assert _saved(gm, league)["games"] == []


def test_the_standings_follow_the_leagues_own_scoring(
    league: dict, as_gm: LeaguePage, gm: ApiClient, api: ApiClient, temp_gm: dict,
    temp_user: dict,
) -> None:
    admin = api.me()
    gm.post(f"/leagues/{league['id']}/members", json={"user_id": admin["id"]})
    third = next(
        m["name"] for m in _saved(gm, league)["members"] if m["user_id"] == admin["id"]
    )
    # The player wins by the most; the GM loses narrowly, then draws twice.
    _log(gm, league, temp_user, temp_gm, score_a=20, score_b=19)
    _log(gm, league, temp_gm, admin, score_a=5, score_b=5)
    _log(gm, league, temp_gm, admin, score_a=6, score_b=6)
    page = as_gm.open_league(league)
    # The GM and the admin are level on points: a point of score difference parts them.
    page.wait_points([(PLAYER, 3), (third, 2), (GM, 2)])

    page.fill("leagues.settings.points_win", "2", within=page.SETTINGS)
    page.fill("leagues.settings.points_draw", "4", within=page.SETTINGS)
    page.fill("leagues.settings.points_loss", "1", within=page.SETTINGS)
    page.click((By.XPATH, page.SETTINGS + L.button("common.save")[1].removeprefix(".")))
    page.wait_points([(GM, 9), (third, 8), (PLAYER, 2)])
    assert page.has_text(t("leagues.scoring", win=2, draw=4, loss=1))


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="a new game's date is today in UTC (GameForm.tsx:21 cuts toISOString()), so it is "
    "tomorrow's of an evening in the Americas and yesterday's of a morning in Asia",
)
def test_a_new_game_is_dated_today(
    league: dict, as_player: LeaguePage, driver: WebDriver
) -> None:
    # Somewhere the date is not UTC's, whatever the time now: 14 hours ahead, or 11 behind.
    ahead = datetime.now(timezone.utc).hour >= 11
    zone = "Pacific/Kiritimati" if ahead else "Pacific/Pago_Pago"
    driver.execute_cdp_cmd("Emulation.setTimezoneOverride", {"timezoneId": zone})
    page = as_player.open_league(league)
    page.click(LeaguePage.LOG)
    page.find(page.field("leagues.game.date"))
    today = driver.execute_script("return new Date().toLocaleDateString('en-CA')")
    assert page.value("leagues.game.date") == today


# --------------------------------------------------------------------------
# Running it
# --------------------------------------------------------------------------


def test_finishing_and_renaming_a_league(
    league: dict, as_gm: LeaguePage, driver: WebDriver, gm: ApiClient, settings: Settings
) -> None:
    mark = t("leagues.finished").casefold()
    page = as_gm.open_league(league)
    page.click(L.button("leagues.settings.finish"))
    page.find(L.button("leagues.settings.reopen"))
    assert mark in page.heading().casefold()
    assert mark in LeaguesPage(driver, settings).open_list().card(league).casefold()

    page.open_league(league)
    renamed = unique("league renamed")
    page.fill("leagues.name", renamed, within=page.SETTINGS)
    page.fill("leagues.pointsLimit", "750", within=page.SETTINGS)
    page.click((By.XPATH, page.SETTINGS + L.button("common.save")[1].removeprefix(".")))
    page.wait_loaded(renamed)
    page.wait_for_text(t("leagues.limit", limit=750))
    page.click(L.button("leagues.settings.reopen"))
    page.find(L.button("leagues.settings.finish"))
    assert page.heading() == renamed
    saved = _saved(gm, league)
    assert (saved["name"], saved["points_limit"], saved["status"]) == (renamed, 750, "active")


def test_deleting_a_league_keeps_its_armies(
    league: dict, as_gm: LeaguePage, gm: ApiClient, player: ApiClient, temp_user: dict,
    driver: WebDriver,
) -> None:
    army = add_army(player, points=100)
    register(player, league, temp_user, army)
    page = as_gm.open_league(league)
    page.click(L.button("leagues.settings.delete"))
    page.click((By.XPATH, page.SETTINGS + L.button("common.cancel")[1].removeprefix(".")))
    page.find(L.button("leagues.settings.delete"))
    assert _saved(gm, league)["id"] == league["id"]

    page.click(L.button("leagues.settings.delete"))
    page.click(L.button("leagues.settings.confirmDelete"))
    waits.wait_for(driver, lambda d: page.current_path == "/leagues")
    page.wait_for_text(t("leagues.emptyOrganiser"))
    assert gm.get("/leagues") == []
    assert [a["id"] for a in player.get("/armies")] == [army["id"]]


def test_a_player_has_none_of_the_controls(league: dict, as_player: LeaguePage) -> None:
    page = as_player.open_league(league)
    page.find((By.XPATH, page.MEMBERS))
    assert not page.has((By.XPATH, page.SETTINGS))
    # With nothing shared there is no empty box to wonder at.
    assert not page.has(LeaguePage.BOOKS)


# --------------------------------------------------------------------------
# Books
# --------------------------------------------------------------------------


def _reads(client: ApiClient, league: dict) -> list[str]:
    """The books of a league that reach whoever `client` is."""
    return [b["title"] for b in client.get(f"/leagues/{league['id']}/books")]


def test_sharing_a_book_with_the_players(
    league: dict, as_gm: LeaguePage, player: ApiClient, driver: WebDriver
) -> None:
    title = "Balance Dataslate"
    page = as_gm.open_league(league)
    page.wait_for_text(t("leagues.books.none"))
    page.overwrite(LeaguePage.BOOK_SEARCH, "dataslate")
    page.find(LeaguePage.BOOK_SEARCH).send_keys(Keys.ENTER)
    page.click(page.book_control("add", title))
    who = page.book_control("visibilityFor", title, tag="select")
    # Nobody else gets it until the organiser says so.
    assert page.find(who).get_attribute("value") == "organizer"
    assert _reads(player, league) == []
    # And it is not offered a second time.
    waits.wait_for(
        driver, lambda d: not page.find(page.book_control("add", title)).is_enabled()
    )

    page.choose_in(who, t("leagues.books.visibility.private"))
    tick = (By.XPATH, f"//main//fieldset//label[normalize-space(.)='{PLAYER}']/input")
    page.find(tick)
    assert _reads(player, league) == []
    page.click(tick)
    waits.wait_for(driver, lambda d: _reads(player, league) == [title])

    page.choose_in(who, t("leagues.books.visibility.public"))
    waits.gone(driver, tick)
    assert _reads(player, league) == [title]

    page.click(page.book_control("remove", title))
    page.wait_for_text(t("leagues.books.none"))
    assert _reads(player, league) == []


def _share(client: ApiClient, league: dict, book: dict, visibility: str = "public") -> None:
    client.post(
        f"/leagues/{league['id']}/books", json={"book_id": book["id"], "visibility": visibility}
    )


def test_a_member_opens_the_leagues_books_in_its_order(
    league: dict, gm: ApiClient, api: ApiClient, as_gm: LeaguePage, player: ApiClient,
    driver: WebDriver, settings: Settings,
) -> None:
    rules, missions = "Iron Meridian Core Rules", "Salt Flats Missions"
    for title in (rules, missions):
        _share(gm, league, book_named(api, title))
    page = as_gm.open_league(league)
    waits.wait_for(driver, lambda d: page.book_titles() == [rules, missions])
    assert not page.find(page.book_control("moveUp", rules)).is_enabled()
    page.click(page.book_control("moveUp", missions))
    waits.wait_for(driver, lambda d: page.book_titles() == [missions, rules])
    assert _reads(player, league) == [missions, rules]

    page.click((By.LINK_TEXT, rules))
    waits.url_contains(driver, f"/library/book/{book_named(api, rules)['id']}")
    reader = BookReaderPage(driver, settings)
    assert reader.page_number() == 1


# --------------------------------------------------------------------------
# League guests
# --------------------------------------------------------------------------


@pytest.fixture
def guest_access(api: ApiClient, destructive: None) -> Iterator[None]:
    """Guest access switched on, and the guest accounts made under it deleted.

    A league's guest outlives their league, so the accounts are found and
    deleted one by one rather than left to go with it.
    """
    before = {g["id"] for g in api.get("/users/guests")}
    current = bool(api.get("/settings").get("guest_access_enabled"))
    api.patch("/settings", json={"guest_access_enabled": True})
    yield
    for guest in api.get("/users/guests"):
        if guest["id"] not in before:
            api.delete_user(guest["id"])
    api.patch("/settings", json={"guest_access_enabled": current})


@pytest.fixture
def guest(guest_access: None, gm: ApiClient, league: dict) -> dict:
    return gm.post(f"/leagues/{league['id']}/guests", json={"nickname": GUEST})


def _guest_client(settings: Settings, guest: dict) -> ApiClient:
    client = ApiClient(settings)
    client.token = client.post("/auth/guest-login", json={"code": guest["guest_code"]})["token"]
    return client


def _offer_code(driver: WebDriver, settings: Settings, code: str) -> BasePage:
    """Follow an invitation's link and enter with the code it carries."""
    page = BasePage(driver, settings)
    driver.get(settings.url(f"/guest?code={code}"))
    waits.visible(driver, GUEST_CODE, settings.slow_timeout)
    page.click(L.button("login.enterAsGuest"))
    return page


@pytest.fixture
def as_guest(
    guest: dict, league: dict, logged_out: None, driver: WebDriver, settings: Settings
) -> LeaguePage:
    """The guest's browser, signed in with their code."""
    _offer_code(driver, settings, guest["guest_code"])
    page = LeaguePage(driver, settings)
    page.wait_loaded(league["name"])
    return page


def test_guests_are_not_offered_while_guest_access_is_off(
    league: dict, as_gm: LeaguePage
) -> None:
    page = as_gm.open_league(league)
    page.find((By.XPATH, page.SETTINGS))
    assert not page.has(LeaguePage.GUESTS)


def test_inviting_a_guest(
    guest_access: None, league: dict, as_gm: LeaguePage, driver: WebDriver, settings: Settings
) -> None:
    page = as_gm.open_league(league)
    page.overwrite(LeaguePage.NICKNAME, GUEST)
    page.click(L.button("leagues.guests.invite"))
    code = page.guest_code()
    # They are a player like the others, marked as a guest.
    row = page.find(page.member(GUEST))
    assert t("guests.guest").casefold() in row.text.casefold().removeprefix(GUEST.casefold())
    # The code the organiser sees is one the guest can use.
    me = _guest_client(settings, {"guest_code": code})
    assert [lg["id"] for lg in me.get("/leagues")] == [league["id"]]


def test_the_invitation_and_a_new_code(
    guest: dict, league: dict, as_gm: LeaguePage, driver: WebDriver, settings: Settings
) -> None:
    page = as_gm.open_league(league)
    page.click(page.guest_button("shareGuest", GUEST))
    box = waits.visible(driver, LeaguePage.SHARE_MESSAGE)
    message = box.get_attribute("value") or ""
    assert GUEST in message and league["name"] in message
    assert re.search(rf"https?://\S+/guest\?code={guest['guest_code']}\b", message), message
    box.send_keys(Keys.ESCAPE)
    waits.gone(driver, LeaguePage.SHARE_MESSAGE)

    page.click(page.guest_button("regenerateGuest", GUEST))
    fresh = page.guest_code(but_not=guest["guest_code"])
    with pytest.raises(ApiError) as refused:
        _guest_client(settings, guest)
    assert refused.value.status in (401, 403, 404)
    _guest_client(settings, {"guest_code": fresh})


def test_a_guest_taken_out_keeps_their_armies(
    guest: dict, league: dict, as_gm: LeaguePage, gm: ApiClient, driver: WebDriver,
    settings: Settings,
) -> None:
    them = _guest_client(settings, guest)
    army = add_army(them, points=100)
    page = as_gm.open_league(league)
    page.click(page.guest_button("removeGuest", GUEST))
    dismiss_confirm(driver)
    assert len(_saved(gm, league)["members"]) == 3
    page.click(page.guest_button("removeGuest", GUEST))
    accept_confirm(driver, contains=t("leagues.guests.confirmRemove"))
    waits.gone(driver, page.member(GUEST))

    # Unlike a campaign's guest, whose account goes with them.
    back = _guest_client(settings, guest)
    assert back.get("/leagues") == []
    assert [a["id"] for a in back.get("/armies")] == [army["id"]]


def test_a_guest_enters_their_league_and_nothing_else(
    as_guest: LeaguePage, guest: dict, league: dict, driver: WebDriver
) -> None:
    page = as_guest
    assert page.has(page.nav_locator("/leagues")) and page.has(page.nav_locator("/armies"))
    for route in ("/library", "/armory", "/campaigns", "/characters", "/maps", "/search"):
        assert not page.has(page.nav_locator(route)), route

    # They play like anybody else.
    page.click(LeaguePage.LOG)
    page.log_game(playerB=GM, scoreA="9", scoreB="8")
    page.submit("leagues.game.log")
    assert _line(GUEST, 9, 8, GM) in page.wait_games(1)[0]
    # But run nothing.
    assert not page.has((By.XPATH, page.SETTINGS))
    assert not page.has(LeaguePage.CHOOSE_PLAYER)
    assert not page.has(LeaguePage.GUESTS)


@pytest.mark.parametrize(
    "path", ["/library", "/campaigns", "/characters", "/maps", "/search", "/settings"]
)
def test_a_guest_is_sent_back_to_their_leagues(
    path: str, as_guest: LeaguePage, driver: WebDriver, settings: Settings
) -> None:
    driver.get(settings.url(path))
    as_guest.wait_for_app_shell(settings.slow_timeout)
    waits.wait_for(
        driver,
        lambda d: as_guest.current_path == "/leagues",
        message=f"a guest was allowed to stay on {path}",
    )


def test_a_guest_does_not_see_another_league(
    api: ApiClient, as_guest: LeaguePage, league: dict, driver: WebDriver, settings: Settings
) -> None:
    with temporary_league(api, "not theirs") as other:
        page = LeaguesPage(driver, settings).open_list()
        assert page.card_names() == [league["name"]]
        driver.get(settings.url(f"/leagues/{other['id']}"))
        page.wait_for_text("League not found")
        assert not page.has_text(other["name"])


def test_a_guest_builds_an_army_for_the_leagues_game(
    as_guest: LeaguePage, guest: dict, league: dict, gm: ApiClient, driver: WebDriver,
    settings: Settings,
) -> None:
    armies = ArmiesPage(driver, settings).open_list()
    armies.click(ArmiesPage.NEW)
    name = unique("army guest")
    armies.fill("armies.name", name)
    armies.choose("armies.game", GAME)
    # Another wargame in the library is not mentioned to them.
    assert PLAIN_GAME not in armies.options("armies.game")
    armies.submit("armies.create")
    ArmyPage(driver, settings).wait_loaded(name)

    page = as_guest.open_league(league)
    page.choose_in(
        LeaguePage.MY_ARMY, t("leagues.armyOption", name=name, points=0, cost="pts")
    )

    def registered(driver: WebDriver) -> bool:
        members = _saved(gm, league)["members"]
        return any(m["army"] and m["army"]["name"] == name for m in members if m["is_guest"])

    waits.wait_for(driver, registered, message="the army was never registered")


def test_a_guest_reads_only_the_books_shared_with_them(
    as_guest: LeaguePage, guest: dict, league: dict, gm: ApiClient, api: ApiClient,
    driver: WebDriver, settings: Settings, tmp_path,
) -> None:
    """An army's cited rules open for a guest once the league shares the book."""
    book = army_book(api)
    them = _guest_client(settings, guest)
    roster = write_roster(tmp_path / "guest.ros", unique("army guest cited"))
    with roster.open("rb") as handle:
        army = them.post("/armies/import", files={"file": (roster.name, handle)})
    api.put(
        "/armies/publication-links",
        json={"system_name": GAME, "publication": PUBLICATION, "book_id": book["id"]},
    )
    cited = t("armies.sourcePage", publication=PUBLICATION, page="2")
    try:
        page = ArmyPage(driver, settings).open_army(army)
        page.open_unit("Gearmarshal Warband")
        page.wait_for_text(cited)
        assert not driver.find_elements(By.PARTIAL_LINK_TEXT, cited)
        with pytest.raises(ApiError) as refused:
            them.get(f"/books/{book['id']}")
        assert refused.value.status in (403, 404)

        _share(gm, league, book)
        page.open_army(army)
        page.open_unit("Gearmarshal Warband")
        page.click((By.PARTIAL_LINK_TEXT, cited))
        waits.url_contains(driver, f"/library/book/{book['id']}")
        reader = BookReaderPage(driver, settings)
        waits.wait_for(driver, lambda d: reader.page_number() == 2, message="not on page 2")
    finally:
        api.delete(
            "/armies/publication-links",
            params={"system_name": GAME, "publication": PUBLICATION},
        )
