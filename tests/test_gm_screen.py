"""The GM screen: a GM's own board of tools for running a session.

Covers the empty board and the basic one, adding each kind of tool, moving and
resizing one from the keyboard and finding it there after a reload, renaming
and removing one, what the counter, countdowns, pools, turn order, table,
reference, scratch and pinned-note panels are for, ending a scene, the party
panel with a character in it, a community preset, copying another campaign's
board, exporting and importing one, a file that is no board, two GMs keeping
separate boards, and players being kept out.
"""
from __future__ import annotations

import json
import pathlib
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.campaign_setup import add_page, installed_sheet, join, temporary_campaign
from grimoire_e2e.config import Settings
from grimoire_e2e.downloads import allow_downloads, downloaded
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.campaigns import CampaignDetailPage, accept_confirm, dismiss_confirm
from grimoire_e2e.pages.gm_screen import GmScreen
from grimoire_e2e.server import GrimoireServer

pytestmark = [pytest.mark.campaigns, pytest.mark.gm_screen]

KINDS = (
    "party", "note", "counter", "clocks", "pools", "initiative", "reference", "table", "scratch",
)


@pytest.fixture
def campaign(api: ApiClient, destructive: None) -> Iterator[dict]:
    with temporary_campaign(api, "screen") as created:
        yield created


def _board(driver: WebDriver, settings: Settings, campaign: dict) -> GmScreen:
    screen = GmScreen(driver, settings).open_board(campaign["id"])
    screen.wait_loaded()
    return screen


def _put(client: ApiClient, campaign: dict, *panels: dict) -> None:
    """Replace the caller's board with these panels."""
    client.post(
        f"/campaigns/{campaign['id']}/gm-screen/import",
        json={"document": {"panels": list(panels)}, "replace": True},
    )


def _counter(title: str = "Dread", **config) -> dict:
    return {"kind": "counter", "title": title, "x": 0, "y": 0, "w": 4, "h": 3, "config": config}


def _reload(driver: WebDriver, screen: GmScreen) -> None:
    driver.refresh()
    screen.wait_loaded()


# --------------------------------------------------------------------------
# The board
# --------------------------------------------------------------------------


def test_starting_with_a_basic_board(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = CampaignDetailPage(driver, settings).open_campaign(campaign["id"])
    page.wait_loaded(campaign["name"])
    page.click(("css selector", f'main a[href="/campaigns/{campaign["id"]}/gm-screen"]'))
    screen = GmScreen(driver, settings)
    screen.wait_loaded()
    assert screen.titles() == []

    screen.click(L.button("gmScreen.startBasic"))
    basic = {t(f"gmScreen.kinds.{k}") for k in ("party", "initiative", "clocks", "scratch")}
    waits.wait_for(driver, lambda d: set(screen.titles()) == basic)
    _reload(driver, screen)
    assert set(screen.titles()) == basic


def test_every_kind_of_tool_can_be_added(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    for kind in KINDS:
        screen.add_tool(kind)
    _reload(driver, screen)
    assert sorted(screen.titles()) == sorted(t(f"gmScreen.kinds.{k}") for k in KINDS)


def test_a_tool_stays_where_it_was_put(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    _put(api, campaign, _counter())
    screen = _board(driver, settings, campaign)
    panel = screen.panel("Dread")
    before = panel.box()
    panel.nudge(Keys.ARROW_RIGHT)
    waits.wait_for(driver, lambda d: panel.box()["x"] > before["x"])
    panel.nudge(Keys.ARROW_RIGHT, resize=True)
    waits.wait_for(driver, lambda d: panel.box()["width"] > before["width"])
    placed = panel.box()
    # The write is behind the drawing; the reload has to come after it.
    waits.wait_for(
        driver,
        lambda d: [(p["x"], p["w"]) for p in _panels(api, campaign)] == [(1, 5)],
        message="the new place was never saved",
    )
    _reload(driver, screen)
    # Sideways only: the toolbar above settles a pixel or two either way.
    assert {k: panel.box()[k] for k in ("x", "width")} == {
        k: placed[k] for k in ("x", "width")
    }


def _panels(client: ApiClient, campaign: dict) -> list[dict]:
    return client.get(f"/campaigns/{campaign['id']}/gm-screen")["panels"]


def test_renaming_and_removing_a_tool(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    panel = screen.add_tool("scratch")
    panel.open_settings()
    panel.set("gmScreen.panel.title", "Soundings")
    panel.done(title="Soundings")
    _reload(driver, screen)
    assert screen.titles() == ["Soundings"]

    screen.click(L.aria("gmScreen.panel.remove", tag="button", title="Soundings"))
    dismiss_confirm(driver)
    assert screen.titles() == ["Soundings"]
    panel.remove()
    waits.wait_for(driver, lambda d: screen.has_text(t("gmScreen.empty")))


# --------------------------------------------------------------------------
# The tools
# --------------------------------------------------------------------------


def test_a_counter_clears_at_the_end_of_a_scene(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    panel = screen.add_tool("counter")
    panel.open_settings()
    panel.set("gmScreen.counter.max", "2")
    panel.set("gmScreen.resets.label", "scene")
    panel.done()
    label = t("gmScreen.kinds.counter")
    for expected in ("1", "2"):
        panel.step(label)
        waits.wait_for(driver, lambda d: panel.reading(label) == expected)
    # At its highest it goes no further.
    increase = L.aria("gmScreen.stepper.increase", tag="button", label=label)
    assert not panel.find(increase).is_enabled()
    _reload(driver, screen)
    assert panel.reading(label) == "2"

    screen.reset("scene")
    waits.wait_for(driver, lambda d: panel.reading(label) == "0")


def test_a_reset_leaves_what_it_is_not_for(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    _put(
        api, campaign,
        _counter("Fear", start=0, resets="rest"),
        {**_counter("Doom", start=0, resets=""), "x": 4},
    )
    screen = _board(driver, settings, campaign)
    for name in ("Fear", "Doom"):
        screen.panel(name).step(name)
        waits.wait_for(driver, lambda d: screen.panel(name).reading(name) == "1")
    screen.reset("scene")
    assert screen.panel("Fear").reading("Fear") == "1"
    screen.reset("rest")
    waits.wait_for(driver, lambda d: screen.panel("Fear").reading("Fear") == "0")
    assert screen.panel("Doom").reading("Doom") == "1"


def test_a_countdown_runs_out(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    panel = screen.add_tool("clocks")
    assert t("gmScreen.clocks.empty.countdown") in panel.text()
    panel.type_into(L.aria("gmScreen.clocks.newName", tag="input"), "The tide turns")
    panel.click(L.button("gmScreen.clocks.add.countdown"))
    waits.wait_for(driver, lambda d: t("gmScreen.clocks.left", count=4) in panel.text())
    # Ticking the third box ticks the two before it.
    panel.click(panel.pip("The tide turns", 3))
    waits.wait_for(driver, lambda d: t("gmScreen.clocks.left", count=1) in panel.text())
    panel.click(panel.pip("The tide turns", 4))
    triggered = t("gmScreen.clocks.triggered")
    waits.wait_for(driver, lambda d: triggered in panel.text())
    _reload(driver, screen)
    assert triggered in panel.text()


def test_a_pool_of_tokens(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    panel = screen.add_tool("pools")
    panel.type_into(L.aria("gmScreen.pools.newName", tag="input"), "Lamp oil")
    panel.click(L.button("gmScreen.pools.add"))
    waits.wait_for(driver, lambda d: panel.has(L.aria_text("Lamp oil", tag="output")))
    for expected in ("1", "2"):
        panel.step("Lamp oil")
        waits.wait_for(driver, lambda d: panel.reading("Lamp oil") == expected)
    panel.step("Lamp oil", up=False)
    waits.wait_for(driver, lambda d: panel.reading("Lamp oil") == "1")
    _reload(driver, screen)
    assert panel.reading("Lamp oil") == "1"
    panel.click(L.aria("gmScreen.pools.remove", tag="button", name="Lamp oil"))
    waits.wait_for(driver, lambda d: t("gmScreen.pools.empty") in panel.text())


def test_the_turn_order(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    panel = screen.add_tool("initiative")
    assert t("gmScreen.initiative.empty") in panel.text()

    def order() -> list[str]:
        rows = panel.root().find_elements(By.CSS_SELECTOR, "ol li")
        return [waits.safe_text(row).strip() for row in rows]

    def acting() -> str:
        return waits.safe_text(panel.find((By.CSS_SELECTOR, 'li[aria-current="step"]'))).strip()

    for name, score in (("Eel", 7), ("Maren", 15)):
        panel.type_into(L.aria("gmScreen.initiative.newName", tag="input"), name)
        panel.type_into(L.aria("gmScreen.initiative.score", tag="input"), str(score))
        panel.click(L.button("gmScreen.initiative.add"))
        waits.wait_for(driver, lambda d: any(name in row for row in order()))
    panel.click(L.button("gmScreen.initiative.sort"))
    waits.wait_for(driver, lambda d: [r.splitlines()[-1] for r in order()] == ["Maren", "Eel"])

    # Once round the table is a round.
    def turn_to(name: str, round_number: int) -> None:
        waits.wait_for(
            driver,
            lambda d: name in acting()
            and t("gmScreen.initiative.round", round=round_number) in panel.text(),
            message=f"it was never {name}'s turn in round {round_number}",
        )

    first = acting()
    names = ["Maren", "Eel"] if "Maren" in first else ["Eel", "Maren"]
    panel.click(L.button("gmScreen.initiative.next"))
    turn_to(names[1], 1 if names[0] == "Maren" else 2)
    round_now = 1 if names[0] == "Maren" else 2
    panel.click(L.button("gmScreen.initiative.next"))
    turn_to(names[0], round_now + (1 if names[0] == "Maren" else 0))
    _reload(driver, screen)
    assert names[0] in acting()


def test_rolling_on_a_table(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    panel = screen.add_tool("table")
    assert t("gmScreen.table.empty") in panel.text()
    panel.open_settings()
    entries = ["A lantern", "A knife", "A drowned bell"]
    panel.type_into(
        L.aria("gmScreen.table.entries", tag="textarea", number=1), "\n".join(entries)
    )
    panel.done()
    panel.click(L.button("gmScreen.table.roll", dice=t("gmScreen.table.die", size=3)))
    result = (By.CSS_SELECTOR, '[data-testid="table-result"] dd')
    waits.wait_for(driver, lambda d: panel.has(result))
    rolled = waits.safe_text(panel.find(result))
    entry, number = rolled.rsplit("(", 1)
    # The result is the row of the die, and that row is the one marked.
    assert entry.strip() == entries[int(number.rstrip(")")) - 1]
    assert waits.safe_text(panel.find((By.CSS_SELECTOR, 'td[aria-current="true"]'))
                           ) == entry.strip()
    panel.click(L.button("gmScreen.table.clear"))
    waits.wait_for(driver, lambda d: not panel.has(result))


def test_rules_and_scratch_notes_are_kept(
    campaign: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    screen = _board(driver, settings, campaign)
    rules = screen.add_tool("reference")
    rules.open_settings()
    rules.click(L.button("gmScreen.reference.addSection"))
    title = L.aria("gmScreen.reference.sectionTitle", tag="input", number=1)
    waits.wait_for(driver, lambda d: rules.has(title))
    rules.type_into(title, "Drowning")
    rules.type_into(
        L.aria("gmScreen.reference.sectionText", tag="textarea", number=1),
        "You have **three** breaths.",
    )
    rules.done()

    scratch = screen.add_tool("scratch")
    note = L.aria_text(t("gmScreen.kinds.scratch"), tag="textarea")
    scratch.find(note).send_keys("Maren owes the harbour 12 marks")
    waits.wait_for(
        driver,
        lambda d: any("12 marks" in json.dumps(p["state"]) for p in _panels(api, campaign)),
        message="the scratch note was never saved",
    )
    _reload(driver, screen)
    assert scratch.find(note).get_attribute("value") == "Maren owes the harbour 12 marks"
    assert waits.safe_text(rules.find((By.TAG_NAME, "strong"))) == "three"
    assert "Drowning" in rules.text()


def test_a_pinned_note_follows_the_page(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    page = add_page(api, campaign, "The Drowned Bell", "It tolls at *midnight*.", "gm")
    screen = _board(driver, settings, campaign)
    panel = screen.add_tool("note")
    assert t("gmScreen.note.choose") in panel.text()
    panel.open_settings()
    waits.wait_for(
        driver,
        lambda d: "The Drowned Bell" in panel.setting("gmScreen.note.page").text,
    )
    panel.set("gmScreen.note.page", page["id"])
    panel.done()
    waits.wait_for(driver, lambda d: "It tolls at midnight." in panel.text())

    # Somebody edits the page; the board has the new text without a reload.
    api.patch(f"/campaigns/{campaign['id']}/wiki/{page['id']}", json={"body": "It is silent."})
    waits.wait_for(driver, lambda d: "It is silent." in panel.text())
    api.delete(f"/campaigns/{campaign['id']}/wiki/{page['id']}")
    waits.wait_for(driver, lambda d: t("gmScreen.note.missing") in panel.text())


@pytest.fixture
def maren(
    campaign: dict, temp_user: dict, api: ApiClient, settings: Settings,
    managed_server: GrimoireServer,
) -> Iterator[dict]:
    """A player's character in the campaign, on a sheet from the mock catalogue."""
    player = join(api, settings, campaign, temp_user)
    with installed_sheet(player) as schema:
        character = player.post(
            "/characters",
            json={"schema_ref": schema, "name": "Maren Kettle", "campaign_id": campaign["id"]},
        )
        yield character
        player.delete(f"/characters/{character['id']}")


def test_the_party_joins_the_turn_order(
    campaign: dict, maren: dict, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    screen = _board(driver, settings, campaign)
    party = screen.add_tool("party")
    waits.wait_for(driver, lambda d: "Maren Kettle" in party.text())
    assert t("gmScreen.party.noStats") in party.text()

    turns = screen.add_tool("initiative")
    turns.click(L.button("gmScreen.initiative.addParty", count=1))
    waits.wait_for(
        driver,
        lambda d: "Maren Kettle" in waits.safe_text(turns.find((By.CSS_SELECTOR, "ol li"))),
    )
    # Nobody is left to add.
    assert not turns.has(L.button("gmScreen.initiative.addParty", count=1))


# --------------------------------------------------------------------------
# Boards from elsewhere
# --------------------------------------------------------------------------


def test_a_community_preset(
    campaign: dict, api: ApiClient, managed_server: GrimoireServer, as_admin: LoginPage,
    driver: WebDriver, settings: Settings,
) -> None:
    _put(api, campaign, _counter())
    screen = _board(driver, settings, campaign)
    screen.board_menu("presets")
    use = L.aria("gmScreen.presets.applyNamed", tag="button", name="Tidewrack Screen")
    waits.visible(driver, use)
    # Below what is there first, then in its place.
    screen.click(screen.in_dialog(t("gmScreen.board.append")))
    screen.click(use)
    waits.wait_for(
        driver, lambda d: sorted(screen.titles()) == ["Crew", "Dread", "Pressure", "Soundings"]
    )
    screen.board_menu("presets")
    waits.visible(driver, use)
    screen.click(screen.in_dialog(t("gmScreen.board.replace")))
    screen.click(use)
    waits.wait_for(driver, lambda d: sorted(screen.titles()) == ["Crew", "Pressure", "Soundings"])

    pressure = screen.panel("Pressure")
    assert t("gmScreen.counter.ofMax", value=0, max=12) in pressure.text()
    pressure.click(pressure.pip("Pressure", 5))
    waits.wait_for(
        driver, lambda d: t("gmScreen.counter.ofMax", value=5, max=12) in pressure.text()
    )


def test_copying_another_campaigns_board(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings
) -> None:
    with temporary_campaign(api, "screen to copy") as source:
        _put(api, source, _counter("Suspicion", start=3))
        screen = _board(driver, settings, campaign)
        screen.click(L.button("gmScreen.board.copy"))
        screen.click(screen.in_dialog(source["name"]))
        screen.click(L.button("gmScreen.copy.action"))
        waits.wait_for(driver, lambda d: screen.titles() == ["Suspicion"])
        assert screen.panel("Suspicion").reading("Suspicion") == "3"


def test_exporting_a_board_and_importing_it_elsewhere(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    _put(api, campaign, _counter("Suspicion", max=6))
    allow_downloads(driver, tmp_path)
    screen = _board(driver, settings, campaign)
    screen.board_menu("export")
    exported = downloaded(driver, tmp_path, "*.gm-screen.json")

    with temporary_campaign(api, "screen to fill") as target:
        _put(api, target, _counter("Hope"))
        screen = _board(driver, settings, target)
        driver.find_element(*GmScreen.IMPORT).send_keys(str(exported))
        # Refusing to replace adds it below instead.
        dismiss_confirm(driver)
        screen.wait_status(t("gmScreen.board.imported"))
        waits.wait_for(driver, lambda d: screen.titles() == ["Hope", "Suspicion"])
        assert screen.panel("Suspicion").box()["y"] > screen.panel("Hope").box()["y"]


def test_a_file_that_is_no_board_is_refused(
    campaign: dict, api: ApiClient, as_admin: LoginPage, driver: WebDriver, settings: Settings,
    tmp_path: pathlib.Path,
) -> None:
    _put(api, campaign, _counter())
    wrong = tmp_path / "shopping.json"
    wrong.write_text("rope, oil, bread", encoding="utf-8")
    screen = _board(driver, settings, campaign)
    driver.find_element(*GmScreen.IMPORT).send_keys(str(wrong))
    screen.wait_status(t("gmScreen.board.notJson"))
    # JSON, but of something else.
    wrong.write_text('{"shopping": ["rope"]}', encoding="utf-8")
    driver.find_element(*GmScreen.IMPORT).send_keys(str(wrong))
    accept_confirm(driver)
    waits.wait_for(
        driver,
        lambda d: t("gmScreen.board.notJson") not in screen.text_of(
            (By.CSS_SELECTOR, 'main [role="status"]')
        ),
    )
    assert screen.titles() == ["Dread"]
    assert len(_panels(api, campaign)) == 1


# --------------------------------------------------------------------------
# Whose it is
# --------------------------------------------------------------------------


def test_each_gm_has_a_board_of_their_own(
    campaign: dict, temp_gm: dict, api: ApiClient, as_user, driver: WebDriver, settings: Settings
) -> None:
    _put(api, campaign, _counter())
    second = join(api, settings, campaign, temp_gm, role="gm")
    as_user(temp_gm["username"], temp_gm["password"],
            landing=f"/campaigns/{campaign['id']}/gm-screen")
    screen = GmScreen(driver, settings)
    screen.wait_loaded()
    assert screen.titles() == []
    screen.add_tool("scratch")
    assert [p["kind"] for p in _panels(second, campaign)] == ["scratch"]
    assert [p["title"] for p in _panels(api, campaign)] == ["Dread"]


def test_players_are_kept_out(
    campaign: dict, temp_user: dict, api: ApiClient, as_user, driver: WebDriver,
    settings: Settings,
) -> None:
    _put(api, campaign, _counter())
    join(api, settings, campaign, temp_user)
    as_user(temp_user["username"], temp_user["password"],
            landing=f"/campaigns/{campaign['id']}/gm-screen")
    screen = GmScreen(driver, settings)
    alert = waits.visible(driver, (By.CSS_SELECTOR, 'main [role="alert"]'))
    assert t("gmScreen.gmOnly") in alert.text
    assert not screen.has(GmScreen.ROOT)
    assert not screen.has_text("Dread")
