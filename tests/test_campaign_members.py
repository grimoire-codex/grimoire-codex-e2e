"""Who is in a campaign: invitations, roles, several GMs, and leaving.

Covers declining an invitation, inviting somebody as a GM, what a second GM may
and may not do, making a player a GM and back, handing the campaign over (and
an account that cannot take it), removing a member, leaving, a member's own
character name and sheet link, and what a player's roster leaves out.
"""
from __future__ import annotations

from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import join, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import CampaignDetailPage, CampaignsPage, accept_confirm

pytestmark = pytest.mark.campaigns

INVITE = "campaignDetail.overview.invite"


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "members") as created:
        yield created


def _detail(driver: WebDriver, settings: Settings, campaign: dict) -> CampaignDetailPage:
    page = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    page.wait_loaded(campaign["name"])
    return page


def _as(as_user, user: dict, campaign: dict, driver: WebDriver, settings: Settings):
    """Sign the browser in as `user`, on the campaign's page."""
    as_user(user["username"], user["password"], landing=f"/campaigns/{campaign['id']}/overview")
    page = CampaignDetailPage(driver, settings)
    page.wait_loaded(campaign["name"])
    return page


def _gms(page: CampaignDetailPage, count: int) -> str:
    return page.group_text("campaignDetail.overview.gameMaster", count=count)


def _players(page: CampaignDetailPage) -> str:
    return page.group_text("campaignDetail.overview.players")


# --------------------------------------------------------------------------
# Invitations
# --------------------------------------------------------------------------


def test_declining_an_invitation(
    campaign: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    api.post(f"/campaigns/{campaign['id']}/invite", json={"user_id": temp_user["id"]})
    as_user(temp_user["username"], temp_user["password"], landing="/campaigns")
    listing = CampaignsPage(driver, settings)
    listing.wait_loaded()
    listing.respond_to_invite(campaign["name"], accept=False)
    waits.wait_for(
        driver, lambda d: not listing.has_text(campaign["name"]),
        message="the declined invitation stayed on the list",
    )
    driver.refresh()
    listing.wait_loaded()
    assert not listing.has_text(campaign["name"])


def test_somebody_already_invited_is_not_offered_again(
    campaign: dict, temp_user: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = _detail(driver, settings, campaign)
    page.invite(temp_user["username"])
    offer = L.aria("a11y.campaign.inviteNamed", tag="button", name=temp_user["username"])
    waits.gone(driver, offer)
    driver.refresh()
    page.wait_loaded(campaign["name"])
    assert temp_user["username"] in _players(page)
    page.roster_button(INVITE).click()
    # The panel has loaded once it says who can still be invited, or that nobody can.
    waits.wait_for(
        driver,
        lambda d: page.has_text_anywhere(t("members.allInvited"))
        or page.has_text_anywhere(t("members.inviteSomeone")),
    )
    assert not page.has(offer)


# --------------------------------------------------------------------------
# Several GMs
# --------------------------------------------------------------------------


def test_a_person_invited_as_a_gm_can_run_the_campaign(
    campaign: dict, temp_gm: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    page = _detail(driver, settings, campaign)
    page.invite_as_gm(temp_gm["username"])
    waits.wait_for(
        driver, lambda d: temp_gm["username"] in page.main_text(),
        message="the invited GM never joined the roster",
    )

    as_user(temp_gm["username"], temp_gm["password"], landing="/campaigns")
    listing = CampaignsPage(driver, settings)
    listing.wait_loaded()
    listing.respond_to_invite(campaign["name"], accept=True)
    waits.wait_for(driver, lambda d: campaign["id"] in listing.card_ids())

    page = _detail(driver, settings, campaign)
    assert temp_gm["username"] in _gms(page, 2)
    # A second GM manages the players and has the GM screen...
    assert page.roster_button(INVITE)
    assert page.has((By.CSS_SELECTOR, f'a[href="/campaigns/{campaign["id"]}/gm-screen"]'))
    # ...but the other GM's place, and the campaign itself, are the owner's to change.
    assert not page.has((By.CSS_SELECTOR, 'main button[aria-label^="Remove "]'))
    page.roster_button(INVITE).click()
    waits.wait_for(
        driver,
        lambda d: page.has_text_anywhere(t("members.allInvited"))
        or page.has_text_anywhere(t("members.inviteSomeone")),
    )
    assert not page.has_text_anywhere(t("members.inviteAsGm"))


def test_a_player_is_made_a_gm_and_a_player_again(
    campaign: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    name = temp_user["username"]
    page = _detail(driver, settings, campaign)
    assert name in _players(page)

    page.pick_role(name, "members.makeGm")
    accept_confirm(driver, contains=name)
    waits.wait_for(driver, lambda d: name in _gms(page, 2))
    driver.refresh()
    page.wait_loaded(campaign["name"])
    assert name in _gms(page, 2)
    # With two GMs, the roster says which of them owns the campaign.
    assert t("members.owner") in _gms(page, 2)

    page.pick_role(name, "members.makePlayer")
    accept_confirm(driver, contains=name)
    waits.wait_for(driver, lambda d: name in _players(page))
    assert name not in _gms(page, 1)


def test_handing_the_campaign_over(
    campaign: dict, temp_gm: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, campaign, temp_gm, role="gm")
    page = _detail(driver, settings, campaign)
    page.pick_role(temp_gm["username"], "members.makeOwner")
    accept_confirm(driver, contains=campaign["name"])
    # Whoever hands it over stays on as a GM, and may leave as any member can.
    waits.visible(driver, L.button("campaignDetail.leave"))
    assert not page.has(page.member_control("members.roleMenu", temp_gm["username"]))

    page = _as(as_user, temp_gm, campaign, driver, settings)
    admin = settings.admin_username
    assert page.has(page.member_control("members.roleMenu", admin))
    assert not page.has(L.button("campaignDetail.leave"))


def test_an_account_that_cannot_run_campaigns_cannot_be_handed_one(
    campaign: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    page = _detail(driver, settings, campaign)
    page.click(page.member_control("members.roleMenu", temp_user["username"]))
    item = waits.visible(
        driver, (By.CSS_SELECTOR, '[role="menu"] [role="menuitem"][aria-disabled="true"]')
    )
    assert t("members.makeOwner") in item.text
    assert t("members.makeOwnerUnavailable") in item.text


# --------------------------------------------------------------------------
# Going
# --------------------------------------------------------------------------


def test_removing_a_member_shuts_them_out(
    campaign: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    page = _detail(driver, settings, campaign)
    page.click(page.member_control("a11y.campaign.removeMember", temp_user["username"]))
    accept_confirm(driver, contains=temp_user["username"])
    waits.wait_for(driver, lambda d: temp_user["username"] not in _players(page))
    assert t("campaignDetail.overview.noMembers") in _players(page)

    as_user(temp_user["username"], temp_user["password"],
            landing=f"/campaigns/{campaign['id']}/overview")
    listing = CampaignsPage(driver, settings)
    waits.wait_for(
        driver,
        lambda d: d.find_elements(By.CSS_SELECTOR, 'main [role="alert"]')
        or d.current_url.endswith("/campaigns"),
        message="a removed member's visit was neither refused nor sent away",
    )
    assert not listing.has_text(campaign["name"])


def test_a_player_leaves(
    campaign: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    page = _as(as_user, temp_user, campaign, driver, settings)
    page.click(L.button("campaignDetail.leave"))
    accept_confirm(driver, contains=campaign["name"])
    waits.wait_for(driver, lambda d: d.current_url.endswith("/campaigns"))
    listing = CampaignsPage(driver, settings)
    listing.wait_loaded()
    assert campaign["id"] not in listing.card_ids()


# --------------------------------------------------------------------------
# A member's own entry
# --------------------------------------------------------------------------


def test_a_player_names_their_character_and_links_a_sheet(
    campaign: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    page = _as(as_user, temp_user, campaign, driver, settings)
    page.set_character_name(temp_user["username"], "Maren Kettle")
    waits.wait_for(driver, lambda d: "Maren Kettle" in _players(page))

    page.click(L.button("members.linkSheet"))
    box = waits.visible(driver, L.aria("members.linkSheet", tag="input"))
    box.send_keys("https://sheets.e2e.test/maren")
    page.click(L.button("members.save"))
    link = (By.CSS_SELECTOR, 'main a[href="https://sheets.e2e.test/maren"]')
    waits.visible(driver, link)

    # It is the campaign's record, not this browser's: the GM reads the same.
    as_user(settings.admin_username, settings.admin_password,
            landing=f"/campaigns/{campaign['id']}/overview")
    page.wait_loaded(campaign["name"])
    assert "Maren Kettle" in _players(page)
    assert page.has(link)


def test_a_players_roster_has_nothing_to_manage(
    campaign: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    page = _as(as_user, temp_user, campaign, driver, settings)
    assert settings.admin_username in _gms(page, 1)
    assert temp_user["username"] in _players(page)
    # Their own entry is theirs to edit; everything else is the GM's.
    assert page.has(
        page.member_control("a11y.campaign.editCharacterNameFor", temp_user["username"])
    )
    assert not page.has(L.button(INVITE))
    assert not page.has(CampaignDetailPage.ACTIONS)
    assert not page.has(page.member_control("members.roleMenu", temp_user["username"]))
    assert not page.has(
        (By.CSS_SELECTOR, f'a[href="/campaigns/{campaign["id"]}/gm-screen"]')
    )
