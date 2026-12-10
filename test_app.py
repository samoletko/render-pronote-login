"""Offline checks: never authenticate against a real PRONOTE server."""

import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as web
import login_worker as worker
import requests
from pronotepy.exceptions import PronoteAPIError


FAKE_USER = "unit-test-user"
FAKE_PASSWORD = "__not_real_credentials__"


class WebTests(unittest.TestCase):
    def setUp(self):
        web.app.config.update(TESTING=True, SECRET_KEY="test-only-secret", SESSION_COOKIE_SECURE=False)
        web.attempts.clear()
        self.client = web.app.test_client()
        page = self.client.get("/")
        self.token = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
        self.payload = {"username": FAKE_USER, "password": FAKE_PASSWORD}

    def post(self, payload=None):
        return self.client.post("/api/login", json=self.payload if payload is None else payload, headers={"X-CSRF-Token": self.token})

    def test_health_and_page(self):
        self.assertEqual(self.client.get("/healthz").json, {"status": "ok"})
        page = self.client.get("/")
        self.assertIn(web.TARGET_URL, page.text)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])

    def test_page_assets_work_without_folders(self):
        page = self.client.get("/")
        self.assertIn('/assets/style.css', page.text)
        self.assertIn('/assets/app.js', page.text)
        css = self.client.get('/assets/style.css')
        js = self.client.get('/assets/app.js')
        self.assertEqual(css.status_code, 200)
        self.assertEqual(js.status_code, 200)
        self.assertEqual(css.mimetype, 'text/css')
        self.assertEqual(js.mimetype, 'application/javascript')
        self.assertIn('login-form', js.text)

    @patch.object(web, "run_login")
    def test_csrf_failure_never_starts_login(self, login):
        response = self.client.post("/api/login", json=self.payload)
        self.assertEqual(response.status_code, 403)
        login.assert_not_called()

    @patch.object(web, "run_login")
    def test_invalid_input_never_starts_login(self, login):
        for body in ([], {"username": 1, "password": "x"}, {"username": "  ", "password": "x"}, {"username": "x", "password": "x" * 1025}):
            self.assertEqual(self.post(body).status_code, 400)
        login.assert_not_called()

    @patch.object(web, "outbound_ip", return_value=("203.0.113.42", None))
    @patch.object(web, "run_login", return_value={"success": True, "code": "ok", "message": "Login successful."})
    def test_success_shows_ip_without_echoing_secrets(self, login, _ip):
        body = {"username": f" {FAKE_USER} ", "password": "  " + FAKE_PASSWORD + "  ", "target": "https://example.invalid"}
        response = self.post(body)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["success"])
        self.assertEqual(response.json["server_ip"], "203.0.113.42")
        self.assertEqual(response.json["target"], web.TARGET_URL)
        login.assert_called_once_with(FAKE_USER, "  " + FAKE_PASSWORD + "  ")
        self.assertNotIn(FAKE_PASSWORD, response.text)
        self.assertNotIn(FAKE_USER, response.text)
        with self.client.session_transaction() as session:
            self.assertEqual(set(session), {"csrf"})

    @patch.object(web, "outbound_ip", return_value=(None, "IP lookup unavailable"))
    @patch.object(web, "run_login", return_value={"success": True, "code": "ok", "message": "Login successful."})
    def test_ip_failure_does_not_block_login(self, login, _ip):
        response = self.post()
        self.assertTrue(response.json["success"])
        self.assertIsNone(response.json["server_ip"])
        login.assert_called_once()

    @patch.object(web, "outbound_ip", return_value=("203.0.113.42", None))
    @patch.object(web, "run_login", return_value={"success": False, "code": "login_failed", "message": "Login rejected."})
    def test_rate_limit_stops_additional_attempts(self, login, _ip):
        for _ in range(5):
            self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.post().status_code, 429)
        self.assertEqual(login.call_count, 5)

    @patch.object(web, "run_login")
    def test_concurrent_check_is_rejected(self, login):
        web.login_slot.acquire()
        try:
            self.assertEqual(self.post().status_code, 429)
            login.assert_not_called()
        finally:
            web.login_slot.release()

    @patch.object(web.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 45))
    def test_hung_worker_returns_timeout(self, _run):
        result = web.run_login(FAKE_USER, FAKE_PASSWORD)
        self.assertEqual(result["code"], "timeout")
        self.assertNotIn(FAKE_PASSWORD, json.dumps(result))

    @patch.object(web.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="", stderr=FAKE_PASSWORD))
    def test_worker_crash_does_not_expose_stderr(self, _run):
        result = web.run_login(FAKE_USER, FAKE_PASSWORD)
        self.assertEqual(result["code"], "worker_error")
        self.assertNotIn(FAKE_PASSWORD, json.dumps(result))


class WorkerTests(unittest.TestCase):
    @patch.object(worker.pronotepy, "Client", return_value=SimpleNamespace(logged_in=True))
    def test_success(self, client):
        result = worker.attempt(FAKE_USER, FAKE_PASSWORD)
        self.assertTrue(result["success"])
        client.assert_called_once_with(worker.TARGET_URL, username=FAKE_USER, password=FAKE_PASSWORD)

    @patch.object(worker.pronotepy, "Client", return_value=SimpleNamespace(logged_in=False))
    def test_rejected_login(self, _client):
        self.assertEqual(worker.attempt(FAKE_USER, FAKE_PASSWORD)["code"], "login_failed")

    @patch.object(worker.pronotepy, "Client", side_effect=requests.Timeout("private protocol details"))
    def test_network_timeout(self, _client):
        self.assertEqual(worker.attempt(FAKE_USER, FAKE_PASSWORD)["code"], "timeout")

    @patch.object(worker.pronotepy, "Client", side_effect=PronoteAPIError(FAKE_PASSWORD, pronote_error_code=25))
    def test_upstream_exception_is_sanitized(self, _client):
        result = worker.attempt(FAKE_USER, FAKE_PASSWORD)
        self.assertFalse(result["success"])
        self.assertIn("25", result["message"])
        self.assertNotIn(FAKE_PASSWORD, json.dumps(result))

    def test_additional_verification_is_not_bypassed(self):
        error = type("MFAError", (PronoteAPIError,), {})("PIN required")
        with patch.object(worker.pronotepy, "Client", side_effect=error):
            self.assertEqual(worker.attempt(FAKE_USER, FAKE_PASSWORD)["code"], "verification_required")

    def test_dependency_prints_are_not_returned(self):
        def noisy_client(*_args, **_kwargs):
            print(FAKE_PASSWORD)
            print(FAKE_PASSWORD, file=sys.stderr)
            return SimpleNamespace(logged_in=True)
        output = io.StringIO()
        stdin = io.StringIO(json.dumps({"username": FAKE_USER, "password": FAKE_PASSWORD}))
        with patch.object(worker.pronotepy, "Client", side_effect=noisy_client), patch.object(sys, "stdin", stdin), contextlib.redirect_stdout(output):
            worker.main()
        self.assertTrue(json.loads(output.getvalue())["success"])
        self.assertNotIn(FAKE_PASSWORD, output.getvalue())


if __name__ == "__main__":
    unittest.main()
