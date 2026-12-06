from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from cgapi import create_app
from cgapi.config import BEIJING_TZ


class PreviewAndJobsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "jobs.db"
        self.app = create_app(
            {
                "db_path": str(self.db_path),
                "enforce_schedule": False,
                "time_scale": 2000.0,
                "review_delay_sec": 1.0,
                "captcha_mode": "off",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.app.extensions["cgapi_jobs"].shutdown()
        self.tmpdir.cleanup()

    def _login(self, student_id: str, password: str = "123456") -> None:
        res = self.client.post("/api/login", json={"student_id": student_id, "password": password})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["ok"])

    def test_preview_skips_drift_route_and_uses_current_term(self) -> None:
        self._login("2023210001")
        res = self.client.post("/api/preview", json={})
        self.assertEqual(res.status_code, 200)
        plan = res.get_json()["plan"]
        self.assertEqual(plan["reference_scope"], "current")
        self.assertEqual(plan["skipped_count"], 1)
        self.assertIsNone(plan["blocker"])
        self.assertGreater(plan["distance_km"], 2.0)

    def test_preview_falls_back_to_history_term(self) -> None:
        self._login("2023210002")
        res = self.client.post("/api/preview", json={})
        self.assertEqual(res.status_code, 200)
        plan = res.get_json()["plan"]
        self.assertEqual(plan["reference_scope"], "history")
        self.assertEqual(plan["skipped_count"], 1)

    def test_preview_returns_reference_checks_when_no_route_valid(self) -> None:
        self._login("2023210003")
        res = self.client.post("/api/preview", json={})
        self.assertEqual(res.status_code, 400)
        body = res.get_json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["checked_count"], 2)
        self.assertEqual(len(body["reference_checks"]), 2)
        self.assertIn("deviation_percent", body["reference_checks"][0])

    def test_custom_distance_and_duration_validation(self) -> None:
        self._login("2023210001")
        bad_speed = self.client.post("/api/preview", json={"target_km": 5.0, "duration_min": 10.0})
        self.assertEqual(bad_speed.status_code, 400)

        good = self.client.post("/api/preview", json={"target_km": 3.0, "duration_min": 18.0})
        self.assertEqual(good.status_code, 200)
        plan = good.get_json()["plan"]
        self.assertEqual(plan["distance_km"], 3.0)
        self.assertEqual(plan["duration_sec"], 1080)
        self.assertIn("3.0 公里", plan["distance_note"])

    def test_schedule_blocker_outside_daily_hours(self) -> None:
        strict_app = create_app(
            {
                "db_path": str(Path(self.tmpdir.name) / "strict.db"),
                "enforce_schedule": True,
                "captcha_mode": "off",
            }
        )
        try:
            provider = strict_app.extensions["cgapi_provider"]
            user = {"student_id": "2023210001", "student_name": "林知行"}
            late_night = datetime(2026, 12, 6, 23, 15, 0, tzinfo=BEIJING_TZ).timestamp()
            result = provider.preview_run(user, None, None, now_ts=late_night)
            self.assertTrue(result.ok)
            self.assertIsNotNone(result.plan["blocker"])
            self.assertIn("06:00–22:30", result.plan["blocker"])

            after_end = datetime(2026, 12, 25, 10, 0, 0, tzinfo=BEIJING_TZ).timestamp()
            result2 = provider.preview_run(user, None, None, now_ts=after_end)
            self.assertTrue(result2.ok)
            self.assertIn("2026-12-20", result2.plan["blocker"])
        finally:
            strict_app.extensions["cgapi_jobs"].shutdown()

    def test_full_job_lifecycle_to_finished_and_stats_increment(self) -> None:
        self._login("2023210001")
        before_stats = self.client.get("/api/stats").get_json()["stats"]
        self.assertEqual(before_stats["submitted_count"], 0)

        plan = self.client.post("/api/preview", json={"target_km": 2.5, "duration_min": 15}).get_json()["plan"]
        sub = self.client.post("/api/submit", json={"preview_id": plan["preview_id"]})
        self.assertEqual(sub.status_code, 200)
        job_id = sub.get_json()["job"]["id"]

        # Wait for fast-scaled job to finish lifecycle
        final_job = None
        deadline = time.time() + 5.0
        while time.time() < deadline:
            res = self.client.get("/api/job").get_json()
            self.assertTrue(res["ok"])
            self.assertIsInstance(res["server_time"], float)
            final_job = res["job"]
            if final_job and final_job["state"] == "finished":
                break
            time.sleep(0.05)

        self.assertIsNotNone(final_job)
        self.assertEqual(final_job["id"], job_id)
        self.assertEqual(final_job["state"], "finished")
        self.assertIsNotNone(final_job["record"])
        self.assertEqual(final_job["record"]["isValid"], "1")
        self.assertEqual(final_job["record"]["tip"], "运动有效")

        after_stats = self.client.get("/api/stats").get_json()["stats"]
        self.assertEqual(after_stats["running_count"], 0)
        self.assertEqual(after_stats["submitted_count"], 1)

    def test_cancel_running_job_and_restart_abort(self) -> None:
        # Slow app to test cancel & startup abort
        slow_db = Path(self.tmpdir.name) / "slow.db"
        slow_app = create_app(
            {
                "db_path": str(slow_db),
                "enforce_schedule": False,
                "time_scale": 1.0,
                "captcha_mode": "off",
            }
        )
        try:
            c = slow_app.test_client()
            c.post("/api/login", json={"student_id": "2023210001", "password": "123456"})
            plan = c.post("/api/preview", json={}).get_json()["plan"]
            c.post("/api/submit", json={"preview_id": plan["preview_id"]})

            stats = c.get("/api/stats").get_json()["stats"]
            self.assertEqual(stats["running_count"], 1)

            cancel = c.post("/api/job/cancel", json={})
            self.assertEqual(cancel.status_code, 200)
            self.assertEqual(cancel.get_json()["job"]["state"], "cancelled")

            # Simulate leftover running job across server restart
            slow_app.extensions["cgapi_storage"].create_job(
                {
                    "id": "job-stale-1",
                    "student_id": "2023210001",
                    "state": "running",
                    "distance_km": 2.4,
                    "duration_sec": 840,
                    "created_at": time.time(),
                    "message": "running",
                }
            )
        finally:
            slow_app.extensions["cgapi_jobs"].shutdown()

        restarted = create_app({"db_path": str(slow_db), "enforce_schedule": False})
        try:
            stale = restarted.extensions["cgapi_storage"].get_job("job-stale-1")
            self.assertEqual(stale["state"], "failed")
            self.assertIn("服务器重启", stale["message"])
        finally:
            restarted.extensions["cgapi_jobs"].shutdown()


if __name__ == "__main__":
    unittest.main()
