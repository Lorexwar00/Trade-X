from __future__ import annotations

import json
import unittest
from typing import Any
from unittest.mock import patch
from uuid import UUID

from app.auth_boundary import AuthenticatedPrincipal
from app.main import app as production_app
from app.request_limits import STRATEGY_LAB_MAX_BODY_BYTES


class StrategyLabBodyLimitTests(unittest.IsolatedAsyncioTestCase):
    def _scope(self, *, content_length: int | None = None) -> dict[str, Any]:
        headers = [(b"host", b"testserver"), (b"content-type", b"application/json"), (b"idempotency-key", b"fixture-idempotency-key-0001")]
        if content_length is not None:
            headers.append((b"content-length", str(content_length).encode("ascii")))
        return {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/me/strategies",
            "raw_path": b"/api/v1/me/strategies",
            "query_string": b"",
            "root_path": "",
            "headers": headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
            "state": {},
        }

    async def _request(
        self,
        *,
        chunks: list[dict[str, Any]],
        content_length: int | None = None,
        principal: AuthenticatedPrincipal | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        sent: list[dict[str, Any]] = []
        receive_count = 0

        async def receive() -> dict[str, Any]:
            nonlocal receive_count
            receive_count += 1
            if chunks:
                return chunks.pop(0)
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        scope = self._scope(content_length=content_length)
        if principal is None:
            await production_app(scope, receive, send)
        else:
            async def trusted_test_context(inner_scope, inner_receive, inner_send):
                state = inner_scope.setdefault("state", {})
                state["tx_authenticated_principal"] = principal
                state["tx_csrf_verified"] = True
                await production_app(inner_scope, inner_receive, inner_send)

            await trusted_test_context(scope, receive, send)
        return sent, receive_count

    @staticmethod
    def _start(sent: list[dict[str, Any]]) -> dict[str, Any]:
        return next(message for message in sent if message["type"] == "http.response.start")

    @staticmethod
    def _body(sent: list[dict[str, Any]]) -> bytes:
        return b"".join(
            message.get("body", b"")
            for message in sent
            if message["type"] == "http.response.body"
        )

    async def test_declared_oversize_returns_413_before_receive(self) -> None:
        principal = AuthenticatedPrincipal(
            owner_id=UUID("00000000-0000-0000-0000-000000000001"),
            session_hash=b"x" * 32,
        )
        sent, receive_count = await self._request(
            principal=principal,
            content_length=STRATEGY_LAB_MAX_BODY_BYTES + 1,
            chunks=[],
        )
        start = self._start(sent)
        headers = {name.lower(): value for name, value in start["headers"]}
        envelope = json.loads(self._body(sent))
        self.assertEqual(start["status"], 413)
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertTrue(headers[b"x-request-id"])
        self.assertEqual(envelope["error"]["code"], "request_too_large")
        self.assertEqual(envelope["error"]["request_id"], headers[b"x-request-id"].decode("ascii"))
        self.assertEqual(receive_count, 0)

    async def test_chunked_oversize_returns_413_before_json_or_store(self) -> None:
        principal = AuthenticatedPrincipal(
            owner_id=UUID("00000000-0000-0000-0000-000000000001"),
            session_hash=b"x" * 32,
        )
        prefix = (
            b'{"name":"Oversize fixture","version":'
            b'{"rule":"breakout_20_closes","parameters":{"lookback":"20"},"engine_version":"engine-v1"'
        )
        suffix = b"}}"
        body = prefix + b" " * (STRATEGY_LAB_MAX_BODY_BYTES + 1 - len(prefix) - len(suffix)) + suffix
        chunks = [
            {"type": "http.request", "body": body[:700_000], "more_body": True},
            {"type": "http.request", "body": body[700_000:1_400_000], "more_body": True},
            {"type": "http.request", "body": body[1_400_000:], "more_body": False},
        ]
        with (
            patch("app.main._load_strategy", return_value=None),
            patch("app.main.save_strategy") as save_store,
        ):
            sent, receive_count = await self._request(principal=principal, chunks=chunks)

        start = self._start(sent)
        headers = {name.lower(): value for name, value in start["headers"]}
        envelope = json.loads(self._body(sent))
        self.assertEqual(receive_count, 3)
        self.assertEqual(start["status"], 413)
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertTrue(headers[b"x-request-id"])
        self.assertEqual(envelope["error"]["code"], "request_too_large")
        self.assertEqual(envelope["error"]["request_id"], headers[b"x-request-id"].decode("ascii"))
        save_store.assert_not_called()

    async def test_exact_limit_chunked_json_reaches_create_store_boundary(self) -> None:
        principal = AuthenticatedPrincipal(
            owner_id=UUID("00000000-0000-0000-0000-000000000001"),
            session_hash=b"x" * 32,
        )
        prefix = (
            b'{"name":"Boundary fixture","version":'
            b'{"rule":"breakout_20_closes","parameters":{"lookback":"20"},"engine_version":"engine-v1"'
        )
        suffix = b"}}"
        body = prefix + b" " * (STRATEGY_LAB_MAX_BODY_BYTES - len(prefix) - len(suffix)) + suffix
        chunks = [
            {"type": "http.request", "body": body[:700_000], "more_body": True},
            {"type": "http.request", "body": body[700_000:1_400_000], "more_body": True},
            {"type": "http.request", "body": body[1_400_000:], "more_body": False},
        ]
        stored: dict[str, Any] = {}
        strategy = {"id": "fixture-strategy", "name": "Boundary fixture", "versions": []}

        def save_strategy(*args: Any) -> dict[str, bool]:
            stored["args"] = args
            return {"replayed": False}

        with (
            patch("app.main._load_strategy", side_effect=[None, strategy]),
            patch("app.main.save_strategy", side_effect=save_strategy),
        ):
            sent, receive_count = await self._request(principal=principal, chunks=chunks)

        self.assertEqual(receive_count, 3)
        self.assertEqual(self._start(sent)["status"], 201)
        self.assertIn("args", stored)
        self.assertEqual(stored["args"][3], "Boundary fixture")

    async def test_anonymous_oversize_remains_fail_closed_without_receive(self) -> None:
        sent, receive_count = await self._request(
            content_length=STRATEGY_LAB_MAX_BODY_BYTES + 1,
            chunks=[{"type": "http.request", "body": b"x", "more_body": False}],
        )
        start = self._start(sent)
        self.assertEqual(start["status"], 401)
        self.assertEqual(receive_count, 0)
