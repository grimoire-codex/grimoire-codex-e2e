"""Settings > People: accounts, their roles and permissions, and invited guests.

Covers adding, editing and deleting an account, what each permission switch
allows the person themselves, letting one GM past a restriction, and turning a
guest into a permanent account, folding them into one, or removing them. People
made here are named `e2e_...` and removed afterwards.
"""
from __future__ import annotations

import uuid
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, ApiError, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, PeoplePage, SettingsPage

pytestmark = [pytest.mark.settings, pytest.mark.admin]


@pytest.fixture
def people(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> PeoplePage:
    page = PeoplePage(driver, settings).open()
    page.row(settings.admin_username)
    return page


@pytest.fixture
def created_username(api: ApiClient, destructive: None) -> Iterator[str]:
    username = f"e2e_user_{uuid.uuid4().hex[:6]}"
    yield username
    existing = api.find_user(username)
    if existing:
        api.delete_user(existing["id"])


@pytest.fixture
def sign_in(settings: Settings) -> Callable[[dict], ApiClient]:
    """The person's own view of the server, over the API."""

    def _sign_in(user: dict) -> ApiClient:
        client = ApiClient(settings)
        client.login(user["username"], user["password"])
        return client

    return _sign_in


# --------------------------------------------------------------------------
# Accounts
# --------------------------------------------------------------------------


def test_the_roster_marks_the_signed_in_admin(
    people: PeoplePage, settings: Settings, api: ApiClient
) -> None:
    assert t("users.you") in waits.safe_text(people.row(settings.admin_username))
    assert t("users.userCount", count=len(api.list_users())) in people.section_text("users")


def test_adding_a_user(people: PeoplePage, created_username: str, settings: Settings) -> None:
    people.click(L.button("users.addUser"))
    people.type_into((By.ID, "add-user-username"), created_username)
    people.type_into((By.ID, "add-user-password"), "short")
    Select(people.find((By.ID, "add-user-role"))).select_by_value("gm")
    people.click(L.button("users.createUser"))
    # Too short a password is refused, and nobody is added.
    waits.wait_for(
        people.driver,
        lambda d: not d.execute_script(
            "return arguments[0].checkValidity()", d.find_element(By.ID, "add-user-password")
        )
        or t("users.passwordTooShort", min=12) in people.section_text("users"),
        message="a five-letter password was not refused",
    )
    assert not people.has(people.row_locator(created_username))

    people.type_into((By.ID, "add-user-password"), "e2e-password-456")
    people.click(L.button("users.createUser"))
    assert t("users.roles.gm") in waits.safe_text(people.row(created_username))
    ApiClient(settings).login(created_username, "e2e-password-456")


def test_a_username_that_is_taken_is_refused(people: PeoplePage, api: ApiClient) -> None:
    before = len(api.list_users())
    people.click(L.button("users.addUser"))
    people.type_into((By.ID, "add-user-username"), people.settings.admin_username)
    people.type_into((By.ID, "add-user-password"), "e2e-password-456")
    people.click(L.button("users.createUser"))
    people.within("users", (By.CSS_SELECTOR, "[role=alert]"))
    assert len(api.list_users()) == before


def test_changing_a_users_role(temp_user: dict, people: PeoplePage) -> None:
    people.edit(temp_user["username"])
    role = f"role-{temp_user['id']}"
    people.choose(role, "gm")
    waits.wait_for(
        people.driver,
        lambda d: t("users.roles.gm") in waits.safe_text(people.row(temp_user["username"])),
        message="the role badge did not change",
    )
    people.driver.refresh()
    assert t("users.roles.gm") in waits.safe_text(people.row(temp_user["username"]))


def test_setting_someones_password_and_email(
    temp_user: dict, people: PeoplePage, settings: Settings, api: ApiClient
) -> None:
    editor = people.edit(temp_user["username"])
    editor.find_element(*L.button("users.setPassword")).click()
    people.type_into((By.ID, "set-password-inline"), "a-new-password-789")
    people.find((By.ID, "set-password-inline")).send_keys(Keys.ENTER)
    waits.gone(people.driver, (By.ID, "set-password-inline"))
    ApiClient(settings).login(temp_user["username"], "a-new-password-789")

    people.type_into((By.ID, "set-email-inline"), "player@example.com")
    people.find((By.ID, "set-email-inline")).send_keys(Keys.ENTER)
    waits.wait_for(
        people.driver,
        lambda d: "player@example.com" in waits.safe_text(people.row(temp_user["username"])),
        message="the email never showed in the roster",
    )
    assert api.find_user(temp_user["username"])["email"] == "player@example.com"


def test_deleting_a_user(temp_user: dict, people: PeoplePage, api: ApiClient) -> None:
    name = temp_user["username"]
    delete = L.aria("users.deleteUser", tag="button", username=name)
    people.edit(name)
    people.click(delete)
    people.click(L.aria("a11y.settingsAccess.keepUser", tag="button", name=name))
    people.click(delete)
    people.click(L.aria("a11y.settingsAccess.confirmDelete", tag="button", name=name))
    waits.gone(people.driver, people.row_locator(name))
    assert api.find_user(name) is None


def test_the_admin_cannot_demote_or_delete_themselves(
    people: PeoplePage, settings: Settings, api: ApiClient
) -> None:
    name = settings.admin_username
    editor = people.edit(name)
    button = editor.find_element(*L.aria("users.deleteUser", tag="button", username=name))
    assert not button.is_enabled()
    assert button.get_attribute("title") == t("users.cannotDeleteSelf")
    role = editor.find_element(By.ID, f"role-{api.find_user(name)['id']}")
    assert not role.is_enabled()


# --------------------------------------------------------------------------
# Permissions
# --------------------------------------------------------------------------


def test_the_campaign_permission(
    temp_user: dict, people: PeoplePage, as_user, settings: Settings
) -> None:
    people.edit(temp_user["username"])
    people.set_toggle(f"campaign-access-{temp_user['id']}", False)

    # They may still be a player in someone else's campaign, so the page stays;
    # starting one of their own is what goes.
    page = as_user(temp_user["username"], temp_user["password"], landing="/campaigns")
    waits.wait_for(page.driver, lambda d: page.has_text(t("campaigns.accessDisabled")))
    assert not page.has(L.button("campaigns.newCampaign"))


def test_the_api_key_permission(
    temp_user: dict, people: PeoplePage, as_user, settings: Settings
) -> None:
    create = L.button("appSettings.apiKeys.create")
    page = as_user(temp_user["username"], temp_user["password"], "/settings/connections")
    own = SettingsPage(page.driver, settings)
    own.section("share-links")
    assert not own.has((By.ID, "api-keys"))

    admin = PeoplePage(page.driver, settings)
    as_user(settings.admin_username, settings.admin_password, "/settings/people")
    admin.edit(temp_user["username"])
    admin.set_toggle(f"api-keys-{temp_user['id']}", True)

    as_user(temp_user["username"], temp_user["password"], "/settings/connections")
    own.within("api-keys", create)


def test_the_share_link_permission(
    temp_user: dict, people: PeoplePage, sign_in, api: ApiClient
) -> None:
    book = next(b for b in api.list_books(limit=200) if b["title"] == "Tidewrack Core Rules")
    body = {"resource_type": "book", "resource_id": book["id"]}
    person = sign_in(temp_user)
    status = (By.CSS_SELECTOR, f"[data-testid='share-links-status-{temp_user['id']}']")

    people.edit(temp_user["username"])
    picker = f"share-links-{temp_user['id']}"
    options = {o.text: o.get_attribute("value") for o in Select(
        people.find((By.ID, picker))).options}
    people.choose(picker, options[t("users.shareLinks.allow")])
    waits.text_in(people.driver, status, t("users.shareLinks.status.allowed"))
    person.post("/share-links", json=body)

    people.choose(picker, options[t("users.shareLinks.deny")])
    waits.text_in(people.driver, status, t("users.shareLinks.status.denied"))
    with pytest.raises(ApiError) as refused:
        person.post("/share-links", json=body)
    assert refused.value.status == 403

    # The link made while it was allowed is listed here for the admin, paused.
    people.click(L.button("users.shareLinks.listLabel"))
    editor = people.edit(temp_user["username"])
    waits.wait_for(
        people.driver, lambda d: "Tidewrack Core Rules" in waits.safe_text(editor)
    )
    assert t("share.state.suspended") in waits.safe_text(editor)


def test_the_explicit_content_permission(
    temp_user: dict, people: PeoplePage, sign_in
) -> None:
    person = sign_in(temp_user)
    assert "Velvet Thorns" in [s["name"] for s in person.list_systems()]
    people.edit(temp_user["username"])
    people.set_toggle(f"explicit-{temp_user['id']}", False)
    waits.wait_for(
        people.driver,
        lambda d: "Velvet Thorns" not in [s["name"] for s in person.list_systems()],
        message="explicit content stayed visible",
    )


@pytest.fixture
def restricted_system(api: ApiClient, destructive: None) -> Iterator[dict]:
    system = next(s for s in api.list_systems() if s["name"] == "Moth & Marrow")
    api.update_system(system["id"], access_level="admin")
    yield system
    api.update_system(system["id"], access_level=None)


def test_letting_one_gm_past_a_restriction(
    restricted_system: dict, temp_gm: dict, people: PeoplePage, sign_in
) -> None:
    gm = sign_in(temp_gm)

    def visible() -> bool:
        return restricted_system["id"] in [s["id"] for s in gm.list_systems()]

    assert not visible()
    people.edit(temp_gm["username"])
    group = f"[role=group][aria-label={L.css_string(t('access.grants.addSystem'))}]"
    selects = [
        Select(waits.visible(people.driver, (By.CSS_SELECTOR, f"{group} select:nth-of-type({n})")))
        for n in (1, 2)
    ]
    waits.wait_for(people.driver, lambda d: len(selects[0].options) > 1)
    selects[0].select_by_value(restricted_system["id"])
    selects[1].select_by_value("admin")
    people.click((By.CSS_SELECTOR, f"{group} button"))
    revoke = L.aria(
        "a11y.settingsAccess.revokeGrant", tag="button", name=restricted_system["name"]
    )
    waits.visible(people.driver, revoke)
    assert visible()

    people.click(revoke)
    waits.gone(people.driver, revoke)
    assert not visible()


def test_grants_are_for_gms_only(temp_user: dict, people: PeoplePage) -> None:
    editor = people.edit(temp_user["username"])
    assert t("access.grants.gmOnly") in waits.safe_text(editor)


def test_view_in_logs_narrows_the_log_to_that_person(
    temp_user: dict, people: PeoplePage, sign_in
) -> None:
    sign_in(temp_user)
    people.edit(temp_user["username"])
    people.click(L.text("users.activity.viewLogs", tag="a"))
    people.wait_for_area("logs")
    waits.url_contains(people.driver, "user=")
    rows = (By.CSS_SELECTOR, "[role=log] [role=row]")
    waits.wait_for(people.driver, lambda d: d.find_elements(*rows))
    picker = Select(people.find(L.aria("logs.userFilterAriaLabel", tag="select")))
    assert temp_user["username"] in picker.first_selected_option.text


# --------------------------------------------------------------------------
# Guests
# --------------------------------------------------------------------------


@pytest.fixture
def guest(api: ApiClient, destructive: None) -> Iterator[dict]:
    """A guest a GM invited to a campaign, and the campaign's name."""
    before = api.get("/settings")["guest_access_enabled"]
    api.patch("/settings", json={"guest_access_enabled": True})
    campaign = api.post(
        "/campaigns",
        json={"name": f"e2e people {uuid.uuid4().hex[:6]}", "is_gm_campaign": True},
    )
    nickname = f"Visitor {uuid.uuid4().hex[:4]}"
    made = api.post(f"/campaigns/{campaign['id']}/guests", json={"nickname": nickname})
    yield {**made, "nickname": nickname, "campaign": campaign["name"]}
    api.delete(f"/campaigns/{campaign['id']}")
    for left in api.get("/users/guests"):
        if left["display_name"] == nickname:
            api.delete_user(left["id"])
    api.patch("/settings", json={"guest_access_enabled": before})


@pytest.fixture
def guests(guest: dict, people: PeoplePage) -> PeoplePage:
    people.click_within("guests", (By.CSS_SELECTOR, "h3 button[aria-expanded=false]"))
    people.wait_for_text("guests", guest["nickname"])
    assert guest["campaign"] in people.section_text("guests")
    return people


def test_a_guest_becomes_a_permanent_account(
    guests: PeoplePage, guest: dict, created_username: str, settings: Settings
) -> None:
    convert = L.aria("a11y.settingsAccess.convertGuest", tag="button", name=guest["nickname"])
    form = L.aria("a11y.settingsAccess.convertGuest", tag="form", name=guest["nickname"])
    guests.click_within("guests", convert)
    fields = waits.visible(guests.driver, form)
    fields.find_element(*L.aria("guests.usernamePlaceholder", tag="input")).send_keys(
        created_username
    )
    fields.find_element(By.CSS_SELECTOR, "input[type=password]").send_keys("e2e-password-456")
    fields.find_element(*L.button("guests.convert")).click()

    guests.row(created_username)
    guests.wait_for_text("guests", t("guests.none"))
    ApiClient(settings).login(created_username, "e2e-password-456")


def test_a_guest_is_merged_into_the_account_they_already_have(
    temp_user: dict, guests: PeoplePage, guest: dict, sign_in
) -> None:
    guests.click_within("guests", L.aria("guests.selectGuest", tag="input", name=guest["nickname"]))
    target = guests.within("guests", L.aria("guests.mergeTarget", tag="select"))
    Select(target).select_by_value(temp_user["id"])
    guests.click_within("guests", L.button("guests.merge"))
    guests.wait_for_text("guests", t("guests.none"))
    # The place in the campaign goes with them.
    names = [c["name"] for c in sign_in(temp_user).get("/campaigns")]
    assert guest["campaign"] in names


def test_removing_a_guest(guests: PeoplePage, guest: dict, api: ApiClient) -> None:
    delete = L.aria("a11y.settingsAccess.deleteGuest", tag="button", name=guest["nickname"])
    guests.click_within("guests", delete)
    guests.driver.switch_to.alert.dismiss()
    assert guests.has_within("guests", delete)
    guests.click_within("guests", delete)
    guests.driver.switch_to.alert.accept()
    guests.wait_for_text("guests", t("guests.none"))
    assert api.get("/users/guests") == []


def test_there_are_no_guests_to_begin_with(people: PeoplePage) -> None:
    people.click_within("guests", (By.CSS_SELECTOR, "h3 button[aria-expanded=false]"))
    people.wait_for_text("guests", t("guests.none"))
