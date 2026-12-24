"""A campaign's linked resources: library items and files, and who sees them.

Covers the empty panel, linking library items by search and by folder, opening
one, unlinking it, a file uploaded to the campaign, what each visibility means
to a player (public, GM only, and private to one of them), and the GM's own
categories: making, filling, renaming, ordering and deleting them.
"""
from __future__ import annotations

import pathlib
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e.campaign_setup import book_named, join, link, media_named, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaign_panels import ResourcesPanel
from grimoire_e2e.pages.campaigns import CampaignDetailPage, accept_confirm

pytestmark = pytest.mark.campaigns

HANDBOOK = "Diver's Handbook"
CRYPT = "Flooded Crypt (16x12).jpg"


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "resources") as created:
        yield created


def _panel(driver: WebDriver, settings: Settings, campaign: dict) -> ResourcesPanel:
    page = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    page.wait_loaded(campaign["name"])
    return ResourcesPanel(driver)


def _panel_as(
    as_user, user: dict, campaign: dict, driver: WebDriver, settings: Settings
) -> ResourcesPanel:
    as_user(user["username"], user["password"], landing=f"/campaigns/{campaign['id']}/overview")
    CampaignDetailPage(driver, settings).wait_loaded(campaign["name"])
    return ResourcesPanel(driver)


# --------------------------------------------------------------------------
# Linking
# --------------------------------------------------------------------------


def test_linking_a_book_found_by_name(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    panel = _panel(driver, settings, campaign)
    assert t("resources.noResources") in panel.text()

    picker = panel.open_picker()
    picker.search("Handbook")
    picker.tick(HANDBOOK)
    picker.add(1)
    waits.wait_for(driver, lambda d: panel.lists(HANDBOOK))

    driver.refresh()
    waits.wait_for(driver, lambda d: panel.lists(HANDBOOK))
    waits.clickable(driver, panel.row_link(HANDBOOK)).click()
    book = book_named(api, HANDBOOK)
    waits.url_contains(driver, f"/library/book/{book['id']}")


def test_linking_a_whole_folder_of_maps(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    panel = _panel(driver, settings, campaign)
    picker = panel.open_picker()
    picker.show("map")
    picker.open_folder("Harbour District")
    waits.clickable(driver, picker.folder("Under Tunnels")).click()
    picker.add(3)
    waits.wait_for(driver, lambda d: len(panel.names()) == 3)
    assert set(panel.group_names(t("resources.maps"))) == {
        "Smuggler Tunnel.png", "Cistern.webp", "Sluice Room.png",
    }


def test_something_already_linked_is_not_offered_again(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    link(api, campaign, "book", book_named(api, HANDBOOK)["id"])
    panel = _panel(driver, settings, campaign)
    waits.wait_for(driver, lambda d: panel.lists(HANDBOOK))
    picker = panel.open_picker()
    picker.search("Diver")
    waits.visible(driver, picker.item("Diver Sheet"))
    assert not waits.is_present(driver, picker.item(HANDBOOK))


def test_unlinking_leaves_the_book_in_the_library(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    link(api, campaign, "book", book_named(api, HANDBOOK)["id"])
    panel = _panel(driver, settings, campaign)
    waits.wait_for(driver, lambda d: panel.lists(HANDBOOK))
    panel.remove(HANDBOOK)
    waits.wait_for(driver, lambda d: t("resources.noResources") in panel.text())
    assert book_named(api, HANDBOOK)


def test_uploading_a_file_and_deleting_it(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    letter = tmp_path / "harbour-letter.txt"
    letter.write_text("Burn this after reading.", encoding="utf-8")
    panel = _panel(driver, settings, campaign)
    panel.upload(str(letter))
    waits.wait_for(driver, lambda d: panel.lists("harbour-letter.txt"))
    assert t("resources.files") in panel.groups()

    # The row hands back the file that went in.
    href = waits.visible(driver, panel.row_link("harbour-letter.txt")).get_attribute("href")
    content = driver.execute_async_script(
        "const done = arguments[1]; fetch(arguments[0]).then(r => r.text()).then(done, done)",
        href,
    )
    assert content == "Burn this after reading."

    # Unlike a library item, a file exists only here, so removing it asks first.
    panel.remove("harbour-letter.txt")
    accept_confirm(driver, contains=t("resources.deleteFileConfirm"))
    waits.wait_for(driver, lambda d: not panel.lists("harbour-letter.txt"))


# --------------------------------------------------------------------------
# Who sees what
# --------------------------------------------------------------------------


def test_players_see_public_resources_and_not_the_gms(
    campaign: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    link(api, campaign, "book", book_named(api, HANDBOOK)["id"], "public")
    link(api, campaign, "map", media_named(api, "maps", CRYPT)["id"], "public")

    # The GM takes the map back before the players see it.
    panel = _panel(driver, settings, campaign)
    waits.wait_for(driver, lambda d: panel.lists(CRYPT))
    panel.set_visibility(CRYPT, "gm")
    waits.wait_for(
        driver,
        lambda d: next(
            r["visibility"] == "gm"
            for r in api.get(f"/campaigns/{campaign['id']}/resources")
            if r["resource_type"] == "map"
        ),
    )

    panel = _panel_as(as_user, temp_user, campaign, driver, settings)
    waits.wait_for(driver, lambda d: panel.lists(HANDBOOK))
    assert panel.names() == [HANDBOOK]
    # A player reads the list; they do not run it.
    assert t("resources.linkResource") not in panel.text()
    assert not waits.is_present(driver, ResourcesPanel.UPLOAD)


def test_a_private_resource_is_for_the_player_it_is_shared_with(
    campaign: dict, temp_user: dict, temp_gm: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    join(api, settings, campaign, temp_user)
    join(api, settings, campaign, temp_gm)
    link(api, campaign, "map", media_named(api, "maps", CRYPT)["id"], "gm")

    panel = _panel(driver, settings, campaign)
    waits.wait_for(driver, lambda d: panel.lists(CRYPT))
    panel.set_visibility(CRYPT, "private")
    box = waits.clickable(driver, panel.share_box(CRYPT, temp_user["username"]))
    box.click()
    waits.wait_for(
        driver,
        lambda d: api.get(f"/campaigns/{campaign['id']}/resources")[0]["shared_user_ids"]
        == [temp_user["id"]],
    )
    driver.refresh()
    waits.wait_for(driver, lambda d: panel.lists(CRYPT))
    assert panel.visibility(CRYPT) == "private"
    assert waits.present(driver, panel.share_box(CRYPT, temp_user["username"])).is_selected()

    panel = _panel_as(as_user, temp_user, campaign, driver, settings)
    waits.wait_for(driver, lambda d: panel.lists(CRYPT))
    panel = _panel_as(as_user, temp_gm, campaign, driver, settings)
    waits.wait_for(driver, lambda d: t("resources.noResources") in panel.text())


# --------------------------------------------------------------------------
# Categories
# --------------------------------------------------------------------------


def test_filing_resources_under_a_category(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    link(api, campaign, "book", book_named(api, HANDBOOK)["id"])
    link(api, campaign, "map", media_named(api, "maps", CRYPT)["id"])
    panel = _panel(driver, settings, campaign)
    waits.wait_for(driver, lambda d: panel.lists(HANDBOOK) and panel.lists(CRYPT))

    categories = panel.open_categories()
    categories.add("Tonight")
    categories.rename("Tonight", "This session")
    categories.close()
    panel.set_category(HANDBOOK, "This session")
    waits.wait_for(driver, lambda d: panel.group_names("This session") == [HANDBOOK])

    driver.refresh()
    waits.wait_for(driver, lambda d: panel.lists(HANDBOOK))
    assert panel.group_names("This session") == [HANDBOOK]
    assert panel.group_names(t("resources.maps")) == [CRYPT]


def test_ordering_and_deleting_categories(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    path = f"/campaigns/{campaign['id']}/categories"
    ids = {
        name: api.post(path, json={"name": name, "kind": "resource"})["id"]
        for name in ("Later", "Now")
    }
    link(api, campaign, "book", book_named(api, HANDBOOK)["id"], category_id=ids["Later"])
    link(api, campaign, "map", media_named(api, "maps", CRYPT)["id"],
         category_id=ids["Now"])
    panel = _panel(driver, settings, campaign)
    waits.wait_for(driver, lambda d: panel.groups()[:2] == ["Later", "Now"])

    categories = panel.open_categories()
    categories.move_up("Now")
    waits.wait_for(driver, lambda d: panel.groups()[:2] == ["Now", "Later"])
    # One category goes and leaves what was in it; the other takes it along.
    categories.delete("Now", keep_items=True)
    categories.delete("Later", keep_items=False)
    categories.close()
    waits.wait_for(driver, lambda d: panel.names() == [CRYPT])
    driver.refresh()
    waits.wait_for(driver, lambda d: panel.lists(CRYPT))
    assert not {"Now", "Later"} & set(panel.groups())
    assert panel.group_names(t("resources.maps")) == [CRYPT]
