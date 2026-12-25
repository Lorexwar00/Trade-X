from __future__ import annotations

import unittest
from datetime import datetime, timezone
from urllib.parse import urlencode
from uuid import UUID
from unittest.mock import patch

from app.auth_boundary import AuthenticatedPrincipal
from app.cursor import encode_strategy_run_cursor
from app.main import app
from asgi_harness import request, response_json


class StrategyRunHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        key_patch = patch.dict("os.environ", {"TX_CURSOR_HMAC_KEY": "a" * 64})
        key_patch.start()
        self.addCleanup(key_patch.stop)
        self.owner = UUID("00000000-0000-0000-0000-000000000001")
        self.strategy_id = UUID("00000000-0000-0000-0000-000000000002")
        self.other_strategy_id = UUID("00000000-0000-0000-0000-000000000003")
        self.principal = AuthenticatedPrincipal(self.owner, b"a" * 32)
        self.now = datetime(2025, 1, 1, tzinfo=timezone.utc)

    def test_actual_app_pages_bounded_history_and_rejects_bound_cursor_errors(self) -> None:
        first = {"run_id": UUID(int=2), "strategy_id": self.strategy_id, "version_id": UUID(int=9),
                 "run_kind": "backtest", "request_hash": "a" * 64, "created_at": self.now}
        second = {"run_id": UUID(int=1), "strategy_id": self.strategy_id, "version_id": UUID(int=9),
                  "run_kind": "backtest", "request_hash": "b" * 64, "created_at": self.now}
        with patch("app.main.load_strategy_runs", side_effect=[([first], True), ([second], False)]) as loader:
            status1, _, body1 = request(
                app, "GET", f"/api/v1/me/strategies/{self.strategy_id}/runs?limit=1", principal=self.principal
            )
            page1 = response_json(body1)
            status2, _, body2 = request(
                app,
                "GET",
                f"/api/v1/me/strategies/{self.strategy_id}/runs?" + urlencode({"limit": 1, "cursor": page1["next_cursor"]}),
                principal=self.principal,
            )
            page2 = response_json(body2)
        self.assertEqual((status1, status2), (200, 200))
        self.assertEqual([page1["items"][0]["run_id"], page2["items"][0]["run_id"]], [str(UUID(int=2)), str(UUID(int=1))])
        self.assertTrue(page1["has_more"])
        self.assertFalse(page2["has_more"])
        self.assertNotIn("manifest", page1["items"][0])
        self.assertNotIn("result", page1["items"][0])
        self.assertNotIn("provenance", page1["items"][0])
        self.assertEqual(loader.call_args_list[1].args[3], (self.now, UUID(int=2)))

        wrong_strategy = encode_strategy_run_cursor(self.owner, self.other_strategy_id, self.now, UUID(int=1), 1)
        wrong_owner = encode_strategy_run_cursor(UUID(int=77), self.strategy_id, self.now, UUID(int=1), 1)
        wrong_limit = encode_strategy_run_cursor(self.owner, self.strategy_id, self.now, UUID(int=1), 1)
        with patch("app.main.load_strategy_runs") as not_called:
            queries = [
                {"limit": 1, "cursor": "bad"},
                {"limit": 1, "cursor": wrong_strategy},
                {"limit": 1, "cursor": wrong_owner},
                {"limit": 2, "cursor": wrong_limit},
            ]
            responses = [
                request(app, "GET", f"/api/v1/me/strategies/{self.strategy_id}/runs?" + urlencode(query), principal=self.principal)
                for query in queries
            ]
        self.assertEqual([response[0] for response in responses], [400, 400, 400, 400])
        not_called.assert_not_called()
