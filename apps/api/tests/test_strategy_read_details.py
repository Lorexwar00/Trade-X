from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import UUID

from app.auth_boundary import AuthenticatedPrincipal
from app.database import StoreNotFound, StorePayloadTooLarge
from app.main import api, app
from asgi_harness import request, response_json


class StrategyReadDetailTests(unittest.TestCase):
    def setUp(self) -> None:
        self.owner = UUID("00000000-0000-0000-0000-000000000201")
        self.strategy_id = UUID("00000000-0000-0000-0000-000000000202")
        self.version_id = UUID("00000000-0000-0000-0000-000000000203")
        self.run_id = UUID("00000000-0000-0000-0000-000000000204")
        self.principal = AuthenticatedPrincipal(self.owner, b"b" * 32)
        self.now = datetime(2025, 2, 1, tzinfo=timezone.utc)

    def test_anonymous_detail_reads_fail_closed_and_are_not_public_schema(self) -> None:
        paths = (
            f"/api/v1/me/strategies/{self.strategy_id}/versions/{self.version_id}",
            f"/api/v1/me/strategies/{self.strategy_id}/runs/{self.run_id}",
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
        self.assertNotIn(
            "/api/v1/me/strategies/{strategy_id}/versions/{version_id}", public_paths,
        )
        self.assertNotIn("/api/v1/me/strategies/{strategy_id}/runs/{run_id}", public_paths)

    def test_version_and_run_details_are_separate_no_store_payloads(self) -> None:
        version = {
            "version_id": self.version_id, "strategy_id": self.strategy_id,
            "version_number": 3, "strategy_name": "Synthetic", "content_hash": "c" * 64,
            "spec": {"rule": "breakout", "parameters": {"window": "20"}},
            "created_at": self.now, "is_active": True,
        }
        run = {
            "run_id": self.run_id, "strategy_id": self.strategy_id,
            "version_id": self.version_id, "run_kind": "backtest",
            "request_hash": "d" * 64, "created_at": self.now,
            "manifest": {"simulation_only": True}, "result": {"trades": []},
            "provenance": {"fixture": "synthetic"},
        }
        with (
            patch("app.main.load_strategy_version_detail", return_value=version) as version_loader,
            patch("app.main.load_strategy_run_detail", return_value=run) as run_loader,
        ):
            version_status, version_headers, version_body = request(
                app, "GET",
                f"/api/v1/me/strategies/{self.strategy_id}/versions/{self.version_id}",
                principal=self.principal,
            )
            run_status, run_headers, run_body = request(
                app, "GET", f"/api/v1/me/strategies/{self.strategy_id}/runs/{self.run_id}",
                principal=self.principal,
            )
            run2_status, _, run2_body = request(
                app, "GET", f"/api/v1/me/strategies/{self.strategy_id}/runs/{self.run_id}",
                principal=self.principal,
            )
        self.assertEqual((version_status, run_status, run2_status), (200, 200, 200))
        self.assertEqual(version_headers["cache-control"], "no-store")
        self.assertEqual(run_headers["cache-control"], "no-store")
        self.assertEqual(response_json(version_body)["version"]["spec"], version["spec"])
        self.assertTrue(response_json(version_body)["version"]["is_active"])
        self.assertEqual(response_json(run_body)["run"]["result"], run["result"])
        self.assertEqual(response_json(run_body)["run"]["manifest"], run["manifest"])
        self.assertEqual(response_json(run_body)["run"]["provenance"], run["provenance"])
        self.assertNotIn("idempotency_key", response_json(run_body)["run"])
        self.assertEqual(response_json(run_body), response_json(run2_body))
        self.assertEqual(version_loader.call_count, 1)
        self.assertEqual(run_loader.call_count, 2)

    def test_foreign_mismatch_is_not_found_and_oversize_has_no_partial_detail(self) -> None:
        version_path = f"/api/v1/me/strategies/{self.strategy_id}/versions/{self.version_id}"
        run_path = f"/api/v1/me/strategies/{self.strategy_id}/runs/{self.run_id}"
        for loader, path in (
            ("load_strategy_version_detail", version_path),
            ("load_strategy_run_detail", run_path),
        ):
            with self.subTest(path=path), patch(f"app.main.{loader}", side_effect=StoreNotFound):
                status, _headers, body = request(app, "GET", path, principal=self.principal)
                self.assertEqual(status, 404)
                self.assertEqual(response_json(body)["error"]["code"], "not_found")
        for loader, path in (
            ("load_strategy_version_detail", version_path),
            ("load_strategy_run_detail", run_path),
        ):
            with patch(f"app.main.{loader}", side_effect=StorePayloadTooLarge):
                status, headers, body = request(app, "GET", path, principal=self.principal)
            self.assertEqual(status, 413)
            self.assertEqual(headers["cache-control"], "no-store")
            self.assertEqual(response_json(body)["error"]["code"], "response_too_large")
            self.assertNotIn("version" if loader.endswith("version_detail") else "run", response_json(body))
