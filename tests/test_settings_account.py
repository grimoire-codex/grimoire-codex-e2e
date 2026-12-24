"""Settings > Account: your name, email, password, signed-in devices, and leaving.

Runs as the throwaway player account, so nothing here touches the admin the
rest of the suite signs in as. Each saved field is read back after a reload, and
the password and session tests check the server's side of it: the old password is
refused, and a signed-out device really is signed out.
"""
from __future__ import annotations

import uuid

import pytest
import requests
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, ApiError, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = pytest.mark.settings

REVOKE = (By.CSS_SELECTOR, "button[aria-label^='Revoke ']")


@pytest.fixture
def account(driver: WebDriver, settings: Settings, temp_user: dict, as_user) -> SettingsPage:
    as_user(temp_user["username"], temp_user["password"], landing="/settings/account")
    page = SettingsPage(driver, settings)
    page.wait_for_area("account")
    return page


def _change_password(page: SettingsPage, current: str, new: str, confirm: str) -> None:
    for field, value in (("current", current), ("new", new), ("confirm", confirm)):
        page.type_into((By.ID, f"change-password-{field}"), value)
    page.click_within("change-password", L.button("userSettings.changePassword.updatePassword"))


def test_a_display_name_is_shown_instead_of_the_username(
    account: SettingsPage, temp_user: dict
) -> None:
    sidebar = account.SIDEBAR
    # The section has the same id as its field, so ask for the field itself.
    field = (By.CSS_SELECTOR, "input#display-name")
    waits.text_in(account.driver, sidebar, temp_user["username"])
    name = f"Ferrymaster {uuid.uuid4().hex[:4]}"
    account.replace_text(field, name)
    account.click_within("display-name", L.button("userSettings.displayName.save"))
    waits.text_in(account.driver, sidebar, name)

    account.driver.refresh()
    waits.text_in(account.driver, sidebar, name)
    assert waits.visible(account.driver, field).get_attribute("value") == name


def test_the_email_address_is_kept(
    account: SettingsPage, temp_user: dict, api: ApiClient
) -> None:
    address = f"ferry-{uuid.uuid4().hex[:6]}@example.com"
    account.replace_text((By.ID, "user-email"), address)
    account.click_within("email", L.button("common.save"))
    waits.wait_for(
        account.driver,
        lambda d: api.find_user(temp_user["username"])["email"] == address,
        message="the email address was not saved",
    )
    account.driver.refresh()
    assert account.value_of("user-email") == address


def test_changing_the_password(
    account: SettingsPage, temp_user: dict, settings: Settings
) -> None:
    new_password = f"e2e-new-{uuid.uuid4().hex[:8]}"
    _change_password(account, temp_user["password"], new_password, new_password)
    account.wait_for_text("change-password", t("userSettings.changePassword.passwordUpdated"))

    ApiClient(settings).login(temp_user["username"], new_password)
    with pytest.raises(ApiError):
        ApiClient(settings).login(temp_user["username"], temp_user["password"])


@pytest.mark.parametrize(
    "new, confirm, reason",
    [
        ("lantern-harbour-1", "lantern-harbour-2", t("userSettings.changePassword.mismatch")),
        ("short", "short", t("userSettings.changePassword.tooShort", min=12)),
    ],
    ids=["mismatched", "too-short"],
)
def test_a_bad_new_password_is_refused(
    account: SettingsPage,
    temp_user: dict,
    settings: Settings,
    new: str,
    confirm: str,
    reason: str,
) -> None:
    _change_password(account, temp_user["password"], new, confirm)
    account.wait_for_text("change-password", reason)
    ApiClient(settings).login(temp_user["username"], temp_user["password"])


def test_the_wrong_current_password_is_refused(
    account: SettingsPage, temp_user: dict, settings: Settings
) -> None:
    _change_password(account, "not-the-password", "lantern-harbour-1", "lantern-harbour-1")
    account.within("change-password", (By.CSS_SELECTOR, "[role=alert]"))
    ApiClient(settings).login(temp_user["username"], temp_user["password"])


def test_signing_another_device_out(
    account: SettingsPage, temp_user: dict, settings: Settings
) -> None:
    other = ApiClient(settings)
    other.login(temp_user["username"], temp_user["password"])
    before = {s["id"] for s in other.get("/auth/sessions")}

    account.driver.refresh()
    account.wait_for_text("sessions", t("userSettings.sessions.thisDevice"))
    rows = account.section("sessions").find_elements(By.CSS_SELECTOR, "li")
    assert len(rows) == len(before)
    # Only the others can be signed out here; this device has Log out for that.
    buttons = account.section("sessions").find_elements(*REVOKE)
    assert len(buttons) == len(rows) - 1

    account.click_within("sessions", L.button("userSettings.sessions.revokeAllOthers"))
    account.gone_within("sessions", REVOKE)
    account.wait_for_text("sessions", t("userSettings.sessions.thisDevice"))

    # The other device cannot renew its session any more, and this one can. Not
    # asked through ApiClient, which would quietly sign in again.
    refused = requests.post(
        f"{settings.api_url}/auth/refresh", cookies=other.cookies, timeout=settings.timeout
    )
    assert refused.status_code == 401
    account.driver.refresh()
    account.wait_for_area("account")


def test_signing_out_one_session_leaves_the_rest(
    account: SettingsPage, temp_user: dict, settings: Settings
) -> None:
    others = [ApiClient(settings), ApiClient(settings)]
    for client in others:
        client.login(temp_user["username"], temp_user["password"])
    account.driver.refresh()
    account.within("sessions", REVOKE)
    before = len(account.section("sessions").find_elements(*REVOKE))
    account.click_within("sessions", REVOKE)
    waits.wait_for(
        account.driver,
        lambda d: len(account.section("sessions").find_elements(*REVOKE)) == before - 1,
        message="the session signed out stayed in the list",
    )
    account.driver.refresh()
    account.within("sessions", REVOKE)
    assert len(account.section("sessions").find_elements(*REVOKE)) == before - 1


def test_deleting_your_own_account(
    account: SettingsPage, temp_user: dict, api: ApiClient
) -> None:
    delete = L.button("userSettings.deleteAccount.deleteButton")
    account.click_within("delete-account", delete)
    # Backing out leaves the account alone.
    account.click_within("delete-account", L.button("common.cancel"))
    account.click_within("delete-account", delete)
    account.click_within("delete-account", L.button("userSettings.deleteAccount.confirmDelete"))

    waits.visible(account.driver, LoginPage.USERNAME)
    assert api.find_user(temp_user["username"]) is None


def test_an_admin_cannot_delete_their_own_account(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = SettingsPage(driver, settings).open_area("account")
    page.wait_for_text("delete-account", t("userSettings.deleteAccount.adminWarning"))
    button = page.within("delete-account", L.button("userSettings.deleteAccount.deleteButton"))
    assert not button.is_enabled()
