"""Maps, tokens, audio and 3D models, drawn or synthesised from nothing."""
from __future__ import annotations

import base64
import io
import json
import math
import pathlib
import struct
import wave

from PIL import Image, ImageDraw


def _hue(seed: str) -> tuple[int, int, int]:
    h = sum(ord(c) * (i + 3) for i, c in enumerate(seed))
    return (70 + h % 120, 70 + h // 5 % 120, 70 + h // 25 % 120)


def _battlemap(name: str, cols: int, rows: int, cell: int) -> Image.Image:
    img = Image.new("RGB", (cols * cell, rows * cell), _hue(name))
    draw = ImageDraw.Draw(img)
    for x in range(0, img.width, cell):
        draw.line((x, 0, x, img.height), fill=(30, 30, 30))
    for y in range(0, img.height, cell):
        draw.line((0, y, img.width, y), fill=(30, 30, 30))
    draw.rectangle(
        (cell * 2, cell * 2, img.width - cell * 2, img.height - cell * 2),
        outline="white",
        width=5,
    )
    draw.text((cell * 2 + 12, cell * 2 + 12), name, fill="white", font_size=26)
    return img


def map_image(path: pathlib.Path, cols: int = 16, rows: int = 12, cell: int = 50) -> None:
    """A gridded battlemap; the format follows the extension."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = _battlemap(path.stem, cols, rows, cell)
    if path.suffix == ".gif":
        frames = [img, img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)]
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=400, loop=0)
    else:
        img.save(path, quality=80)


def uvtt(path: pathlib.Path, cols: int = 16, rows: int = 12, cell: int = 50) -> None:
    """A Universal VTT export with two walls, a door and a light."""
    path.parent.mkdir(parents=True, exist_ok=True)
    out = io.BytesIO()
    _battlemap(path.stem, cols, rows, cell).save(out, "PNG")

    def pt(x: float, y: float) -> dict[str, float]:
        return {"x": x, "y": y}

    path.write_text(
        json.dumps(
            {
                "format": 0.3,
                "resolution": {
                    "map_origin": pt(0, 0),
                    "map_size": pt(cols, rows),
                    "pixels_per_grid": cell,
                },
                "line_of_sight": [[pt(2, 2), pt(8, 2)], [pt(8, 2), pt(8, 8)]],
                "objects_line_of_sight": [],
                "portals": [
                    {
                        "position": pt(8, 5),
                        "bounds": [pt(8, 4.5), pt(8, 5.5)],
                        "rotation": 0,
                        "closed": True,
                        "freestanding": False,
                    }
                ],
                "lights": [
                    {
                        "position": pt(5, 5),
                        "range": 4,
                        "intensity": 1,
                        "color": "ffeccd8b",
                        "shadows": True,
                    }
                ],
                "environment": {"baked_lighting": False, "ambient_light": "ffffffff"},
                "image": base64.b64encode(out.getvalue()).decode("ascii"),
            }
        ),
        encoding="utf-8",
    )


#: Two seconds of plain blue as VP8, 160x120. Nothing here can encode video, so the clip
#: is carried ready-made.
_CLIP = (
    "GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAALcEU2bdLpNu4tTq4QVSalmU6yBoU"
    "27i1OrhBZUrmtTrIHGTbuMU6uEElTDZ1OsggEiTbuMU6uEHFO7a1OsggLG7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAVSalmoCrXsYMPQkBNgIRMYXZmV0GETGF2ZkSJiECfQAAAAAAAFlSua9euAQAAAAAAAE7XgQFzxYgAAAAA"
    "AAAAAZyBACK1nIN1bmSIgQCGhVZfVlA4g4EBI+ODhAvrwgDgkLCBoLqBeJqBAlWwhFW5gQFV7oEA7AEAAAAAAAACAA"
    "ASVMNn0HNzzWPAi2PFiAAAAAAAAAABZ8iYRaOHRU5DT0RFUkSHi0xhdmMgbGlidnB4Z8ihRaOIRFVSQVRJT05Eh5Mw"
    "MDowMDowMi4wMDAwMDAwMDAAH0O2dUFJ54EAo9qBAACAEAcAnQEqoAB4AABHCIWFiIWEiAICAnWqA/gCBpORFXaVCc"
    "UtKhOKWlQnFLSoTilpUJxS0qE4paVCcUtKhOKWlKAA/v6UgH/npmvMH+Tn/zsGxLteAACjmIEAyAARAgABEBAAGAAY"
    "WC/0AAiAgQywAKOYgQGQABECAAEQEAAYABhYL/QACICBDLAAo5iBAlgAEQIAARAQABgAGFgv9AAIgIEMsACjmIEDIA"
    "ARAgABEBAAGAAYWC/0AAiAgQywAKOYgQPoABECAAEQEAAYABhYL/QACICBDLAAo5iBBLAAEQIAARAQABgAGFgv9AAI"
    "gIEMsACjmIEFeAARAgABEBAUYABhYL/QACICBDLAAKOYgQZAABECAAEQEAAYABhYL/QACICBDLAAo5iBBwgAEQIAAR"
    "AQABgAGFgv9AAIgIEMsAAcU7trkbuPs4EAt4r3gQHxggF38IED"
)


def video(path: pathlib.Path) -> None:
    """An animated map, too small to be worth looking at."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64decode(_CLIP))


def token(path: pathlib.Path, size: int = 280) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((6, 6, size - 6, size - 6), fill=(*_hue(path.stem), 255))
    draw.text((size // 4, size // 2 - 16), path.stem[:9], fill="white", font_size=26)
    if path.suffix in (".jpg", ".jpeg"):
        img = img.convert("RGB")
    img.save(path)


def frame(path: pathlib.Path, size: int = 400) -> None:
    """A ring with a transparent middle, for the token editor."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse(
        (8, 8, size - 8, size - 8), outline=(*_hue(path.stem), 255), width=34
    )
    img.save(path)


def cover(path: pathlib.Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (300, 300), _hue(path.parent.name)).save(path)


def audio(path: pathlib.Path, seconds: float = 4.0, pitch: int = 220) -> None:
    """A quiet sine tone as WAV, the one format the standard library can write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rate = 8000
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(
            b"".join(
                struct.pack("<h", int(3000 * math.sin(2 * math.pi * pitch * i / rate)))
                for i in range(int(rate * seconds))
            )
        )


#: Corners and faces of a square-based pyramid, enough to render and orbit.
_CORNERS = ((0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0), (10, 10, 24))
_FACES = ((0, 2, 1), (0, 3, 2), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4))


def model(path: pathlib.Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".obj":
        lines = [f"v {x} {y} {z}" for x, y, z in _CORNERS]
        lines += ["f " + " ".join(str(i + 1) for i in face) for face in _FACES]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return
    out = bytearray(b"e2e mock model".ljust(80, b"\0") + struct.pack("<I", len(_FACES)))
    for face in _FACES:
        out += struct.pack("<3f", 0, 0, 0)
        for i in face:
            out += struct.pack("<3f", *_CORNERS[i])
        out += struct.pack("<H", 0)
    path.write_bytes(bytes(out))
