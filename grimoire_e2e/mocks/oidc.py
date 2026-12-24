"""An OpenID Connect provider: discovery, a sign-in page, tokens, userinfo."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

CLIENT_ID = "grimoire-e2e"
CLIENT_SECRET = "e2e-client-secret"
_KEY_ID = "e2e-key"

#: Who can sign in. Each is a button on the provider's page.
PEOPLE: dict[str, dict[str, Any]] = {
    "maren": {
        "sub": "idp-maren",
        "preferred_username": "maren",
        "name": "Maren Holt",
        "email": "maren@e2e.test",
        "email_verified": True,
        "groups": ["player"],
    },
    "tobias": {
        "sub": "idp-tobias",
        "preferred_username": "tobias",
        "name": "Tobias Rill",
        "email": "tobias@e2e.test",
        "email_verified": True,
        "groups": ["gm"],
    },
}


class OidcProvider:
    def __init__(self, issuer: str) -> None:
        self.issuer = issuer
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._codes: dict[str, dict[str, Any]] = {}
        self._tokens: dict[str, dict[str, Any]] = {}

    def env(self, **overrides: str) -> dict[str, str]:
        """Environment that points a Grimoire server at this provider."""
        return {
            "OIDC_ENABLED": "true",
            "OIDC_ISSUER_URL": self.issuer,
            "OIDC_CLIENT_ID": CLIENT_ID,
            "OIDC_CLIENT_SECRET": CLIENT_SECRET,
            "OIDC_AUTO_REGISTER": "true",
            "OIDC_GROUPS_CLAIM": "groups",
            **overrides,
        }

    def handle(self, request: Any, path: str) -> Any:
        if path == "/.well-known/openid-configuration":
            return {
                "issuer": self.issuer,
                "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token",
                "userinfo_endpoint": f"{self.issuer}/userinfo",
                "jwks_uri": f"{self.issuer}/jwks",
                "end_session_endpoint": f"{self.issuer}/logout",
                "response_types_supported": ["code"],
                "subject_types_supported": ["public"],
                "id_token_signing_alg_values_supported": ["RS256"],
            }
        if path == "/jwks":
            public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self._key.public_key()))
            return {"keys": [{**public, "kid": _KEY_ID, "use": "sig", "alg": "RS256"}]}
        if path == "/authorize":
            return self._sign_in_page(request)
        if path == "/approve":
            return self._approve(request)
        if path == "/token":
            return self._token(request)
        if path == "/userinfo":
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            return self._tokens.get(token) or (401, {"error": "invalid_token"})
        if path == "/logout":
            return "<h1>Signed out of the e2e provider</h1>"
        return None

    def _sign_in_page(self, request: Any) -> str:
        carried = "".join(
            f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v[0])}">'
            for k, v in request.query.items()
        )
        buttons = "".join(
            f'<button id="as-{key}" name="person" value="{key}">{person["name"]}</button>'
            for key, person in PEOPLE.items()
        )
        return (
            "<!doctype html><title>e2e provider</title><h1>Sign in as</h1>"
            f'<form action="{self.issuer}/approve">{carried}{buttons}'
            '<button id="deny" name="person" value="">Refuse</button></form>'
        )

    def _approve(self, request: Any) -> Any:
        from .server import Reply

        asked = {k: v[0] for k, v in request.query.items()}
        person = PEOPLE.get(asked.get("person", ""))
        answer = {"state": asked.get("state", "")}
        if person is None:
            answer["error"] = "access_denied"
        else:
            answer["code"] = secrets.token_urlsafe(16)
            self._codes[answer["code"]] = {**asked, "claims": person}
        return Reply(302, headers={"Location": f"{asked['redirect_uri']}?{urlencode(answer)}"})

    def _token(self, request: Any) -> Any:
        form = request.form()
        grant = self._codes.pop(form.get("code", ""), None)
        if grant is None:
            return 400, {"error": "invalid_grant"}
        if challenge := grant.get("code_challenge"):
            digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != challenge:
                return 400, {"error": "invalid_grant", "error_description": "PKCE mismatch"}
        now = int(time.time())
        id_token = jwt.encode(
            {
                "iss": self.issuer,
                "aud": CLIENT_ID,
                "iat": now,
                "exp": now + 600,
                "nonce": grant.get("nonce"),
                **grant["claims"],
            },
            self._key,
            algorithm="RS256",
            headers={"kid": _KEY_ID},
        )
        access = secrets.token_urlsafe(24)
        self._tokens[access] = grant["claims"]
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": 600,
            "id_token": id_token,
        }
