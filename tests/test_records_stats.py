from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cgapi import create_app


class RecordsAndStatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "records.db"
        self.app = create_app(
            {
                "db_path": str(self.db_path),
                "enforce_schedule": False,
                "captcha_mode": "off",
            }
        )
        self.client = self.app.test_client()
        self.client.post("/api/login", json={"student_id": "2023210001", "password": "123456"})

    def tearDown(self) -> None:
        self.app.extensions["cgapi_jobs"].shutdown()
        self.tmpdir.cleanup()

    def test_terms_and_records_analysis_and_audit_tracking(self) -> None:
        terms_res = self.client.get("/api/terms")
        self.assertEqual(terms_res.status_code, 200)
        terms = terms_res.get_json()["terms"]
        self.assertGreaterEqual(len(terms), 2)
        self.assertTrue(any(t["current"] for t in terms))

        rec_res = self.client.post("/api/records", json={})
        self.assertEqual(rec_res.status_code, 200)
        body = rec_res.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["term"]["current"])

        rows = body["records"]["data"]
        self.assertGreaterEqual(len(rows), 7)

        # Verify revoked record exposes changed_from_valid=True
        revoked = next(r for r in rows if r["id"] == "rec-001-revoked")
        self.assertTrue(revoked["audit"]["available"])
        self.assertTrue(revoked["audit"]["changed_from_valid"])
        self.assertEqual(len(revoked["audit"]["events"]), 2)

        # Verify analysis structure matches frontend expectations
        analysis = body["analysis"]
        self.assertGreaterEqual(len(analysis["reasons"]), 2)
        self.assertGreaterEqual(analysis["timing"]["outside_daily_hours"], 1)
        self.assertIn("odometer", analysis["valid_ranges"])
        self.assertIn("avgSpeed", analysis["valid_ranges"])
        self.assertIn("stepMinute", analysis["valid_ranges"])
        self.assertRegex(
            analysis["rules"]["source"],
            r"^https://tyxy\.njtech\.edu\.cn/info/1175/\d+\.htm$",
        )

        # Query past semester explicitly
        past_id = next(t["id"] for t in terms if not t["current"])
        past_res = self.client.post("/api/records", json={"term_id": past_id})
        self.assertEqual(past_res.status_code, 200)
        past_body = past_res.get_json()
        self.assertEqual(past_body["term"]["id"], past_id)
        self.assertGreaterEqual(len(past_body["records"]["data"]), 1)


if __name__ == "__main__":
    unittest.main()
