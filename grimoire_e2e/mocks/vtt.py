"""The virtual tabletop the `lantern-vtt` connector add-on sends things to."""
from __future__ import annotations

from typing import Any

#: A key the service accepts, and the campaigns it knows.
API_KEY = "lantern_e2e_0123456789"
CAMPAIGNS = [
    {"id": "vtt-harbour", "name": "Harbour Watch", "role": "GM"},
    {"id": "vtt-guest", "name": "Someone Else's Table", "role": "PLAYER"},
]


class VirtualTabletop:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        #: What arrived, oldest first: `{"kind", "path", "body"}`.
        self.received: list[dict[str, Any]] = []

    def handle(self, request: Any, path: str) -> Any:
        if request.headers.get("x-api-key") != API_KEY:
            return 401, {"message": "That key is not valid here"}
        if path == "/api/campaigns":
            return {"campaigns": CAMPAIGNS}
        if request.method in ("POST", "PUT") and path.startswith("/api/items/"):
            kind = path.split("/")[3]
            self.received.append({"kind": kind, "path": path, "body": request.body})
            return {"item": {"id": f"{kind}-{len(self.received)}"}}
        return 404, {"message": "No such thing"}
