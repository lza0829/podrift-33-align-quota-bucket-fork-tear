from __future__ import annotations

import importlib.util
import unittest

from tests import fixtures_overage as fixtures

_HAS_HTTP = importlib.util.find_spec("fastapi") is not None and importlib.util.find_spec("httpx") is not None


@unittest.skipUnless(_HAS_HTTP, "fastapi/httpx not available")
class OverageApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        cls.client = TestClient(app)

    def setUp(self) -> None:
        fixtures.reset_overage_tables()

    def test_projection_endpoints_support_separate_arms(self) -> None:
        from app.db import db

        with db() as conn:
            fixtures.projection_three_details_two(conn)

        card_response = self.client.post("/api/超额投影/重放", json={"真源": "card"})
        self.assertEqual(card_response.status_code, 200)
        card_state = card_response.json()["超额投影"]
        self.assertEqual(card_state["超额家数"], 3)
        self.assertEqual(card_state["重放超额家数"], 2)

        detail_response = self.client.post("/api/超额投影/重放", json={"真源": "detail"})
        self.assertEqual(detail_response.status_code, 200)
        detail_state = detail_response.json()["超额投影"]
        self.assertEqual(detail_state["超额家数"], 2)
        self.assertEqual(detail_state["投影超额家数"], 2)

        align = self.client.get("/api/对读?arm=card").json()
        self.assertEqual(align["超额家数"], 2)  # detail arm corrected stored card above

    def test_manual_version_conflict_returns_409(self) -> None:
        first = self.client.post("/api/超额投影/手改", json={"超额家数": 4, "expected_version": 1})
        self.assertEqual(first.status_code, 200)
        stale = self.client.post("/api/超额投影/手改", json={"超额家数": 5, "expected_version": 1})
        self.assertEqual(stale.status_code, 409)
        self.assertIn("当前", stale.json()["detail"])

    def test_failed_occupancy_write_does_not_leave_projection_advance(self) -> None:
        response = self.client.post(
            "/api/占用明细",
            json={
                "owner_name": "API半截户",
                "cpu_used": 3,
                "cpu_entitlement": 1,
                "truth_source": "detail",
                "fail_after_write": True,
            },
        )
        self.assertEqual(response.status_code, 500)
        state = self.client.get("/api/超额投影?arm=detail").json()
        self.assertEqual(state["占用明细"], [])
        self.assertEqual(state["超额家数"], 0)
        stele = self.client.get("/api/差额碑").json()["差额碑"]
        self.assertEqual(stele, [])


if __name__ == "__main__":
    unittest.main()
