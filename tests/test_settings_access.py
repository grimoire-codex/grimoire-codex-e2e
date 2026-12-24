"""Settings > Access & sharing: what people may reach across the whole server.

Each setting is made in the browser as the admin and then checked from the side
it is meant to hold: a player who no longer sees the books, a GM who still does,
an upload that is turned away. Everything is put back afterwards.
"""
from __future__ import annotations

from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, ApiError, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage, SettingsPage, SystemDetailPage

pytestmark = [pytest.mark.settings, pytest.mark.admin]

FOLDER = "books/Tidewrack/Supplements"


@pytest.fixture
def access(
    api: ApiClient, destructive: None, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> Iterator[SettingsPage]:
    keys = (
        "restricted_categories",
        "campaign_uploads_disabled",
        "campaign_upload_max_file_mb",
        "campaign_upload_max_total_mb",
        "share_links_role_gm",
        "share_links_role_player",
    )
    before = api.get("/settings")
    # The upload limits are only in the settings everybody may read.
    before.update(api.get("/settings/ui"))
    yield SettingsPage(driver, settings).open_area("access")
    api.patch("/settings", json={k: before[k] for k in keys})
    for rule in api.get("/settings/folder-access")["rules"]:
        api.delete("/settings/folder-access", params={"path": rule["path"]})


def _titles(settings: Settings, user: dict) -> set[str]:
    client = ApiClient(settings)
    client.login(user["username"], user["password"])
    return {b["title"] for b in client.list_books(limit=500)}


def test_a_restricted_category_is_hidden_from_players(
    temp_user: dict,
    temp_gm: dict,
    access: SettingsPage,
    settings: Settings,
    api: ApiClient,
    as_user,
) -> None:
    assert "Nine Fathoms" in _titles(settings, temp_user)
    access.choose("access-adventure", "gm")
    waits.wait_for(
        access.driver,
        lambda d: api.get("/settings")["restricted_categories"] == {"adventure": "gm"},
        message="the restriction was not saved",
    )
    assert "Nine Fathoms" in _titles(settings, temp_gm)

    as_user(temp_user["username"], temp_user["password"])
    tidewrack = next(s for s in api.list_systems() if s["name"] == "Tidewrack")
    page = SystemDetailPage(access.driver, settings)
    page.open_system(tidewrack["id"])
    page.wait_loaded("Tidewrack")
    waits.wait_for(access.driver, lambda d: "Tidewrack Core Rules" in page.page_text())
    # The whole shelf goes, not only its books.
    assert "Adventures" not in page.section_counts()

    # Core books cannot be restricted, so there is nothing to choose for them.
    as_user(settings.admin_username, settings.admin_password, "/settings/access")
    access.section("category-access")
    assert access.chosen("access-adventure") == "gm"
    assert not access.has((By.ID, "access-core"))


def test_restricting_a_folder(
    temp_user: dict, temp_gm: dict, access: SettingsPage, settings: Settings
) -> None:
    title = "Bestiary of the Shelf"
    assert title in _titles(settings, temp_user)
    access.wait_for_text("folder-access", t("appSettings.folderAccess.empty"))
    access.click_within("folder-access", L.button("appSettings.folderAccess.add"))
    tree = (By.CSS_SELECTOR, "[data-testid='folder-access-tree']")
    access.within("folder-access", tree)
    access.click_within(
        "folder-access", L.aria("files.expandFolder", tag="button", name="Tidewrack")
    )
    access.click_within("folder-access", (By.CSS_SELECTOR, f"button[title='{FOLDER}']"))
    access.wait_for_text("folder-access", FOLDER)
    access.click_within("folder-access", L.button("appSettings.folderAccess.restrict"))

    remove = L.aria("appSettings.folderAccess.removeLabel", tag="button", path=FOLDER)
    access.within("folder-access", remove)
    assert title not in _titles(settings, temp_user)
    assert title in _titles(settings, temp_gm)

    # Admins only takes it from the GM too.
    level = L.aria("appSettings.folderAccess.levelLabel", tag="select", path=FOLDER)
    Select(access.within("folder-access", level)).select_by_value("admin")
    waits.wait_for(access.driver, lambda d: title not in _titles(settings, temp_gm))

    access.click_within("folder-access", remove)
    access.confirm()
    access.wait_for_text("folder-access", t("appSettings.folderAccess.empty"))
    assert title in _titles(settings, temp_user)


def test_share_links_by_role(
    temp_user: dict, access: SettingsPage, settings: Settings, api: ApiClient
) -> None:
    book = next(b for b in api.list_books(limit=200) if b["title"] == "Tidewrack Core Rules")
    player = ApiClient(settings)
    player.login(temp_user["username"], temp_user["password"])
    body = {"resource_type": "book", "resource_id": book["id"]}

    assert not access.driver.find_element(By.ID, "share-role-admin").is_enabled()
    access.set_toggle("share-role-player", False)
    waits.wait_for(
        access.driver, lambda d: not api.get("/settings")["share_links_role_player"]
    )
    with pytest.raises(ApiError) as refused:
        player.post("/share-links", json=body)
    assert refused.value.status == 403

    access.set_toggle("share-role-player", True)
    waits.wait_for(access.driver, lambda d: api.get("/settings")["share_links_role_player"])
    link = player.post("/share-links", json=body)
    player.delete(f"/share-links/{link['id']}")


def test_turning_campaign_uploads_off(
    temp_gm: dict, access: SettingsPage, settings: Settings, api: ApiClient
) -> None:
    gm = ApiClient(settings)
    gm.login(temp_gm["username"], temp_gm["password"])
    campaign = gm.post("/campaigns", json={"name": "e2e uploads", "is_gm_campaign": True})

    def upload() -> None:
        gm.post(f"/campaigns/{campaign['id']}/files", files={"file": ("a.txt", b"notes")})

    try:
        upload()
        access.set_toggle("campaign_uploads_disabled", True)
        waits.wait_for(
            access.driver, lambda d: api.get("/settings/ui")["campaign_uploads_disabled"]
        )
        with pytest.raises(ApiError) as refused:
            upload()
        assert refused.value.status == 403
    finally:
        gm.delete(f"/campaigns/{campaign['id']}")


def test_a_limit_on_upload_size_is_kept(access: SettingsPage, api: ApiClient) -> None:
    box = access.within("campaign-uploads", (By.CSS_SELECTOR, "input[type=number]"))
    access.driver.execute_script("arguments[0].select()", box)
    box.send_keys("7\t")
    waits.wait_for(
        access.driver,
        lambda d: api.get("/settings/ui")["campaign_upload_max_file_mb"] == 7,
        message="the limit was not saved",
    )


@pytest.mark.xfail(
    strict=True,
    reason="GET /settings leaves the upload settings out (to_typed in "
    "backend/services/app_settings.py:199), and CampaignUploadsSection.tsx:36 reads them "
    "from there, so the section always loads as 'uploads on, no limits'",
)
def test_the_upload_settings_are_shown_again_after_a_reload(
    access: SettingsPage, api: ApiClient
) -> None:
    access.set_toggle("campaign_uploads_disabled", True)
    waits.wait_for(
        access.driver, lambda d: api.get("/settings/ui")["campaign_uploads_disabled"]
    )
    access.driver.refresh()
    access.within("campaign-uploads", (By.ID, "campaign_uploads_disabled"))
    assert access.is_on("campaign_uploads_disabled")


def test_the_admin_sees_and_revokes_everyones_api_keys(
    temp_gm: dict, access: SettingsPage, settings: Settings, api: ApiClient
) -> None:
    api.patch(f"/users/{temp_gm['id']}", json={"api_keys_enabled": True})
    gm = ApiClient(settings)
    gm.login(temp_gm["username"], temp_gm["password"])
    gm.post("/api-keys", json={"name": "Ferry timetable", "permissions": {"*": "read"}})

    access.driver.refresh()
    access.wait_for_text("all-api-keys", "Ferry timetable")
    assert t("appSettings.apiKeys.row.owner", name=temp_gm["username"]) in access.section_text(
        "all-api-keys"
    )
    # Someone else's key can be revoked but not edited.
    assert not access.has_within(
        "all-api-keys", L.aria("a11y.settings.editNamed", tag="button", name="Ferry timetable")
    )
    revoke = L.aria("a11y.settings.revokeNamed", tag="button", name="Ferry timetable")
    access.click_within("all-api-keys", revoke)
    access.confirm()
    access.gone_within("all-api-keys", revoke)
    assert gm.get("/api-keys") == []
