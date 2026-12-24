"""The Universal VTT editor: /maps/editor and /maps/:id/vtt-editor.

A map that is not in the library: choosing an image or a .uvtt, checking the
grid, drawing walls, object walls, doors, windows and lights, changing and
deleting them, undo and redo, the player's view, the lighting of the whole
map, then downloading the .uvtt or sending it to a campaign. A library map:
opening it from its page, saving what is drawn, the export carrying it, and
the file on disk staying as it was. What is drawn is checked in the file that
comes out, since that is what a virtual tabletop will read.
"""
from __future__ import annotations

import json
import pathlib
from typing import Iterator

import pytest
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.expected_conditions import alert_is_present

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.media_setup import media_named, temporary_media
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.media_detail import MapDetailPage
from grimoire_e2e.pages.vtt_editor import VttEditorPage

pytestmark = pytest.mark.vtt

#: Squares across and down the picture the tests draw on, and pixels to a square.
SIZE, CELL = 8, 50


@pytest.fixture
def blank(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> VttEditorPage:
    """The editor before anything has been chosen."""
    page = VttEditorPage(driver, settings)
    page.open()
    waits.visible(driver, page.DROPZONE)
    return page


@pytest.fixture
def editor(blank: VttEditorPage, tmp_path: pathlib.Path) -> VttEditorPage:
    """A picture of eight squares by eight, ready to draw on."""
    picture = tmp_path / "e2e-map.png"
    media.map_image(picture, SIZE, SIZE, CELL)
    blank.choose_file(picture)
    blank.set_cells(SIZE, SIZE)
    blank.confirm_grid(SIZE)
    return blank


def _exported(page: VttEditorPage, folder: pathlib.Path) -> dict:
    """Export what is drawn, and read the file that arrives."""
    allow_downloads(page.driver, folder)
    page.export()
    return json.loads(downloaded(page.driver, folder, "*.uvtt").read_text(encoding="utf-8"))


def _line(*points: tuple[float, float]) -> list[dict[str, float]]:
    return [{"x": x, "y": y} for x, y in points]


# --------------------------------------------------------------------------
# Choosing a map and its grid
# --------------------------------------------------------------------------


def test_a_picture_goes_to_the_grid_first(blank: VttEditorPage, tmp_path: pathlib.Path) -> None:
    picture = tmp_path / "e2e-map.png"
    media.map_image(picture, SIZE, SIZE, CELL)
    blank.choose_file(picture)
    waits.visible(blank.driver, blank.CALIBRATOR)
    blank.set_cells(4, 4)
    # The two ways of saying it agree: four squares across 400 pixels.
    size = L.aria("maps.vtt.calibrate.cellPx", tag="input")
    assert float(blank.find(size).get_attribute("value")) == 100
    blank.set_number("maps.vtt.calibrate.cellPx", CELL)
    waits.text_in(
        blank.driver,
        ("css selector", '[data-testid="calibrator-dims"]'),
        t("maps.vtt.calibrate.result", width=SIZE, height=SIZE),
    )
    blank.confirm_grid(SIZE)
    assert blank.has(blank.GRID)
    blank.wait_for_counts()


def test_a_universal_vtt_file_opens_on_what_it_holds(
    blank: VttEditorPage, tmp_path: pathlib.Path
) -> None:
    source = tmp_path / "e2e-gate.uvtt"
    media.uvtt(source)
    blank.choose_file(source)
    # Its grid is in the file, so there is nothing to confirm.
    blank.wait_drawing(16)
    blank.wait_for_counts(walls=2, portals=1, lights=1)


def test_a_file_that_is_not_a_map_is_refused(blank: VttEditorPage, tmp_path: pathlib.Path) -> None:
    wrong = tmp_path / "e2e-wrong.uvtt"
    wrong.write_text("not a map", encoding="utf-8")
    blank.choose_file(wrong)
    waits.wait_for(
        blank.driver, lambda d: blank.has_text_anywhere(t("maps.vtt.source.error.not-json"))
    )
    assert blank.has(blank.DROPZONE)


def test_changing_the_grid_after_drawing_asks_first(editor: VttEditorPage) -> None:
    editor.tool("light")
    editor.click_at(4, 4)
    editor.wait_for_counts(lights=1)
    again = L.button("maps.vtt.grid.recalibrate")
    editor.section("grid").find_element(*again).click()
    asked = waits.wait_for(editor.driver, alert_is_present())
    assert asked.text == t("maps.vtt.recalibrateConfirm")
    asked.accept()
    waits.visible(editor.driver, editor.CALIBRATOR)


# --------------------------------------------------------------------------
# Drawing
# --------------------------------------------------------------------------


def test_everything_drawn_is_in_the_exported_file(
    editor: VttEditorPage, tmp_path: pathlib.Path
) -> None:
    editor.tool("wall")
    editor.draw_line((1, 1), (7, 1), (7, 7))
    editor.tool("object")
    editor.draw_line((2, 5), (3, 5))
    editor.tool("portal")
    editor.click_at(3, 1)
    editor.click_at(4, 1)
    editor.tool("window")
    editor.click_at(7, 3)
    editor.click_at(7, 4)
    editor.tool("light")
    editor.click_at(4, 4)
    editor.wait_for_counts(walls=1, objects=1, portals=2, lights=1)
    assert editor.is_unsaved()

    made = _exported(editor, tmp_path / "out")
    assert made["resolution"]["map_size"] == {"x": SIZE, "y": SIZE}
    assert made["resolution"]["pixels_per_grid"] == CELL
    assert made["line_of_sight"] == [_line((1, 1), (7, 1), (7, 7))]
    assert made["objects_line_of_sight"] == [_line((2, 5), (3, 5))]
    assert [(p["bounds"], p["closed"]) for p in made["portals"]] == [
        (_line((3, 1), (4, 1)), True),
        (_line((7, 3), (7, 4)), False),
    ]
    assert made["lights"][0]["position"] == {"x": 4, "y": 4}
    assert made["image"], "the picture was left out"
    waits.wait_for(editor.driver, lambda d: not editor.is_unsaved())


def test_points_snap_to_the_grid_unless_told_not_to(
    editor: VttEditorPage, tmp_path: pathlib.Path
) -> None:
    editor.tool("wall")
    editor.draw_line((1.2, 1.2), (3.2, 1.2))
    editor.snap("half")
    editor.draw_line((1.45, 2.45), (3.45, 2.45))
    editor.snap("free")
    editor.draw_line((1.3, 4.3), (3.3, 4.3))
    editor.wait_for_counts(walls=3)
    on_grid, on_half, free = _exported(editor, tmp_path / "out")["line_of_sight"]
    assert on_grid == _line((1, 1), (3, 1))
    assert on_half == _line((1.5, 2.5), (3.5, 2.5))
    # A click lands on a whole pixel, so only near where it was aimed.
    assert free[0]["x"] == pytest.approx(1.3, abs=0.05)
    assert free[0]["x"] not in (1, 1.5)


def test_undo_and_redo(editor: VttEditorPage) -> None:
    editor.tool("light")
    editor.click_at(4, 4)
    editor.wait_for_counts(lights=1)
    editor.click(L.aria("maps.vtt.undo", tag="button"))
    editor.wait_for_counts()
    editor.click(L.aria("maps.vtt.redo", tag="button"))
    editor.wait_for_counts(lights=1)
    editor.press_key("z", ctrlKey=True)
    editor.wait_for_counts()
    editor.press_key("z", ctrlKey=True, shiftKey=True)
    editor.wait_for_counts(lights=1)


def test_escape_abandons_a_wall_half_drawn(editor: VttEditorPage) -> None:
    draft = ("css selector", '[data-testid="draft-path"]')
    editor.tool("wall")
    editor.click_at(1, 1)
    editor.click_at(5, 1)
    waits.present(editor.driver, draft)
    editor.press_key("Escape")
    waits.gone(editor.driver, draft)
    editor.press_key("Enter")
    editor.wait_for_counts()


def test_choosing_a_wall_and_deleting_it(editor: VttEditorPage) -> None:
    editor.tool("wall")
    editor.draw_line((1, 2), (5, 2))
    editor.draw_line((1, 6), (5, 6))
    editor.tool("select")
    assert t("maps.vtt.selection.none") in editor.selection_text()
    editor.click_at(3, 2)
    about = t("maps.vtt.selection.wall", count=2)
    waits.wait_for(editor.driver, lambda d: about in editor.selection_text())
    editor.delete_selected()
    editor.wait_for_counts(walls=1)
    editor.click_at(3, 6)
    waits.wait_for(editor.driver, lambda d: about in editor.selection_text())
    editor.press_key("Delete")
    editor.wait_for_counts()


def test_turning_a_door_into_a_window(editor: VttEditorPage, tmp_path: pathlib.Path) -> None:
    editor.tool("portal")
    editor.click_at(2, 2)
    editor.click_at(3, 2)
    editor.wait_for_counts(portals=1)
    editor.tool("select")
    editor.click_at(2.5, 2)
    window = L.button("maps.vtt.portal.window")
    waits.wait_for(
        editor.driver, lambda d: editor.section("selection").find_elements(*window)
    )[0].click()
    waits.wait_for(
        editor.driver, lambda d: t("maps.vtt.portal.windowHint") in editor.selection_text()
    )
    door = _exported(editor, tmp_path / "out")["portals"][0]
    assert door["closed"] is False


def test_a_light_starts_from_a_preset_and_can_be_tuned(
    editor: VttEditorPage, tmp_path: pathlib.Path
) -> None:
    preset = L.aria("maps.vtt.light.preset", tag="select")

    def chosen() -> str:
        return editor.find(preset).get_attribute("value")

    editor.tool("light")
    # A light opens for editing as it is placed.
    editor.click_at(4, 4)
    editor.click(("css selector", '[data-testid="light-preset-campfire"]'))
    waits.wait_for(editor.driver, lambda d: chosen() == "campfire")
    editor.set_number("maps.vtt.light.range", 3)
    waits.wait_for(editor.driver, lambda d: chosen() != "campfire")
    editor.set_number("maps.vtt.light.x", 6)
    light = _exported(editor, tmp_path / "out")["lights"][0]
    assert (light["range"], light["position"]) == (3, {"x": 6, "y": 4})


def test_a_map_already_lit_warns_about_lights(
    editor: VttEditorPage, tmp_path: pathlib.Path
) -> None:
    editor.tool("light")
    editor.click_at(4, 4)
    environment = editor.section("environment")
    baked = environment.find_element("css selector", 'input[type="checkbox"]')
    assert t("maps.vtt.environment.bakedWarning", count=1) not in environment.text
    baked.click()
    waits.wait_for(
        editor.driver,
        lambda d: t("maps.vtt.environment.bakedWarning", count=1) in environment.text,
    )
    assert _exported(editor, tmp_path / "out")["environment"]["baked_lighting"] is True


# --------------------------------------------------------------------------
# The player's view
# --------------------------------------------------------------------------


def test_the_players_view_darkens_the_map_and_the_token_walks(editor: VttEditorPage) -> None:
    editor.show_player_view()
    assert editor.has(editor.SHROUD)
    x, y = editor.token_square()
    editor.press_key("ArrowRight")
    waits.wait_for(editor.driver, lambda d: editor.token_square() == (x + 1, y))
    editor.press_key("ArrowDown", shiftKey=True)
    waits.wait_for(editor.driver, lambda d: editor.token_square() == (x + 1, y + 0.5))
    # Only a preview, so there is nothing to save.
    assert not editor.is_unsaved()
    editor.section("preview").find_element(*L.button("maps.vtt.preview.hide")).click()
    waits.gone(editor.driver, editor.SHROUD)


def test_a_token_with_neither_light_nor_night_vision_is_explained(editor: VttEditorPage) -> None:
    editor.show_player_view()
    editor.set_number("maps.vtt.preview.light", 0)
    hint = t("maps.vtt.preview.darkHint")
    night = editor.section("preview").find_element(
        *L.aria("maps.vtt.preview.nightVision", tag="input")
    )
    if night.is_selected():
        night.click()
    waits.wait_for(
        editor.driver, lambda d: hint in waits.safe_text(editor.section("preview"))
    )
    night.click()
    waits.wait_for(
        editor.driver, lambda d: hint not in waits.safe_text(editor.section("preview"))
    )


# --------------------------------------------------------------------------
# Leaving
# --------------------------------------------------------------------------


def test_leaving_with_something_unsaved_asks_first(editor: VttEditorPage) -> None:
    editor.tool("light")
    editor.click_at(4, 4)
    editor.wait_for_counts(lights=1)
    editor.back()
    asked = waits.wait_for(editor.driver, alert_is_present())
    assert asked.text == t("maps.vtt.unsavedConfirm")
    asked.dismiss()
    editor.wait_for_counts(lights=1)
    editor.back()
    waits.wait_for(editor.driver, alert_is_present()).accept()
    waits.wait_for(editor.driver, lambda d: editor.current_path == "/maps")


def test_sending_a_finished_map_to_a_campaign(
    editor: VttEditorPage, api: ApiClient, destructive: None
) -> None:
    editor.tool("wall")
    editor.draw_line((1, 1), (5, 1))
    editor.wait_for_counts(walls=1)
    with temporary_campaign(api, "vtt") as campaign:
        editor.send_to(campaign["name"])
        waits.url_contains(editor.driver, f"/campaigns/{campaign['id']}")
        waits.wait_for(editor.driver, lambda d: editor.has_text("e2e-map"))
        resources = api.get(f"/campaigns/{campaign['id']}/resources")
        assert "e2e-map.uvtt" in json.dumps(resources)
    names = [m["filename"] for m in api.get("/maps", params={"limit": 500})["maps"]]
    assert "e2e-map.uvtt" not in names, "it was put in the library as well"


# --------------------------------------------------------------------------
# A map of the library
# --------------------------------------------------------------------------


@pytest.fixture
def undrawn(api: ApiClient, destructive: None) -> Iterator[dict]:
    """A map nobody has drawn on."""
    name = "Cistern (16x12).jpg"
    with temporary_media(api, "maps", "undrawn", {name: media.map_image}) as (_, made):
        yield made[name]


@pytest.fixture
def library_editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> VttEditorPage:
    return VttEditorPage(driver, settings)


def test_a_library_map_opens_from_its_page_on_the_grid_it_has(
    library_editor: VttEditorPage, undrawn: dict
) -> None:
    page = library_editor
    detail = MapDetailPage(page.driver, page.settings)
    detail.open_item(undrawn["id"])
    detail.wait_loaded(undrawn["filename"])
    detail.click(L.button("maps.vtt.edit"))
    waits.url_contains(page.driver, f"/maps/{undrawn['id']}/vtt-editor")
    expected = t("maps.vtt.calibrate.result", width=16, height=12)
    waits.text_in(page.driver, ("css selector", '[data-testid="calibrator-dims"]'), expected)
    assert not page.has(page.DROPZONE)


def test_what_is_drawn_on_a_library_map_is_kept_and_exported(
    library_editor: VttEditorPage, api: ApiClient, undrawn: dict
) -> None:
    page = library_editor
    page.open_map(undrawn["id"])
    page.confirm_grid(16)
    page.tool("wall")
    page.draw_line((2, 2), (10, 2))
    page.tool("light")
    page.click_at(5, 5)
    page.wait_for_counts(walls=1, lights=1)
    assert page.is_unsaved()
    page.save()

    # Drawn on now, so it opens straight on the drawing.
    page.open_map(undrawn["id"])
    page.wait_drawing(16)
    page.wait_for_counts(walls=1, lights=1)
    made = page.exported()
    assert made["line_of_sight"] == [_line((2, 2), (10, 2))]
    assert made["lights"][0]["position"] == {"x": 5, "y": 5}
    folder = str(pathlib.PurePosixPath(undrawn["relative_path"]).parent)
    assert [e["name"] for e in api.browse(folder)["entries"]] == [undrawn["filename"]]


def test_editing_a_universal_vtt_of_the_library_leaves_the_file_alone(
    library_editor: VttEditorPage, api: ApiClient, destructive: None
) -> None:
    page = library_editor
    with temporary_media(api, "maps", "gate", {"Sluice Gate.uvtt": media.uvtt}) as (_, made):
        gate = made["Sluice Gate.uvtt"]
        page.open_map(gate["id"])
        page.wait_drawing(16)
        page.wait_for_counts(walls=2, portals=1, lights=1)
        page.tool("select")
        page.click_at(4, 2)
        waits.wait_for(
            page.driver,
            lambda d: t("maps.vtt.selection.wall", count=2) in page.selection_text(),
        )
        page.delete_selected()
        page.wait_for_counts(walls=1, portals=1, lights=1)
        page.save()
        assert len(page.exported()["line_of_sight"]) == 1

        detail = MapDetailPage(page.driver, page.settings)
        detail.open_item(gate["id"])
        detail.wait_loaded(gate["filename"])
        assert detail.detail("vttWalls") == "2"


def test_a_picture_with_a_linked_vtt_asks_which_to_edit(
    library_editor: VttEditorPage, api: ApiClient, destructive: None
) -> None:
    page = library_editor
    files = {"Reef.png": media.map_image, "Reef lit.uvtt": media.uvtt}
    with temporary_media(api, "maps", "linked", files) as (_, made):
        picture, lit = made["Reef.png"], made["Reef lit.uvtt"]
        api.post(
            "/duplicates/link",
            json={
                "resource_type": "map",
                "parent_id": picture["id"],
                "children": [{"id": lit["id"], "kind": "universal-vtt", "label": ""}],
            },
        )
        detail = MapDetailPage(page.driver, page.settings)
        detail.open_item(picture["id"])
        detail.wait_loaded("Reef.png")
        detail.click(L.button("maps.vtt.edit"))
        choices = waits.wait_for(page.driver, lambda d: d.find_elements(*detail.MENU_ITEMS))
        assert len(choices) == 2
        linked = next(c for c in choices if t("maps.vtt.target.vtt") in c.text)
        linked.click()
        waits.url_contains(page.driver, f"/maps/{lit['id']}/vtt-editor")
        page.wait_drawing(16)
        page.wait_for_counts(walls=2, portals=1, lights=1)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: a map's page offers players Edit VTT (EditVttButton.tsx never looks at the "
        "role), and the editor a Save button, but saving needs a GM or admin "
        "(update_map_authoring in backend/routers/maps/core.py), so whatever they draw is lost."
    ),
)
def test_a_player_is_not_offered_an_editor_that_cannot_save(
    as_user, driver: WebDriver, settings: Settings, api: ApiClient, temp_user: dict
) -> None:
    item = media_named(api, "maps", "Bell Tower.jpg")
    as_user(temp_user["username"], temp_user["password"])
    detail = MapDetailPage(driver, settings)
    detail.open_item(item["id"])
    detail.wait_loaded(item["filename"])
    assert not detail.has(L.button("maps.vtt.edit"))
