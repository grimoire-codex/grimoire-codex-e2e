"""Settings > Users (/settings/users), as the admin.

Covers the roster marking the signed-in admin, adding a user through the
form, changing a user's role, deleting a user through the inline
confirmation, and the admin being unable to delete themselves. Users made
here are named `e2e_…` and removed afterwards.
"""
from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage

pytestmark = pytest.mark.settings


@pytest.fixture
def users(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> SettingsPage:
    page = SettingsPage(driver, settings)
    page.open_tab("users")
    waits.wait_for(driver, lambda d: page.has_text(settings.admin_username))
    return page


def _row_locator(username: str):
    return (By.XPATH, f"//main//tr[.//*[normalize-space(text())={L.xpath_string(username)}]]")


def _row(page: SettingsPage, username: str):
    return waits.visible(page.driver, _row_locator(username))


def _expand(page: SettingsPage, username: str) -> None:
    _row(page, username).click()
    waits.visible(page.driver, L.aria("users.deleteUser", tag="button", username=username))


@pytest.fixture
def created_username(api: ApiClient, destructive: None) -> Iterator[str]:
    username = f"e2e_user_{uuid.uuid4().hex[:6]}"
    yield username
    existing = api.find_user(username)
    if existing:
        api.delete_user(existing["id"])


def test_the_roster_marks_the_signed_in_admin(users: SettingsPage, settings: Settings) -> None:
    assert t("users.you") in waits.safe_text(_row(users, settings.admin_username))


def test_adding_a_user(users: SettingsPage, created_username: str, api: ApiClient) -> None:
    users.click(L.button("users.addUser"))
    waits.visible(users.driver, (By.ID, "add-user-username")).send_keys(created_username)
    users.driver.find_element(By.ID, "add-user-password").send_keys("e2e-password-456")
    Select(users.driver.find_element(By.ID, "add-user-role")).select_by_value("gm")
    users.click(L.button("users.createUser"))

    row = _row(users, created_username)
    assert "gm" in waits.safe_text(row).casefold()
    # The account is real: it can sign in.
    ApiClient(users.settings).login(created_username, "e2e-password-456")


def test_changing_a_users_role(users: SettingsPage, temp_user: dict, api: ApiClient) -> None:
    users.driver.refresh()
    users.wait_for_app_shell()
    _expand(users, temp_user["username"])
    Select(waits.visible(users.driver, (By.ID, f"role-{temp_user['id']}"))).select_by_value("gm")
    waits.wait_for(
        users.driver,
        lambda d: "gm" in waits.safe_text(_row(users, temp_user["username"])).casefold(),
        message="the role badge did not change",
    )
    users.driver.refresh()
    users.wait_for_app_shell()
    assert "gm" in waits.safe_text(_row(users, temp_user["username"])).casefold()


def test_deleting_a_user(users: SettingsPage, temp_user: dict, api: ApiClient) -> None:
    users.driver.refresh()
    users.wait_for_app_shell()
    _expand(users, temp_user["username"])
    users.click(L.aria("users.deleteUser", tag="button", username=temp_user["username"]))
    waits.visible(users.driver, L.text("users.deleteConfirm"))
    users.click(L.button("common.yes"))
    waits.gone(users.driver, _row_locator(temp_user["username"]))
    assert api.find_user(temp_user["username"]) is None


def test_the_admin_cannot_delete_themselves(users: SettingsPage, settings: Settings) -> None:
    _expand(users, settings.admin_username)
    button = users.driver.find_element(
        *L.aria("users.deleteUser", tag="button", username=settings.admin_username)
    )
    assert not button.is_enabled()
    assert button.get_attribute("title") == t("users.cannotDeleteSelf")
