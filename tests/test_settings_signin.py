"""Settings > Sign-in: the login message, guest codes, and setting up single sign-on.

Signing in *through* a provider is test_oidc.py; this is the form an admin fills
in, against the mock provider's real discovery document.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, ApiError, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = [pytest.mark.settings, pytest.mark.admin, pytest.mark.auth]


@pytest.fixture
def signin(
    managed_server, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> Iterator[SettingsPage]:
    before = api.get("/settings")
    yield SettingsPage(driver, settings).open_area("sign-in")
    keep = {
        k: v
        for k, v in before.items()
        if (k.startswith("oidc_") and f"{k}_env_locked" in before)
        or k in ("guest_access_enabled", "custom_login_message_enabled", "custom_login_message")
    }
    # An empty secret means "no change"; this is what the form sends to forget it.
    api.patch("/settings", json={**keep, "oidc_client_secret": "__CLEAR__"})


# --------------------------------------------------------------------------
# The login message
# --------------------------------------------------------------------------


def test_a_message_above_the_login_form(signin: SettingsPage, settings: Settings) -> None:
    words = f"Ring the bell twice {uuid.uuid4().hex[:4]}"
    signin.set_toggle("custom_login_message_enabled", True)
    editor = L.aria("authSettings.customMessage.editorLabel")
    box = signin.within("login-message", editor)
    box.click()
    box.send_keys(words)
    signin.click_within("login-message", L.button("common.save"))
    waits.wait_for(
        signin.driver,
        lambda d: words in str(ApiClient(settings).get("/auth/config")),
        message="the message was not saved",
    )

    login = LoginPage(signin.driver, settings)
    login.open_signed_out()
    login.wait_for_form()
    waits.wait_for(signin.driver, lambda d: login.has_text_anywhere(words))


def test_no_message_when_it_is_turned_off(
    signin: SettingsPage, api: ApiClient, settings: Settings
) -> None:
    api.patch(
        "/settings",
        json={"custom_login_message_enabled": True, "custom_login_message": "Mind the step"},
    )
    signin.driver.refresh()
    signin.set_toggle("custom_login_message_enabled", False)
    waits.wait_for(
        signin.driver, lambda d: not api.get("/settings")["custom_login_message_enabled"]
    )
    login = LoginPage(signin.driver, settings)
    login.open_signed_out()
    login.wait_for_form()
    assert not login.has_text_anywhere("Mind the step")


# --------------------------------------------------------------------------
# Guests
# --------------------------------------------------------------------------


def test_guest_codes_can_be_turned_off(
    signin: SettingsPage, api: ApiClient, settings: Settings
) -> None:
    signin.set_toggle("guest_access_enabled", True)
    waits.wait_for(signin.driver, lambda d: api.get("/settings")["guest_access_enabled"])
    campaign = api.post("/campaigns", json={"name": "e2e guests", "is_gm_campaign": True})
    try:
        code = api.post(
            f"/campaigns/{campaign['id']}/guests", json={"nickname": "Passer-by"}
        )["guest_code"]
        guest = ApiClient(settings)
        guest.post("/auth/guest-login", json={"code": code})

        signin.set_toggle("guest_access_enabled", False)
        waits.wait_for(
            signin.driver, lambda d: not api.get("/settings")["guest_access_enabled"]
        )
        with pytest.raises(ApiError) as refused:
            ApiClient(settings).post("/auth/guest-login", json={"code": code})
        assert refused.value.status in (401, 403)
        # And the login page no longer asks for one.
        login = LoginPage(signin.driver, settings)
        login.open_signed_out()
        login.wait_for_form()
        assert not login.has_text_anywhere(t("login.haveInviteCode"))
    finally:
        api.patch("/settings", json={"guest_access_enabled": True})
        api.delete(f"/campaigns/{campaign['id']}")


# --------------------------------------------------------------------------
# Single sign-on
# --------------------------------------------------------------------------


def test_password_sign_in_cannot_be_the_only_door_shut(signin: SettingsPage) -> None:
    """With no single sign-on, turning passwords off would lock everybody out."""
    box = waits.present(signin.driver, (By.ID, "password_auth_enabled"))
    assert box.is_selected() and not box.is_enabled()
    signin.wait_for_text("password-sign-in", t("authSettings.passwordAuth.needsOidc"))


OIDC_TOGGLE = (By.CSS_SELECTOR, "[aria-labelledby='oidc_enabled-label']")


def _save_field(page: SettingsPage, field: str, value: str) -> None:
    """These save as they are left."""
    page.replace_text((By.ID, field), value)
    page.find((By.ID, field)).send_keys(Keys.TAB)


def test_setting_up_a_provider(
    signin: SettingsPage, api: ApiClient, mocks, settings: Settings
) -> None:
    # Turned on with nothing filled in, it says so.
    signin.click_within("oidc", OIDC_TOGGLE)
    signin.wait_for_text("oidc", t("authSettings.oidc.notConfigured"))

    issuer = mocks.url("/oidc")
    _save_field(signin, "oidc_issuer_url", issuer)
    signin.click_within("oidc", L.button("authSettings.oidc.autopopulate"))
    waits.wait_for(
        signin.driver,
        lambda d: signin.value_of("oidc_token_endpoint").startswith(issuer),
        message="the provider's addresses were not filled in",
    )
    _save_field(signin, "oidc_client_id", "grimoire-e2e")
    signin.replace_text((By.ID, "oidc_client_secret"), "a-secret-for-the-form")
    signin.click_within("oidc", L.aria("a11y.settingsAccess.saveSecret", tag="button"))
    signin.gone_within("oidc", L.text("authSettings.oidc.notConfigured"))

    saved = api.get("/settings")
    assert saved["oidc_configured"] and saved["oidc_client_secret_set"]
    assert saved["oidc_authorization_endpoint"].startswith(issuer)
    # The secret is never handed back.
    signin.driver.refresh()
    assert signin.value_of("oidc_client_id") == "grimoire-e2e"
    assert "a-secret-for-the-form" not in signin.driver.page_source
    assert "a-secret-for-the-form" not in str(saved)

    # The login page has a button for it.
    login = LoginPage(signin.driver, settings)
    login.open_signed_out()
    login.wait_for_form()
    waits.visible(signin.driver, login.SSO)


def test_a_provider_that_does_not_answer(signin: SettingsPage, mocks) -> None:
    # The form is only there once single sign-on is on.
    signin.click_within("oidc", OIDC_TOGGLE)
    # There is nobody to ask until an address is given.
    ask = signin.within("oidc", L.button("authSettings.oidc.autopopulate"))
    assert not ask.is_enabled()
    _save_field(signin, "oidc_issuer_url", mocks.url("/nobody-home"))
    signin.click_within("oidc", L.button("authSettings.oidc.autopopulate"))
    waits.wait_for(
        signin.driver,
        lambda d: signin.has_within("oidc", (By.ID, "oidc_issuer_url-error")),
        message="nothing was said about the provider not answering",
    )
    assert signin.value_of("oidc_token_endpoint") == ""
