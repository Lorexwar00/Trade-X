from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import UUID

from app.auth_boundary import AuthenticatedPrincipal
from app.database import StoreNotFound
from app.main import api, app
from asgi_harness import request, response_json


class StrategyReadPageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.owner = UUID("00000000-0000-0000-0000-000000000101")
        self.strategy_id = UUID("00000000-0000-0000-0000-000000000102")
        self.principal = AuthenticatedPrincipal(self.owner, b"a" * 32)
        self.now = datetime(2025, 1, 1, tzinfo=timezone.utc)

    def test_anonymous_and_client_owner_header_fail_closed(self) -> None:
        paths = (
            f"/api/v1/me/strategies/{self.strategy_id}",
            f"/api/v1/me/strategies/{self.strategy_id}/versions",
        )
        for path in paths:
            with self.subTest(path=path):
                status, headers, body = request(
                    app, "GET", path, headers={"X-Owner-ID": str(self.owner)},
                )
                self.assertEqual(status, 401)
                self.assertEqual(response_json(body)["error"]["code"], "unauthenticated")
                self.assertEqual(headers["cache-control"], "no-store")
        public_paths = api.openapi()["paths"]
        self.assertNotIn("/api/v1/me/strategies/{strategy_id}", public_paths)
        self.assertNotIn("/api/v1/me/strategies/{strategy_id}/versions", public_paths)

    def test_strategy_header_and_version_page_are_bounded_no_store_and_stable(self) -> None:
        strategy = {
            "id": self.strategy_id, "name": "Synthetic", "revision": 2,
            "active_version_id": UUID("00000000-0000-0000-0000-000000000103"),
            "created_at": self.now, "updated_at": self.now,
        }
        newest = {
            "version_id": strategy["active_version_id"], "strategy_id": self.strategy_id,
            "version_number": 2, "strategy_name": "Synthetic", "content_hash": "a" * 64,
            "created_at": self.now, "is_active": True,
        }
        older = {**newest, "version_id": UUID("00000000-0000-0000-0000-000000000104"),
                 "version_number": 1, "is_active": False}
        with (
            patch("app.main.load_strategy_detail", return_value=strategy),
            patch("app.main.load_strategy_versions", side_effect=[([newest], True), ([older], False)]) as versions,
        ):
            strategy_status, strategy_headers, strategy_body = request(
                app, "GET", f"/api/v1/me/strategies/{self.strategy_id}", principal=self.principal,
            )
            page1_status, page1_headers, page1_body = request(
                app, "GET", f"/api/v1/me/strategies/{self.strategy_id}/versions?limit=1",
                principal=self.principal,
            )
            page1 = response_json(page1_body)
            page2_status, _page2_headers, page2_body = request(
                app, "GET",
                f"/api/v1/me/strategies/{self.strategy_id}/versions?limit=1&before_version_number={page1['next_before_version_number']}",
                principal=self.principal,
            )
        self.assertEqual((strategy_status, page1_status, page2_status), (200, 200, 200))
        self.assertEqual(strategy_headers["cache-control"], "no-store")
        self.assertEqual(page1_headers["cache-control"], "no-store")
        self.assertEqual(response_json(strategy_body)["strategy"]["active_version_id"], str(strategy["active_version_id"]))
        self.assertNotIn("versions", response_json(strategy_body)["strategy"])
        self.assertTrue(page1["has_more"])
        self.assertEqual(page1["next_before_version_number"], 2)
        self.assertNotIn("spec", page1["items"][0])
        self.assertEqual(response_json(page2_body)["items"][0]["version_number"], 1)
        self.assertFalse(response_json(page2_body)["has_more"])
        self.assertEqual(versions.call_args_list[1].args[3], 2)

    def test_missing_or_foreign_strategy_returns_not_found(self) -> None:
        with patch("app.main.load_strategy_detail", side_effect=StoreNotFound):
            status, _headers, body = request(
                app, "GET", f"/api/v1/me/strategies/{self.strategy_id}", principal=self.principal,
            )
        self.assertEqual(status, 404)
        self.assertEqual(response_json(body)["error"]["code"], "not_found")
        with patch("app.main.load_strategy_versions", side_effect=StoreNotFound):
            status, _headers, body = request(
                app, "GET", f"/api/v1/me/strategies/{self.strategy_id}/versions", principal=self.principal,
            )
        self.assertEqual(status, 404)
        self.assertEqual(response_json(body)["error"]["code"], "not_found")
