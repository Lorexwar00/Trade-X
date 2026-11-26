import json
import hashlib
import unittest
from uuid import uuid4

from app.auth_boundary import AuthenticatedPrincipal, FailClosedMeMiddleware, sanitized_validation_errors


class AuthBoundaryTests(unittest.TestCase):
    def make_scope(self, path: str, method: str = "GET", state: dict | None = None, headers: list | None = None) -> dict:
        return {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": headers or [],
            "state": state or {},
        }

    def invoke(self, scope: dict) -> tuple[list[dict], bool, bool]:
        messages: list[dict] = []
        downstream_called = False
        receive_called = False

        async def downstream(_scope, _receive, _send):
            nonlocal downstream_called
            downstream_called = True

        app = FailClosedMeMiddleware(downstream)

        async def receive():
            nonlocal receive_called
            receive_called = True
            return {"type": "http.request", "body": b"{invalid-json", "more_body": False}

        async def send(message: dict):
            messages.append(message)

        coroutine = app(scope, receive, send)
        try:
            coroutine.send(None)
        except StopIteration:
            pass
        else:
            self.fail("The ASGI guard unexpectedly suspended on external I/O.")
        return messages, downstream_called, receive_called

    def test_unauthenticated_profile_and_accounts_fail_closed_before_body_parsing(self):
        for method, path in (
            ("GET", "/api/v1/me/profile"),
            ("PATCH", "/api/v1/me/profile"),
            ("GET", "/api/v1/me/accounts"),
            ("POST", "/api/v1/me/orders"),
        ):
            with self.subTest(method=method, path=path):
                messages, downstream_called, receive_called = self.invoke(self.make_scope(path, method))
                self.assertFalse(downstream_called)
                self.assertFalse(receive_called)
                self.assertEqual(messages[0]["status"], 401)
                self.assertIn((b"cache-control", b"no-store"), messages[0]["headers"])
                payload = json.loads(messages[1]["body"])
                self.assertEqual(payload["error"]["code"], "unauthenticated")
                self.assertTrue(payload["error"]["request_id"])

    def test_only_trusted_in_process_principal_passes_guard(self):
        scope = self.make_scope(
            "/api/v1/me/profile",
            state={
                "tx_authenticated_principal": AuthenticatedPrincipal(
                    owner_id=uuid4(), session_hash=hashlib.sha256(uuid4().bytes).digest()
                )
            },
        )
        messages, downstream_called, _receive_called = self.invoke(scope)
        self.assertTrue(downstream_called)
        self.assertEqual(messages, [])

    def test_client_header_or_untyped_state_cannot_supply_identity(self):
        scope = self.make_scope(
            "/api/v1/me/profile",
            state={"tx_authenticated_principal": {"owner_id": str(uuid4())}},
            headers=[(b"x-owner-id", str(uuid4()).encode("ascii"))],
        )
        messages, downstream_called, _receive_called = self.invoke(scope)
        self.assertFalse(downstream_called)
        self.assertEqual(messages[0]["status"], 401)

    def test_principal_requires_opaque_32_byte_session_reference(self):
        with self.assertRaises(ValueError):
            AuthenticatedPrincipal(owner_id=uuid4(), session_hash=b"short")

    def test_unrelated_public_route_is_not_intercepted(self):
        messages, downstream_called, _receive_called = self.invoke(self.make_scope("/health"))
        self.assertTrue(downstream_called)
        self.assertEqual(messages, [])

    def test_non_http_scope_is_not_intercepted(self):
        scope = {"type": "websocket", "path": "/api/v1/me/profile"}
        messages, downstream_called, _receive_called = self.invoke(scope)
        self.assertTrue(downstream_called)
        self.assertEqual(messages, [])

    def test_validation_error_sanitizer_never_reflects_input_values(self):
        fields = sanitized_validation_errors(
            [
                {"loc": ("body", "format_locale"), "msg": "bad", "input": "private-secret", "ctx": {"x": "private-secret"}},
                {"loc": ("body", "attacker-controlled-field-name"), "msg": "extra", "input": "private-secret"},
            ]
        )
        self.assertEqual(
            fields,
            [
                {"path": "format_locale", "code": "invalid_value", "message": "Valore non valido."},
                {"path": "$", "code": "invalid_value", "message": "Valore non valido."},
            ],
        )
        self.assertNotIn("private-secret", repr(fields))
        self.assertNotIn("attacker-controlled-field-name", repr(fields))


if __name__ == "__main__":
    unittest.main()
