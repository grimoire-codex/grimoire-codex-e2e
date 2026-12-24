"""Pages coming into and out of a campaign's wiki, and coming back.

Covers exporting as a folder of Markdown, one file and a JSON bundle, and
importing the first and last elsewhere with their nesting, a picked folder and
a file that is none of those, what a player's export leaves out; note
templates from the community, written by hand, uploaded and exported; a page's
history, comparing and restoring a version; and the trash.
"""
from __future__ import annotations

import json
import pathlib
import zipfile
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import add_page, join, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import accept_confirm
from grimoire_e2e.pages.wiki import ImportDialog, TemplatesDialog, TrashDialog, WikiPage
from grimoire_e2e.server import GrimoireServer

pytestmark = [pytest.mark.campaigns, pytest.mark.campaign_notes]


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "wiki") as created:
        yield created


@pytest.fixture
def wiki(api: ApiClient, campaign: dict) -> dict:
    """A small wiki: a page, one nested under it, and one for the GM alone."""
    harbour = add_page(api, campaign, "Harbour", "Salt and rope. ||The bell is hollow.||")
    add_page(api, campaign, "Old Quay", "Slippery.", parent_id=harbour["id"])
    add_page(api, campaign, "Ambush", "Three eels.", visibility="gm")
    return campaign


def _notes(
    driver: WebDriver, settings: Settings, campaign: dict, note: str = None
) -> WikiPage:
    page = WikiPage(driver, settings).open_notes(campaign["id"], note)
    page.wait_loaded()
    return page


def _import(notes: WikiPage) -> ImportDialog:
    notes.footer("import")
    return ImportDialog(notes.driver)


def _pages(api: ApiClient, campaign: dict) -> dict[str, dict]:
    return {p["title"]: p for p in api.get(f"/campaigns/{campaign['id']}/wiki")}


# --------------------------------------------------------------------------
# Export and import
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("export", "pattern"), [("exportMd", "*.zip"), ("exportJson", "*.json")]
)
def test_a_wiki_moves_to_another_campaign(
    export: str, pattern: str, wiki: dict, api: ApiClient, as_admin: LoginPage,
    driver: WebDriver, settings: Settings, tmp_path: pathlib.Path,
) -> None:
    allow_downloads(driver, tmp_path)
    _notes(driver, settings, wiki).export(export)
    bundle = downloaded(driver, tmp_path, pattern)

    with temporary_campaign(api, "wiki copy") as target:
        notes = _notes(driver, settings, target)
        dialog = _import(notes)
        dialog.give(str(bundle))
        waits.wait_for(driver, lambda d: t("wiki.imported", count=3) in dialog.text())
        dialog.close()
        waits.wait_for(driver, lambda d: notes.lists("Harbour"))
        # Nested as it was, and still nobody's business but the GM's.
        fold = L.aria("a11y.campaignNotes.subpagesOf", tag="button", title="Harbour")
        assert notes.has(fold)
        pages = _pages(api, target)
        assert pages["Old Quay"]["parent_id"] == pages["Harbour"]["id"]
        assert pages["Ambush"]["visibility"] == "gm"
        notes.click(notes.row_link("Harbour"))
        waits.wait_for(driver, lambda d: notes.secrets() == ["The bell is hollow."])


def test_one_file_holds_every_page(
    wiki: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    allow_downloads(driver, tmp_path)
    _notes(driver, settings, wiki).export("exportMdFile")
    text = downloaded(driver, tmp_path, "*.md").read_text(encoding="utf-8")
    for expected in ("Harbour", "Salt and rope.", "Old Quay", "Slippery.", "Three eels."):
        assert expected in text


def test_a_players_export_has_no_secrets(
    wiki: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    join(api, settings, wiki, temp_user)
    as_user(temp_user["username"], temp_user["password"], landing=f"/campaigns/{wiki['id']}/notes")
    notes = WikiPage(driver, settings)
    notes.wait_loaded()
    waits.wait_for(driver, lambda d: notes.lists("Harbour"))
    # Bringing pages in, and the templates, are the GM's.
    assert not notes.has(L.button("wiki.import"))
    assert not notes.has(L.button("wiki.templates"))

    allow_downloads(driver, tmp_path)
    notes.export("exportJson")
    exported = downloaded(driver, tmp_path, "*.json").read_text(encoding="utf-8")
    assert "Salt and rope." in exported
    assert "hollow" not in exported
    assert "eels" not in exported


def test_importing_a_folder(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    vault = tmp_path / "vault"
    (vault / "People").mkdir(parents=True)
    (vault / "Welcome.md").write_text("Start here.", encoding="utf-8")
    (vault / "People" / "Maren.md").write_text("A *diver*.", encoding="utf-8")
    notes = _notes(driver, settings, campaign)
    dialog = _import(notes)
    dialog.give(str(vault), folder=True)
    waits.wait_for(
        driver, lambda d: d.find_elements(*ImportDialog.ROOT)
        and t("wiki.importing") not in dialog.text()
        and "Imported" in dialog.text(),
    )
    dialog.close()
    waits.wait_for(driver, lambda d: notes.lists("Maren"))
    # The folder became the page they sit under.
    pages = _pages(api, campaign)
    assert pages["Maren"]["parent_id"] == pages["People"]["id"]
    notes.click(notes.row_link("Maren"))
    waits.wait_for(driver, lambda d: "A diver." in notes.rendered_text())


def test_a_file_that_is_no_wiki_is_refused(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    wrong = tmp_path / "shopping.json"
    wrong.write_text(json.dumps({"shopping": ["rope"]}), encoding="utf-8")
    notes = _notes(driver, settings, campaign)
    dialog = _import(notes)
    dialog.give(str(wrong))
    assert dialog.error()
    dialog.close()
    assert notes.has_text(t("wiki.noPages"))


# --------------------------------------------------------------------------
# Templates
# --------------------------------------------------------------------------


def test_starting_a_page_from_a_community_template(
    campaign: dict, managed_server: GrimoireServer, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    notes = _notes(driver, settings, campaign)
    notes.footer("templates")
    dialog = TemplatesDialog(driver)
    waits.wait_for(driver, lambda d: t("wiki.templatesNone") in dialog.text())
    dialog.show("browse")
    folder = waits.clickable(
        driver, (By.XPATH, "//*[@id='wiki-templates-panel']//h3/button[span[.='Harbour']]")
    )
    folder.click()
    for name in ("Tavern", "Wreck"):
        dialog.press("wiki.templateDownload", name)
        waits.visible(driver, dialog.control("wiki.templateDownloadAgain", name))

    dialog.show("mine")
    waits.wait_for(driver, lambda d: "LOCATIONS" in dialog.text().upper())
    dialog.use("Tavern")
    # The page is only filled in; it is written when it is saved.
    title = waits.visible(driver, WikiPage.TITLE)
    assert title.get_attribute("value") == "Tavern"
    assert "## Rumours" in driver.find_element(*WikiPage.BODY).get_attribute("value")
    notes.fill(title="The Crooked Lantern")
    notes.save()
    waits.wait_for(driver, lambda d: notes.lists("The Crooked Lantern"))
    assert waits.visible(driver, (By.CSS_SELECTOR, "main table"))

    # A template can say who its pages are for.
    notes.footer("templates")
    TemplatesDialog(driver).use("Wreck")
    waits.visible(driver, WikiPage.TITLE)
    chosen = driver.find_element(*WikiPage.VISIBILITY).get_attribute("value")
    assert chosen == "gm"


def test_writing_a_template_changing_it_and_deleting_it(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    notes = _notes(driver, settings, campaign)
    notes.footer("templates")
    dialog = TemplatesDialog(driver)
    dialog.show("create")
    dialog.submit("wiki.templateCreate")
    assert dialog.error() == t("wiki.templateNameRequired")

    dialog.fill("templateName", "Crew member")
    dialog.fill("templateBody", "**Owes:** nothing")
    dialog.submit("wiki.templateCreate")
    waits.visible(driver, dialog.control("common.edit", "Crew member"))
    dialog.press("common.edit", "Crew member")
    waits.wait_for(
        driver,
        lambda d: "nothing" in d.find_element(
            By.CSS_SELECTOR, "#wiki-templates-panel textarea"
        ).get_attribute("value"),
    )
    dialog.fill("templateBody", "**Owes:** twelve marks")
    dialog.submit("common.save")
    waits.visible(driver, dialog.control("common.edit", "Crew member"))

    dialog.use("Crew member")
    waits.wait_for(
        driver,
        lambda d: "twelve marks" in d.find_element(*WikiPage.BODY).get_attribute("value"),
    )
    notes.save()
    waits.wait_for(driver, lambda d: "Owes: twelve marks" in notes.rendered_text())

    # Deleting the template leaves the pages made from it.
    notes.footer("templates")
    dialog = TemplatesDialog(driver)
    dialog.press("common.delete", "Crew member")
    accept_confirm(driver, contains="Crew member")
    waits.wait_for(driver, lambda d: t("wiki.templatesNone") in dialog.text())
    dialog.driver.find_element(*TemplatesDialog.ROOT).find_element(
        *L.aria("common.close")
    ).click()
    assert notes.lists("Crew member")


def test_a_template_goes_out_as_a_folder_and_comes_in_as_a_file(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    source = tmp_path / "ship.md"
    source.write_text("---\ntitle: New Ship\n---\n\n**Draught:**\n", encoding="utf-8")
    notes = _notes(driver, settings, campaign)
    notes.footer("templates")
    dialog = TemplatesDialog(driver)
    waits.present(driver, TemplatesDialog.UPLOAD).send_keys(str(source))
    export = (
        By.CSS_SELECTOR,
        f'#wiki-templates-panel button[title={L.css_string(t("wiki.templateExport"))}]',
    )
    allow_downloads(driver, tmp_path)
    waits.clickable(driver, export).click()
    bundle = downloaded(driver, tmp_path, "*.zip")
    with zipfile.ZipFile(bundle) as files:
        body = next(n for n in files.namelist() if n.endswith(".md"))
        assert "**Draught:**" in files.read(body).decode()
        assert any(n.endswith(".yml") for n in files.namelist())
    assert t("wiki.templatesNone") not in dialog.text()


# --------------------------------------------------------------------------
# History and trash
# --------------------------------------------------------------------------


def test_comparing_and_restoring_an_earlier_version(
    campaign: dict, temp_user: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver,
    settings: Settings,
) -> None:
    player = join(api, settings, campaign, temp_user)
    page = add_page(
        api, campaign, "Harbour Rules", "No swimming.\n\nNo singing.", "members",
        shared_write_user_ids=[temp_user["id"]],
    )
    # One person's edits run together for ten minutes; another's are a version.
    player.patch(
        f"/campaigns/{campaign['id']}/wiki/{page['id']}",
        json={"body": "No swimming.\n\nSinging is fine."},
    )
    notes = _notes(driver, settings, campaign, page["id"])
    waits.wait_for(driver, lambda d: "Singing is fine." in notes.rendered_text())
    history = notes.open_history()
    versions = history.versions()
    assert len(versions) == 2
    assert temp_user["username"] in versions[0] and t("wiki.history.current") in versions[0]
    assert settings.admin_username in versions[1]

    history.choose(1)
    diff = [line.strip() for line in waits.visible(driver, history.DIFF).text.splitlines()]
    assert "− No singing." in diff and "+ Singing is fine." in diff
    history.press("text")
    waits.wait_for(driver, lambda d: "No singing." in history.text())
    history.press("restore")
    accept_confirm(driver)
    waits.gone(driver, history.ROOT)
    waits.wait_for(driver, lambda d: "No singing." in notes.rendered_text())
    driver.refresh()
    notes.wait_loaded()
    waits.wait_for(driver, lambda d: "No singing." in notes.rendered_text())


def test_bringing_a_page_back_from_the_trash_or_not(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    for title in ("Lost Chart", "Bad Idea"):
        page = add_page(api, campaign, title, f"About the {title}.")
        api.delete(f"/campaigns/{campaign['id']}/wiki/{page['id']}")
    notes = _notes(driver, settings, campaign)
    notes.footer("trash.open")
    trash = TrashDialog(driver)
    waits.wait_for(driver, lambda d: "Lost Chart" in trash.text())
    trash.press("purge", "Bad Idea")
    accept_confirm(driver, contains="Bad Idea")
    waits.gone(driver, trash.button("purge", "Bad Idea"))
    # Bringing one back opens it.
    trash.press("restore", "Lost Chart")
    waits.gone(driver, TrashDialog.ROOT)
    waits.wait_for(driver, lambda d: "About the Lost Chart." in notes.rendered_text())
    assert notes.lists("Lost Chart") and not notes.lists("Bad Idea")
    notes.footer("trash.open")
    trash = TrashDialog(driver)
    waits.wait_for(driver, lambda d: t("wiki.trash.empty") in trash.text())


def test_a_player_restores_only_what_was_theirs(
    campaign: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    player = join(api, settings, campaign, temp_user)
    for client, title, visibility in (
        (api, "The Notice", "group"), (api, "Ambush", "gm"), (player, "My Page", "group"),
    ):
        page = add_page(client, campaign, title, visibility=visibility)
        client.delete(f"/campaigns/{campaign['id']}/wiki/{page['id']}")
    as_user(temp_user["username"], temp_user["password"],
            landing=f"/campaigns/{campaign['id']}/notes")
    notes = WikiPage(driver, settings)
    notes.wait_loaded()
    notes.footer("trash.open")
    trash = TrashDialog(driver)
    waits.visible(driver, trash.button("restore", "My Page"))
    # What they could read is listed, and not theirs to bring back.
    assert "The Notice" in trash.text()
    assert not notes.has(trash.button("restore", "The Notice"))
    assert not notes.has(trash.button("purge", "The Notice"))
    assert "Ambush" not in trash.text()
