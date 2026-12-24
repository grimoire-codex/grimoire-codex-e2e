"""When a campaign plays: its schedule, who can come, and the calendar feed.

Covers setting a weekly schedule in the editor, one that names no day, a list
of single dates, switching a schedule off and removing it, answering for the
coming sessions as a player and as the GM, calling one session off and back on,
the .ics download, and a subscription link that works until it is revoked.
"""
from __future__ import annotations

import datetime as dt
import pathlib
from typing import Iterator

import pytest
import requests
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import join, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaign_panels import AvailabilityTable, CalendarMenu, ScheduleForm
from grimoire_e2e.pages.campaigns import (
    CampaignDetailPage,
    CampaignEditor,
    CampaignsPage,
    accept_confirm,
)

pytestmark = [pytest.mark.campaigns, pytest.mark.sessions]


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "schedule") as created:
        yield created


@pytest.fixture
def scheduled(api: ApiClient, campaign: dict) -> dict:
    """A campaign that plays on three set days, the first a week from now."""
    dates = [(dt.date.today() + dt.timedelta(days=7 * n)).isoformat() for n in (1, 2, 3)]
    api.put(
        f"/campaigns/{campaign['id']}/schedule",
        json={"frequency": "custom", "custom_dates": dates, "time_local": "19:30",
              "timezone": "UTC"},
    )
    return {**campaign, "dates": dates}


@pytest.fixture
def no_calendar_link(api: ApiClient) -> Iterator[None]:
    """The admin starts without a subscription link and is left without one."""
    api.delete("/campaigns/calendar/subscription")
    yield
    api.delete("/campaigns/calendar/subscription")


def _detail(driver: WebDriver, settings: Settings, campaign: dict) -> CampaignDetailPage:
    page = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    page.wait_loaded(campaign["name"])
    return page


def _open_form(page: CampaignDetailPage) -> ScheduleForm:
    page.action("campaignDetail.edit")
    return ScheduleForm(page.driver)


def _as(as_user, user: dict, campaign: dict, driver: WebDriver, settings: Settings) -> None:
    as_user(user["username"], user["password"], landing=f"/campaigns/{campaign['id']}/overview")
    CampaignDetailPage(driver, settings).wait_loaded(campaign["name"])


# --------------------------------------------------------------------------
# The schedule
# --------------------------------------------------------------------------


def test_setting_a_weekly_schedule(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _detail(driver, settings, campaign)
    form = _open_form(page)
    assert not form.is_enabled()
    form.toggle()
    form.frequency("weekly")
    form.day("tuesday")
    form.save()
    waits.visible(driver, ScheduleForm.EDIT)
    CampaignEditor(driver).press("campaignEditor.cancel")

    summary = f"{t('schedule.frequency.weekly')} — {t('schedule.days.tuesday')}"
    waits.wait_for(driver, lambda d: page.has_text(summary))
    driver.refresh()
    page.wait_loaded(campaign["name"])
    waits.wait_for(driver, lambda d: page.has_text(summary))
    # The coming sessions are asked about straight away, each on a Tuesday.
    head = waits.visible(driver, ("css selector", "main table thead"))
    columns = head.text.split(t("schedule.availability.player"), 1)[1]
    assert columns.count("Tue") >= 2
    assert not any(day in columns for day in ("Mon", "Wed", "Thu", "Fri", "Sat", "Sun"))


def test_a_schedule_needs_a_day(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    form = _open_form(_detail(driver, settings, campaign))
    form.toggle()
    form.frequency("monthly")
    form.save()
    accept_confirm(driver, contains=t("schedule.selectDay"))
    assert not waits.is_present(driver, ScheduleForm.EDIT)
    assert not api.get(f"/campaigns/{campaign['id']}/schedule")["definition"]


def test_a_schedule_of_single_dates(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _detail(driver, settings, campaign)
    form = _open_form(page)
    form.toggle()
    form.frequency("custom")
    assert page.has_text_anywhere(t("schedule.noDatesYet"))
    for days in (3, 10):
        form.add_date((dt.date.today() + dt.timedelta(days=days)).isoformat())
    form.save()
    waits.visible(driver, ScheduleForm.EDIT)
    CampaignEditor(driver).press("campaignEditor.cancel")
    dates = t("campaignDetail.overview.customDates", count=2)
    waits.wait_for(driver, lambda d: page.has_text(dates))
    row = AvailabilityTable(driver).row(settings.admin_username)
    assert len(row.find_elements("tag name", "td")) == 2


def test_switching_a_schedule_off_and_removing_it(
    scheduled: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _detail(driver, settings, scheduled)
    waits.visible(driver, AvailabilityTable.ROOT)
    form = _open_form(page)
    form.toggle()
    CampaignEditor(driver).press("campaignEditor.cancel")
    waits.gone(driver, AvailabilityTable.ROOT)

    # Switched off, it is kept: on again, it is the same schedule.
    form = _open_form(page)
    assert not form.is_enabled()
    form.toggle()
    dates = t("campaignDetail.overview.customDates", count=3)
    waits.wait_for(driver, lambda d: page.has_text_anywhere(dates))

    waits.clickable(driver, ScheduleForm.EDIT).click()
    waits.clickable(driver, L.button("schedule.remove")).click()
    accept_confirm(driver, contains=t("schedule.removeConfirm"))
    waits.wait_for(driver, lambda d: not form.is_enabled())
    CampaignEditor(driver).press("campaignEditor.cancel")
    waits.gone(driver, AvailabilityTable.ROOT)


# --------------------------------------------------------------------------
# Availability
# --------------------------------------------------------------------------


def test_a_player_answers_for_themselves_only(
    scheduled: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    join(api, settings, scheduled, temp_user)
    _as(as_user, temp_user, scheduled, driver, settings)
    chart = AvailabilityTable(driver)
    name = temp_user["username"]
    assert t("a11y.campaignNotes.availabilityNotSet") in chart.cell_text(name)
    chart.choose(name, "tentative")
    tentative = t("schedule.availability.tentative")
    waits.wait_for(driver, lambda d: tentative in chart.cell_text(name))
    assert not chart.can_answer(settings.admin_username)

    # The GM sees the answer.
    as_user(settings.admin_username, settings.admin_password,
            landing=f"/campaigns/{scheduled['id']}/overview")
    CampaignDetailPage(driver, settings).wait_loaded(scheduled["name"])
    assert tentative in chart.cell_text(name)
    # Only the date that was answered for.
    assert tentative not in chart.cell_text(name, column=1)


def test_the_gm_answers_for_a_player_and_calls_a_session_off(
    scheduled: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, scheduled, temp_user)
    page = _detail(driver, settings, scheduled)
    chart = AvailabilityTable(driver)
    chart.choose(temp_user["username"], "unavailable")
    waits.wait_for(
        driver,
        lambda d: t("schedule.availability.unavailable") in chart.cell_text(temp_user["username"]),
    )

    admin = settings.admin_username
    chart.choose(admin, "cancelSession", role="menuitem")
    called_off = t("schedule.availability.cancelled")
    waits.wait_for(driver, lambda d: page.has_text(called_off))
    assert page.main_text().count(called_off) == 1

    _as(as_user, temp_user, scheduled, driver, settings)
    waits.wait_for(driver, lambda d: page.has_text(called_off))
    # A player reads that it is off, and cannot put it back on.
    assert not page.has(L.title("schedule.availability.uncancel"))

    as_user(admin, settings.admin_password, landing=f"/campaigns/{scheduled['id']}/overview")
    page.wait_loaded(scheduled["name"])
    page.click(L.title("schedule.availability.uncancel", tag="button"))
    waits.wait_for(driver, lambda d: not page.has_text(called_off))


# --------------------------------------------------------------------------
# Calendars
# --------------------------------------------------------------------------


def test_downloading_the_sessions_as_a_calendar_file(
    scheduled: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    allow_downloads(driver, tmp_path)
    _detail(driver, settings, scheduled)
    CalendarMenu(driver).download()
    text = downloaded(driver, tmp_path, "*.ics").read_text(encoding="utf-8")
    assert text.startswith("BEGIN:VCALENDAR")
    for date in scheduled["dates"]:
        assert f"{date.replace('-', '')}T1930" in text


def test_a_subscription_link_works_until_it_is_revoked(
    scheduled: dict, no_calendar_link: None, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    _detail(driver, settings, scheduled)
    calendar = CalendarMenu(driver)
    calendar.subscribe()
    waits.visible(driver, L.button("calendar.getLink"))
    assert calendar.feed_url("campaignFeed") is None
    calendar.press("getLink")
    first = waits.wait_for(driver, lambda d: calendar.feed_url("campaignFeed"))

    # A calendar app has no session: the address is all it needs.
    feed = requests.get(first, timeout=settings.timeout)
    assert feed.ok and scheduled["name"] in feed.text.replace("\r\n ", "")

    calendar.press("regenerate")
    second = waits.wait_for(
        driver, lambda d: (url := calendar.feed_url("campaignFeed")) != first and url
    )
    assert not requests.get(first, timeout=settings.timeout).ok
    assert requests.get(second, timeout=settings.timeout).ok

    calendar.press("revoke")
    waits.visible(driver, L.button("calendar.getLink"))
    assert calendar.feed_url("campaignFeed") is None
    assert not requests.get(second, timeout=settings.timeout).ok


def test_the_campaign_list_has_one_feed_for_everything(
    scheduled: dict, no_calendar_link: None, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    listing = CampaignsPage(driver, settings)
    listing.open()
    listing.wait_loaded()
    calendar = CalendarMenu(driver)
    calendar.subscribe()
    calendar.press("getLink")
    url = waits.wait_for(driver, lambda d: calendar.feed_url("allFeed"))
    # There is no campaign here to have a feed of its own.
    assert calendar.feed_url("campaignFeed") is None
    assert scheduled["name"] in requests.get(url, timeout=settings.timeout).text.replace(
        "\r\n ", ""
    )
