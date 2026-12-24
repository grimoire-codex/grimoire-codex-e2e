"""GrimoireCodexDB's API, as far as Grimoire uses it (backend/codex/client.py)."""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

#: Records in the shape of `GET /{books,systems}/{id}/grimoire`.
BOOKS: dict[str, dict[str, Any]] = {
    "bk_tidewrack": {
        "title": "Tidewrack Core Rules",
        "description": "Dive the drowned city, from GrimoireCodexDB.",
        "authors": ["Odalys Finch", "Perrin Vale"],
        "publisher": "Hollow Lantern Press",
        "year": 2021,
        "genres": ["Nautical Horror"],
        "product_code": "HLP-0001",
    },
    "bk_ninefathoms": {
        "title": "Nine Fathoms",
        "description": "A wreck dive for four, from GrimoireCodexDB.",
        "authors": ["Perrin Vale"],
        "publisher": "Hollow Lantern Press",
        "year": 2022,
    },
}
SYSTEMS: dict[str, dict[str, Any]] = {
    "sy_tidewrack": {
        "name": "Tidewrack",
        "description": "Salvage divers and the city below, from GrimoireCodexDB.",
        "publishers": [{"name": "Hollow Lantern Press", "url": ""}],
        "genres": ["Nautical Horror"],
        "edition": "1st Edition",
        "year": 2021,
    },
    "sy_emberfall": {"name": "Emberfall", "description": "Fire keepers.", "year": 2018},
}


class CodexDB:
    def __init__(self, url: str) -> None:
        self.url = url
        self.reset()

    def reset(self) -> None:
        """Forget submissions and collection marks."""
        self.submitted: list[dict[str, Any]] = []
        self.collection: set[tuple[str, str]] = set()
        self._records = {"books": copy.deepcopy(BOOKS), "systems": copy.deepcopy(SYSTEMS)}

    def handle(self, request: Any, path: str) -> Any:
        if not request.headers.get("authorization", "").startswith("Bearer "):
            return 401, {"error": "Sign in first"}
        parts = path.strip("/").split("/")
        if parts[:2] != ["api", "v1"]:
            return None
        return self._route(request, parts[2:])

    def _route(self, request: Any, parts: list[str]) -> Any:
        method = request.method
        if parts == ["me"]:
            return {"user": {"id": "us_e2e", "name": "e2e-librarian", "role": "editor"}}
        if parts == ["match"]:
            return self._match(request.json())
        if parts == ["search"]:
            return self._search(request.query)
        if parts == ["uploads"]:
            return {"key": f"covers/{hashlib.sha256(request.body).hexdigest()}.webp"}
        if parts[:2] == ["me", "collection"]:
            return self._collection(method, parts[2:], request)
        if parts[0] == "grimoire" and method == "POST":
            return self._submit(parts[1], request.json())
        if len(parts) == 3 and parts[2] == "grimoire":
            record = self._records.get(parts[0], {}).get(parts[1])
            if record is None:
                return None
            return {
                "codex_id": parts[1],
                "codex_url": f"{self.url}/{parts[0]}/{parts[1]}",
                **record,
            }
        return None

    def _match(self, signals: dict[str, Any]) -> dict[str, Any]:
        wanted = json.dumps(signals).lower()
        candidates = [
            {
                "book": {"id": key, "title": rec["title"], "systems": [], "year": rec.get("year")},
                "confidence": 0.95,
                "reasons": ["title"],
            }
            for key, rec in self._records["books"].items()
            if rec["title"].lower() in wanted
        ]
        best = candidates[0]["book"]["id"] if candidates else None
        return {"candidates": candidates, "best": best}

    def _search(self, query: dict[str, list[str]]) -> dict[str, Any]:
        text = query.get("q", [""])[0].lower()
        kind = query.get("type", ["system"])[0]
        found = [
            {"id": key, "name": rec.get("name") or rec.get("title"), "detail": str(rec.get("year"))}
            for key, rec in self._records[f"{kind}s"].items()
            if text and text in (rec.get("name") or rec.get("title", "")).lower()
        ]
        return {"items": found}

    def _submit(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.submitted.append({"kind": kind, **payload})
        n = len(self.submitted)
        codex_id = payload.get("codex_id") or f"{kind[:2]}_new{n:04d}"
        self._records[kind].setdefault(codex_id, {}).update(payload.get("record", {}))
        return {"codex_id": codex_id, "edit": {"id": f"ed_{n:04d}", "status": "applied"}}

    def _collection(self, method: str, parts: list[str], request: Any) -> Any:
        if len(parts) == 2:
            mark = (parts[0], parts[1])
            if method == "DELETE":
                self.collection.discard(mark)
            else:
                self.collection.add(mark)
            return {"ok": True}
        if method in ("PUT", "POST"):
            sent = request.json()
            self.collection = {
                (kind, key) for kind in ("books", "systems") for key in sent.get(kind, [])
            }
        return {
            kind: sum(1 for k, _ in self.collection if k == kind) for kind in ("books", "systems")
        }
