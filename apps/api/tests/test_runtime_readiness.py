from __future__ import annotations

import unittest
from unittest.mock import patch

from app.main import api, app
from asgi_harness import request, response_json


class RuntimeReadinessASGITests(unittest.TestCase):
    def test_liveness_is_independent_of_database_state(self) -> None:
        with patch(
            "app.main.probe_runtime_database_ready",
            side_effect=RuntimeError("synthetic database failure"),
        ) as probe:
            status, headers, body = request(app, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(response_json(body), {"status": "ok"})
        self.assertNotIn("cache-control", headers)
        probe.assert_not_called()

    def test_ready_response_is_generic_no_store_and_hidden_from_openapi(self) -> None:
        with patch("app.main.probe_runtime_database_ready", return_value=True):
            status, headers, body = request(app, "GET", "/health/ready")
        self.assertEqual(status, 200)
        self.assertEqual(response_json(body), {"status": "ready"})
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertNotIn("/health/ready", api.openapi()["paths"])

    def test_false_or_raising_probe_fails_closed_without_details(self) -> None:
        failing_probes = (
            False,
            RuntimeError("synthetic DSN and database details"),
        )
        for probe_result in failing_probes:
            with self.subTest(probe_result=type(probe_result).__name__):
                if isinstance(probe_result, Exception):
                    patcher = patch(
                        "app.main.probe_runtime_database_ready",
                        side_effect=probe_result,
                    )
                else:
                    patcher = patch(
                        "app.main.probe_runtime_database_ready",
                        return_value=probe_result,
                    )
                with patcher:
                    status, headers, body = request(app, "GET", "/health/ready")
                self.assertEqual(status, 503)
                self.assertEqual(response_json(body), {"status": "not_ready"})
                self.assertEqual(headers["cache-control"], "no-store")
                self.assertNotIn("access-control-allow-origin", headers)
                self.assertNotIn(b"DSN", body)
                self.assertNotIn(b"database details", body)


if __name__ == "__main__":
    unittest.main()
