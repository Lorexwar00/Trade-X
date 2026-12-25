from __future__ import annotations

import json
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from app.auth_boundary import FailClosedMeMiddleware
from app.main import app as protected_api_app
from app.session_adapter import (
    SESSION_COOKIE_NAME,
    TrustedSessionMiddleware,
    session_cookie_value,
    session_csrf_token,
    session_hash_from_scope,
    session_token_hash,
)
from asgi_harness import request as harness_request, response_json


def request(app, method, path, headers=None, body=b""):
    request_headers = {"host": "trade-x.test"}
    request_headers.update(headers or {})
    return harness_request(app, method, path, headers=request_headers, body=body)


class SessionAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw_token = b"a" * 32
        self.owner_a = uuid4()
        self.owner_b = uuid4()
        self.key = b"k" * 32
        self.trusted_origin = "https://trade-x.test"
        self.downstream_calls = 0
        self.resolver_calls = 0

    def resolver(self, session_hash: bytes):
        self.resolver_calls += 1
        if session_hash == session_token_hash(self.raw_token):
            return self.owner_a
        return None

    def make_app(
        self,
        resolver=None,
        csrf_key: bytes | None = b"k" * 32,
        origins=None,
        public_origin: str | None = None,
    ):
        async def downstream(scope, receive, send):
            self.downstream_calls += 1
            await receive()
            state = scope.get("state", {})
            principal = state.get("tx_authenticated_principal")
            body = json.dumps(
                {
                    "owner_id": str(principal.owner_id) if principal else None,
                    "csrf_verified": state.get("tx_csrf_verified") is True,
                },
                separators=(",", ":"),
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})

        return TrustedSessionMiddleware(
            FailClosedMeMiddleware(downstream),
            resolver or self.resolver,
            csrf_hmac_key=csrf_key,
            public_origin=self.trusted_origin if public_origin is None else public_origin,
            trusted_origins={self.trusted_origin} if origins is None else origins,
        )

    def cookie(self, raw_token: bytes | None = None) -> str:
        token = self.raw_token if raw_token is None else raw_token
        return f"{SESSION_COOKIE_NAME}={session_cookie_value(token)}"

    def test_session_hash_parser_rejects_duplicate_or_malformed_cookie(self) -> None:
        value = session_cookie_value(self.raw_token)
        self.assertEqual(
            session_hash_from_scope(
                {"headers": [(b"cookie", f"{SESSION_COOKIE_NAME}={value}".encode("ascii"))]}
            ),
            session_token_hash(self.raw_token),
        )
        self.assertIsNone(
            session_hash_from_scope(
                {"headers": [(b"cookie", f"{SESSION_COOKIE_NAME}={value}; {SESSION_COOKIE_NAME}={value}".encode("ascii"))]}
            )
        )
        self.assertIsNone(
            session_hash_from_scope(
                {"headers": [(b"cookie", f"{SESSION_COOKIE_NAME}=not-a-session".encode("ascii"))]}
            )
        )

    def test_missing_invalid_revoked_and_expired_sessions_fail_closed(self) -> None:
        app = self.make_app(resolver=lambda _session_hash: None)
        cases = (
            ("missing", {}),
            ("invalid", {"cookie": self.cookie(b"i" * 32)}),
            ("revoked", {"cookie": self.cookie(b"r" * 32)}),
            ("expired", {"cookie": self.cookie(b"e" * 32)}),
        )
        for label, headers in cases:
            with self.subTest(label=label):
                self.downstream_calls = 0
                status, response_headers, body = request(
                    app,
                    "POST",
                    "/api/v1/me/strategies",
                    headers={**headers, "x-owner-id": str(self.owner_b)},
                    body=b'{"owner_id":"spoofed"}',
                )
                self.assertEqual(status, 401)
                self.assertEqual(response_json(body)["error"]["code"], "unauthenticated")
                self.assertEqual(response_headers["cache-control"], "no-store")
                self.assertNotIn("access-control-allow-origin", response_headers)
                self.assertEqual(self.downstream_calls, 0)

    def test_resolver_failure_is_unavailable_and_does_not_call_route(self) -> None:
        def failed(_session_hash: bytes):
            raise RuntimeError("synthetic resolver failure")

        status, headers, body = request(
            self.make_app(resolver=failed),
            "GET",
            "/api/v1/me/strategies",
            headers={"cookie": self.cookie()},
        )
        self.assertEqual(status, 503)
        self.assertEqual(response_json(body)["error"]["code"], "dependency_unavailable")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(self.downstream_calls, 0)

    def test_owner_comes_only_from_resolver_and_private_read_is_no_store(self) -> None:
        status, headers, body = request(
            self.make_app(),
            "GET",
            "/api/v1/me/strategies",
            headers={
                "cookie": self.cookie(),
                "x-owner-id": str(self.owner_b),
                "origin": self.trusted_origin,
            },
            body=json.dumps({"owner_id": str(self.owner_b)}).encode("utf-8"),
        )
        self.assertEqual(status, 200)
        self.assertEqual(response_json(body)["owner_id"], str(self.owner_a))
        self.assertFalse(response_json(body)["csrf_verified"])
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertTrue(headers["x-csrf-token"].startswith("v1."))
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertEqual(self.downstream_calls, 1)

    def test_session_owner_cannot_read_another_owners_strategy(self) -> None:
        strategy_id = uuid4()
        app = TrustedSessionMiddleware(
            protected_api_app,
            self.resolver,
            csrf_hmac_key=self.key,
            public_origin=self.trusted_origin,
            trusted_origins={self.trusted_origin},
        )
        with patch("app.main.load_strategy_detail", return_value=None) as loader:
            status, headers, body = request(
                app,
                "GET",
                f"/api/v1/me/strategies/{strategy_id}",
                headers={
                    "cookie": self.cookie(),
                    "x-owner-id": str(self.owner_b),
                    "origin": self.trusted_origin,
                },
            )
        self.assertEqual(status, 404)
        self.assertEqual(response_json(body)["error"]["code"], "not_found")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(loader.call_args.args[0].owner_id, self.owner_a)
        self.assertEqual(loader.call_args.args[1], strategy_id)

    def test_valid_csrf_is_session_bound_and_only_then_sets_internal_marker(self) -> None:
        session_hash = session_token_hash(self.raw_token)
        token = session_csrf_token(session_hash, self.key)
        status, headers, body = request(
            self.make_app(),
            "POST",
            "/api/v1/me/strategies",
            headers={
                "cookie": self.cookie(),
                "origin": self.trusted_origin,
                "x-csrf-token": token,
            },
            body=b"{}",
        )
        self.assertEqual(status, 200)
        self.assertTrue(response_json(body)["csrf_verified"])
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertIn("x-csrf-token", headers)

    def test_missing_wrong_expired_or_cross_origin_csrf_is_rejected_before_route(self) -> None:
        session_hash = session_token_hash(self.raw_token)
        stale = session_csrf_token(
            session_hash, self.key, int(time.time()) - 901,
        )
        wrong_session = session_csrf_token(
            session_token_hash(b"w" * 32), self.key,
        )
        cases = (
            ("missing_origin", {"x-csrf-token": session_csrf_token(session_hash, self.key)}),
            (
                "allowlisted_but_wrong_destination",
                {
                    "origin": "https://other.test",
                    "x-csrf-token": session_csrf_token(session_hash, self.key),
                },
            ),
            ("missing_token", {"origin": self.trusted_origin}),
            ("wrong_session", {"origin": self.trusted_origin, "x-csrf-token": wrong_session}),
            ("expired_token", {"origin": self.trusted_origin, "x-csrf-token": stale}),
            ("cross_origin", {"origin": "https://attacker.test", "x-csrf-token": session_csrf_token(session_hash, self.key)}),
        )
        app = self.make_app(origins={self.trusted_origin, "https://other.test"})
        for label, csrf_headers in cases:
            with self.subTest(label=label):
                self.downstream_calls = 0
                status, headers, body = request(
                    app,
                    "POST",
                    "/api/v1/me/strategies",
                    headers={"cookie": self.cookie(), **csrf_headers},
                    body=b'{"strategy":"synthetic"}',
                )
                self.assertEqual(status, 403)
                self.assertEqual(response_json(body)["error"]["code"], "csrf_failed")
                self.assertEqual(headers["cache-control"], "no-store")
                self.assertNotIn("access-control-allow-origin", headers)
                self.assertEqual(self.downstream_calls, 0)

    def test_missing_csrf_configuration_is_not_permissive(self) -> None:
        app = self.make_app(csrf_key=None, origins={self.trusted_origin})
        status, headers, body = request(
            app,
            "POST",
            "/api/v1/me/strategies",
            headers={
                "cookie": self.cookie(),
                "origin": self.trusted_origin,
                "x-csrf-token": session_csrf_token(
                    session_token_hash(self.raw_token), self.key,
                ),
            },
            body=b"{}",
        )
        self.assertEqual(status, 503)
        self.assertEqual(response_json(body)["error"]["code"], "dependency_unavailable")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(self.downstream_calls, 0)


if __name__ == "__main__":
    unittest.main()
