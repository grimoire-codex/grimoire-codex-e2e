"""Stand-ins for the services Grimoire talks to, so a run needs no internet.

`MockServices` is one small HTTP server with a section per service:

    /addons/   a community add-on repository (index, themes, sheets, ...)
    /codex/    GrimoireCodexDB's API
    /oidc/     an OpenID Connect provider with its own sign-in page
    /vtt/      a virtual tabletop that a connector add-on sends things to

It is also the proxy the server under test is given for everything else: a
request to a made-up host such as `catalogue.e2e.test` is answered here, and
one to a real host is refused. `refused` lists those.

Every request is recorded, so a test can check what Grimoire actually sent.
"""
from .server import MockServices, Recorded

__all__ = ["MockServices", "Recorded"]
