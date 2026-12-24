"""The token editor: /tokens/editor and /tokens/:id/editor.

Starting from a file or from the library; turning, flipping, dragging and
starting over; the frames that come with the app and the library's own; output
size and background. The two ways out are checked by what comes out: the PNG
that is downloaded, and the token a campaign or a character ends up with,
which reopens as it was made. Nothing is ever put in the library.
"""
from __future__ import annotations

import json
import pathlib
from typing import Callable

import pytest
from PIL import Image
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import join, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.media_setup import media_named
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.token_editor import TokenEditorPage

pytestmark = pytest.mark.token_editor

RED = (192, 48, 48, 255)


def _red(path: pathlib.Path, size: int = 300) -> pathlib.Path:
    Image.new("RGB", (size, size), RED[:3]).save(path)
    return path


@pytest.fixture
def start(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> TokenEditorPage:
    """The editor before a picture has been chosen."""
    page = TokenEditorPage(driver, settings)
    page.open()
    waits.visible(driver, page.DROPZONE)
    return page


@pytest.fixture
def editor(start: TokenEditorPage, tmp_path: pathlib.Path) -> TokenEditorPage:
    """A plain red square, so what the editor does to it is easy to see."""
    start.choose_file(_red(tmp_path / "e2e-token.png"))
    return start


def _colour_in(drawn: Callable[[pathlib.Path], object], path: pathlib.Path) -> tuple[int, ...]:
    """The colour a mock token or frame is drawn in, near its top edge."""
    drawn(path)
    with Image.open(path) as picture:
        return picture.convert("RGBA").getpixel((picture.width // 2, picture.height * 25 // 400))


def _near(pixel: tuple[int, ...], colour: tuple[int, ...]) -> bool:
    return all(abs(a - b) <= 6 for a, b in zip(pixel, colour))


# --------------------------------------------------------------------------
# Choosing a picture
# --------------------------------------------------------------------------


def test_a_library_token_opens_straight_into_the_editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    page = TokenEditorPage(driver, settings)
    page.path = f"/tokens/{media_named(api, 'tokens', 'Lamp Keeper.png')['id']}/editor"
    page.open()
    page.wait_for_canvas()
    assert not page.has(page.DROPZONE)


def test_starting_from_a_picture_in_the_library(
    start: TokenEditorPage, tmp_path: pathlib.Path
) -> None:
    start.choose_from_library("Lamp Keeper")
    made = start.download(tmp_path / "out")
    # The mock tokens are discs of a colour made from their name.
    keeper = _colour_in(media.token, tmp_path / "Lamp Keeper.png")
    assert _near(made.getpixel((made.width // 2, made.width // 10)), keeper)


def test_changing_the_picture_goes_back_to_choosing(editor: TokenEditorPage) -> None:
    editor.click(L.button("tokenEditor.changeImage"))
    waits.visible(editor.driver, editor.DROPZONE)


# --------------------------------------------------------------------------
# Placing it
# --------------------------------------------------------------------------


def test_rotating_and_resetting(editor: TokenEditorPage) -> None:
    assert editor.rotation() == 0
    editor.click(L.aria("tokenEditor.rotateRight", tag="button"))
    editor.wait_for_rotation(15)
    editor.click(L.aria("tokenEditor.rotateLeft", tag="button"))
    editor.click(L.aria("tokenEditor.rotateLeft", tag="button"))
    editor.wait_for_rotation(-15)
    editor.click(L.aria("tokenEditor.reset", tag="button"))
    editor.wait_for_rotation(0)


def test_double_clicking_starts_over(editor: TokenEditorPage) -> None:
    editor.click(L.aria("tokenEditor.rotateRight", tag="button"))
    editor.wait_for_rotation(15)
    ActionChains(editor.driver).double_click(editor.find(editor.CANVAS)).perform()
    editor.wait_for_rotation(0)


def test_flipping_turns_the_picture_round(start: TokenEditorPage, tmp_path: pathlib.Path) -> None:
    halves = Image.new("RGB", (300, 300), (20, 20, 200))
    halves.paste(RED[:3], (0, 0, 150, 300))
    halves.save(tmp_path / "halves.png")
    start.choose_file(tmp_path / "halves.png")
    before = start.download(tmp_path / "out")
    left = (before.width // 4, before.height // 2)
    assert _near(before.getpixel(left), RED)
    flip = L.aria("tokenEditor.flipHorizontal", tag="button")
    start.click(flip)
    waits.wait_for(
        start.driver, lambda d: start.find(flip).get_attribute("aria-pressed") == "true"
    )
    after = start.download(tmp_path / "out")
    assert _near(after.getpixel(left), (20, 20, 200, 255))


def test_dragging_moves_the_picture(editor: TokenEditorPage, tmp_path: pathlib.Path) -> None:
    before = editor.download(tmp_path / "out")
    corner = (before.width // 20, before.height // 2)
    assert _near(before.getpixel(corner), RED)
    editor.drag(100, 0)
    # Moved off the left edge, leaving nothing behind it there.
    assert editor.download(tmp_path / "out").getpixel(corner)[3] == 0


# --------------------------------------------------------------------------
# Size, background and frames
# --------------------------------------------------------------------------


def test_the_output_is_the_size_chosen(editor: TokenEditorPage, tmp_path: pathlib.Path) -> None:
    editor.set_size(140)
    assert editor.download(tmp_path / "out").size == (140, 140)
    warning = t("tokenEditor.lowResWarning", width=300, height=300, size=1024)
    assert not editor.has_text(warning)
    editor.set_size(1024)
    waits.wait_for(editor.driver, lambda d: editor.has_text(warning))
    assert editor.download(tmp_path / "out").size == (1024, 1024)


def test_a_background_shows_behind_a_picture_with_gaps(
    start: TokenEditorPage, tmp_path: pathlib.Path
) -> None:
    disc = tmp_path / "disc.png"
    media.token(disc)
    start.choose_file(disc)
    assert start.download(tmp_path / "out").getpixel((2, 2))[3] == 0
    start.click(L.aria("tokenEditor.color_white", tag="button"))
    waits.wait_for(
        start.driver,
        lambda d: start.find(L.aria("tokenEditor.color_white", tag="button")).get_attribute(
            "aria-pressed"
        )
        == "true",
    )
    assert _near(start.download(tmp_path / "out").getpixel((2, 2)), (255, 255, 255, 255))


def test_a_shape_without_a_colour_only_crops(
    editor: TokenEditorPage, tmp_path: pathlib.Path
) -> None:
    editor.choose_frame(t("tokenEditor.shape_circle"))
    ringed = editor.download(tmp_path / "out")
    top = (ringed.width // 2, 4)
    assert ringed.getpixel((2, 2))[3] == 0, "the corners were not cropped"
    assert not _near(ringed.getpixel(top), RED), "no ring was drawn"

    editor.click(L.aria("tokenEditor.frameColorNone", tag="button"))
    waits.wait_for(
        editor.driver,
        lambda d: _near(editor.download(tmp_path / "out").getpixel(top), RED),
        message="the ring was never taken away",
    )
    assert editor.download(tmp_path / "out").getpixel((2, 2))[3] == 0


def test_a_frame_from_the_library_goes_round_the_token(
    editor: TokenEditorPage, tmp_path: pathlib.Path
) -> None:
    brass = _colour_in(media.frame, tmp_path / "Brass Ring.png")
    editor.choose_frame("Brass Ring")
    framed = editor.download(tmp_path / "out")
    side = framed.width
    # The mock frame is a ring 34 pixels thick, 8 in from the edge of 400.
    on_ring = (side // 2, side * 25 // 400)
    assert _near(framed.getpixel(on_ring), brass)
    assert _near(framed.getpixel((side // 2, side // 2)), RED)

    editor.choose_frame(t("tokenEditor.noFrame"))
    assert _near(editor.download(tmp_path / "out").getpixel(on_ring), RED)


def test_searching_frames(editor: TokenEditorPage) -> None:
    editor.frame("Rope Ring")
    editor.search_frames("brass")
    waits.wait_for(editor.driver, lambda d: not editor.has_frame("Rope Ring"))
    assert editor.has_frame("Brass Ring")
    editor.search_frames("zzqx")
    message = t("tokenEditor.noFramesMatch", query="zzqx")
    waits.wait_for(editor.driver, lambda d: editor.has_text(message))


# --------------------------------------------------------------------------
# Sending it somewhere
# --------------------------------------------------------------------------


def _token_names(api: ApiClient) -> set[str]:
    return {i["filename"] for i in api.get("/tokens", params={"limit": 500})["tokens"]}


def test_sending_a_token_to_a_campaign(
    editor: TokenEditorPage, api: ApiClient, destructive: None
) -> None:
    library = _token_names(api)
    with temporary_campaign(api, "tokens") as campaign:
        editor.open_send_dialog()
        editor.choose_destination(campaign["name"], t("tokenEditor.defaultCategory"))
        waits.url_contains(editor.driver, f"/campaigns/{campaign['id']}")
        # Named for the picture's default, whatever file it came from.
        waits.wait_for(editor.driver, lambda d: editor.has_text("token-token"))
        assert "token-token.png" in json.dumps(api.get(f"/campaigns/{campaign['id']}/resources"))
    assert _token_names(api) == library, "the token was put in the library as well"


def test_a_player_makes_a_token_for_their_character_and_changes_it(
    as_user,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
    temp_user: dict,
    tmp_path: pathlib.Path,
) -> None:
    with temporary_campaign(api, "their token") as campaign:
        join(api, settings, campaign, temp_user)
        as_user(temp_user["username"], temp_user["password"])
        page = TokenEditorPage(driver, settings)
        page.open()
        page.choose_file(_red(tmp_path / "me.png"))
        page.set_size(512)
        page.click(L.aria("tokenEditor.rotateRight", tag="button"))
        page.wait_for_rotation(15)
        page.choose_frame("Rope Ring")

        dialog = page.open_send_dialog()
        waits.wait_for(driver, lambda d: temp_user["username"] in dialog.text)
        assert t("tokenEditor.sendToOwnedCampaign") not in dialog.text
        page.choose_destination(temp_user["username"])
        waits.url_contains(driver, f"/campaigns/{campaign['id']}")

        # It opens again just as it was left, and saving writes over it.
        edit = L.aria("members.editTokenFor", name=temp_user["username"])
        page.click(edit)
        page.wait_for_canvas()
        page.wait_for_rotation(15)
        assert page.size() == 512
        assert page.frame("Rope Ring").get_attribute("aria-pressed") == "true"
        page.set_size(256)
        page.click(L.button("tokenEditor.asCharacterToken"))
        waits.url_contains(driver, f"/campaigns/{campaign['id']}")
        page.click(edit)
        page.wait_for_canvas()
        page.wait_for_rotation(15)
        assert page.size() == 256


def test_somebody_with_no_campaign_is_told_so(
    as_user, driver: WebDriver, settings: Settings, temp_user: dict, tmp_path: pathlib.Path
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = TokenEditorPage(driver, settings)
    page.open()
    page.choose_file(_red(tmp_path / "me.png"))
    page.open_send_dialog()
    waits.wait_for(driver, lambda d: page.no_campaigns())
