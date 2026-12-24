"""Single sign-on, through the mock provider in grimoire_e2e/mocks/oidc.py.

Every server here is started pointed at that provider. The browser really goes
there, picks who to be, and is sent back, so the whole exchange is the app's own.
"""
from __future__ import annotations

from typing import Callable, Optional

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, ApiError, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage
from grimoire_e2e.session import authenticate

pytestmark = pytest.mark.auth

DENY = (By.ID, "deny")


def _as(person: str) -> waits.Locator:
    """The provider's button to sign in as someone."""
    return (By.ID, f"as-{person}")


@pytest.fixture
def sso(launch, mocks, driver: WebDriver) -> Callable[..., tuple[LoginPage, ApiClient]]:
    """Start a server with single sign-on. Gives its login page and an admin client."""

    def start(**overrides: str) -> tuple[LoginPage, ApiClient]:
        server = launch(env=mocks.oidc.env(**overrides))
        page = LoginPage(driver, server.settings())
        return page, server.admin()

    return start


def _sign_in(page: LoginPage, person: Optional[str], path: str = "/") -> None:
    """From the login page, through the provider. None is refused there."""
    page.driver.get(page.settings.url(path))
    page.click(LoginPage.SSO, timeout=page.settings.slow_timeout)
    page.click(_as(person) if person else DENY)


def test_the_first_sign_in_makes_an_account(sso, driver: WebDriver) -> None:
    page, api = sso(OIDC_GM_GROUP="gm", OIDC_PLAYER_GROUP="player")
    _sign_in(page, "tobias")
    page.wait_for_app_shell(timeout=page.settings.slow_timeout)
    # Who they are, and what they may do, came from the provider.
    account = api.find_user("tobias")
    assert (account["role"], account["email"]) == ("gm", "tobias@e2e.test")
    assert "id_token" not in driver.current_url and "token=" not in driver.current_url

    SettingsPage(driver, page.settings).logout()
    _sign_in(page, "tobias")
    page.wait_for_app_shell(timeout=page.settings.slow_timeout)
    # The same account again, not a second one.
    assert [u["id"] for u in api.list_users() if u["username"] == "tobias"] == [account["id"]]


def test_the_role_follows_the_providers_groups(sso, driver: WebDriver) -> None:
    # Both people exist here as players until the provider says otherwise.
    page, api = sso(OIDC_GM_GROUP="gm", OIDC_PLAYER_GROUP="player")
    _sign_in(page, "maren")
    page.wait_for_app_shell(timeout=page.settings.slow_timeout)
    maren = api.find_user("maren")
    assert maren["role"] == "player"
    api.patch(f"/users/{maren['id']}", json={"role": "gm"})
    page.open_signed_out()
    _sign_in(page, "maren")
    page.wait_for_app_shell(timeout=page.settings.slow_timeout)
    assert api.find_user("maren")["role"] == "player"


def test_someone_in_none_of_the_groups_is_turned_away(sso) -> None:
    # Hers is "player", which counts by default: here it goes by another name.
    page, api = sso(OIDC_PLAYER_GROUP="deckhands")
    _sign_in(page, "maren")
    waits.wait_for(
        page.driver,
        lambda d: page.has_text_anywhere(
            t("login.oidcError", error="no matching group in OIDC claims")
        ),
    )
    assert api.find_user("maren") is None


def test_saying_no_at_the_provider(sso) -> None:
    page, api = sso()
    before = len(api.list_users())
    _sign_in(page, None)
    failure = t("login.oidcError", error="").strip()
    waits.wait_for(page.driver, lambda d: page.has_text_anywhere(failure))
    page.wait_for_form()
    assert not page.has(LoginPage.NAV)
    assert len(api.list_users()) == before


def test_strangers_are_refused_when_accounts_are_not_made_for_them(sso) -> None:
    page, api = sso(OIDC_AUTO_REGISTER="false", OIDC_MATCH_BY="email")
    _sign_in(page, "maren")
    waits.wait_for(
        page.driver,
        lambda d: page.has_text_anywhere("no matching user and auto-register is disabled"),
    )
    assert api.find_user("maren") is None

    # Someone the admin already added is recognised by their address instead.
    known = api.create_user("m.holt", "e2e-password-456", email="maren@e2e.test")
    _sign_in(page, "maren")
    page.wait_for_app_shell(timeout=page.settings.slow_timeout)
    assert api.find_user("maren") is None
    assert api.find_user("m.holt")["id"] == known["id"]


def test_a_link_opened_while_signed_out_still_opens(sso, driver: WebDriver) -> None:
    page, _ = sso()
    _sign_in(page, "maren", path="/search?q=lantern")
    page.wait_for_app_shell(timeout=page.settings.slow_timeout)
    waits.url_contains(driver, "/search?q=lantern")


def test_going_straight_to_the_provider(sso, driver: WebDriver) -> None:
    page, _ = sso(OIDC_AUTO_LAUNCH="true")
    driver.get(page.settings.url("/"))
    page.click(_as("maren"), timeout=page.settings.slow_timeout)
    page.wait_for_app_shell(timeout=page.settings.slow_timeout)

    # Logging out must not sign you straight back in.
    SettingsPage(driver, page.settings).logout()
    waits.visible(driver, LoginPage.SSO)
    # And an admin can always ask for the form.
    page.open_signed_out("/?autoLaunch=0")
    page.wait_for_form()


def test_turning_password_sign_in_off(sso, driver: WebDriver) -> None:
    page, api = sso()
    settings: Settings = page.settings
    authenticate(driver, settings, (settings.admin_username, settings.admin_password))
    admin = SettingsPage(driver, settings).open_area("sign-in")
    admin.click((By.ID, "password_auth_enabled"))
    admin.confirm("authSettings.passwordAuth.confirmOff")
    waits.wait_for(driver, lambda d: not api.get("/settings")["password_auth_enabled"])

    page.open_signed_out()
    waits.visible(driver, LoginPage.SSO)
    assert not page.has(LoginPage.USERNAME)
    # Nor by going round the page.
    with pytest.raises(ApiError) as refused:
        ApiClient(settings).login(settings.admin_username, settings.admin_password)
    assert refused.value.status == 403


def test_what_the_environment_sets_is_locked_in_the_form(sso, driver: WebDriver) -> None:
    page, _ = sso()
    settings = page.settings
    authenticate(driver, settings, (settings.admin_username, settings.admin_password))
    form = SettingsPage(driver, settings).open_area("sign-in")
    issuer = waits.visible(driver, (By.ID, "oidc_issuer_url"))
    assert not issuer.is_enabled()
    form.wait_for_text("oidc", t("authSettings.oidc.envLocked"))
    # What it does not set is still the admin's.
    form.replace_text((By.ID, "oidc_button_text"), "Harbour pass")
    driver.execute_script("document.activeElement.blur()")
    waits.wait_for(
        driver, lambda d: "Harbour pass" in str(ApiClient(settings).get("/auth/config"))
    )
    page.open_signed_out()
    waits.visible(driver, L.literal_text("Harbour pass", tag="button"))
