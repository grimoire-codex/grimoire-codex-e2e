"""Share links: a public address for one item, opened without an account.

Making one from every kind of item, the two addresses it has, passwords,
expiry, revoking and deleting it, and what a stranger sees when a link no
longer works. Then who may make them, and the server-wide switch. The list of
links in the settings is in test_settings_connections.py, and sharing a
character's portrait in test_character_sheets.py.
"""
from __future__ import annotations

import pathlib
import sqlite3
from typing import Iterator

import pytest
import requests
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import book_named, join, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.media_setup import media_named
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import BookReaderPage, LoginPage, SystemDetailPage
from grimoire_e2e.pages.media_detail import MediaDetailPage
from grimoire_e2e.pages.share_links import ShareDialog, SharePage
from grimoire_e2e.server import GrimoireServer
from grimoire_e2e.session import authenticate, clear_session

pytestmark = pytest.mark.share

#: One item of each media kind, and what its share page plays or shows it in.
SHARED = {
    "maps": ("Bell Tower.jpg", "main img"),
    "tokens": ("Net Mender.png", "main img"),
    "audio": ("Splash.wav", "main audio"),
    "models": ("Buoy.stl", None),
}


@pytest.fixture(autouse=True)
def no_links_left(api: ApiClient, destructive: None) -> Iterator[None]:
    yield
    for link in api.get("/share-links"):
        api.delete(f"/share-links/{link['id']}")


def _share_media(driver: WebDriver, settings: Settings, kind: str, item: dict) -> ShareDialog:
    page = MediaDetailPage(driver, settings, kind).open_item(item["id"])
    page.wait_loaded(item["filename"])
    page.more_menu_item("share.button").click()
    dialog = ShareDialog(driver, settings)
    waits.text_in(driver, dialog.ROOT, t("share.dialog.none"))
    return dialog


@pytest.fixture
def map_item(api: ApiClient) -> dict:
    return media_named(api, "maps", "Bell Tower.jpg")


@pytest.fixture
def map_share(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, map_item: dict
) -> ShareDialog:
    """The dialog for a map nobody has shared yet."""
    return _share_media(driver, settings, "maps", map_item)


def _signed_out(driver: WebDriver, settings: Settings) -> SharePage:
    clear_session(driver, settings)
    return SharePage(driver, settings)


# --------------------------------------------------------------------------
# Making a link and opening it
# --------------------------------------------------------------------------


@pytest.mark.parametrize("kind", list(SHARED))
def test_anyone_with_the_link_can_open_the_item(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient, kind: str
) -> None:
    filename, player = SHARED[kind]
    item = media_named(api, kind, filename)
    dialog = _share_media(driver, settings, kind, item)
    dialog.create("e2e handout")
    link = dialog.copy("e2e handout")

    page = _signed_out(driver, settings).open_link(link)
    assert pathlib.PurePath(filename).stem in page.heading()
    assert page.has_text("e2e handout")
    if player:
        shown = waits.visible(driver, ("css selector", player))
        waits.wait_for(
            driver,
            lambda d: d.execute_script(
                "const e = arguments[0]; return e.naturalWidth > 0 || e.readyState >= 1;", shown
            ),
            message=f"the shared {kind} never loaded",
        )
    else:
        # Nothing to preview, so only what the file will be called.
        assert page.has_text(".stl")
    got = page.fetched()
    assert (got["status"], got["size"]) == (200, item["file_size"])


def test_sharing_a_book_from_the_shelf_and_the_reader(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    title = "Tidewrack Core Rules"
    book = book_named(api, title)
    shelf = SystemDetailPage(driver, settings)
    shelf.open_system(book["game_system_id"])
    shelf.wait_loaded("Tidewrack")
    shelf.open_actions_menu(title)
    shelf.menu_item("share.button").click()
    dialog = ShareDialog(driver, settings)
    dialog.create("e2e rules")

    # The reader's own menu leads to the same links.
    reader = BookReaderPage(driver, settings)
    reader.open_book(book["id"])
    reader.wait_for_page_render()
    reader.menu_item("share.button").click()
    link = dialog.copy("e2e rules")

    page = _signed_out(driver, settings).open_link(link)
    page.wait_for_heading(title)
    got = page.fetched()
    assert (got["status"], got["type"]) == (200, "application/pdf")


def test_the_file_address_is_the_file_itself(map_share: ShareDialog, map_item: dict) -> None:
    map_share.create("e2e vtt")
    address = map_share.copy("e2e vtt", "copyFile")
    assert address.endswith(".jpg"), "some tools go by the extension"
    got = requests.get(address, timeout=30)
    assert got.headers["content-type"] == "image/jpeg"
    assert len(got.content) == map_item["file_size"]


def test_sharing_a_token_from_a_campaign(
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    temp_user: dict,
    tmp_path: pathlib.Path,
) -> None:
    picture = tmp_path / "token.png"
    media.token(picture)
    with temporary_campaign(api, "shared token") as campaign:
        member = join(api, settings, campaign, temp_user)
        # The page is headed with who the token is of, never whose account it is.
        name = "Marl of the Tides"
        path = f"/campaigns/{campaign['id']}/members/{temp_user['id']}"
        member.patch(path, json={"character_name": name})
        members = api.get(f"/campaigns/{campaign['id']}")["members"]
        seat = next(m["id"] for m in members if m["user_id"] == temp_user["id"])
        with picture.open("rb") as body:
            member.post(
                f"/campaigns/{campaign['id']}/members/{seat}/token",
                files={"file": ("token.png", body, "image/png")},
            )
        driver.get(settings.url(f"/campaigns/{campaign['id']}"))
        waits.clickable(driver, L.aria("members.shareTokenFor", name=name)).click()
        dialog = ShareDialog(driver, settings)
        # It follows whoever the token belongs to, and says so.
        waits.text_in(driver, dialog.ROOT, t("share.dialog.pictureNote"))
        dialog.create("e2e avatar")
        link = dialog.copy("e2e avatar")
        page = _signed_out(driver, settings).open_link(link)
        page.wait_for_heading(name)
        assert page.fetched()["type"] == "image/png"


# --------------------------------------------------------------------------
# Passwords
# --------------------------------------------------------------------------


def test_a_password_is_asked_for_before_anything_is_shown(
    map_share: ShareDialog, driver: WebDriver, settings: Settings
) -> None:
    map_share.type_password("short")
    assert not map_share.can_create(), "a password too short to guard anything was taken"
    map_share.create("e2e secret", password="correct horse")
    # A tool that loads the file directly could not type it.
    assert not map_share.offers("e2e secret", "copyFile")
    link = map_share.copy("e2e secret")

    page = _signed_out(driver, settings).open_link(link)
    page.wait_for_heading(t("sharePage.lockedTitle"))
    assert not page.has_text("Bell Tower"), "the item was named before the password"
    page.unlock("wrong horse")
    waits.wait_for(driver, lambda d: page.has_text(t("sharePage.wrongPassword")))
    page.unlock("correct horse")
    waits.wait_for(driver, lambda d: "Bell Tower" in page.heading())
    # That browser stays let in.
    driver.refresh()
    assert "Bell Tower" in page.heading()
    assert page.fetched()["status"] == 200


# --------------------------------------------------------------------------
# Links that stop working
# --------------------------------------------------------------------------


def _is_dead(page: SharePage) -> bool:
    page.wait_for_heading(t("sharePage.missingTitle"))
    return page.has_text(t("sharePage.missingBody")) and not page.has(page.DOWNLOAD)


def test_revoking_a_link_ends_it(
    map_share: ShareDialog, driver: WebDriver, settings: Settings
) -> None:
    map_share.create("e2e revoked")
    link = map_share.copy("e2e revoked")
    address = map_share.copy("e2e revoked", "copyFile")
    map_share.revoke("e2e revoked")
    assert not map_share.offers("e2e revoked", "copyLink")
    assert requests.get(address, timeout=30).status_code == 404
    map_share.delete("e2e revoked")
    assert _is_dead(_signed_out(driver, settings).open_link(link))


def test_a_link_lasts_as_long_as_it_was_given(
    map_share: ShareDialog,
    api: ApiClient,
    driver: WebDriver,
    settings: Settings,
    managed_server: GrimoireServer,
) -> None:
    map_share.create("e2e forever", expiry="never")
    assert t("share.row.noExpiry") in waits.safe_text(map_share.row("e2e forever"))
    map_share.create("e2e a day", expiry="day")
    assert t("share.row.noExpiry") not in waits.safe_text(map_share.row("e2e a day"))
    link = map_share.copy("e2e a day")

    # Nobody can wait a day, so the day is moved instead.
    made = next(s for s in api.get("/share-links") if s["label"] == "e2e a day")
    with sqlite3.connect(managed_server.workdir / "data" / "grimoire.db", timeout=30) as db:
        db.execute(
            "UPDATE share_links SET expires_at = '2020-01-01 00:00:00' WHERE id = ?", (made["id"],)
        )
    assert _is_dead(_signed_out(driver, settings).open_link(link))
    listed = next(s for s in api.get("/share-links") if s["label"] == "e2e a day")
    assert listed["state"] == "expired"


def test_an_address_that_was_never_a_link(driver: WebDriver, settings: Settings) -> None:
    page = _signed_out(driver, settings)
    assert _is_dead(page.open_link(settings.url("/share/e2e-never-was-one")))


# --------------------------------------------------------------------------
# Who may make them
# --------------------------------------------------------------------------


def _menu(driver: WebDriver, settings: Settings, item: dict) -> list[str]:
    page = MediaDetailPage(driver, settings, "maps").open_item(item["id"])
    page.wait_loaded(item["filename"])
    return [waits.safe_text(i).strip() for i in page.open_more_menu()]


def test_a_gm_may_share_and_a_player_may_not(
    as_user,
    driver: WebDriver,
    settings: Settings,
    temp_gm: dict,
    temp_user: dict,
    map_item: dict,
) -> None:
    as_user(temp_gm["username"], temp_gm["password"])
    assert t("share.button") in _menu(driver, settings, map_item)
    as_user(temp_user["username"], temp_user["password"])
    offered = _menu(driver, settings, map_item)
    assert t("share.button") not in offered
    # OTFBM is set up with a share link, so it goes too.
    assert t("maps.otfbm.menuLabel") not in offered


def test_a_player_allowed_to_share_can(
    as_user, driver: WebDriver, settings: Settings, api: ApiClient, temp_user: dict, map_item: dict
) -> None:
    api.patch(f"/users/{temp_user['id']}", json={"share_links": "allow"})
    as_user(temp_user["username"], temp_user["password"])
    dialog = _share_media(driver, settings, "maps", map_item)
    dialog.create("e2e a player's")
    link = dialog.copy("e2e a player's")
    page = _signed_out(driver, settings).open_link(link)
    assert "Bell Tower" in page.heading()


def test_an_admin_can_turn_share_links_off_for_the_server(launch, driver: WebDriver) -> None:
    server = launch(env={"SHARE_LINKS_ENABLED": "false"})
    settings, api = server.settings(), server.admin()
    credentials = (settings.admin_username, settings.admin_password)
    authenticate(driver, settings, credentials, landing="/maps")
    item = media_named(api, "maps", "Bell Tower.jpg")
    assert t("share.button") not in _menu(driver, settings, item)
