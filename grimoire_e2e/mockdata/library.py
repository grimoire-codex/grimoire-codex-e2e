"""The mock library's contents. See docs/library-structure.md in the app repo.

Each block says which feature it is there for. When a test needs a shape the
library lacks, add it here rather than uploading it from the test: every
worker's server starts with a copy of this tree already scanned.
"""
from __future__ import annotations

import json
import pathlib

from . import documents as doc
from . import media

AGNOSTIC = "books/System Agnostic"

#: Folder markers, for seeding a server over the API, where a dotfile cannot be
#: uploaded and the folder's markers are set by a request instead.
FOLDER_MARKERS: dict[str, dict] = {
    "books/Emberfall": {"container_kind": "parent"},
    "books/Hollow Lantern Press": {"container_kind": "publisher"},
    "armory/Iron Meridian": {"container_kind": "parent"},
    "books/Velvet Thorns": {"nsfw": True},
    "tokens/Ring Frames": {"frames_container": True},
}

#: The marker file each of those is on disk.
_MARKER_FILES = {
    ("container_kind", "parent"): ".parent-system-container",
    ("container_kind", "publisher"): ".publisher-container",
    ("nsfw", True): ".nsfw",
    ("frames_container", True): ".frames-container",
}


def _books(root: pathlib.Path) -> None:
    b = root / "books"

    # An ordinary system with several categories, subfolder groups, an archive,
    # and a rulebook long enough to page, search and bookmark.
    t = b / "Tidewrack"
    doc.pdf(
        t / "Core" / "Tidewrack Core Rules.pdf",
        "Tidewrack Core Rules",
        [("Introduction", 2), ("Making a Diver", 4), ("Salvage", 3), ("The Deep Table", 3)],
        words="The brinewarden keeps the salvage ledger.",
        author="Odalys Finch",
    )
    doc.opf(
        t / "Core" / "Tidewrack Core Rules.opf",
        "Tidewrack Core Rules",
        "Odalys Finch",
        "Hollow Lantern Press",
        2021,
        ["nautical", "salvage"],
    )
    doc.pdf(
        t / "Core" / "Diver's Handbook.pdf",
        "Diver's Handbook",
        [("Gear", 3), ("Pressure", 2)],
        words="Every brinewarden started as a diver.",
    )
    for name in ("The Drowned Belfry", "Nine Fathoms", "A Lamp for Maren"):
        doc.pdf(t / "Adventures" / f"{name}.pdf", name, [("The Hook", 1), ("The Wreck", 2)])
    for name in ("Part One", "Part Two"):
        doc.pdf(t / "Adventures" / "The Long Descent" / f"{name}.pdf", f"Long Descent {name}")
    doc.pdf(t / "Supplements" / "Bestiary of the Shelf.pdf", "Bestiary of the Shelf", [("Eels", 2)])
    doc.archive(t / "Supplements" / "Handout Pack.zip", {"readme.txt": "Print these."})
    doc.pdf(
        t / "Character Sheets" / "Diver Sheet.pdf",
        "Diver Sheet",
        form_fields=("Name", "Calling", "Breath"),
    )
    (t / "tags.json").write_text(json.dumps({".": ["Nautical"]}), encoding="utf-8")

    # Every other readable format, in one system.
    m = b / "Moth & Marrow"
    doc.epub(m / "Core" / "Moth and Marrow.epub", "Moth and Marrow", "Ivo Szabo", "A moonwright.")
    doc.markdown(m / "Core" / "Quick Rules.md", "Quick Rules", "The moonwright mends the sky.", 40)
    doc.text(m / "Supplements" / "Errata.txt", "Errata", 2)
    doc.text(m / "Supplements" / "Designer Notes.rtf", "Designer Notes", 2)
    doc.comic(m / "Supplements" / "The Paper Moth.cbz", "The Paper Moth")
    doc.comic(m / "Supplements" / "Marrow Tales.cbt", "Marrow Tales")
    media.map_image(m / "Handouts" / "Moth Handout.png", 6, 8)

    # More than one page of books on a single shelf.
    for n in range(1, 131):
        doc.text(b / "Starfall Reaches" / "Magazines" / f"Reaches Dispatch {n:03d}.txt",
                 f"Reaches Dispatch {n:03d}", 1)
    doc.pdf(b / "Starfall Reaches" / "Core" / "Starfall Reaches.pdf", "Starfall Reaches",
            [("Ships", 2), ("Crews", 2)], words="The voidlark sings on arrival.")

    # A game kept as editions, with a shelf the editions share.
    e = b / "Emberfall"
    for edition in ("1st Edition", "2nd Edition"):
        doc.pdf(e / edition / "Core" / f"Emberfall {edition}.pdf", f"Emberfall {edition}",
                [("Embers", 2), ("Ash", 2)], words="The cinderwright answers the brinewarden.")
    doc.pdf(e / "shared-library" / "Supplements" / "Emberfall Atlas.pdf", "Emberfall Atlas")

    # A publisher's shelf of unrelated games.
    h = b / "Hollow Lantern Press"
    doc.pdf(h / "Glasshouse Rules" / "Core" / "Glasshouse Rules.pdf", "Glasshouse Rules")
    doc.pdf(h / "Quiet Engines" / "Core" / "Quiet Engines.pdf", "Quiet Engines")

    # The two special collections.
    doc.pdf(root / AGNOSTIC / "Zines" / "Doors and Dread.pdf", "Doors and Dread")
    doc.pdf(root / AGNOSTIC / "Tables" / "One Hundred Rumours.pdf", "One Hundred Rumours")
    doc.pdf(b / "One-Page RPGs" / "Goose Parliament.pdf", "Goose Parliament")
    doc.pdf(b / "One-Page RPGs" / "Three Ghosts One Coat.pdf", "Three Ghosts One Coat")

    # Explicit, so hidden from anyone who has not turned that content on.
    doc.pdf(b / "Velvet Thorns" / "Core" / "Velvet Thorns.pdf", "Velvet Thorns")


def _armory(root: pathlib.Path) -> None:
    ed = root / "armory" / "Iron Meridian" / "3rd Edition"
    doc.pdf(ed / "Core" / "Iron Meridian Core Rules.pdf", "Iron Meridian Core Rules",
            [("Movement", 2), ("Shooting", 2)], words="The gearmarshal moves first.")
    doc.pdf(ed / "Rules Updates" / "Balance Dataslate.pdf", "Balance Dataslate")
    doc.pdf(ed / "Missions" / "Salt Flats Missions.pdf", "Salt Flats Missions")
    for faction in ("Copper Legion", "Tallow Court"):
        doc.pdf(ed / "Factions" / faction / f"Codex - {faction}.pdf", f"Codex: {faction}",
                [("Units", 3)])
    doc.pdf(ed / "Factions" / "Copper Legion" / "Verdigris Guard" / "Codex - Verdigris Guard.pdf",
            "Codex: Verdigris Guard")
    doc.pdf(root / "armory" / "Skiff Skirmish" / "Core" / "Skiff Skirmish.pdf", "Skiff Skirmish")


def _maps(root: pathlib.Path) -> None:
    m = root / "maps"
    for name in ("Flooded Crypt (16x12)", "Bell Tower", "Salt Mine", "Kelp Garden"):
        media.map_image(m / "Harbour District" / f"{name}.jpg")
    media.uvtt(m / "Harbour District" / "Harbour Gate.uvtt")
    media.map_image(m / "Harbour District" / "Under Tunnels" / "Smuggler Tunnel.png")
    media.map_image(m / "Harbour District" / "Under Tunnels" / "Cistern.webp")
    media.map_image(m / "Harbour District" / "Under Tunnels" / "Sluice Room.png")
    media.map_image(m / "Wild Places" / "Windmill Hill.png", 20, 14)
    media.map_image(m / "Wild Places" / "Stone Circle.webp", 14, 14)
    media.map_image(m / "Wild Places" / "Firefly Marsh.gif", 10, 8)
    media.video(m / "Wild Places" / "Drifting Fog.webm")
    doc.pdf(m / "Wild Places" / "Hex Atlas.pdf", "Hex Atlas", [("North", 1), ("South", 1)])
    doc.archive(m / "Wild Places" / "Layered Sources.zip", {"notes.txt": "layers"})
    (m / "Harbour District" / "tags.json").write_text(
        json.dumps({".": ["Harbour"], "Salt Mine.jpg": ["Underground"]}), encoding="utf-8"
    )


def _tokens(root: pathlib.Path) -> None:
    t = root / "tokens"
    for name in ("Harbour Guard", "Net Mender", "Lamp Keeper", "Ferry Pilot"):
        media.token(t / "Townsfolk" / f"{name}.png")
    for name in ("Brine Hound.png", "Eel Knight.webp", "Gull Swarm.jpg"):
        media.token(t / "Creatures" / name)
    for name in ("Brass Ring", "Rope Ring"):
        media.frame(t / "Ring Frames" / f"{name}.png")


def _audio(root: pathlib.Path) -> None:
    a = root / "audio"
    for i, name in enumerate(("Low Tide", "Harbour Bells", "Storm Warning", "Quiet Docks")):
        media.audio(a / "Harbour Nights" / f"{i + 1:02d} {name}.wav", 6, 196 + 40 * i)
    media.cover(a / "Harbour Nights" / "cover.jpg")
    for i, name in enumerate(("Door Creak", "Splash", "Gull Cry")):
        media.audio(a / "Sound Effects" / f"{name}.wav", 2, 330 + 60 * i)


def _models(root: pathlib.Path) -> None:
    m = root / "models"
    for name in ("Buoy", "Diving Bell", "Lantern Post", "Crab Trap"):
        media.model(m / "Dockside Terrain" / f"{name}.stl")
    media.model(m / "Dockside Terrain" / "Pier Section.obj")
    for state in ("Presupported", "Unsupported"):
        media.model(m / "Brine Hounds" / state / "brine-hound.stl")
    media.model(m / "Brine Hounds" / "Presupported" / "brine-hound-alpha.stl")


def build_library(root: pathlib.Path) -> None:
    """Write the whole tree under `root`."""
    for make in (_books, _armory, _maps, _tokens, _audio, _models):
        make(root)
    for folder, markers in FOLDER_MARKERS.items():
        for marker in markers.items():
            (root / folder / _MARKER_FILES[marker]).touch()
