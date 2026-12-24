"""A campaign's notes (/campaigns/:id/notes) — the campaign wiki.

Covers reaching the notes from the campaign and back, the empty state,
writing a page in the editor and seeing its markdown rendered, editing it,
following a [[wiki link]] to another page and one that creates its page,
backlinks, link suggestions, embedding a book at a page and a map, subpages,
searching and filtering the page tree, hiding a page, deleting one or several,
a private page saving itself and an unsaved one being offered back.

Then who reads what: a player sees shared pages without their ||secrets||,
two GMs see each other's `||@gms ...||` secrets and not the plain ones, and a
page is opened to one player to read or to write.
"""
from __future__ import annotations

import uuid
from typing import Callable, Iterator

import pytest
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import book_named, join, link, media_named
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import CampaignDetailPage, accept_confirm, headed_dialog
from grimoire_e2e.pages.wiki import WikiPage

pytestmark = [pytest.mark.campaigns, pytest.mark.campaign_notes]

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
    notes.click(L.text("campaignNotes.backToOverview", tag="a"))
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


def test_a_link_to_a_page_that_is_not_there_creates_it(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    notes = _notes(driver, settings, campaign)
    notes.new_page()
    notes.fill(title="Session Two", body="Next stop: [[The Bell Tower]].")
    notes.save()
    waits.wait_for(driver, lambda d: notes.lists("The Bell Tower"))
    waits.clickable(driver, notes.row_link("The Bell Tower")).click()
    waits.wait_for(driver, lambda d: notes.backlinks() == ["Session Two"])
    assert notes.has_text(t("wiki.emptyPage"))


def test_the_editor_suggests_pages_to_link(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    target = add_page("Harbour Master", "Keeps the ledger.")
    add_page("Lighthouse")
    notes = _notes(driver, settings, campaign)
    notes.new_page()
    notes.fill(title="People", body="Ask ")
    notes.insert("insertLink", "Harb")
    body = driver.find_element(*WikiPage.BODY)
    options = (By.CSS_SELECTOR, f'{L.aria("wiki.linkSuggestions")[1]} [role="option"]')
    waits.wait_for(
        driver,
        lambda d: [waits.safe_text(o).strip() for o in d.find_elements(*options)]
        == ["Harbour Master"],
    )
    body.send_keys(Keys.ENTER)
    waits.gone(driver, options)
    assert body.get_attribute("value") == "Ask [[Harbour Master]]"
    notes.save()
    waits.clickable(driver, L.literal_text("Harbour Master", tag="p/a")).click()
    waits.wait_for(driver, lambda d: notes.selected_note() == target["id"])


def test_embedding_a_book_at_a_page_and_a_map(
    campaign: dict, member: dict, api: ApiClient, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    book = book_named(api, "Diver's Handbook")
    crypt = media_named(api, "maps", "Bell Tower.jpg")
    link(api, campaign, "book", book["id"])
    link(api, campaign, "map", crypt["id"])
    notes = _notes(driver, settings, campaign)
    notes.new_page()
    notes.fill(title="Handouts", body="Read this: ", visibility="group")
    notes.insert_embed("Diver's Handbook", page=2)
    notes.insert_embed("Bell Tower.jpg")
    notes.save()

    book_card = (By.CSS_SELECTOR, f'main a[href="/library/book/{book["id"]}?page=2"]')
    label = t("wiki.embedBookPage", title="Diver's Handbook", page=2)
    waits.wait_for(driver, lambda d: label in d.find_element(*book_card).text)
    page = notes.selected_note()

    # The table reads the same page, and the card opens the book where it says.
    as_user(member["username"], member["password"],
            landing=f"/campaigns/{campaign['id']}/notes?note={page}")
    waits.visible(driver, (By.CSS_SELECTOR, f'main a[href="/maps/{crypt["id"]}"]'))
    waits.clickable(driver, book_card).click()
    waits.url_contains(driver, f"/library/book/{book['id']}")
    waits.url_contains(driver, "page=2")


def test_subpages_nest_and_fold(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    add_page("Harbour District")
    notes = _notes(driver, settings, campaign)
    notes.new_page()
    notes.fill(title="The Old Quay", body="Slippery.")
    notes.set_parent("Harbour District")
    notes.save()
    waits.wait_for(driver, lambda d: notes.lists("The Old Quay"))
    fold = L.aria("a11y.campaignNotes.subpagesOf", tag="button", title="Harbour District")
    waits.clickable(driver, fold).click()
    waits.wait_for(driver, lambda d: not notes.lists("The Old Quay"))
    assert notes.lists("Harbour District")
    waits.clickable(driver, fold).click()
    waits.wait_for(driver, lambda d: notes.lists("The Old Quay"))


def test_deleting_several_pages_at_once(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    for title in ("Scrap one", "Scrap two", "Keeper"):
        add_page(title)
    notes = _notes(driver, settings, campaign)
    waits.wait_for(driver, lambda d: notes.lists("Keeper"))
    # The open page counts as selected, so the first is simply opened.
    notes.click(notes.row_link("Scrap one"))
    waits.visible(driver, L.literal_text("Scrap one", tag="h2"))
    # The app takes either modifier; Ctrl-click is a context menu on a Mac.
    ActionChains(driver).key_down(Keys.META).click(
        driver.find_element(*notes.row_link("Scrap two"))
    ).key_up(Keys.META).perform()
    waits.wait_for(driver, lambda d: notes.has_text(t("wiki.selectedCount", count=2)))
    notes.press("deleteSelected")
    dialog = headed_dialog("wiki-bulk-title")
    assert t("wiki.bulkDeleteLine", count=2) in waits.visible(driver, dialog).text
    notes.press("bulkConfirmDeleteOnly")
    waits.wait_for(driver, lambda d: not notes.lists("Scrap one"))
    assert not notes.lists("Scrap two")
    assert notes.lists("Keeper")


# --------------------------------------------------------------------------
# Not losing work
# --------------------------------------------------------------------------


def test_a_private_page_saves_itself(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = add_page("Prep", "Empty.", visibility="gm")
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "Empty." in notes.rendered_text())
    notes.edit()
    notes.fill(body="Three eels in the cistern.")
    waits.wait_for(
        driver, lambda d: notes.has_text(t("wiki.saveStatus.saved")),
        message="the private page never saved itself",
    )
    # Nobody pressed Save, and it is there all the same.
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "Three eels in the cistern." in notes.rendered_text())


def test_unsaved_changes_to_a_shared_page_are_offered_back(
    campaign: dict, add_page, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = add_page("Public Notice", "Harbour closed.")
    add_page("Elsewhere")
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "Harbour closed." in notes.rendered_text())
    notes.edit()
    notes.fill(body="Harbour open again.")
    waits.wait_for(driver, lambda d: notes.has_text(t("wiki.saveStatus.draft")))

    # Come back to the page: it still reads as it did, with the draft beside it.
    driver.get("about:blank")
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: notes.has_text(t("wiki.draft.thisPage")))
    assert "Harbour closed." in notes.rendered_text()
    notes.press("draft.review")
    assert notes.draft_text() == "Harbour open again."
    notes.press("draft.restore")
    waits.visible(driver, WikiPage.BODY)
    notes.save()
    waits.wait_for(driver, lambda d: "Harbour open again." in notes.rendered_text())
    assert not notes.has_text(t("wiki.draft.thisPage"))


def test_an_archived_campaigns_notes_can_still_be_read(
    campaign: dict, add_page, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    page = add_page("Epilogue", "They all drowned.")
    api.put(f"/campaigns/{campaign['id']}/archive", json={"archived": True})
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "They all drowned." in notes.rendered_text())
    # Taking a copy along is still possible; bringing pages in is not.
    assert notes.has(L.button("wiki.export"))
    assert not notes.has(L.button("wiki.import"))
    assert not notes.has(L.button("wiki.templates"))


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="an archived campaign's notes still offer New Page, Edit and Delete, which the "
    "server then refuses with a 409: can_edit/can_delete in backend/routers/campaigns/wiki.py "
    "leave out the campaign's lock, and WikiSidebarHeader never looks at it",
)
def test_an_archived_campaigns_notes_offer_no_changes(
    campaign: dict, add_page, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    page = add_page("Epilogue", "They all drowned.")
    api.put(f"/campaigns/{campaign['id']}/archive", json={"archived": True})
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "They all drowned." in notes.rendered_text())
    offered = [
        control
        for control in (L.button("wiki.newPage"), L.button("common.edit"), WikiPage.DELETE)
        if notes.has(control)
    ]
    assert not offered


# --------------------------------------------------------------------------
# Who reads what
# --------------------------------------------------------------------------


@pytest.fixture
def member(api: ApiClient, campaign: dict, temp_user: dict, settings: Settings) -> dict:
    """The temp player, invited to the campaign and having accepted."""
    join(api, settings, campaign, temp_user)
    return temp_user


@pytest.fixture
def second_gm(api: ApiClient, campaign: dict, temp_gm: dict, settings: Settings) -> dict:
    join(api, settings, campaign, temp_gm, role="gm")
    return temp_gm


def _notes_as(
    as_user, user: dict, campaign: dict, note: str, driver: WebDriver, settings: Settings
) -> WikiPage:
    as_user(user["username"], user["password"],
            landing=f"/campaigns/{campaign['id']}/notes?note={note}")
    notes = WikiPage(driver, settings)
    notes.wait_loaded()
    return notes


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


def test_two_gms_share_only_the_secrets_meant_for_both(
    campaign: dict, add_page, member: dict, second_gm: dict, as_admin: LoginPage, as_user,
    driver: WebDriver, settings: Settings,
) -> None:
    page = add_page("Villain", "The mayor is kind.\n\n||My eyes only.||\n\n||@gms The cultist.||")
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: notes.secrets() == ["My eyes only."])
    assert notes.secrets("wiki.gmsSecretHint") == ["The cultist."]

    notes = _notes_as(as_user, second_gm, campaign, page["id"], driver, settings)
    waits.wait_for(
        driver, lambda d: notes.secrets("wiki.gmsSecretHint") == ["The cultist."]
    )
    assert notes.secrets() == []
    assert "My eyes only." not in driver.page_source

    notes = _notes_as(as_user, member, campaign, page["id"], driver, settings)
    waits.wait_for(driver, lambda d: "The mayor is kind." in notes.rendered_text())
    # Not merely hidden from view: neither was sent.
    assert "The cultist." not in driver.page_source
    assert "My eyes only." not in driver.page_source


def test_the_editor_writes_both_kinds_of_secret(
    campaign: dict, second_gm: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    notes = _notes(driver, settings, campaign)
    notes.new_page()
    notes.fill(title="Cult", body="", visibility="group")
    notes.insert("insertGmsSecret", "The bell is hollow.")
    driver.find_element(*WikiPage.BODY).send_keys(Keys.END, Keys.ENTER, Keys.ENTER)
    notes.insert("insertOwnSecret", "So is the priest.")
    notes.press("preview")

    def marked(_: WebDriver) -> bool:
        return notes.secrets("wiki.gmsSecretHint") == ["The bell is hollow."] and (
            notes.secrets() == ["So is the priest."]
        )

    waits.wait_for(driver, marked, message="the preview never showed both secrets")
    notes.save()
    waits.gone(driver, WikiPage.BODY)
    waits.wait_for(driver, marked, message="the saved page never showed both secrets")


def test_showing_a_gm_page_to_the_table(
    campaign: dict, add_page, member: dict, as_admin: LoginPage, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    page = add_page("The Reveal", "It was the lighthouse keeper.", visibility="gm")
    notes = _notes_as(as_user, member, campaign, page["id"], driver, settings)
    waits.wait_for(driver, lambda d: notes.has_text(t("wiki.noPages")))
    assert not notes.has_text("lighthouse keeper")

    admin = {"username": settings.admin_username, "password": settings.admin_password}
    notes = _notes_as(as_user, admin, campaign, page["id"], driver, settings)
    notes.set_visibility("vis_group")

    notes = _notes_as(as_user, member, campaign, page["id"], driver, settings)
    waits.wait_for(driver, lambda d: "It was the lighthouse keeper." in notes.rendered_text())
    # A page for everyone is everyone's to write in, but its author's to close again.
    assert notes.can_edit()
    assert not notes.has(WikiPage.CHANGE_VISIBILITY)


def test_sharing_a_page_with_one_player_to_read_then_to_write(
    campaign: dict, add_page, member: dict, second_gm: dict, api: ApiClient,
    as_admin: LoginPage, as_user, driver: WebDriver, settings: Settings,
) -> None:
    page = add_page("Maren's Letter", "Come alone.", visibility="gm")
    admin = {"username": settings.admin_username, "password": settings.admin_password}
    notes = _notes(driver, settings, campaign, page["id"])
    notes.set_visibility("vis_members")
    waits.clickable(driver, notes.share_box("Read", member["username"])).click()

    def shares() -> tuple[list, list]:
        saved = api.get(f"/campaigns/{campaign['id']}/wiki/{page['id']}")
        return saved["shared_user_ids"], saved["shared_write_user_ids"]

    waits.wait_for(driver, lambda d: shares() == ([member["id"]], []))
    notes = _notes_as(as_user, member, campaign, page["id"], driver, settings)
    waits.wait_for(driver, lambda d: "Come alone." in notes.rendered_text())
    assert not notes.can_edit()

    # Write includes read, so the read box is ticked for them and locked.
    notes = _notes_as(as_user, admin, campaign, page["id"], driver, settings)
    waits.clickable(driver, WikiPage.CHANGE_VISIBILITY).click()
    waits.clickable(driver, notes.share_box("Write", member["username"])).click()
    waits.wait_for(driver, lambda d: shares() == ([member["id"]], [member["id"]]))
    assert not driver.find_element(*notes.share_box("Read", member["username"])).is_enabled()

    notes = _notes_as(as_user, member, campaign, page["id"], driver, settings)
    waits.wait_for(driver, lambda d: "Come alone." in notes.rendered_text())
    notes.edit()
    notes.fill(body="Bring a friend.")
    notes.save()
    waits.wait_for(driver, lambda d: "Bring a friend." in notes.rendered_text())

    # The other GM is not on the list, so for them there is no such page.
    notes = _notes_as(as_user, second_gm, campaign, page["id"], driver, settings)
    waits.wait_for(driver, lambda d: notes.has_text(t("wiki.noPages")))


def test_a_players_own_page_and_the_levels_they_are_offered(
    campaign: dict, member: dict, as_user, driver: WebDriver, settings: Settings
) -> None:
    as_user(member["username"], member["password"], landing=f"/campaigns/{campaign['id']}/notes")
    notes = WikiPage(driver, settings)
    notes.wait_loaded()
    notes.new_page()
    # Only a GM's secrets are kept, so a player is not offered one.
    assert not notes.has(L.button("wiki.insertSecret"))
    notes.fill(title="My theory", body="The tide is alive.")
    notes.save()
    waits.wait_for(driver, lambda d: "The tide is alive." in notes.rendered_text())
    assert notes.visibility_levels() == [
        t(f"wiki.{key}") for key in ("vis_self", "vis_me_and_gm", "vis_group", "vis_members")
    ]
    page = notes.selected_note()

    admin = {"username": settings.admin_username, "password": settings.admin_password}
    notes = _notes_as(as_user, admin, campaign, page, driver, settings)
    waits.wait_for(driver, lambda d: notes.has_text(t("wiki.noPages")))
    notes = _notes_as(as_user, member, campaign, page, driver, settings)
    notes.set_visibility("vis_me_and_gm")
    notes = _notes_as(as_user, admin, campaign, page, driver, settings)
    waits.wait_for(driver, lambda d: "The tide is alive." in notes.rendered_text())
    assert notes.has_text(t("wiki.byAuthor", name=member["username"]))


def test_hiding_a_page_is_only_for_oneself(
    campaign: dict, add_page, member: dict, as_user, driver: WebDriver, settings: Settings
) -> None:
    add_page("House rules")
    add_page("Recap")
    as_user(member["username"], member["password"], landing=f"/campaigns/{campaign['id']}/notes")
    notes = WikiPage(driver, settings)
    notes.wait_loaded()
    waits.wait_for(driver, lambda d: notes.lists("House rules"))
    notes.hide("House rules")
    waits.wait_for(driver, lambda d: not notes.lists("House rules"))
    driver.refresh()
    notes.wait_loaded()
    waits.wait_for(driver, lambda d: notes.lists("Recap"))
    assert not notes.lists("House rules")

    notes.filter("filterHidden")
    waits.wait_for(driver, lambda d: notes.lists("House rules"))
    notes.hide("House rules", on=False)
    notes.filter("filterHidden")
    waits.wait_for(driver, lambda d: notes.lists("House rules") and notes.lists("Recap"))
    # None of these are the player's own.
    notes.filter("filterMine")
    waits.wait_for(driver, lambda d: not notes.lists("Recap"))

    admin = {"username": settings.admin_username, "password": settings.admin_password}
    as_user(admin["username"], admin["password"], landing=f"/campaigns/{campaign['id']}/notes")
    notes.wait_loaded()
    waits.wait_for(driver, lambda d: notes.lists("House rules"))
