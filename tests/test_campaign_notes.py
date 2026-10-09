"""A campaign's notes (/campaigns/:id/notes) — the campaign wiki.

Covers reaching the notes from the campaign and back, the empty state,
writing a page in the editor and seeing its markdown rendered, editing it,
following a [[wiki link]] to another page, searching the page tree, deleting
a page, and what a player member sees: GM ||secrets|| and GM-only pages
withheld, shared pages shown.
"""
from __future__ import annotations

import uuid
from typing import Callable, Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import CampaignDetailPage, accept_confirm
from grimoire_e2e.pages.wiki import WikiPage

pytestmark = pytest.mark.campaigns

PREFIX = "e2e campaign"


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    created = api.post(
        "/campaigns",
        json={
            "name": f"{PREFIX} notes {uuid.uuid4().hex[:6]}",
            "description": "",
            "is_gm_campaign": True,
        },
    )
    yield created
    api.delete(f"/campaigns/{created['id']}")


@pytest.fixture
def add_page(api: ApiClient, campaign: dict) -> Callable[..., dict]:
    def _add(title: str, body: str = "", visibility: str = "group") -> dict:
        return api.post(
            f"/campaigns/{campaign['id']}/wiki",
            json={"title": title, "body": body, "visibility": visibility},
        )

    return _add


def _notes(driver: WebDriver, settings: Settings, campaign: dict, note: str = None) -> WikiPage:
    page = WikiPage(driver, settings).open_notes(campaign["id"], note)
    page.wait_loaded()
    return page


def test_notes_are_reached_from_the_campaign_and_lead_back(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    detail = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    detail.wait_loaded(campaign["name"])
    notes_link = f'main a[href="/campaigns/{campaign["id"]}/notes"]'
    waits.clickable(driver, ("css selector", notes_link)).click()
    notes = WikiPage(driver, settings)
    notes.wait_loaded()
    assert notes.has_text(t("wiki.noPages"))
    notes.click(L.button("campaignNotes.backToOverview"))
    waits.url_contains(driver, f"/campaigns/{campaign['id']}/overview")


def test_writing_a_page_renders_its_markdown(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    notes = _notes(driver, settings, campaign)
    notes.new_page()
    notes.fill(title="Session Zero", body="The party meets at **the Crooked Lantern**.")
    notes.save()

    waits.wait_for(driver, lambda d: notes.selected_note())
    strong = waits.visible(driver, ("css selector", "main strong"))
    assert waits.safe_text(strong) == "the Crooked Lantern"
    assert "Session Zero" in notes.tree_titles()
    assert "**" not in notes.rendered_text()


def test_editing_a_page(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = add_page("Lore", "Old text.")
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "Old text." in notes.rendered_text())
    notes.edit()
    notes.fill(body="New text, *revised*.")
    notes.save()
    waits.wait_for(driver, lambda d: "New text, revised." in notes.rendered_text())
    assert "Old text." not in notes.rendered_text()


def test_a_wiki_link_opens_the_linked_page(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    target = add_page("The Crooked Lantern", "A tavern by the docks.")
    source = add_page("Session One", "We met at [[The Crooked Lantern]].")
    notes = _notes(driver, settings, campaign, source["id"])
    link = waits.visible(driver, L.literal_text("The Crooked Lantern", tag="a"))
    link.click()
    waits.wait_for(driver, lambda d: notes.selected_note() == target["id"])
    waits.wait_for(driver, lambda d: "A tavern by the docks." in notes.rendered_text())


def test_searching_the_page_tree(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    add_page("Factions")
    add_page("Locations")
    notes = _notes(driver, settings, campaign)
    waits.wait_for(driver, lambda d: {"Factions", "Locations"} <= set(notes.tree_titles()))
    notes.search("Fact")
    waits.wait_for(
        driver,
        lambda d: "Factions" in notes.rendered_text() and "Locations" not in notes.tree_titles(),
        message="search did not narrow the tree",
    )


def test_deleting_a_page(
    campaign: dict,
    add_page,
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
) -> None:
    page = add_page("Scratch")
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "Scratch" in notes.tree_titles())
    notes.click(WikiPage.DELETE)
    accept_confirm(driver)
    waits.wait_for(driver, lambda d: "Scratch" not in notes.tree_titles())
    assert not api.get(f"/campaigns/{campaign['id']}/wiki")


# --------------------------------------------------------------------------
# What players see
# --------------------------------------------------------------------------


@pytest.fixture
def member(api: ApiClient, campaign: dict, temp_user: dict, settings: Settings) -> dict:
    """The temp player, invited to the campaign and having accepted."""
    api.post(f"/campaigns/{campaign['id']}/invite", json={"user_id": temp_user["id"]})
    player = ApiClient(settings)
    player.login(temp_user["username"], temp_user["password"])
    player.patch(
        f"/campaigns/{campaign['id']}/members/{temp_user['id']}", json={"status": "accepted"}
    )
    return temp_user


def test_gm_sees_secrets_highlighted(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = add_page("Villain", "The mayor is kind. ||The mayor is the cultist.||")
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: notes.secrets())
    assert notes.secrets() == ["The mayor is the cultist."]


def test_players_never_see_secrets_or_gm_only_pages(
    campaign: dict,
    add_page,
    member: dict,
    driver: WebDriver,
    settings: Settings,
    as_user,
) -> None:
    shared = add_page("Villain", "The mayor is kind. ||The mayor is the cultist.||")
    add_page("GM Prep", "Encounter tables.", visibility="gm")

    landing = f"/campaigns/{campaign['id']}/notes?note={shared['id']}"
    as_user(member["username"], member["password"], landing=landing)
    notes = WikiPage(driver, settings)
    notes.wait_loaded()
    waits.wait_for(driver, lambda d: "The mayor is kind." in notes.rendered_text())
    assert "cultist" not in notes.rendered_text()
    assert not notes.secrets()
    assert "GM Prep" not in notes.tree_titles()
