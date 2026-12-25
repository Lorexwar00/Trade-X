from __future__ import annotations

import unittest
from datetime import datetime, timezone
from urllib.parse import urlencode
from uuid import UUID
from unittest.mock import patch

from app.auth_boundary import AuthenticatedPrincipal
from app.cursor import encode_strategy_cursor
from app.main import app
from asgi_harness import request, response_json


class StrategySummaryPagingTests(unittest.TestCase):
    def setUp(self) -> None:
        key_patch = patch.dict("os.environ", {"TX_CURSOR_HMAC_KEY": "a" * 64})
        key_patch.start()
        self.addCleanup(key_patch.stop)
        self.owner = UUID("00000000-0000-0000-0000-000000000001")
        self.other = UUID("00000000-0000-0000-0000-000000000002")
        self.principal = AuthenticatedPrincipal(self.owner, b"a" * 32)
        self.now = datetime(2025, 1, 1, tzinfo=timezone.utc)

    def test_actual_app_advances_pages_with_bounded_summaries(self) -> None:
        first = {"id": UUID(int=2), "name": "first", "revision": 1, "active_version_id": None,
                 "created_at": self.now, "updated_at": self.now}
        second = {"id": UUID(int=1), "name": "second", "revision": 1, "active_version_id": None,
                  "created_at": self.now, "updated_at": self.now}
        with patch("app.main.load_strategy_summaries", side_effect=[([first], True), ([second], False)]) as loader:
            status1, _, body1 = request(app, "GET", "/api/v1/me/strategies?limit=1", principal=self.principal)
            page1 = response_json(body1)
            status2, _, body2 = request(
                app, "GET", "/api/v1/me/strategies?" + urlencode({"limit": 1, "cursor": page1["next_cursor"]}),
                principal=self.principal,
            )
            page2 = response_json(body2)
        self.assertEqual((status1, status2), (200, 200))
        self.assertEqual([page1["items"][0]["id"], page2["items"][0]["id"]], [str(UUID(int=2)), str(UUID(int=1))])
        self.assertTrue(page1["has_more"])
        self.assertFalse(page2["has_more"])
        self.assertNotIn("versions", page1["items"][0])
        self.assertNotIn("promotions", page1["items"][0])
        self.assertEqual(loader.call_args_list[1].args[2], (self.now, UUID(int=2)))

    def test_actual_app_rejects_invalid_owner_and_limit_cursors_before_store(self) -> None:
        foreign = encode_strategy_cursor(self.other, self.now, UUID(int=9), 1)
        valid = encode_strategy_cursor(self.owner, self.now, UUID(int=9), 1)
        with patch("app.main.load_strategy_summaries") as loader:
            cases = (
                urlencode({"limit": 1, "cursor": "bad"}),
                urlencode({"limit": 1, "cursor": foreign}),
                urlencode({"limit": 2, "cursor": valid}),
            )
            responses = [request(app, "GET", "/api/v1/me/strategies?" + query, principal=self.principal) for query in cases]
        self.assertEqual([item[0] for item in responses], [400, 400, 400])
        self.assertTrue(all(response_json(item[2])["error"]["code"] == "invalid_cursor" for item in responses))
        loader.assert_not_called()
