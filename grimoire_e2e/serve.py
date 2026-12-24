"""Run one server with the mock library and services, to look around in by hand.

    python3 -m grimoire_e2e.serve

Prints the address and sign-in, and runs until interrupted. Useful for writing
a test: this is exactly what each pytest worker's server looks like.
"""
from __future__ import annotations

import contextlib
import pathlib
import signal
import tempfile
import time

from .mocks import MockServices
from .server import GrimoireServer, app_repo, check_frontend, prepare_template, running


def main() -> None:
    # A plain `kill` has to take the server down too, as does an interrupt when
    # started in the background, where the shell has it ignored.
    for stop in (signal.SIGTERM, signal.SIGINT):
        signal.signal(stop, signal.default_int_handler)
    if stale := check_frontend(app_repo()):
        print(f"WARNING: {stale}")
    with tempfile.TemporaryDirectory(prefix="grimoire-e2e-serve-") as tmp:
        workdir = pathlib.Path(tmp)
        prepare_template(workdir)
        mocks = MockServices().start()
        with running(GrimoireServer(workdir, mocks)) as server:
            server.admin().use_addon_catalogue(mocks.url("/addons/index.json"))
            settings = server.settings()
            print(f"{server.base_url}  {settings.admin_username} / {settings.admin_password}")
            print(f"mock services: {mocks.origin}\nworking directory: {workdir}", flush=True)
            with contextlib.suppress(KeyboardInterrupt):
                while True:
                    time.sleep(3600)


if __name__ == "__main__":
    main()
