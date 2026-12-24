"""Setting up armies and leagues for the tests about them."""
from __future__ import annotations

import pathlib
import zipfile
from contextlib import contextmanager
from typing import Any, Iterator

from .api import ApiClient, ApiError
from .library_setup import unique

#: The mock armory's wargame with factions, one of which has a part of its own.
GAME = "Iron Meridian 3rd Edition"
FACTION = "Copper Legion"
SUB_FACTION = "Verdigris Guard"
#: The other one, which has none.
PLAIN_GAME = "Skiff Skirmish"

#: The publication the sample roster cites, and the armory's own book of it.
PUBLICATION = "Copper Legion"
ARMY_BOOK = "Codex - Copper Legion.pdf"

#: A roster as BattleScribe and New Recruit write one: a warband of 95 points, 15
#: of them an upgrade's, and a lone captain of 60.
ROSTER = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<roster id="r-1" name="{name}" battleScribeVersion="2.03" gameSystemId="gs-1"
        gameSystemName="{game}" xmlns="http://www.battlescribe.net/schema/rosterSchema">
  <costs><cost name="pts" typeId="points" value="155.0"/></costs>
  <costLimits><costLimit name="pts" typeId="points" value="{limit}"/></costLimits>
  <forces>
    <force id="f-1" name="Patrol" catalogueId="c-1" catalogueName="Meridian - {catalogue}">
      <publications><publication id="p-1" name="{publication}"/></publications>
      <selections>
        <selection id="u-1" name="Gearmarshal Warband" number="5" type="unit"
                   publicationId="p-1" page="2">
          <costs><cost name="pts" typeId="points" value="80.0"/></costs>
          <categories><category id="k-1" name="Battleline" primary="true"/></categories>
          <profiles>
            <profile id="pr-1" name="Gearmarshal" typeName="Unit">
              <characteristics>
                <characteristic name="Move">6"</characteristic>
                <characteristic name="Save">3+</characteristic>
              </characteristics>
            </profile>
          </profiles>
          <rules>
            <rule id="ru-1" name="Slow and Certain">
              <description>May not run, and need not.</description>
            </rule>
          </rules>
          <selections>
            <selection id="s-1" name="Rivet Cannon" number="1" type="upgrade">
              <costs><cost name="pts" typeId="points" value="15.0"/></costs>
            </selection>
          </selections>
        </selection>
        <selection id="u-2" name="Tide Captain" number="1" type="model">
          <costs><cost name="pts" typeId="points" value="60.0"/></costs>
        </selection>
      </selections>
    </force>
  </forces>
</roster>
"""


def write_roster(
    path: pathlib.Path,
    name: str,
    game: str = GAME,
    catalogue: str = f"{FACTION}: {SUB_FACTION}",
    limit: int = 200,
    publication: str = PUBLICATION,
) -> pathlib.Path:
    """A roster file: XML as it is for .ros, zipped for .rosz."""
    xml = ROSTER.format(
        name=name, game=game, catalogue=catalogue, limit=limit, publication=publication
    )
    if path.suffix == ".rosz":
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f"{path.stem}.ros", xml)
    else:
        path.write_text(xml, encoding="utf-8")
    return path


def wargame(api: ApiClient, name: str = GAME) -> dict:
    rows = api.get("/systems", params={"include_children": "true", "game_type": "wargame"})
    return next(s for s in rows if s["name"] == name)


def faction(api: ApiClient, name: str = FACTION, game: str = GAME) -> dict:
    rows = api.get(f"/systems/{wargame(api, game)['id']}/factions")["factions"]
    return next(f for f in rows if f["name"] == name)


def army_book(api: ApiClient) -> dict:
    """The book of the faction the sample roster cites."""
    return next(b for b in api.list_books(limit=500) if b["filename"] == ARMY_BOOK)


def add_army(client: ApiClient, what: str = "", points: int = 0, **fields: Any) -> dict:
    """A hand-built army of whoever `client` is signed in as, with one unit when it has points."""
    units = [{"name": "Gearmarshal Warband", "number": 5, "points": points}] if points else []
    name = unique(" ".join(p for p in ("army", what) if p))
    return client.post("/armies", json={"name": name, "units": units} | fields)


def clear_armies(client: ApiClient) -> None:
    """Delete the armies `client` owns."""
    for army in client.get("/armies"):
        client.delete(f"/armies/{army['id']}")


@contextmanager
def temporary_league(
    organiser: ApiClient, what: str = "", players: tuple[dict, ...] = (), **fields: Any
) -> Iterator[dict]:
    """A league run by whoever `organiser` is signed in as, deleted afterwards."""
    name = unique(" ".join(p for p in ("league", what) if p))
    created = organiser.post("/leagues", json={"name": name} | fields)
    try:
        for player in players:
            organiser.post(f"/leagues/{created['id']}/members", json={"user_id": player["id"]})
        yield created
    finally:
        try:
            organiser.delete(f"/leagues/{created['id']}")
        except ApiError as exc:
            # The test deleted it itself.
            if exc.status != 404:
                raise


def register(client: ApiClient, league: dict, player: dict, army: dict | None) -> None:
    """Choose the army a member plays in the league."""
    client.put(
        f"/leagues/{league['id']}/members/{player['id']}/army",
        json={"army_id": army["id"] if army else None},
    )
