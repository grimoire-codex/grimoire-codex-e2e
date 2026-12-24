"""Guest invite codes: a GM hands out a code, a guest enters a campaign with it.

Guest access is an instance setting and off by default, so the fixture turns
it on for the test and puts it back afterwards (skipping if the server pins
it with GUEST_ACCESS_ENABLED). Covers the login page hiding the code entry
while guest access is off, a GM creating a guest from the campaign's roster,
a guest entering with that code and landing in the campaign, what they find
there, everywhere else they are kept out of, a deep link pre-filling the code,
codes that stop working once regenerated or once the guest is removed, and the
GM sharing, replacing and removing a guest from the campaign's page.
"""
from __future__ import annotations

import re
import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import add_page, book_named, link, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import BasePage, LoginPage
from grimoire_e2e.pages.campaigns import CampaignDetailPage, accept_confirm
from grimoire_e2e.pages.wiki import WikiPage

pytestmark = [pytest.mark.auth, pytest.mark.campaigns]

GUEST_CODE = (By.ID, "guest-code")
SHARE_MESSAGE = L.aria("guests.shareTitle", tag="textarea")


def _set_guest_access(api: ApiClient, on: bool) -> None:
    api.patch("/settings", json={"guest_access_enabled": on})


@pytest.fixture
def guest_access(api: ApiClient, destructive: None) -> Iterator[None]:
    current = api.get("/settings")
    if current.get("guest_access_env_locked"):
        pytest.skip("GUEST_ACCESS_ENABLED pins guest access on this server")
    _set_guest_access(api, True)
    yield
    _set_guest_access(api, bool(current.get("guest_access_enabled")))


@pytest.fixture
def guest_access_off(api: ApiClient, destructive: None) -> Iterator[None]:
    current = api.get("/settings")
    if current.get("guest_access_env_locked"):
        pytest.skip("GUEST_ACCESS_ENABLED pins guest access on this server")
    _set_guest_access(api, False)
    yield
    _set_guest_access(api, bool(current.get("guest_access_enabled")))


@pytest.fixture
def campaign(api: ApiClient, guest_access: None) -> Iterator[dict]:
    created = api.post(
        "/campaigns",
        json={
            "name": f"e2e campaign guests {uuid.uuid4().hex[:6]}",
            "description": "",
            "is_gm_campaign": True,
        },
    )
    yield created
    for guest in api.get(f"/campaigns/{created['id']}/guests") or []:
        api.delete(f"/campaigns/{created['id']}/guests/{guest['id']}")
    api.delete(f"/campaigns/{created['id']}")


@pytest.fixture
def guest(api: ApiClient, campaign: dict) -> dict:
    return api.post(f"/campaigns/{campaign['id']}/guests", json={"nickname": "E2E Guest"})


class GuestLogin(BasePage):
    """The guest half of the login screen."""

    path = "/"

    def reveal(self) -> None:
        """Show the invite-code box, re-clicking until it is there.

        Under a loaded run a click can land while the login screen is still
        settling and be lost, leaving the box hidden; keep asking until it shows.
        """

        def shown(driver) -> bool:
            if any(e.is_displayed() for e in driver.find_elements(*GUEST_CODE)):
                return True
            for button in driver.find_elements(*L.button("login.haveInviteCode")):
                if button.is_displayed() and button.is_enabled():
                    button.click()
            return False

        waits.wait_for(self.driver, shown, message="the invite-code box never showed")

    def enter(self, code: str) -> None:
        self.reveal()
        box = self.driver.find_element(*GUEST_CODE)
        box.clear()
        box.send_keys(code)
        self.click(L.button("login.enterAsGuest"))


def _login_screen(
    driver: WebDriver, settings: Settings, logged_out: None, query: str = ""
) -> GuestLogin:
    page = GuestLogin(driver, settings)
    driver.get(settings.url(f"/{query}"))
    waits.visible(driver, (By.ID, "login-username"), settings.slow_timeout)
    return page


def _refused(page: GuestLogin) -> None:
    """The code was turned away: an error shows and no app shell appears."""
    waits.wait_for(
        page.driver,
        lambda d: page.has_text_anywhere(t("login.guestInvalidCode"))
        or page.has_text_anywhere("Invalid invite code"),
        message="no error for a code that should be refused",
    )
    assert not page.has(page.NAV)


# --------------------------------------------------------------------------
# The login screen
# --------------------------------------------------------------------------


def test_code_entry_is_hidden_while_guest_access_is_off(
    guest_access_off: None, driver: WebDriver, settings: Settings, logged_out: None
) -> None:
    page = _login_screen(driver, settings, logged_out)
    assert not page.has(L.button("login.haveInviteCode"))
    assert not page.has(GUEST_CODE)


def test_a_guest_enters_with_their_code_and_lands_in_the_campaign(
    guest: dict, campaign: dict, driver: WebDriver, settings: Settings, logged_out: None
) -> None:
    page = _login_screen(driver, settings, logged_out)
    page.enter(guest["guest_code"])

    page.wait_for_app_shell(timeout=settings.slow_timeout)
    waits.url_contains(driver, f"/campaigns/{campaign['id']}")
    CampaignDetailPage(driver, settings).wait_loaded(campaign["name"])
    # A guest's sidebar has no library at all.
    assert not page.has(page.nav_locator("/library"))


def test_what_a_guest_finds_in_their_campaign(
    guest: dict, campaign: dict, api: ApiClient, driver: WebDriver, settings: Settings,
    logged_out: None,
) -> None:
    link(api, campaign, "book", book_named(api, "Diver's Handbook")["id"])
    shared = add_page(api, campaign, "Welcome Aboard", "Mind the gap. ||It bites.||")
    add_page(api, campaign, "Ambush", "Three eels.", visibility="gm")
    page = _login_screen(driver, settings, logged_out)
    page.enter(guest["guest_code"])
    detail = CampaignDetailPage(driver, settings)
    detail.wait_loaded(campaign["name"])
    waits.wait_for(driver, lambda d: "Diver's Handbook" in detail.main_text())
    assert not detail.has(CampaignDetailPage.ACTIONS)

    notes = WikiPage(driver, settings).open_notes(campaign["id"], shared["id"])
    notes.wait_loaded()
    waits.wait_for(driver, lambda d: "Mind the gap." in notes.rendered_text())
    assert "bites" not in driver.page_source
    assert not notes.lists("Ambush")
    # A page for everyone is theirs to write in too, not to close to others.
    assert notes.can_edit()
    assert not notes.has(WikiPage.CHANGE_VISIBILITY)


def test_a_guest_is_kept_out_of_another_campaign(
    guest: dict, campaign: dict, api: ApiClient, driver: WebDriver, settings: Settings,
    logged_out: None,
) -> None:
    with temporary_campaign(api, "not theirs") as other:
        page = _login_screen(driver, settings, logged_out)
        page.enter(guest["guest_code"])
        waits.url_contains(driver, f"/campaigns/{campaign['id']}")
        driver.get(settings.url(f"/campaigns/{other['id']}/overview"))
        page.wait_for_app_shell()
        waits.wait_for(driver, lambda d: page.has_text("Not a member of this campaign"))
        assert other["name"] not in driver.page_source


@pytest.mark.parametrize("path", ["/library", "/maps", "/search", "/settings", "/leagues"])
def test_a_guest_cannot_reach_the_rest(
    path: str, guest: dict, campaign: dict, driver: WebDriver, settings: Settings,
    logged_out: None,
) -> None:
    page = _login_screen(driver, settings, logged_out)
    page.enter(guest["guest_code"])
    waits.url_contains(driver, f"/campaigns/{campaign['id']}")

    driver.get(settings.url(path))
    page.wait_for_app_shell()
    waits.wait_for(
        driver,
        lambda d: "/campaigns" in d.current_url,
        message=f"a guest was allowed to stay on {path}",
    )


def test_a_deep_link_prefills_the_code(
    guest: dict, driver: WebDriver, settings: Settings, logged_out: None
) -> None:
    _login_screen(driver, settings, logged_out, query=f"guest?code={guest['guest_code']}")
    box = waits.visible(driver, GUEST_CODE)
    assert box.get_attribute("value") == guest["guest_code"]


def test_an_unknown_code_is_refused(
    guest_access: None, driver: WebDriver, settings: Settings, logged_out: None
) -> None:
    page = _login_screen(driver, settings, logged_out)
    page.enter("NOTACODE00")
    _refused(page)


def test_a_regenerated_code_replaces_the_old_one(
    guest: dict,
    campaign: dict,
    api: ApiClient,
    driver: WebDriver,
    settings: Settings,
    logged_out: None,
) -> None:
    fresh = api.post(f"/campaigns/{campaign['id']}/guests/{guest['id']}/regenerate")
    guests = api.get(f"/campaigns/{campaign['id']}/guests")
    new_code = fresh.get("guest_code") or next(
        g["guest_code"] for g in guests if g["id"] == guest["id"]
    )
    assert new_code != guest["guest_code"]

    page = _login_screen(driver, settings, logged_out)
    page.enter(guest["guest_code"])
    _refused(page)

    page.enter(new_code)
    waits.url_contains(driver, f"/campaigns/{campaign['id']}")


def test_a_removed_guest_can_no_longer_enter(
    guest: dict,
    campaign: dict,
    api: ApiClient,
    driver: WebDriver,
    settings: Settings,
    logged_out: None,
) -> None:
    api.delete(f"/campaigns/{campaign['id']}/guests/{guest['id']}")
    page = _login_screen(driver, settings, logged_out)
    page.enter(guest["guest_code"])
    _refused(page)


# --------------------------------------------------------------------------
# The GM's side
# --------------------------------------------------------------------------


def test_a_gm_creates_a_guest_whose_code_works(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    detail = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    detail.wait_loaded(campaign["name"])
    detail.roster_button("guests.guests").click()
    nickname = waits.visible(
        driver,
        (By.CSS_SELECTOR, f"input[placeholder={L.css_string(t('guests.nicknamePlaceholder'))}]"),
    )
    nickname.send_keys("Table Guest")
    detail.click(L.button("guests.add"))

    code_element = waits.wait_for(
        driver,
        lambda d: [c for c in d.find_elements(By.TAG_NAME, "code") if waits.safe_text(c).strip()],
        message="the new guest's code never appeared",
    )[0]
    code = waits.safe_text(code_element).strip()
    assert code in {g["guest_code"] for g in api.get(f"/campaigns/{campaign['id']}/guests")}

    # The code the GM sees is one a guest can actually use.
    ApiClient(settings).post("/auth/guest-login", json={"code": code})


def _on_guest(action: str) -> waits.Locator:
    return L.aria(f"a11y.campaign.{action}", tag="button", name="E2E Guest")


def _guest_list(driver: WebDriver, settings: Settings, campaign: dict) -> CampaignDetailPage:
    detail = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    detail.wait_loaded(campaign["name"])
    detail.roster_button("guests.guests").click()
    waits.visible(driver, _on_guest("shareGuest"))
    return detail


def test_the_message_to_send_a_guest(
    guest: dict, campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    _guest_list(driver, settings, campaign).click(_on_guest("shareGuest"))
    text = waits.visible(driver, SHARE_MESSAGE).get_attribute("value")
    # The message is all a friend gets, so the link in it has to be the code's.
    assert re.search(rf"https?://\S+{guest['guest_code']}", text), text


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="the share dialog is drawn outside the Guests popover, which takes a press in it "
    "for one outside and closes (AnchoredPopover.tsx onDoc), taking the dialog along before "
    "the click lands: none of its buttons work with a mouse",
)
def test_copying_the_message_leaves_the_dialog_open(
    guest: dict, campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    detail = _guest_list(driver, settings, campaign)
    detail.click(_on_guest("shareGuest"))
    waits.visible(driver, SHARE_MESSAGE)
    detail.click(L.button("guests.copyMessage"))
    assert detail.has(SHARE_MESSAGE)


def test_replacing_a_guests_code_and_removing_them(
    guest: dict, campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    api: ApiClient,
) -> None:
    detail = _guest_list(driver, settings, campaign)
    detail.click(_on_guest("regenerateGuest"))
    shown = (By.TAG_NAME, "code")
    waits.wait_for(
        driver,
        lambda d: [waits.safe_text(c) for c in d.find_elements(*shown)]
        not in ([], [guest["guest_code"]]),
        message="the guest's code never changed",
    )
    [kept] = api.get(f"/campaigns/{campaign['id']}/guests")
    assert waits.safe_text(driver.find_element(*shown)) == kept["guest_code"]

    detail.click(_on_guest("removeGuest"))
    accept_confirm(driver, contains=t("guests.confirmRemove"))
    waits.visible(driver, L.text("guests.none"))
    assert api.get(f"/campaigns/{campaign['id']}/guests") == []
