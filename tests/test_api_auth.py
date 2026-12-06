from __future__ import annotations

import base64
import tempfile
import time
import unittest
from pathlib import Path

from cgapi import create_app


class AuthApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        self.app = create_app(
            {
                "db_path": str(self.db_path),
                "enforce_schedule": False,
                "time_scale": 100.0,
                "review_delay_sec": 0.2,
                "captcha_mode": "auto",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.app.extensions["cgapi_jobs"].shutdown()
        self.tmpdir.cleanup()

    def test_index_and_static_assets(self) -> None:
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        html = res.get_data(as_text=True)
        self.assertIn("跑步小站 · 南京工业大学", html)
        self.assertIn("/static/css/bootstrap.min.css", html)
        self.assertIn("/static/css/app.css", html)
        self.assertIn("/static/js/app.js", html)

        for asset in ("/static/css/bootstrap.min.css", "/static/css/app.css", "/static/js/app.js"):
            with self.client.get(asset) as r:
                self.assertEqual(r.status_code, 200)
                self.assertGreater(len(r.data), 1000)

    def test_unauthenticated_endpoints_require_login(self) -> None:
        session_res = self.client.get("/api/session")
        self.assertEqual(session_res.status_code, 200)
        self.assertEqual(session_res.headers.get("Cache-Control"), "no-store")
        self.assertEqual(session_res.get_json(), {"ok": True, "authenticated": False, "user": None})

        for method, path in (
            ("GET", "/api/terms"),
            ("GET", "/api/job"),
            ("POST", "/api/records"),
            ("POST", "/api/preview"),
            ("POST", "/api/submit"),
            ("POST", "/api/job/cancel"),
        ):
            r = self.client.open(path, method=method, json={})
            self.assertEqual(r.status_code, 401, f"{method} {path} should require login")
            body = r.get_json()
            self.assertFalse(body["ok"])
            self.assertEqual(body["code"], "login_required")

    def test_wrong_password_triggers_captcha_and_valid_captcha_logs_in(self) -> None:
        r1 = self.client.post("/api/login", json={"student_id": "2023210001", "password": "wrong"})
        self.assertEqual(r1.status_code, 400)
        self.assertFalse(r1.get_json()["ok"])

        # Second attempt without captcha prompts captcha_required with valid PNG
        r2 = self.client.post("/api/login", json={"student_id": "2023210001", "password": "123456"})
        body2 = r2.get_json()
        self.assertFalse(body2["ok"])
        self.assertEqual(body2["code"], "captcha_required")
        self.assertTrue(body2["captcha_image"].startswith("data:image/png;base64,"))
        png_bytes = base64.b64decode(body2["captcha_image"].split(",", 1)[1])
        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        # Refresh captcha endpoint works
        rc = self.client.post("/api/captcha", json={})
        self.assertEqual(rc.status_code, 200)
        self.assertTrue(rc.get_json()["captcha_image"].startswith("data:image/png;base64,"))

        # Read expected captcha code from test session
        with self.client.session_transaction() as sess:
            code = sess["auth_state"]["captcha_code"]

        r3 = self.client.post(
            "/api/login",
            json={"student_id": "2023210001", "password": "123456", "captcha_code": code},
        )
        self.assertEqual(r3.status_code, 200)
        body3 = r3.get_json()
        self.assertTrue(body3["ok"])
        self.assertEqual(body3["user"]["student_id"], "2023210001")

        # Verify session restores
        rs = self.client.get("/api/session")
        self.assertTrue(rs.get_json()["authenticated"])

    def test_dynamic_student_login_never_stores_password(self) -> None:
        r = self.client.post("/api/login", json={"student_id": "2024998877", "password": "my-secret-password"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])

        storage = self.app.extensions["cgapi_storage"]
        user_row = storage.get_user("2024998877")
        self.assertIsNotNone(user_row)
        self.assertIsNone(user_row["password_hash"])

    def test_logout_cancels_active_unsubmitted_job(self) -> None:
        # Use slow time_scale so job stays running while logging out
        self.app.extensions["cgapi_jobs"].shutdown()
        self.app = create_app(
            {
                "db_path": str(self.db_path),
                "enforce_schedule": False,
                "time_scale": 1.0,
                "captcha_mode": "off",
            }
        )
        self.client = self.app.test_client()

        self.assertTrue(
            self.client.post("/api/login", json={"student_id": "2023210001", "password": "123456"}).get_json()["ok"]
        )
        plan = self.client.post("/api/preview", json={}).get_json()["plan"]
        sub = self.client.post("/api/submit", json={"preview_id": plan["preview_id"]}).get_json()
        self.assertTrue(sub["ok"])
        job_id = sub["job"]["id"]

        # Logout should cancel the active unsubmitted job
        lo = self.client.post("/api/logout", json={}).get_json()
        self.assertTrue(lo["ok"])

        time.sleep(0.1)
        job = self.app.extensions["cgapi_storage"].get_job(job_id)
        self.assertEqual(job["state"], "cancelled")


if __name__ == "__main__":
    unittest.main()
