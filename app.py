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

from flask import Flask, Response, jsonify, render_template_string, request, session
import requests
from werkzeug.middleware.proxy_fix import ProxyFix


ROOT = Path(__file__).resolve().parent
TARGET_URL = "https://4010004a.index-education.net/pronote/eleve.html"
IP_NOTE = (
    "Public outbound IPv4 reported by ipify. Render may use a different IP for "
    "the connection to PRONOTE; this is not a confirmed PRONOTE-observed address."
)


# Page assets are embedded so GitHub folder uploads are unnecessary.

PAGE_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="csrf-token" content="{{ csrf }}">
  <meta name="color-scheme" content="light">
  <title>PRONOTE login check</title>
  <link rel="stylesheet" href="{{ url_for('asset_css') }}">
  <script src="{{ url_for('asset_js') }}" defer></script>
</head>
<body>
  <main class="shell">
    <header class="page-header">
      <span class="brand-mark" aria-hidden="true">P<span>·</span></span>
      <p>Connection diagnostics</p>
    </header>
    <section class="card" aria-labelledby="title">
      <div class="intro">
        <span class="eyebrow">PRONOTE / STUDENT SPACE</span>
        <h1 id="title">Check your login.</h1>
        <p class="lede">A quick connection check from this server to your school's PRONOTE.</p>
      </div>

      <div class="school">
        <span class="school-symbol" aria-hidden="true">⌂</span>
        <div><strong>Collège International Marie de France</strong><a href="{{ target }}" target="_blank" rel="noopener noreferrer">4010004a.index-education.net</a></div>
      </div>

      <form id="login-form">
        <div class="field">
          <label for="username">PRONOTE username</label>
          <input id="username" name="username" type="text" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="256" required placeholder="Your student username">
        </div>
        <div class="field">
          <label for="password">Password</label>
          <input id="password" name="password" type="password" autocomplete="current-password" maxlength="1024" required placeholder="Your PRONOTE password">
        </div>
        <button class="primary" id="submit-button" type="submit"><span class="spinner" id="spinner" hidden></span><span id="button-label">Test login</span></button>
        <p class="privacy">Your credentials pass through this server to PRONOTE for this check. The app does not save or log them.</p>
      </form>

      <section class="result" id="result" role="status" aria-live="polite" tabindex="-1" hidden>
        <span class="result-label" id="result-label"></span>
        <p id="result-message"></p>
      </section>

      <div class="network-panel">
        <div class="network-top"><span class="eyebrow">SERVER OUTBOUND IPv4</span><button type="button" class="text-button" id="refresh-ip">Refresh</button></div>
        <p class="ip" id="server-ip" aria-live="polite">Checking…</p>
        <p class="ip-detail" id="ip-detail">Reported by an external IP check from this server.</p>
        <p class="network-note">Render can use different outbound IPs. This address may differ from the one PRONOTE sees.</p>
      </div>
    </section>
    <footer>Independent diagnostic tool. Use your direct PRONOTE credentials.<br>ENT / EduConnect and additional verification are not supported.</footer>
  </main>
</body>
</html>
"""

PAGE_CSS = r""":root { font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #152638; background: #f1f5f8; font-synthesis: none; }
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; background: radial-gradient(ellipse at 50% 0%, #e1ebf4 0, transparent 68%); }
.shell { width: min(100% - 32px, 520px); margin: 0 auto; padding: 38px 0 30px; }
.page-header { display: flex; align-items: center; gap: 12px; margin: 0 0 24px 4px; }
.page-header p { font-size: 14px; font-weight: 650; color: #576c7f; }
.brand-mark { display: grid; place-items: center; position: relative; width: 36px; height: 36px; border-radius: 11px; background: #173d61; color: white; font-weight: 800; font-size: 22px; }
.brand-mark span { position: absolute; color: #9fe5cf; bottom: 3px; right: 6px; }
.card { padding: 36px; background: #fff; border: 1px solid #dce5ed; border-radius: 22px; box-shadow: 0 14px 45px #1d3c5b0a; }
.eyebrow { color: #52697d; font-size: 12px; letter-spacing: .12em; font-weight: 750; }
h1 { font-size: clamp(28px, 6vw, 36px); line-height: 1.2; letter-spacing: -.045em; margin: 10px 0 12px; font-weight: 750; }
.lede { color: #5b6f81; line-height: 1.6; font-size: 16px; margin: 0; }
.school { display: flex; align-items: center; gap: 12px; margin: 24px 0 28px; padding: 15px; border: 1px solid #dfe7ed; border-radius: 12px; background: #f9fbfc; }
.school-symbol { color: #54738c; font-size: 28px; }
.school strong { display: block; font-size: 14px; line-height: 1.5; font-weight: 650; }
a { color: #526e87; text-underline-offset: 3px; font-size: 13px; overflow-wrap: anywhere; }
.field { margin-bottom: 19px; }
label { display: block; margin-bottom: 8px; font-size: 14px; font-weight: 650; }
input { width: 100%; padding: 13px 14px; color: #132f49; font: inherit; font-size: 16px; border: 1px solid #cbd7e1; border-radius: 9px; background: #fff; transition: border-color .15s, box-shadow .15s; }
input::placeholder { color: #8a99a7; }
input:focus { border-color: #2c638f; box-shadow: 0 0 0 3px #2c638f1c; outline: none; }
button { cursor: pointer; font: inherit; }
.primary { display: flex; align-items: center; justify-content: center; gap: 10px; width: 100%; padding: 14px 20px; margin-top: 6px; border: 0; border-radius: 9px; background: #173d61; color: #fff; font-size: 15px; font-weight: 650; transition: background .15s; }
.primary:hover { background: #245377; }
.primary:disabled { cursor: wait; opacity: .7; }
button:focus-visible { outline: 3px solid #5d99c9; outline-offset: 4px; }
.privacy { font-size: 13px; line-height: 1.65; color: #6a7d8d; margin: 13px 0 0; }
.network-panel { border-top: 1px solid #e7edf2; margin-top: 26px; padding-top: 22px; }
.network-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.text-button { border: 0; padding: 4px 0 4px 10px; color: #315c7f; background: transparent; font-size: 13px; }
.text-button:disabled { opacity: .5; cursor: wait; }
.ip { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 24px; font-weight: 600; letter-spacing: -.02em; margin: 12px 0 8px; overflow-wrap: anywhere; }
.ip-detail { margin: 0; font-size: 13px; line-height: 1.5; color: #5d7487; }
.network-note { margin: 8px 0 0; font-size: 13px; line-height: 1.6; color: #708291; }
.result { padding: 16px; margin-top: 22px; border: 1px solid #cbdbe9; background: #f2f7fb; border-radius: 10px; }
.result[data-state="success"] { border-color: #b4d8c8; background: #f0faf5; color: #1a6249; }
.result[data-state="error"] { border-color: #edc4bb; background: #fff5f2; color: #934737; }
.result-label { font-size: 14px; font-weight: 750; }
.result p { margin: 6px 0 0; font-size: 14px; line-height: 1.6; }
footer { margin: 20px 10px 0; font-size: 13px; line-height: 1.8; text-align: center; color: #718393; }
.spinner { width: 16px; height: 16px; border: 2px solid #ffffff50; border-top-color: #fff; border-radius: 50%; animation: spin 1s linear infinite; }
[hidden] { display: none !important; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spinner { animation: none; } }
@media (max-width: 480px) { .shell { padding-top: 20px; } .card { padding: 26px 22px; border-radius: 17px; } .school { padding: 12px; } }
"""

PAGE_JS = r""""use strict";

const form = document.getElementById("login-form");
const submitButton = document.getElementById("submit-button");
const refreshButton = document.getElementById("refresh-ip");
const result = document.getElementById("result");
let loginRunning = false;
let refreshTask = null;

function showResult(state, title, message) {
  result.hidden = false;
  result.dataset.state = state;
  document.getElementById("result-label").textContent = title;
  document.getElementById("result-message").textContent = message;
}

function showIp(data) {
  document.getElementById("server-ip").textContent = data.server_ip || "Unavailable";
  let detail = data.ip_error || "Reported by ipify from this server.";
  if (data.server_ip && data.ip_checked_at) {
    detail += " Checked " + new Date(data.ip_checked_at).toLocaleTimeString() + ".";
  }
  document.getElementById("ip-detail").textContent = detail;
}

async function refreshIp() {
  if (loginRunning || refreshTask) return;
  refreshButton.disabled = true;
  refreshTask = fetch("/api/server-ip", {cache: "no-store", signal: AbortSignal.timeout(12000)})
    .then(async response => {
      if (!response.ok) throw new Error("IP check failed");
      showIp(await response.json());
    })
    .catch(() => showIp({ip_error: "The server's public IP could not be checked right now."}));
  try { await refreshTask; }
  finally {
    refreshTask = null;
    refreshButton.disabled = loginRunning;
  }
}

refreshButton.addEventListener("click", refreshIp);
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (loginRunning) return;
  loginRunning = true;
  submitButton.disabled = true;
  refreshButton.disabled = true;
  document.getElementById("button-label").textContent = "Checking login…";
  document.getElementById("spinner").hidden = false;
  showResult("pending", "Connecting to PRONOTE", "Please wait. This check can take up to a minute.");
  // Take the password out of the field immediately; never persist it.
  const payload = {
    username: document.getElementById("username").value.trim(),
    password: document.getElementById("password").value
  };
  document.getElementById("password").value = "";
  try {
    // Let the initial IP lookup finish so it cannot overwrite the login's newer check.
    if (refreshTask) await refreshTask;
    const requestBody = JSON.stringify(payload);
    payload.password = "";
    const response = await fetch("/api/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content
      },
      body: requestBody,
      signal: AbortSignal.timeout(65000)
    });
    const data = await response.json();
    if ("server_ip" in data) showIp(data);
    showResult(data.success ? "success" : "error", data.success ? "Success" : "Login check failed", data.message || "The server returned an unexpected response.");
  } catch (error) {
    showResult("error", "Connection error", error.name === "TimeoutError"
      ? "The check timed out. Wait a minute before trying again."
      : "Could not read the server response. Check the deployment and try again.");
  } finally {
    payload.password = "";
    loginRunning = false;
    submitButton.disabled = false;
    refreshButton.disabled = false;
    document.getElementById("button-label").textContent = "Test login";
    document.getElementById("spinner").hidden = true;
    result.focus();
  }
});

refreshIp();
"""

app = Flask(__name__, static_folder=None)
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
    return render_template_string(PAGE_HTML, target=TARGET_URL, csrf=session["csrf"])


@app.get("/assets/style.css")
def asset_css():
    return Response(PAGE_CSS, mimetype="text/css")


@app.get("/assets/app.js")
def asset_js():
    return Response(PAGE_JS, mimetype="application/javascript")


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
