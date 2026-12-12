"""Wire-level checks against docs/openapi-v1-candidate.yaml (DF-03 parity)."""

import asyncio
import hashlib
import os
import unittest
from unittest import mock
from uuid import UUID, uuid4

from app.auth_boundary import AuthenticatedPrincipal
from app.cursor import MAX_CURSOR_LENGTH, InvalidCursor, decode_account_cursor
from app.main import app
from tests.asgi_harness import request, response_json


def _principal() -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(owner_id=uuid4(), session_hash=hashlib.sha256(uuid4().bytes).digest())


def _assert_uuid(test: unittest.TestCase, value: str) -> None:
    test.assertEqual(str(UUID(value)), value, "X-Request-ID must be a canonical UUID string")


class RequestIdHeaderTests(unittest.TestCase):
    def test_every_response_carries_a_server_generated_uuid(self):
        cases = (
            ("public 200", "GET", "/health", None, 200),
            ("unknown route 404", "GET", "/does-not-exist", None, 404),
            ("method not allowed 405", "DELETE", "/health", None, 405),
            ("fail-closed 401", "GET", "/api/v1/me/accounts", None, 401),
            ("validation 400", "GET", "/api/v1/me/accounts?limit=0", _principal(), 400),
        )
        for label, method, path, principal, status in cases:
            with self.subTest(label):
                got_status, headers, _body = request(app, method, path, principal=principal)
                self.assertEqual(got_status, status)
                self.assertIn("x-request-id", headers)
                _assert_uuid(self, headers["x-request-id"])

    def test_error_envelope_repeats_the_header_value(self):
        for principal, path in ((None, "/api/v1/me/profile"), (_principal(), "/api/v1/me/accounts?limit=0")):
            with self.subTest(path=path, authenticated=principal is not None):
                _status, headers, body = request(app, "GET", path, principal=principal)
                self.assertEqual(response_json(body)["error"]["request_id"], headers["x-request-id"])

    def test_unexpected_500_still_carries_the_header(self):
        principal = _principal()
        sent: list[dict] = []

        async def run() -> None:
            scope = {
                "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
                "scheme": "http", "path": "/api/v1/me/accounts", "raw_path": b"/api/v1/me/accounts",
                "query_string": b"", "root_path": "", "headers": [(b"host", b"testserver")],
                "client": ("127.0.0.1", 1), "server": ("testserver", 80),
                "state": {"tx_authenticated_principal": principal},
            }

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                sent.append(message)

            await app(scope, receive, send)

        with mock.patch("app.main.load_accounts", side_effect=RuntimeError("boom")):
            # Starlette re-raises after sending the 500 so the server can log it.
            with self.assertRaises(RuntimeError):
                asyncio.run(run())
        start = next(m for m in sent if m["type"] == "http.response.start")
        self.assertEqual(start["status"], 500)
        headers = {k.decode(): v.decode() for k, v in start["headers"]}
        _assert_uuid(self, headers["x-request-id"])
        body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        self.assertEqual(response_json(body)["error"]["request_id"], headers["x-request-id"])

    def test_client_supplied_id_is_ignored_and_ids_are_unique(self):
        spoofed = str(uuid4())
        _s1, first, _b1 = request(app, "GET", "/health", headers={"X-Request-ID": spoofed})
        _s2, second, _b2 = request(app, "GET", "/health")
        self.assertNotEqual(first["x-request-id"], spoofed)
        self.assertNotEqual(first["x-request-id"], second["x-request-id"])
        self.assertEqual(list(first).count("x-request-id"), 1)


class AccountCursorLengthTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"TX_CURSOR_HMAC_KEY": "ab" * 32})
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _cursor(length: int) -> str:
        signature = "A" * 43
        return "A" * (length - len(signature) - 1) + "." + signature

    def test_cap_matches_openapi_spec(self):
        self.assertEqual(MAX_CURSOR_LENGTH, 2048)

    def test_cursor_over_2048_characters_is_rejected_as_validation_error(self):
        for length in (2049, 3072):
            with self.subTest(length=length), mock.patch("app.main.load_accounts") as load:
                status, _headers, body = request(
                    app, "GET", f"/api/v1/me/accounts?cursor={self._cursor(length)}", principal=_principal()
                )
                self.assertEqual(status, 400)
                self.assertEqual(response_json(body)["error"]["code"], "validation_error")
                load.assert_not_called()

    def test_cursor_of_exactly_2048_characters_reaches_the_decoder(self):
        with mock.patch("app.main.load_accounts") as load:
            status, _headers, body = request(
                app, "GET", f"/api/v1/me/accounts?cursor={self._cursor(2048)}", principal=_principal()
            )
        self.assertEqual(status, 400)
        self.assertEqual(response_json(body)["error"]["code"], "invalid_cursor")
        load.assert_not_called()

    def test_decoder_rejects_overlong_token_directly(self):
        with self.assertRaises(InvalidCursor):
            decode_account_cursor(self._cursor(MAX_CURSOR_LENGTH + 1), uuid4(), 50)


if __name__ == "__main__":
    unittest.main()
