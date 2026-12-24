"""Filling in a character sheet (/characters/:id).

Mostly on the mock catalogue's Tidewrack Diver, which has a field of every kind:
text, numbers, a tick, a choice, a list of rows, picks from a content catalogue
and calculated values. Covers saving as you type and what is there after a
reload; limits; warnings; setting a calculated value by hand and handing it
back; rows; picking, filtering, searching, reading and removing content, and
making your own; the All values window; and exporting.

A second sheet, pasted in by the fixture, draws itself: tabs, boxes to tick,
tiers, plus and minus buttons, buttons that change several values, a window that
asks a question, a field that only shows when it matters, an automatic value,
blocks to reorder and a picture. The character's own art, how it is framed and
the public link to it are here too.
"""
from __future__ import annotations

import json
import pathlib
from typing import Any, Iterator

import pytest
from PIL import Image
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import installed_sheet
from grimoire_e2e.character_setup import add_character, clear_characters, content_pack, values
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import accept_confirm, dismiss_confirm, headed_dialog
from grimoire_e2e.pages.characters import (
    CharacterSheetPage,
    ContentBrowser,
    PortraitDialog,
    PromptDialog,
)
from grimoire_e2e.session import clear_session

pytestmark = pytest.mark.characters

DRAWN = """\
id: e2e-drawn
name: Drawn Diver
version: 1.0.0
system: Tidewrack
name_field: name
content_types:
  oath:
    label: Oath
    label_plural: Oaths
    fields:
      name: {type: text, label: Name}
      speaks: {type: multiselect, label: Speaks, options: [Gull, Eel, Bell]}
fields:
  name: {type: text, label: Name}
  level: {type: number, label: Level, min: 1, max: 4, default: 1}
  vigour: {type: number, label: Vigour, default_from: "10 + level"}
  air_used: {type: number, label: Air used, min: 0, default: 0}
  trained: {type: multiselect, label: Trained, options: [Swim, Haul, Mend]}
  expert: {type: multiselect, label: Expert, options: [Swim, Haul, Mend]}
  tongues: {type: multiselect, label: Tongues, options: [Gull, Eel, Bell]}
  squire: {type: text, label: Squire, visible_if: "level >= 3"}
  sworn:
    type: content_ref
    label: Sworn
    content_type: oath
    on_pick:
      - {grant: tongues, from: speaks}
      - {prompt: advance}
  order: {type: text, label: Order}
  sketch: {type: image, label: Sketch}
computed:
  air_max: {formula: "level + 2", label: Air}
actions:
  - name: rest
    label: Rest
    confirm: Rest until dawn?
    steps:
      - {set: air_used, to: "0"}
  - name: level_up
    label: Level up
    steps:
      - {set: level, to: "level + 1"}
      - {prompt: advance}
prompts:
  advance:
    label: Advance
    steps:
      - {key: tongue, type: choose, target: tongues, count: 1, label: New tongue}
    apply:
      - {add: tongues, values: "answer.tongue"}
"""

DRAWN_LAYOUT = """\
<g-tabs>
  <g-tab title="Body">
    <g-field name="level" stepper="reset"/>
    <g-field name="vigour"/>
    <g-field name="squire"/>
    <p>Air <g-pips count="air_max" value="air_used" label="Air"/></p>
    <p>Swimming <g-tier value="Swim" fields="trained expert" labels="-|T|E"
      titles="Untrained|Trained|Expert" label="Swimming"/></p>
    <g-action name="rest"/>
    <g-action name="level_up"/>
  </g-tab>
  <g-tab title="Mind">
    <g-field name="sworn"/>
    <g-field name="tongues"/>
    <g-field name="sketch"/>
    <g-order field="order">
      <g-order-item key="oath"><p>An oath</p></g-order-item>
      <g-order-item key="debt"><p>A debt</p></g-order-item>
    </g-order>
  </g-tab>
</g-tabs>
"""


@pytest.fixture
def diver(api: ApiClient, destructive: None) -> Iterator[str]:
    with installed_sheet(api, "diver") as schema:
        yield schema
        clear_characters(api)


@pytest.fixture
def pack(api: ApiClient, destructive: None) -> Iterator[None]:
    with content_pack(api):
        yield


@pytest.fixture
def character(api: ApiClient, diver: str) -> dict:
    return add_character(api, diver)


@pytest.fixture
def sheet(
    character: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> CharacterSheetPage:
    """A new diver's sheet, open."""
    return CharacterSheetPage(driver, settings).open_character(character["id"])


@pytest.fixture
def drawn_character(api: ApiClient, destructive: None) -> Iterator[dict]:
    schema = api.post("/characters/schemas", json={"text": DRAWN, "layout": DRAWN_LAYOUT})
    yield add_character(api, schema["schema_id"])
    clear_characters(api)
    api.delete(f"/characters/schemas/{schema['schema_id']}")


@pytest.fixture
def drawn(
    drawn_character: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> CharacterSheetPage:
    return CharacterSheetPage(driver, settings).open_character(drawn_character["id"])


@pytest.fixture
def picture(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "art.png"
    Image.new("RGB", (120, 240), "teal").save(path)
    return path


def _wait_saved(sheet: CharacterSheetPage, api: ApiClient, **expected: Any) -> None:
    """Wait for edits to be saved: the sheet saves a moment after typing stops.

    "Saved" on the page stays up from one save to the next, so the server is
    asked which values it has. The page's own word is what the tests check,
    after a reload.
    """
    character = {"id": sheet.character_id()}

    def landed(driver) -> bool:
        saved = values(api, character)
        return all(saved.get(name) == value for name, value in expected.items())

    waits.wait_for(sheet.driver, landed, message=f"never saved: {expected}")


# --------------------------------------------------------------------------
# Fields
# --------------------------------------------------------------------------


def test_what_is_filled_in_is_still_there_after_a_reload(
    sheet: CharacterSheetPage, api: ApiClient
) -> None:
    assert (sheet.value("Depth"), sheet.value("Breath")) == ("1", "10")
    assert not sheet.ticked("Tethered")
    sheet.select("Suit", "Brass")
    sheet.tick("Tethered")
    sheet.fill("Depth", "4")
    sheet.fill("Notes", "Owes the bellwright.\nTwice.")
    sheet.wait_saved()
    _wait_saved(sheet, api, notes="Owes the bellwright.\nTwice.", depth=4)

    sheet.reload()
    assert sheet.value("Suit") == "Brass"
    assert sheet.ticked("Tethered")
    assert sheet.value("Depth") == "4"
    assert sheet.value("Notes") == "Owes the bellwright.\nTwice."


def test_renaming_from_the_header_and_from_the_sheet(
    sheet: CharacterSheetPage, character: dict, driver: WebDriver, api: ApiClient
) -> None:
    """The header's name is saved when the box is left. It and the sheet's own are one name."""
    sheet.rename("Ama of the Bell")
    _wait_saved(sheet, api, hero_name="Ama of the Bell")
    sheet.reload()
    assert sheet.name() == "Ama of the Bell"
    assert sheet.value("Name") == "Ama of the Bell"

    sheet.fill("Name", "Ama Twice-Drowned")
    waits.wait_for(
        driver, lambda d: sheet.name() == "Ama Twice-Drowned",
        message="the header never followed the sheet's name field",
    )
    _wait_saved(sheet, api, hero_name="Ama Twice-Drowned")
    assert api.get(f"/characters/{character['id']}")["name"] == "Ama Twice-Drowned"


@pytest.mark.xfail(
    strict=True,
    reason="after a rename in the header, the sheet's own name field shows the old name until "
    "the page is reloaded (useCharacterData.ts rename keeps the values it had)",
)
def test_the_sheets_own_name_follows_the_header_at_once(
    sheet: CharacterSheetPage, api: ApiClient
) -> None:
    sheet.rename("Ama of the Bell")
    _wait_saved(sheet, api, hero_name="Ama of the Bell")
    waits.wait_for(sheet.driver, lambda d: sheet.value("Name") == "Ama of the Bell", timeout=5)


def test_calculated_values_and_warnings_follow_the_numbers(sheet: CharacterSheetPage) -> None:
    sheet.wait_computed("Pressure", "2")
    assert sheet.warnings() == []
    sheet.fill("Depth", "6")
    sheet.wait_computed("Pressure", "12")
    waits.wait_for(sheet.driver, lambda d: sheet.warnings() == ["Too deep for this breath."])
    sheet.fill("Breath", "12")
    waits.wait_for(sheet.driver, lambda d: sheet.warnings() == [])


def test_a_number_past_its_limit_is_brought_back(
    sheet: CharacterSheetPage, api: ApiClient
) -> None:
    """Depth stops at 20."""
    sheet.fill("Depth", "95")
    sheet.box("Depth").send_keys(Keys.TAB)
    waits.wait_for(sheet.driver, lambda d: values(api, {"id": sheet.character_id()})["depth"] != 1)
    sheet.reload()
    assert sheet.value("Depth") == "20"
    assert sheet.computed("Pressure") == "40"


def test_setting_a_calculated_value_by_hand_and_handing_it_back(
    sheet: CharacterSheetPage, api: ApiClient
) -> None:
    sheet.override("Pressure", "9")
    changed = L.aria("characters.overriddenValue", tag="button", label="Pressure", value="9")
    sheet.find(changed)
    _wait_saved(sheet, api, _overrides={"pressure": 9})
    sheet.reload()
    # It stays put, whatever it would have been worked out from.
    sheet.fill("Depth", "7")
    sheet.wait_saved()
    sheet.find(changed)

    sheet.click(L.aria("characters.resetOverride", tag="button", label="Pressure"))
    sheet.wait_computed("Pressure", "14")


def test_rows_are_added_totalled_moved_and_removed(
    sheet: CharacterSheetPage, api: ApiClient
) -> None:
    assert sheet.has_text(t("characters.listEmpty"))
    sheet.add_row("Add salvage")
    # A new row starts with the column's default.
    assert sheet.rows() == [["", "1"]]
    sheet.fill_row(0, "Ship's bell", "12")
    sheet.add_row("Add salvage")
    sheet.fill_row(1, "Spyglass", "2")
    sheet.wait_computed("Load", "14")

    sheet.row_button("characters.moveRowUp", 1).click()
    assert sheet.rows() == [["Spyglass", "2"], ["Ship's bell", "12"]]
    _wait_saved(
        sheet, api,
        salvage=[{"name": "Spyglass", "weight": 2}, {"name": "Ship's bell", "weight": 12}],
    )
    sheet.reload()
    assert sheet.rows() == [["Spyglass", "2"], ["Ship's bell", "12"]]

    sheet.row_button("characters.removeRow", 1).click()
    assert sheet.rows() == [["Spyglass", "2"]]
    sheet.wait_computed("Load", "2")


def test_all_values_searches_and_sets(sheet: CharacterSheetPage, api: ApiClient) -> None:
    dialog = sheet.all_values()
    dialog.search("no such value")
    dialog.wait_for_text(t("characters.noValuesMatch"))
    dialog.search("breath")
    waits.wait_for(
        sheet.driver,
        # Labels are drawn in capitals.
        lambda d: [x.text.casefold() for x in dialog.root.find_elements(By.TAG_NAME, "label")]
        == ["breath"],
        message="the search never narrowed to Breath",
    )
    box = dialog.find((By.CSS_SELECTOR, ".gc-field input"))
    box.send_keys(Keys.END, Keys.BACKSPACE, Keys.BACKSPACE, "17")
    dialog.close()
    assert sheet.value("Breath") == "17"
    _wait_saved(sheet, api, breath=17)


# --------------------------------------------------------------------------
# Content
# --------------------------------------------------------------------------


def test_picking_an_entry_from_the_catalogue(
    pack: None, sheet: CharacterSheetPage, driver: WebDriver
) -> None:
    sheet.choose_entry("Calling")
    browser = ContentBrowser(driver, "Callings")
    browser.wait_names(["Bellwright", "Eel Singer", "Lamp Warden"])
    browser.facet("berth", "Fore")
    browser.wait_names(["Bellwright", "Lamp Warden"])
    browser.search("light")
    # "Carries the last light down": the description is searched too.
    browser.wait_names(["Lamp Warden"])
    browser.show("Lamp Warden")
    browser.wait_for_text("Carries the last light down.")
    browser.add("Lamp Warden")
    waits.gone(driver, browser.ROOT)
    waits.wait_for(driver, lambda d: sheet.chosen("Calling") == "Lamp Warden")
    sheet.wait_saved()

    sheet.reload()
    assert sheet.chosen("Calling") == "Lamp Warden"
    sheet.click(L.aria("characters.clearChoice", tag="button"))
    waits.wait_for(driver, lambda d: sheet.chosen("Calling") == "—")


def test_a_list_of_picks_and_one_of_your_own(
    pack: None, sheet: CharacterSheetPage, driver: WebDriver, api: ApiClient
) -> None:
    sheet.browse_content()
    browser = ContentBrowser(driver, "Knacks")
    browser.search("nothing like it")
    browser.wait_for_text(t("characters.noEntries"))
    browser.find(browser.SEARCH).send_keys(*[Keys.BACKSPACE] * 15)
    browser.wait_names(["Slow Heart", "Wreck Sense"])
    # Stays open, to pick several.
    browser.add("Wreck Sense")
    waits.wait_for(driver, lambda d: browser.added("Wreck Sense"))
    assert not browser.added("Slow Heart")
    browser.add("Slow Heart")
    waits.wait_for(driver, lambda d: browser.added("Slow Heart"))
    browser.close()
    sheet.wait_content(["Wreck Sense", "Slow Heart"])

    sheet.click(sheet.entry_toggle("Slow Heart"))
    waits.wait_for(driver, lambda d: sheet.has_text("Spend half as much breath."))
    sheet.click(sheet.entry_toggle("Slow Heart", shown=True))
    waits.wait_for(driver, lambda d: not sheet.has_text("Spend half as much breath."))

    sheet.click(L.button("characters.addCustom"))
    # Its own fields open under the list, and "Name" is also a field above it.
    names = driver.find_elements(By.XPATH, "//main//label[@for][normalize-space(.)='Name']")
    driver.find_element(By.ID, names[-1].get_attribute("for")).send_keys("Barnacle Skin")
    sheet.wait_content(["Wreck Sense", "Slow Heart", "Barnacle Skin"])
    sheet.row_button("characters.removeEntry", 0).click()
    sheet.wait_content(["Slow Heart", "Barnacle Skin"])
    waits.wait_for(
        driver,
        lambda d: [k.get("name") for k in values(api, {"id": sheet.character_id()})["knacks"]]
        == [None, "Barnacle Skin"],
        message="the list was never saved",
    )
    sheet.reload()
    sheet.wait_content(["Slow Heart", "Barnacle Skin"])


def test_a_pick_whose_pack_is_gone_is_kept_and_says_so(
    character: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    with content_pack(api):
        api.put(
            f"/characters/{character['id']}",
            json={"data": {"knacks": [{"_ref": _ref_of(api, "knack", "Slow Heart")}]}},
        )
        sheet = CharacterSheetPage(driver, settings).open_character(character["id"])
        sheet.wait_content(["Slow Heart"])
        assert not sheet.has_text(t("characters.entryMissing"))
    sheet.reload()
    waits.wait_for(driver, lambda d: sheet.has_text(t("characters.entryMissing")))
    assert len(sheet.content_names()) == 1


def _ref_of(api: ApiClient, content_type: str, name: str) -> str:
    schema = api.get("/characters/schemas")["schemas"][0]["schema_id"]
    entries = api.get(f"/content/{schema}/{content_type}")["entries"]
    return next(e["entry_id"] for e in entries if e["name"] == name)


# --------------------------------------------------------------------------
# A sheet that draws itself
# --------------------------------------------------------------------------


def test_tabs_and_a_field_that_only_shows_when_it_matters(drawn: CharacterSheetPage) -> None:
    assert drawn.tab("Body").get_attribute("aria-selected") == "true"
    assert not drawn.has_field("Squire")
    drawn.fill("Level", "3")
    drawn.fill("Squire", "Pip")

    drawn.tab("Mind").click()
    waits.wait_for(drawn.driver, lambda d: drawn.has_text("An oath"))
    assert not drawn.has_field("Squire")
    drawn.tab("Body").click()
    assert drawn.value("Squire") == "Pip"
    drawn.fill("Level", "1")
    waits.wait_for(drawn.driver, lambda d: not drawn.has_field("Squire"))


def test_plus_and_minus_stop_at_the_limits(drawn: CharacterSheetPage) -> None:
    more = L.aria("characters.stepper.increase", tag="button", label="Level")
    less = L.aria("characters.stepper.decrease", tag="button", label="Level")
    assert drawn.find(less).get_attribute("aria-disabled") == "true"
    for expected in ("2", "3", "4"):
        drawn.click(more)
        waits.wait_for(drawn.driver, lambda d: drawn.value("Level") == expected)
    assert drawn.find(more).get_attribute("aria-disabled") == "true"
    drawn.click(L.aria("characters.stepper.reset", tag="button", label="Level"))
    waits.wait_for(drawn.driver, lambda d: drawn.value("Level") == "1")


def test_an_automatic_value_until_it_is_typed_over(
    drawn: CharacterSheetPage, api: ApiClient
) -> None:
    assert drawn.value("Vigour") == "11"
    drawn.fill("Level", "2")
    waits.wait_for(drawn.driver, lambda d: drawn.value("Vigour") == "12")
    drawn.fill("Vigour", "20")
    _wait_saved(drawn, api, vigour=20)
    drawn.reload()
    assert drawn.value("Vigour") == "20"
    drawn.click(L.aria("characters.resetToAuto", tag="button"))
    waits.wait_for(drawn.driver, lambda d: drawn.value("Vigour") == "12")


def test_boxes_to_tick_and_a_button_that_clears_them(
    drawn: CharacterSheetPage, driver: WebDriver, api: ApiClient
) -> None:
    # As many as the sheet works out: level + 2.
    assert drawn.pips("Air") == [False] * 3
    # Ticking one uses everything up to it.
    drawn.tick_pip("Air", 2)
    waits.wait_for(driver, lambda d: drawn.pips("Air") == [True, True, False])
    _wait_saved(drawn, api, air_used=2)
    drawn.reload()
    assert drawn.pips("Air") == [True, True, False]

    drawn.action("Rest")
    dismiss_confirm(driver)
    assert drawn.pips("Air") == [True, True, False]
    drawn.action("Rest")
    accept_confirm(driver, contains="Rest until dawn?")
    waits.wait_for(driver, lambda d: drawn.pips("Air") == [False] * 3)


def test_a_tier_climbs_a_ladder_of_lists(drawn: CharacterSheetPage, api: ApiClient) -> None:
    assert drawn.tier("Swimming").first_selected_option.text == "Untrained"
    drawn.tier("Swimming").select_by_visible_text("Expert")
    _wait_saved(drawn, api, trained=["Swim"], expert=["Swim"])
    drawn.reload()
    assert drawn.tier("Swimming").first_selected_option.text == "Expert"
    drawn.tier("Swimming").select_by_visible_text("Trained")
    _wait_saved(drawn, api, trained=["Swim"], expert=[])


def test_a_button_that_asks_a_question(
    drawn: CharacterSheetPage, driver: WebDriver, api: ApiClient
) -> None:
    drawn.action("Level up")
    asked = PromptDialog(driver, "Advance")
    asked.press(asked.LATER)
    waits.gone(driver, asked.ROOT)
    assert drawn.value("Level") == "2"

    drawn.action("Level up")
    asked = PromptDialog(driver, "Advance")
    asked.choose("Eel")
    asked.press(asked.CONFIRM)
    waits.gone(driver, asked.ROOT)
    assert drawn.value("Level") == "3"
    drawn.tab("Mind").click()
    waits.wait_for(driver, lambda d: drawn.ticked("Eel"))
    assert not drawn.ticked("Gull")
    _wait_saved(drawn, api, level=3, tongues=["Eel"])


@pytest.fixture
def iron_oath(api: ApiClient, drawn_character: dict) -> Iterator[None]:
    """An oath to swear on the drawn sheet, made for everyone on the server."""
    ruleset = api.post("/rulesets", json={"schema_id": "e2e-drawn", "name": "e2e oaths"})
    api.post(
        f"/rulesets/{ruleset['id']}/entries",
        json={"content_type": "oath", "data": {"name": "Iron Oath", "speaks": ["Bell"]}},
    )
    yield
    api.delete(f"/rulesets/{ruleset['id']}")


def test_what_a_pick_brings_and_a_question_kept_for_later(
    iron_oath: None, drawn: CharacterSheetPage, driver: WebDriver, api: ApiClient
) -> None:
    drawn.tab("Mind").click()
    drawn.choose_entry("Sworn")
    ContentBrowser(driver, "Oaths").add("Iron Oath")
    asked = PromptDialog(driver, "Advance")
    asked.press(asked.LATER)
    waits.gone(driver, asked.ROOT)
    # The oath's own tongue came with it.
    waits.wait_for(driver, lambda d: drawn.ticked("Bell"))

    # A question a pick asked is kept on the sheet until it is answered.
    waits.wait_for(driver, lambda d: drawn.has_text(t("characters.promptPending")))
    _wait_saved(drawn, api, tongues=["Bell"])
    drawn.reload()
    drawn.click(L.literal_text("Advance", tag="button"))
    asked = PromptDialog(driver, "Advance")
    asked.choose("Eel")
    asked.press(asked.CONFIRM)
    waits.wait_for(driver, lambda d: not drawn.has_text(t("characters.promptPending")))
    drawn.tab("Mind").click()
    waits.wait_for(driver, lambda d: drawn.ticked("Eel"))

    # Taking the oath back takes what it brought.
    drawn.click(L.aria("characters.clearChoice", tag="button"))
    waits.wait_for(driver, lambda d: not drawn.ticked("Bell"))


def test_blocks_put_in_another_order(
    drawn: CharacterSheetPage, driver: WebDriver, api: ApiClient
) -> None:
    def order() -> list[str]:
        blocks = driver.find_elements(By.CSS_SELECTOR, "main .gc-order-content")
        return [waits.safe_text(b) for b in blocks]

    drawn.tab("Mind").click()
    waits.wait_for(driver, lambda d: order() == ["An oath", "A debt"])
    handle = L.aria("characters.orderMove", tag="button", position=1, count=2)
    drawn.find(handle).send_keys(Keys.ARROW_DOWN)
    waits.wait_for(driver, lambda d: order() == ["A debt", "An oath"])
    _wait_saved(drawn, api, order="debt\noath")
    drawn.reload()
    drawn.tab("Mind").click()
    waits.wait_for(driver, lambda d: order() == ["A debt", "An oath"])


def test_a_picture_on_the_sheet(
    drawn: CharacterSheetPage, driver: WebDriver, picture: pathlib.Path
) -> None:
    drawn.tab("Mind").click()
    waits.wait_for(driver, lambda d: drawn.has_text("An oath"))
    chooser = L.aria("characters.chooseImage", tag="input", label="Sketch")
    waits.present(driver, chooser).send_keys(str(picture))
    drawn_picture = (By.CSS_SELECTOR, "main .gc-image img")
    _wait_drawn(driver, drawn_picture)
    drawn.reload()
    drawn.tab("Mind").click()
    _wait_drawn(driver, drawn_picture)

    drawn.click(L.aria("characters.removeImage", tag="button", label="Sketch"))
    accept_confirm(driver)
    waits.gone(driver, drawn_picture)


def _wait_drawn(driver: WebDriver, locator: waits.Locator) -> None:
    """Wait for a picture that has really loaded, not only its place on the page."""
    waits.wait_for(
        driver,
        lambda d: any(
            d.execute_script("return arguments[0].naturalWidth > 0", image)
            for image in d.find_elements(*locator)
        ),
        message=f"no picture was drawn at {locator[1]}",
    )


# --------------------------------------------------------------------------
# Art
# --------------------------------------------------------------------------

HEADER_ART = (By.CSS_SELECTOR, "main header img")


def _add_art(sheet: CharacterSheetPage, picture: pathlib.Path) -> None:
    chooser = L.aria("characters.addPortrait", tag="input")
    waits.present(sheet.driver, chooser).send_keys(str(picture))
    _wait_drawn(sheet.driver, HEADER_ART)


def test_art_is_added_framed_and_removed(
    sheet: CharacterSheetPage, character: dict, driver: WebDriver, api: ApiClient,
    picture: pathlib.Path,
) -> None:
    _add_art(sheet, picture)
    sheet.reload()
    _wait_drawn(driver, HEADER_ART)

    sheet.click(L.aria("characters.viewPortrait", tag="button"))
    dialog = PortraitDialog(driver, character["name"])
    assert not dialog.root.find_element(*dialog.SAVE).is_enabled()
    # A slider moves by its step, 0.1, for each arrow key.
    dialog.find(dialog.ZOOM).send_keys(*[Keys.ARROW_RIGHT] * 5)
    dialog.press(dialog.SAVE)
    waits.wait_for(
        driver,
        lambda d: (api.get(f"/characters/{character['id']}")["portrait_crop"] or {}).get("zoom")
        == 1.5,
        message="the framing was never saved",
    )
    sheet.reload()
    sheet.click(L.aria("characters.viewPortrait", tag="button"))
    dialog = PortraitDialog(driver, character["name"])
    assert dialog.find(dialog.ZOOM).get_attribute("value") == "1.5"

    dialog.press(dialog.REMOVE)
    accept_confirm(driver, contains=character["name"])
    waits.gone(driver, HEADER_ART)
    sheet.reload()
    assert not driver.find_elements(*HEADER_ART)


def test_a_file_that_is_no_picture_is_refused(
    sheet: CharacterSheetPage, driver: WebDriver, tmp_path: pathlib.Path
) -> None:
    fake = tmp_path / "art.png"
    fake.write_text("not a picture")
    waits.present(driver, L.aria("characters.addPortrait", tag="input")).send_keys(str(fake))
    assert sheet.text_of(CharacterSheetPage.ALERT)
    assert not driver.find_elements(*HEADER_ART)


def test_sharing_art_with_a_public_link(
    sheet: CharacterSheetPage, character: dict, driver: WebDriver, settings: Settings,
    api: ApiClient, picture: pathlib.Path,
) -> None:
    _add_art(sheet, picture)
    sheet.click(L.aria("characters.viewPortrait", tag="button"))
    dialog = PortraitDialog(driver, character["name"])
    dialog.press(dialog.SHARE)
    share = headed_dialog("share-dialog-title")
    waits.visible(driver, share)
    waits.clickable(driver, L.button("share.form.create")).click()
    waits.clickable(driver, L.button("share.row.copyLink"))
    [link] = api.get("/share-links")
    try:
        clear_session(driver, settings)
        driver.get(link["url"])
        _wait_drawn(driver, (By.TAG_NAME, "img"))
        assert sheet.has_text_anywhere(character["name"])
        # Only the art is shared: the rest of the sheet still needs an account.
        assert not sheet.has_text_anywhere("Pressure")

        api.post(f"/share-links/{link['id']}/revoke")
        driver.refresh()
        waits.wait_for(driver, lambda d: sheet.has_text_anywhere(t("sharePage.missingBody")))
    finally:
        api.delete(f"/share-links/{link['id']}")


# --------------------------------------------------------------------------
# Taking it away
# --------------------------------------------------------------------------


def test_exporting_a_character(
    sheet: CharacterSheetPage, character: dict, driver: WebDriver, api: ApiClient,
    tmp_path: pathlib.Path,
) -> None:
    api.put(f"/characters/{character['id']}", json={"data": {"depth": 5}})
    allow_downloads(driver, tmp_path / "out")
    sheet.click(CharacterSheetPage.EXPORT)
    exported = json.loads(downloaded(driver, tmp_path / "out", "*.json").read_text())
    assert exported["name"] == character["name"]
    assert exported["data"]["depth"] == 5
    # The sheet travels with it, so it opens on a server without one.
    assert exported["schema"]["name"] == "Tidewrack Diver"
