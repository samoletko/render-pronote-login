"""A small, fixed-target PRONOTE login diagnostic for Render."""

from collections import deque
from datetime import datetime, timezone
import hmac
import ipaddress
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time

from flask import Flask, jsonify, render_template, request, session
import requests
from werkzeug.middleware.proxy_fix import ProxyFix


ROOT = Path(__file__).resolve().parent
TARGET_URL = "https://4010004a.index-education.net/pronote/eleve.html"
IP_NOTE = (
    "Public outbound IPv4 reported by ipify. Render may use a different IP for "
    "the connection to PRONOTE; this is not a confirmed PRONOTE-observed address."
)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=8192,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=os.environ.get("RENDER") == "true",
)
# Render terminates HTTPS at its proxy. Do not trust forwarded client IPs.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=0)
attempts = deque()
attempt_lock = threading.Lock()
login_slot = threading.BoundedSemaphore(1)


def outbound_ip():
    """Ask an external service what public source IP it observes."""
    try:
        response = requests.get("https://api.ipify.org", params={"format": "json"}, timeout=(3, 5))
        response.raise_for_status()
        address = ipaddress.IPv4Address(response.json()["ip"])
        return str(address), None
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None, "The server's public IP could not be checked right now."


def ip_details():
    address, error = outbound_ip()
    return {
        "server_ip": address,
        "ip_error": error,
        "ip_note": IP_NOTE,
        "ip_checked_at": datetime.now(timezone.utc).isoformat(),
    }


def run_login(username, password):
    """Keep the library in a short-lived process with a hard time limit.

    Credentials go through stdin, never command-line arguments or files.
    Do not log stdout/stderr: dependency errors can contain private data.
    """
    try:
        result = subprocess.run(
            [sys.executable, str(ROOT / "login_worker.py")],
            input=json.dumps({"username": username, "password": password}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=45,
            cwd=ROOT,
        )
    except subprocess.TimeoutExpired:
        return {"success": False, "code": "timeout", "message": "PRONOTE took too long to respond. Try again later."}
    except OSError:
        return {"success": False, "code": "worker_error", "message": "The login service could not start."}
    try:
        data = json.loads(result.stdout)
        if result.returncode != 0 or not isinstance(data, dict):
            raise ValueError("Invalid worker response")
        if not isinstance(data.get("success"), bool) or not isinstance(data.get("message"), str):
            raise ValueError("Invalid worker response")
        return data
    except (ValueError, TypeError):
        return {"success": False, "code": "worker_error", "message": "The login service could not complete the check."}


@app.after_request
def private_response(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "connect-src 'self'; img-src 'self'; object-src 'none'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    return response


@app.get("/")
def index():
    session.setdefault("csrf", secrets.token_urlsafe(32))
    return render_template("index.html", target=TARGET_URL, csrf=session["csrf"])


@app.get("/healthz")
def health():
    return jsonify(status="ok")


@app.get("/api/server-ip")
def server_ip():
    return jsonify(**ip_details())


@app.post("/api/login")
def login():
    token = request.headers.get("X-CSRF-Token", "")
    expected = session.get("csrf", "")
    if not expected or not hmac.compare_digest(token.encode(), expected.encode()):
        return jsonify(success=False, code="csrf", message="Refresh the page before trying again."), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(success=False, code="invalid_request", message="Send a JSON object."), 400
    username, password = body.get("username"), body.get("password")
    if (
        not isinstance(username, str) or not isinstance(password, str)
        or not username.strip() or not password
        or len(username) > 256 or len(password) > 1024
    ):
        return jsonify(success=False, code="invalid_request", message="Enter a username and password."), 400

    # One small personal tester: at most five checks per minute across the app.
    # Run a single Gunicorn worker so this in-memory limit remains global.
    with attempt_lock:
        now = time.monotonic()
        while attempts and now - attempts[0] >= 60:
            attempts.popleft()
        if len(attempts) >= 5:
            response = jsonify(success=False, code="rate_limit", message="Too many checks. Wait a minute before trying again.")
            response.headers["Retry-After"] = "60"
            return response, 429
        if not login_slot.acquire(blocking=False):
            return jsonify(success=False, code="busy", message="A login check is already running. Try again shortly."), 429
        attempts.append(now)
    try:
        details = ip_details()
        result = run_login(username.strip(), password)
        return jsonify(**result, **details, target=TARGET_URL)
    finally:
        login_slot.release()


@app.errorhandler(413)
def too_large(_error):
    return jsonify(success=False, code="invalid_request", message="The request is too large."), 413


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
