"""The audio player, saved playlists and the soundboard.

Covers playing a folder and a single track, the controls (pause, next,
previous, repeat, seek), moving on by itself at the end of a track, the player
staying put while the app is browsed, the queue (jump, reorder, remove, play
next), saving the queue as a playlist and loading, adding, renaming and
deleting it, the soundboard (adding sounds one by one and in bulk, playing over
each other, looping, configuring, surviving a reload), and saved sets being
private to whoever saved them.

The mock library's audio is real: an album of four six-second tones and a
folder of three two-second effects, so playback is checked on the <audio>
element rather than on the button that starts it.
"""
from __future__ import annotations

from typing import Iterator

import pytest
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import unique
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.audio_player import AudioPlayerBar, SavedSetsDialog, Soundboard
from grimoire_e2e.pages.gallery import GalleryPage

pytestmark = pytest.mark.audio_player

#: In the order the gallery lists them, which is the order a folder plays in.
ALBUM = ["01 Low Tide.wav", "02 Harbour Bells.wav", "03 Storm Warning.wav", "04 Quiet Docks.wav"]
EFFECTS = ["Door Creak.wav", "Gull Cry.wav", "Splash.wav"]


def _open_gallery(driver: WebDriver, settings: Settings) -> GalleryPage:
    page = GalleryPage(driver, settings, "audio")
    page.open()
    page.wait_loaded()
    return page


@pytest.fixture
def gallery(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> GalleryPage:
    return _open_gallery(driver, settings)


@pytest.fixture
def player(driver: WebDriver) -> AudioPlayerBar:
    return AudioPlayerBar(driver)


@pytest.fixture
def board(driver: WebDriver) -> Soundboard:
    return Soundboard(driver)


def _play_folder(page: GalleryPage, folder: str) -> None:
    page.click(L.aria("audio.playFolder", tag="button", folder=folder))


@pytest.fixture
def album(gallery: GalleryPage, player: AudioPlayerBar) -> AudioPlayerBar:
    """The player with the whole album queued, held on its first track."""
    _play_folder(gallery, "Harbour Nights")
    player.wait_for_track(ALBUM[0])
    player.repeat_on()
    return player


def _open_saved_sets(page: GalleryPage) -> SavedSetsDialog:
    page.click(L.button("audioSets.title"))
    return SavedSetsDialog(page.driver)


@pytest.fixture
def set_name(api: ApiClient, destructive: None) -> Iterator[str]:
    """A name for a saved set, which is deleted under it or anything it is renamed to."""
    name = unique("set")
    try:
        yield name
    finally:
        for saved in api.get("/audio-sets")["sets"]:
            if saved["name"].startswith(name):
                api.delete(f"/audio-sets/{saved['id']}")


# --------------------------------------------------------------------------
# Playing
# --------------------------------------------------------------------------


def test_playing_a_folder_queues_it_and_starts(album: AudioPlayerBar) -> None:
    album.wait_playing()
    album.wait_for_queue(*ALBUM)
    # Repeat holds this track, not the buttons.
    album.next()
    album.wait_for_track(ALBUM[1])
    album.wait_playing()
    album.previous()
    album.wait_for_track(ALBUM[0])


def test_the_next_track_starts_by_itself(gallery: GalleryPage, player: AudioPlayerBar) -> None:
    _play_folder(gallery, "Sound Effects")
    player.wait_for_track(EFFECTS[0])
    player.wait_for_track(EFFECTS[1])
    player.wait_for_track(EFFECTS[2])
    # The end of the queue stops there rather than starting over.
    waits.visible(player.driver, L.aria("audio.play", tag="button"))
    assert player.current() == EFFECTS[2]


def test_repeat_starts_a_finished_track_again(
    gallery: GalleryPage, player: AudioPlayerBar
) -> None:
    _play_folder(gallery, "Sound Effects")
    player.wait_for_track(EFFECTS[0])
    player.repeat_on()
    # It comes back round: the position goes backwards, with the track unchanged.
    seen: list[float] = []

    def went_round(_driver) -> bool:
        seen.append(player.position())
        return len(seen) > 1 and seen[-1] < seen[-2]

    current = player.current()
    waits.wait_for(player.driver, went_round, message="the track never repeated")
    assert player.current() == current


def test_pausing_keeps_the_place(album: AudioPlayerBar) -> None:
    album.wait_playing()
    album.pause()
    held = album.position()
    assert held > 0
    album.play()
    waits.wait_for(album.driver, lambda d: album.position() > held)

    album.pause()
    album.seek_to_start()
    waits.wait_for(album.driver, lambda d: album.position() == 0)


def test_the_player_carries_on_while_browsing(
    album: AudioPlayerBar, gallery: GalleryPage
) -> None:
    album.wait_playing()
    for route in ("/library", "/maps", "/campaigns"):
        gallery.goto_via_nav(route)
        assert album.current() == ALBUM[0]
    # The same playback, not a restart on arrival.
    album.wait_playing()
    album.close()
    gallery.goto_via_nav("/audio")
    gallery.wait_loaded()
    assert not album.is_open()


def test_a_tracks_page_plays_it_alone(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient,
    player: AudioPlayerBar,
) -> None:
    track = next(a for a in api.get("/audio")["audio"] if a["filename"] == ALBUM[2])
    driver.get(settings.url(f"/audio/{track['id']}"))
    waits.clickable(
        driver, L.aria("a11y.audio.playTrack", tag="main button", title=ALBUM[2])
    ).click()
    player.wait_for_track(ALBUM[2])
    player.wait_playing()
    assert player.queued() == [ALBUM[2]]
    # The page's own button is the same player's.
    waits.clickable(
        driver, L.aria("a11y.audio.pauseTrack", tag="main button", title=ALBUM[2])
    ).click()
    waits.visible(driver, L.aria("audio.play", tag="button"))


# --------------------------------------------------------------------------
# The queue
# --------------------------------------------------------------------------


def test_rearranging_the_queue(album: AudioPlayerBar) -> None:
    album.jump_to(ALBUM[2])
    album.wait_for_track(ALBUM[2])

    first, second, third, fourth = ALBUM
    album.move(fourth, Keys.ARROW_UP)
    album.wait_for_queue(first, second, fourth, third)
    # The one that is playing carries on, from its new place.
    assert album.current() == third
    album.remove(second)
    album.wait_for_queue(first, fourth, third)
    # Taking out the one that is playing moves on to whatever takes its place.
    album.remove(third)
    album.wait_for_track(fourth)


def test_play_next_goes_straight_after_the_current_track(
    album: AudioPlayerBar, gallery: GalleryPage
) -> None:
    gallery.toggle_folder("Sound Effects")
    gallery.click(L.aria("a11y.audio.playNext", tag="button", title="Splash.wav"))
    album.wait_for_queue(ALBUM[0], "Splash.wav", *ALBUM[1:])
    waits.visible(
        gallery.driver, L.aria("a11y.audio.queued", tag="button", title="Splash.wav")
    )


# --------------------------------------------------------------------------
# Saved playlists
# --------------------------------------------------------------------------


def test_saving_a_playlist_and_loading_it_later(
    album: AudioPlayerBar, driver: WebDriver, settings: Settings, set_name: str
) -> None:
    album.remove(ALBUM[1])
    album.wait_for_queue(ALBUM[0], ALBUM[2], ALBUM[3])
    dialog = album.save_queue()
    dialog.name(set_name)
    dialog.save()
    album.close()

    sets = _open_saved_sets(_open_gallery(driver, settings))
    assert t("audioSets.trackCount", count=3) in sets.row_text(set_name)
    sets.load(set_name)
    sets.wait_closed()
    album.wait_for_queue(ALBUM[0], ALBUM[2], ALBUM[3])


def test_loading_over_a_queue_asks_and_adding_does_not(
    album: AudioPlayerBar, gallery: GalleryPage, set_name: str
) -> None:
    dialog = album.save_queue()
    dialog.name(set_name)
    dialog.save()
    _play_folder(gallery, "Sound Effects")
    album.wait_for_queue(*EFFECTS)

    sets = _open_saved_sets(gallery)
    sets.append(set_name)
    sets.wait_closed()
    album.wait_for_queue(*EFFECTS, *ALBUM)

    sets = _open_saved_sets(gallery)
    sets.load(set_name)
    assert t("audioSets.confirmReplaceQueue") in waits.safe_text(sets.root)
    assert album.queued() == [*EFFECTS, *ALBUM]
    sets.confirm_replace()
    sets.wait_closed()
    album.wait_for_queue(*ALBUM)


def test_renaming_overwriting_and_deleting_a_playlist(
    album: AudioPlayerBar, gallery: GalleryPage, set_name: str
) -> None:
    dialog = album.save_queue()
    dialog.name(set_name)
    dialog.save()
    renamed = f"{set_name} night"
    sets = _open_saved_sets(gallery)
    sets.rename(set_name, renamed)
    gallery.click(L.aria("common.close", tag="[role=dialog] button"))
    sets.wait_closed()

    # Saving under a name already taken says it will replace that one.
    gallery.driver.refresh()
    gallery.wait_loaded()
    album.open_queue()
    album.remove(ALBUM[3])
    dialog = album.save_queue()
    dialog.name(renamed)
    warning = t("audioSets.overwriteWarning", name=renamed)
    waits.wait_for(gallery.driver, lambda d: warning in waits.safe_text(dialog.root))
    dialog.save()

    gallery.driver.refresh()
    gallery.wait_loaded()
    sets = _open_saved_sets(gallery)
    assert sets.names().count(renamed) == 1
    assert t("audioSets.trackCount", count=3) in sets.row_text(renamed)
    sets.delete(renamed)
    gallery.driver.refresh()
    gallery.wait_loaded()
    assert renamed not in _open_saved_sets(gallery).names()


@pytest.mark.xfail(
    strict=True,
    reason=(
        "App bug: AudioQueuePanel.tsx and AudioSetsModal.tsx each fetch the saved sets for "
        "themselves (hooks/useAudioSets.ts), so with the queue open, a set renamed or deleted "
        "under Saved sets keeps its old name there. Saving the queue under the new name "
        "replaces that set without the warning."
    ),
)
def test_replacing_a_playlist_renamed_a_moment_ago_is_warned_about(
    album: AudioPlayerBar, gallery: GalleryPage, set_name: str
) -> None:
    dialog = album.save_queue()
    dialog.name(set_name)
    dialog.save()
    sets = _open_saved_sets(gallery)
    sets.rename(set_name, f"{set_name} night")
    gallery.click(L.aria("common.close", tag="[role=dialog] button"))
    sets.wait_closed()
    dialog = album.save_queue()
    dialog.name(f"{set_name} night")
    # Worked out from what is typed, so it is there at once or not at all.
    assert t("audioSets.overwriteWarning", name=f"{set_name} night") in waits.safe_text(dialog.root)


def test_saved_sets_belong_to_whoever_saved_them(
    api: ApiClient, driver: WebDriver, settings: Settings, set_name: str, temp_user: dict, as_user
) -> None:
    track = api.get("/audio")["audio"][0]["id"]
    body = {"kind": "playlist", "name": set_name, "entries": [{"audio_id": track}]}
    api.post("/audio-sets", json=body)
    as_user(temp_user["username"], temp_user["password"])
    sets = _open_saved_sets(_open_gallery(driver, settings))
    assert sets.names() == []
    assert t("audioSets.empty") in waits.safe_text(sets.root)


# --------------------------------------------------------------------------
# The soundboard
# --------------------------------------------------------------------------


def _add_to_board(page: GalleryPage, *titles: str) -> None:
    for title in titles:
        page.click(L.aria("a11y.audio.addToSoundboard", tag="button", title=title))
        waits.visible(page.driver, L.aria("a11y.audio.onSoundboard", tag="button", title=title))


@pytest.fixture
def two_pads(gallery: GalleryPage, board: Soundboard) -> Soundboard:
    gallery.toggle_folder("Harbour Nights")
    _add_to_board(gallery, ALBUM[0], ALBUM[1])
    waits.wait_for(gallery.driver, lambda d: board.pads() == ALBUM[:2])
    return board


def test_sounds_on_the_board_play_together(two_pads: Soundboard) -> None:
    for title in ALBUM[:2]:
        two_pads.loop(title)
        two_pads.pad(title).click()
        two_pads.wait_playing(title)
    # Neither the queue's player nor the other pad was touched.
    assert two_pads.is_playing(ALBUM[0])
    assert not AudioPlayerBar(two_pads.driver).is_open()

    two_pads.pad(ALBUM[0]).click()
    two_pads.wait_playing(ALBUM[0], False)
    assert two_pads.is_playing(ALBUM[1])
    two_pads.stop_all()
    two_pads.wait_playing(ALBUM[1], False)


def test_the_board_survives_a_reload(two_pads: Soundboard, gallery: GalleryPage) -> None:
    two_pads.loop(ALBUM[1])
    two_pads.close()
    gallery.driver.refresh()
    gallery.wait_loaded()
    two_pads.reopen()
    assert two_pads.pads() == ALBUM[:2]
    waits.visible(gallery.driver, L.aria("soundboard.loopOn", tag="button", name=ALBUM[1]))


def test_configuring_the_board(two_pads: Soundboard) -> None:
    two_pads.configure()
    two_pads.pad(ALBUM[1]).send_keys(Keys.ARROW_LEFT)
    waits.wait_for(two_pads.driver, lambda d: two_pads.pads() == [ALBUM[1], ALBUM[0]])
    two_pads.remove(ALBUM[1])
    waits.wait_for(two_pads.driver, lambda d: two_pads.pads() == [ALBUM[0]])
    # A pad is only a sound again once configuring is done.
    two_pads.pad(ALBUM[0]).click()
    assert not two_pads.is_playing(ALBUM[0])
    two_pads.finish_configuring()
    two_pads.pad(ALBUM[0]).click()
    two_pads.wait_playing(ALBUM[0])


def test_adding_selected_tracks_and_saving_the_board(
    gallery: GalleryPage, board: Soundboard, set_name: str
) -> None:
    gallery.set_grouped(False)
    bar = gallery.bar.enter_select_mode()
    gallery.select_cards("Door Creak", "Splash")
    bar.root.find_element(*L.button("soundboard.addSelected")).click()
    waits.wait_for(
        gallery.driver, lambda d: board.pads() == ["Door Creak.wav", "Splash.wav"]
    )
    board.loop("Splash.wav")
    dialog = board.save()
    dialog.name(set_name)
    dialog.save()

    # Loaded over a changed board, it puts back the pads and their loops.
    board.configure()
    board.remove("Door Creak.wav")
    board.panel.find_element(*L.aria("soundboard.loopOn", tag="button", name="Splash.wav")).click()
    board.finish_configuring()
    board.close()
    sets = _open_saved_sets(gallery)
    assert t("audioSets.padCount", count=2) in sets.row_text(set_name)
    sets.load(set_name)
    sets.confirm_replace()
    sets.wait_closed()
    waits.wait_for(
        gallery.driver, lambda d: board.pads() == ["Door Creak.wav", "Splash.wav"]
    )
    waits.visible(gallery.driver, L.aria("soundboard.loopOn", tag="button", name="Splash.wav"))
