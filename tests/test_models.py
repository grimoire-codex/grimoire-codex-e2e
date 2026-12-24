"""3D models: the viewer on /models/:id, and what the page knows of a model.

The viewer draws each format it can read, turns with the mouse and has a
wireframe; a format it cannot read, a damaged file and one too large to open
unasked each say so. The page tells presupported models from unsupported ones by
their folders, lets a GM correct that and mark adult content, and switches
between the versions of a model. Browsing, tags and downloads are the same for
every kind of media, and are in test_galleries.py and test_media_detail.py.
"""
from __future__ import annotations

import json
import pathlib
import struct
import zipfile
from typing import Iterator

import pytest
from PIL import Image, ImageChops
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.library_setup import remove_folder, scan, unique
from grimoire_e2e.media_setup import Draw, media_named, temporary_media
from grimoire_e2e.mockdata import media
from grimoire_e2e.pages import LoginPage
from grimoire_e2e.pages.model_viewer import ModelDetailPage

pytestmark = pytest.mark.media_detail

#: A four-sided solid: enough to look like something from any side.
CORNERS = ((0, 0, 0), (20, 0, 0), (10, 18, 0), (10, 6, 20))
FACES = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))


def ply(path: pathlib.Path) -> None:
    lines = [
        "ply",
        "format ascii 1.0",
        f"element vertex {len(CORNERS)}",
        *(f"property float {axis}" for axis in "xyz"),
        f"element face {len(FACES)}",
        "property list uchar int vertex_indices",
        "end_header",
        *(" ".join(map(str, c)) for c in CORNERS),
        *("3 " + " ".join(map(str, f)) for f in FACES),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def threemf(path: pathlib.Path) -> None:
    vertices = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in CORNERS)
    triangles = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in FACES)
    package = "http://schemas.openxmlformats.org/package/2006"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            f'<Types xmlns="{package}/content-types"><Default Extension="rels" ContentType='
            '"application/vnd.openxmlformats-package.relationships+xml"/><Default Extension='
            '"model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{package}/relationships"><Relationship Id="r1" '
            'Target="/3D/3dmodel.model" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
            "</Relationships>",
        )
        z.writestr(
            "3D/3dmodel.model",
            '<model unit="millimeter" xmlns='
            '"http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
            f'<object id="1" type="model"><mesh><vertices>{vertices}</vertices>'
            f"<triangles>{triangles}</triangles></mesh></object></resources>"
            '<build><item objectid="1"/></build></model>',
        )


def glb(path: pathlib.Path) -> None:
    corners = b"".join(struct.pack("<3f", *CORNERS[i]) for face in FACES for i in face)
    count = len(FACES) * 3
    scene = {
        "asset": {"version": "2.0"},
        "scenes": [{"nodes": [0]}],
        "scene": 0,
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": len(corners)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(corners)}],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": count,
                "type": "VEC3",
                "min": [0, 0, 0],
                "max": [20, 18, 20],
            }
        ],
    }
    text = json.dumps(scene).encode()
    text += b" " * (-len(text) % 4)
    chunks = struct.pack("<I4s", len(text), b"JSON") + text
    chunks += struct.pack("<I4s", len(corners), b"BIN\0") + corners
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks)


@pytest.fixture
def page(as_admin: LoginPage, driver: WebDriver, settings: Settings) -> ModelDetailPage:
    return ModelDetailPage(driver, settings)


@pytest.fixture
def buoy(page: ModelDetailPage, api: ApiClient) -> dict:
    """A model of the library, open in the viewer."""
    item = media_named(api, "models", "Buoy.stl")
    show(page, item)
    page.wait_for_viewer()
    return item


def show(page: ModelDetailPage, item: dict) -> None:
    page.open_item(item["id"])
    page.wait_loaded(item["filename"])


def looks_the_same(one: Image.Image, other: Image.Image) -> bool:
    """Whether two pictures match, but for the odd pixel along an edge."""
    changed = sum(ImageChops.difference(one, other).histogram()[25:])
    return changed < one.width * one.height / 1000


def wait_until_still(page: ModelDetailPage) -> None:
    """Wait for two looks in a row to be the same: a model coasts after it is let go."""
    last = [page.picture()]

    def still(_driver) -> bool:
        now = page.picture()
        same = looks_the_same(now, last[0])
        last[0] = now
        return same

    waits.wait_for(page.driver, still, message="the model never stopped moving")


# --------------------------------------------------------------------------
# The viewer
# --------------------------------------------------------------------------


def test_a_model_opens_in_the_viewer(page: ModelDetailPage, buoy: dict) -> None:
    assert page.detail("triangles") == "6"
    assert not page.wireframe_on()


@pytest.mark.parametrize(
    "filename, draw", [("Float.ply", ply), ("Float.3mf", threemf), ("Float.glb", glb)]
)
def test_the_viewer_reads_other_formats(
    page: ModelDetailPage, api: ApiClient, destructive: None, filename: str, draw: Draw
) -> None:
    with temporary_media(api, "models", "formats", {filename: draw}) as (_, made):
        show(page, made[filename])
        page.wait_for_viewer()


def test_a_wireframe_shows_only_the_edges(page: ModelDetailPage, buoy: dict) -> None:
    solid = page.ink()
    page.toggle_wireframe()
    assert page.wireframe_on()
    waits.wait_for(page.driver, lambda d: 0 < page.ink() < solid / 2)
    page.toggle_wireframe()
    waits.wait_for(page.driver, lambda d: page.ink() == solid)


def test_the_wireframe_button_is_true_of_the_next_model(
    page: ModelDetailPage, api: ApiClient, buoy: dict
) -> None:
    crab = media_named(api, "models", "Crab Trap.stl")
    solid = page.ink()
    page.toggle_wireframe()
    waits.wait_for(page.driver, lambda d: page.ink() < solid / 2)
    page.next()
    page.wait_loaded(crab["filename"])
    page.wait_for_viewer()
    wait_until_still(page)
    # The two are the same shape, so they have the same amount to draw.
    assert page.wireframe_on() == (page.ink() < solid / 2)


def test_turning_a_model_and_putting_it_back(page: ModelDetailPage, buoy: dict) -> None:
    before = page.picture()
    page.turn()
    waits.wait_for(
        page.driver,
        lambda d: not looks_the_same(page.picture(), before),
        message="dragging never turned the model",
    )
    wait_until_still(page)
    page.click(page.RESET)
    waits.wait_for(
        page.driver,
        lambda d: looks_the_same(page.picture(), before),
        message="the view was never put back",
    )


def test_a_format_without_a_viewer_can_be_downloaded(
    page: ModelDetailPage, api: ApiClient
) -> None:
    item = media_named(api, "models", "Pier Section.obj")
    show(page, item)
    waits.wait_for(page.driver, lambda d: page.has_text(t("models.viewerUnavailable")))
    assert not page.has(page.CANVAS)
    got = page.fetched(page.find(L.text("models.download", tag="a")))
    assert (got["status"], got["size"]) == (200, item["file_size"])


def test_a_damaged_model_says_it_cannot_be_shown(
    page: ModelDetailPage, api: ApiClient, destructive: None
) -> None:
    broken = {"Wreck.glb": lambda path: path.write_bytes(b"not a model at all")}
    with temporary_media(api, "models", "damaged", broken) as (_, made):
        show(page, made["Wreck.glb"])
        waits.wait_for(
            page.driver,
            lambda d: page.has_text(t("models.viewerError")),
            timeout=page.settings.slow_timeout,
        )
        assert not page.has(page.WIREFRAME)


def test_a_very_large_model_waits_to_be_asked(
    page: ModelDetailPage, api: ApiClient, managed_server, destructive: None
) -> None:
    name = unique("large")
    folder = managed_server.library / "models" / name
    folder.mkdir(parents=True)
    try:
        path = folder / "Leviathan.ply"
        ply(path)
        # A byte past the limit, but nothing on the disk: the rest is a hole
        # that comes after the end of the model.
        with path.open("r+b") as f:
            f.truncate(256 * 1024 * 1024 + 1)
        scan(api)
        show(page, media_named(api, "models", "Leviathan.ply"))
        waits.wait_for(page.driver, lambda d: page.has_text(t("models.viewerTooLarge")))
        assert not page.has(page.CANVAS)
        page.click(page.LOAD_ANYWAY)
        page.wait_for_viewer()
    finally:
        remove_folder(api, f"models/{name}")


# --------------------------------------------------------------------------
# What the page knows of a model
# --------------------------------------------------------------------------


@pytest.fixture
def printed(api: ApiClient, destructive: None) -> Iterator[dict[str, dict]]:
    """One model as sites hand them out: with supports, without, and saying nothing."""
    files = {
        "Presupported/Selkie A.stl": media.model,
        "Unsupported/Selkie B.stl": media.model,
        "Selkie C.stl": media.model,
    }
    with temporary_media(api, "models", "selkies", files) as (_, made):
        yield made


def test_supports_are_read_from_the_folder(
    page: ModelDetailPage, printed: dict[str, dict]
) -> None:
    for filename, key in (
        ("Selkie A.stl", "models.presupported"),
        ("Selkie B.stl", "models.unsupported"),
        ("Selkie C.stl", "models.supportUnknown"),
    ):
        show(page, printed[filename])
        assert page.supports() == t(key), filename


def test_correcting_whether_a_model_has_supports(
    page: ModelDetailPage, printed: dict[str, dict]
) -> None:
    item = printed["Selkie C.stl"]
    show(page, item)
    page.change_supports("models.presupported")
    page.change_supports("models.unsupported")
    page.driver.refresh()
    page.wait_loaded(item["filename"])
    assert page.supports() == t("models.unsupported")
    page.change_supports("models.supportUnknown")


def test_marking_a_model_as_adult_content(
    page: ModelDetailPage, api: ApiClient, printed: dict[str, dict]
) -> None:
    item = printed["Selkie C.stl"]
    show(page, item)
    assert not page.find(page.EXPLICIT).is_selected()
    page.click(page.EXPLICIT)
    waits.wait_for(page.driver, lambda d: api.get(f"/models/{item['id']}")["is_explicit"])
    page.driver.refresh()
    page.wait_loaded(item["filename"])
    assert page.find(page.EXPLICIT).is_selected()


def test_switching_between_the_versions_of_a_model(
    page: ModelDetailPage, api: ApiClient, printed: dict[str, dict]
) -> None:
    main, bare = printed["Selkie A.stl"], printed["Selkie B.stl"]
    api.post(
        "/duplicates/link",
        json={
            "resource_type": "model",
            "parent_id": main["id"],
            "children": [{"id": bare["id"], "kind": "unsupported", "label": "For resin"}],
        },
    )
    show(page, main)
    page.wait_for_viewer()
    assert len(page.versions()) == 2
    assert "For resin" in waits.safe_text(page.version(bare["filename"]))
    page.version(bare["filename"]).click()
    page.wait_loaded(bare["filename"])
    assert page.item_id() == bare["id"]
    page.wait_for_viewer()
    assert page.supports() == t("models.unsupported")


def test_a_player_can_look_but_not_change(
    as_user, driver: WebDriver, settings: Settings, api: ApiClient, temp_user: dict
) -> None:
    as_user(temp_user["username"], temp_user["password"])
    page = ModelDetailPage(driver, settings)
    show(page, media_named(api, "models", "brine-hound-alpha.stl"))
    page.wait_for_viewer()
    assert page.supports() == t("models.presupported")
    assert not page.has(page.SUPPORTS)
    assert not page.has(page.EXPLICIT)
