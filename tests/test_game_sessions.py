"""Sessions a table plans for itself: proposed, signed up for, played, written up.

Covers the empty list, a player proposing a session and signing up with it, a
GM scheduling it, seats running out into a waiting list that moves up when
somebody drops out, choosing the players, recording who came and changing it,
writing down a session that was never planned, a player's report in the notes,
calling a session off and putting it back on, withdrawing one, and the rule
that a session's details hold no secrets.
"""
from __future__ import annotations

import datetime as dt
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.campaign_setup import add_page, join, second_browser, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import CampaignDetailPage, accept_confirm
from grimoire_e2e.pages.game_sessions import SessionDialog, SessionsPanel
from grimoire_e2e.pages.wiki import WikiPage

pytestmark = [pytest.mark.campaigns, pytest.mark.sessions]

KEEP = "The Sunken Keep"


def _day(offset: int) -> str:
    return (dt.date.today() + dt.timedelta(days=offset)).isoformat()


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "sessions") as created:
        yield created


@pytest.fixture
def player(api: ApiClient, settings: Settings, campaign: dict, temp_user: dict) -> dict:
    """The temp player, in the campaign, with a `client` of their own."""
    return {**temp_user, "client": join(api, settings, campaign, temp_user)}


@pytest.fixture
def other(api: ApiClient, settings: Settings, campaign: dict, temp_gm: dict) -> dict:
    """A second player."""
    return {**temp_gm, "client": join(api, settings, campaign, temp_gm)}


def _session(client: ApiClient, campaign: dict, title: str = KEEP, **fields) -> dict:
    return client.post(
        f"/campaigns/{campaign['id']}/game-sessions", json={"title": title, **fields}
    )


def _panel(driver: WebDriver, settings: Settings, campaign: dict) -> SessionsPanel:
    page = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    page.wait_loaded(campaign["name"])
    return SessionsPanel(driver)


def _panel_as(as_user, user: dict, campaign: dict, driver: WebDriver, settings: Settings):
    as_user(user["username"], user["password"], landing=f"/campaigns/{campaign['id']}/overview")
    CampaignDetailPage(driver, settings).wait_loaded(campaign["name"])
    return SessionsPanel(driver)


# --------------------------------------------------------------------------
# Planning
# --------------------------------------------------------------------------


def test_a_player_proposes_a_session_and_is_signed_up(
    campaign: dict, player: dict, api: ApiClient, as_user, driver: WebDriver, settings: Settings
) -> None:
    add_page(api, campaign, "Harbour Lore", "Salt and rope.")
    panel = _panel_as(as_user, player, campaign, driver, settings)
    waits.wait_for(driver, lambda d: t("gameSessions.emptyAhead") in panel.text())
    # Writing down what was played is the GM's.
    assert not panel.offers("record")

    dialog = panel.open("propose")
    assert dialog.ticked(t("gameSessions.form.join"))
    dialog.fill(KEEP, "Bring rope. See [[Harbour Lore]].", seats=3)
    dialog.submit("gameSessions.form.submitPropose")
    panel.wait_card(
        KEEP,
        t("gameSessions.status.proposed"),
        t("gameSessions.noDate"),
        t("gameSessions.youAreIn"),
        t("gameSessions.seats", taken=1, seats=3),
    )
    driver.refresh()
    panel.wait_card(KEEP, "Bring rope.", player["username"])
    # The plan is rendered like a note, links and all.
    waits.clickable(driver, ("xpath", "//article//a[normalize-space(.)='Harbour Lore']")).click()
    waits.url_contains(driver, "/notes?note=")


def test_a_session_needs_a_name_and_keeps_no_secrets(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    panel = _panel(driver, settings, campaign)
    dialog = panel.open("propose")
    dialog.press("gameSessions.form.submitPropose")
    # The browser holds an unnamed one back; the dialog stays up.
    assert driver.find_element(*dialog.ROOT).is_displayed()
    dialog.fill(KEEP, "Everyone reads this. ||The keep is a trap.||")
    dialog.press("gameSessions.form.submitPropose")
    assert "secret" in dialog.error()
    assert api.get(f"/campaigns/{campaign['id']}/game-sessions")["sessions"] == []


def test_the_gm_puts_a_proposal_on_the_calendar_and_takes_it_off(
    campaign: dict, player: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    _session(player["client"], campaign, join=True)
    panel = _panel(driver, settings, campaign)
    panel.wait_card(KEEP, t("gameSessions.proposedBy", name=player["username"]))
    panel.act(KEEP, "schedule")
    dialog = SessionDialog(driver)
    dialog.fill(date=_day(5), time="19:30")
    dialog.submit("gameSessions.form.submitSchedule")
    # Whoever schedules it runs it, unless they say otherwise.
    panel.wait_card(
        KEEP,
        t("gameSessions.status.scheduled"),
        t("gameSessions.runBy", name=settings.admin_username),
        "7:30",
    )

    panel.act(KEEP, "unschedule")
    panel.wait_card(KEEP, t("gameSessions.status.proposed"))
    driver.refresh()
    panel.wait_card(KEEP, t("gameSessions.status.proposed"), player["username"])


def test_a_full_session_keeps_a_waiting_list(
    campaign: dict, player: dict, other: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    """Two people at once: the second seat comes free while the other looks on."""
    _session(api, campaign, status="scheduled", session_date=_day(6), seats=1)
    panel = _panel_as(as_user, player, campaign, driver, settings)
    panel.wait_card(KEEP, t("gameSessions.seats", taken=0, seats=1))
    panel.press(KEEP, "join")
    panel.wait_card(KEEP, t("gameSessions.youAreIn"))

    landing = f"/campaigns/{campaign['id']}/overview"
    with second_browser(settings, other, landing=landing) as second:
        CampaignDetailPage(second, settings).wait_loaded(campaign["name"])
        waiting = SessionsPanel(second)
        waiting.wait_card(KEEP, t("gameSessions.joinWaiting"))
        waiting.press(KEEP, "joinWaiting")
        waiting.wait_card(
            KEEP, t("gameSessions.youAreWaiting"), t("gameSessions.waitingList", count=1)
        )

        panel.press(KEEP, "leave")
        waits.wait_for(
            driver, lambda d: t("gameSessions.youAreIn") not in panel.card_text(KEEP)
        )
        # The other screen is told, without a reload.
        waiting.wait_card(KEEP, t("gameSessions.youAreIn"))
        assert t("gameSessions.waitingList", count=1) not in waiting.card_text(KEEP)


def test_the_gm_chooses_the_players(
    campaign: dict, player: dict, other: dict, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    _session(player["client"], campaign, join=True)
    panel = _panel(driver, settings, campaign)
    panel.wait_card(KEEP, player["username"])
    panel.act(KEEP, "choosePlayers")
    dialog = SessionDialog(driver)
    assert dialog.ticked(player["username"])
    dialog.tick(player["username"], on=False)
    dialog.tick(other["username"])
    dialog.submit("common.save")
    signed_up = f"{t('gameSessions.signedUp', count=1)}: {other['username']}"
    panel.wait_card(KEEP, signed_up)
    driver.refresh()
    panel.wait_card(KEEP, signed_up)


def test_calling_a_session_off_and_putting_it_back_on(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    _session(api, campaign, status="scheduled", session_date=_day(4))
    panel = _panel(driver, settings, campaign)
    panel.act(KEEP, "callOff")
    accept_confirm(driver, contains=KEEP)
    waits.wait_for(driver, lambda d: t("gameSessions.emptyAhead") in panel.text())

    panel.show("past")
    panel.wait_card(KEEP, t("gameSessions.status.cancelled"))
    panel.act(KEEP, "reopen")
    waits.wait_for(driver, lambda d: t("gameSessions.emptyPast") in panel.text())
    panel.show("ahead")
    panel.wait_card(KEEP, t("gameSessions.status.scheduled"))


def test_a_player_withdraws_their_own_proposal_and_no_one_elses(
    campaign: dict, player: dict, api: ApiClient, as_user, driver: WebDriver, settings: Settings
) -> None:
    _session(player["client"], campaign, "The Long Quay")
    _session(api, campaign, KEEP)
    panel = _panel_as(as_user, player, campaign, driver, settings)
    panel.wait_card("The Long Quay", t("gameSessions.status.proposed"))
    assert not panel.has_menu(KEEP)
    panel.act("The Long Quay", "withdraw")
    accept_confirm(driver, contains="The Long Quay")
    waits.gone(driver, panel.card("The Long Quay"))
    assert KEEP in panel.text()


# --------------------------------------------------------------------------
# Afterwards
# --------------------------------------------------------------------------


def test_recording_who_came(
    campaign: dict, player: dict, other: dict, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    made = _session(api, campaign, status="scheduled", session_date=_day(-1))
    player["client"].put(
        f"/campaigns/{campaign['id']}/game-sessions/{made['id']}/players/{player['id']}"
    )
    panel = _panel(driver, settings, campaign)
    panel.wait_card(KEEP, t("gameSessions.overdue"), player["username"])

    panel.press(KEEP, "attendance")
    dialog = SessionDialog(driver)
    # Those who signed up are taken to have come until the GM says otherwise.
    assert dialog.ticked(player["username"])
    dialog.tick(player["username"], on=False)
    dialog.tick(other["username"])
    dialog.submit("common.save")

    # It is over, so it moves to the past, and the section goes there with it.
    panel.wait_card(
        KEEP,
        t("gameSessions.status.played"),
        f"{t('gameSessions.came', count=1)}: {other['username']}",
        f"{t('gameSessions.missed', count=1)}: {player['username']}",
    )
    panel.act(KEEP, "editAttendance")
    dialog = SessionDialog(driver)
    dialog.tick(player["username"])
    dialog.submit("common.save")
    panel.wait_card(KEEP, t("gameSessions.came", count=2))
    assert t("gameSessions.missed", count=1) not in panel.card_text(KEEP)


def test_writing_down_a_session_nobody_planned(
    campaign: dict, player: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    panel = _panel(driver, settings, campaign)
    dialog = panel.open("record")
    dialog.fill("A quiet night in port", date=_day(-3))
    dialog.tick(player["username"])
    dialog.submit("common.save")
    panel.show("past")
    panel.wait_card(
        "A quiet night in port",
        t("gameSessions.status.played"),
        t("gameSessions.runBy", name=settings.admin_username),
        f"{t('gameSessions.came', count=1)}: {player['username']}",
    )


def test_a_player_writes_a_report_everyone_can_read(
    campaign: dict, player: dict, other: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    _session(
        api, campaign, status="played", session_date=_day(-2),
        attended=[player["id"]], gm_id=api.me()["id"],
    )
    panel = _panel_as(as_user, player, campaign, driver, settings)
    panel.show("past")
    panel.press(KEEP, "writeReport")
    waits.url_contains(driver, "/notes")
    notes = WikiPage(driver, settings)
    waits.visible(driver, WikiPage.TITLE)
    notes.fill(body="We flooded the lower hall.")
    notes.save()
    waits.wait_for(driver, lambda d: "We flooded the lower hall." in notes.rendered_text())

    panel = _panel_as(as_user, other, campaign, driver, settings)
    panel.show("past")
    panel.wait_card(KEEP, t("gameSessions.reports"))
    links = panel.report_links(KEEP)
    assert len(links) == 1 and player["username"] in links[0]
    # Only those who were there write one.
    assert t("gameSessions.writeReport") not in panel.card_text(KEEP)
    waits.clickable(driver, ("css selector", 'article a[href*="note="]')).click()
    waits.wait_for(driver, lambda d: "We flooded the lower hall." in notes.rendered_text())
