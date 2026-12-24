"""A community add-on repository, served from the files in `addons/`.

The files are laid out as in the real repository. The index files, which carry
each download's SHA-256, are worked out when they are asked for, so editing a
definition here needs no second step.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parent / "addons"

#: What the scrapers' made-up site answers, by path.
SOURCES: dict[str, Any] = {
    "/systems.json": [
        {
            "name": "Tidewrack",
            "tagline": "Salvage divers and the city below, from the Wreck Registry.",
            "publisher": "Hollow Lantern Press",
            "year": 2021,
            "genre": ["nautical horror"],
        },
        {"name": "Moth & Marrow", "tagline": "Mend the sky.", "year": 2019, "genre": ["fantasy"]},
    ],
    "/books.json": [
        {
            "name": "Nine Fathoms",
            "summary": "A wreck dive for four, from the Wreck Registry.",
            "authors": ["Perrin Vale"],
            "publisher": "Hollow Lantern Press",
            "year": 2022,
        }
    ],
}


#: Definitions published again since, by file: what is served instead of the file.
_REVISED: dict[pathlib.Path, bytes] = {}


def _read(path: pathlib.Path) -> bytes:
    return _REVISED.get(path) or path.read_bytes()


def _sha(path: pathlib.Path) -> str:
    return hashlib.sha256(_read(path)).hexdigest()


def _load(path: pathlib.Path) -> dict[str, Any]:
    text = _read(path).decode("utf-8")
    return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)


def _entry(path: pathlib.Path, *keys: str) -> dict[str, Any]:
    """The index row for a definition: its own description plus where it is."""
    data = _load(path)
    wanted = ("id", "name", "version", "description", "author", *keys)
    row = {k: data[k] for k in wanted if k in data}
    return {**row, "path": path.relative_to(ROOT).as_posix(), "sha256": _sha(path)}


class AddonCatalogue:
    def publish(self, path: str, version: str) -> None:
        """Release a new version of a definition, until `withdraw`."""
        file = ROOT / path
        current = str(_load(file)["version"])
        _REVISED[file] = _read(file).replace(current.encode(), version.encode(), 1)

    def withdraw(self) -> None:
        """Go back to serving every definition as it is on disk."""
        _REVISED.clear()

    def handle(self, request: Any, path: str) -> Any:
        builders = {
            "/index.json": self._addons,
            "/themes/index.json": self._themes,
            "/templates/index.json": self._templates,
            "/character-sheets/index.json": self._sheets,
            "/content-packs/index.json": self._packs,
            "/gm-screens/index.json": self._screens,
        }
        if path in builders:
            return {"version": 1, "generated": "2026-01-01T00:00:00Z", **builders[path]()}
        file = (ROOT / path.lstrip("/")).resolve()
        if file.is_file() and file.is_relative_to(ROOT):
            return _read(file)
        return None

    def source(self, request: Any) -> Any:
        """The site the scrapers read, reached through the proxy."""
        return SOURCES.get(request.path)

    def _addons(self) -> dict[str, Any]:
        rows = []
        for folder in ("scrapers", "importers", "connectors"):
            for path in sorted((ROOT / folder).glob("*/*.yml")):
                row = _entry(path, "kind", "target")
                row["requires_script"] = False
                if row["kind"] == "character-importer":
                    row.update(
                        target="character",
                        sheet=_load(path)["importer"]["sheet"],
                        user_installable=True,
                    )
                rows.append(row)
        return {"addons": rows}

    def _themes(self) -> dict[str, Any]:
        rows = []
        for path in sorted((ROOT / "themes").glob("*/*.json")):
            row = _entry(path, "mode", "app_mode")
            row["modes"] = sorted(_load(path)["variants"])
            rows.append(row)
        return {"themes": rows}

    def _templates(self) -> dict[str, Any]:
        rows, folders = [], []
        for folder in sorted(p for p in (ROOT / "templates").iterdir() if p.is_dir()):
            folders.append({"path": folder.name, "name": _load(folder / "_folder.yml")["name"]})
            for path in sorted(folder.glob("*/*.yml")):
                body = path.with_suffix(".md")
                rows.append(
                    {
                        **_entry(path, "category", "system"),
                        "folder": folder.name,
                        "body_path": body.relative_to(ROOT).as_posix(),
                        "body_sha256": _sha(body),
                    }
                )
        return {"folders": folders, "templates": rows}

    def _sheets(self) -> dict[str, Any]:
        rows = []
        for path in sorted((ROOT / "character-sheets").glob("*/*.json")):
            row = _entry(path, "system", "license", "attribution")
            row.update(
                custom_layout=False,
                custom_mobile_layout=False,
                field_count=len(_load(path)["fields"]),
            )
            rows.append(row)
        return {"sheets": rows}

    def _packs(self) -> dict[str, Any]:
        rows = []
        for folder in sorted(p for p in (ROOT / "content-packs").iterdir() if p.is_dir()):
            meta = _load(folder / "_meta.json")
            files = sorted(folder.glob("*.json"))
            content = [p for p in files if p.name != "_meta.json"]
            rows.append(
                {
                    **meta,
                    "files": [
                        {
                            "name": p.name,
                            "path": p.relative_to(ROOT).as_posix(),
                            "sha256": _sha(p),
                            "bytes": p.stat().st_size,
                        }
                        for p in files
                    ],
                    "content_types": [p.stem for p in content],
                    "entry_count": sum(len(json.loads(p.read_text())) for p in content),
                }
            )
        return {"packs": rows}

    def _screens(self) -> dict[str, Any]:
        rows = []
        for path in sorted((ROOT / "gm-screens").glob("*/*.json")):
            row = _entry(path, "system", "license", "attribution")
            row["panel_count"] = len(_load(path)["panels"])
            rows.append(row)
        return {"screens": rows}
