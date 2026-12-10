# PRONOTE login tester for Render

A small Flask web app for manually testing your own **direct PRONOTE student login** against:

https://4010004a.index-education.net/pronote/eleve.html

It displays success or a short error, plus a public outbound IPv4 lookup performed by the server. It uses `pronotepy` to speak PRONOTE's authentication protocol; the Promoyenne `/api/login` endpoint from the earlier script is not used.

## Deploy on Render

1. Extract this folder and put **its contents** at the root of a GitHub or GitLab repository. `app.py`, `requirements.txt`, `render.yaml`, `.python-version`, `login_worker.py`, `templates/`, and `static/` must all be included. Do not upload a ZIP as the repository's only file.
2. On Render choose **New → Web Service → Git Provider** and connect that repository. The **Existing Image** tab in your screenshot is for an already-built container image, not these source files.
3. Choose these settings:

   | Setting | Value |
   | --- | --- |
   | Language | Python 3 |
   | Root Directory | Leave empty if these files are at the repository root |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 90` |
   | Health Check Path | `/healthz` |

4. Add a secret environment variable named `SECRET_KEY`, with a random value (for example, from `python -c "import secrets; print(secrets.token_hex(32))"`). Do not put your PRONOTE password in an environment variable. The included `.python-version` selects the latest Python 3.12 patch on Render.
5. Deploy, open the `https://…onrender.com` address, and enter your own PRONOTE username and password on the page.

Alternatively, select **New → Blueprint**, connect the same repository, and let `render.yaml` configure the service and generate `SECRET_KEY` for you. The blueprint selects Render's free plan; choose another available plan if needed.

If you commit the entire `render-pronote-login` folder instead of its contents, set Root Directory to `render-pronote-login` for a manually configured Web Service. The supplied blueprint assumes files at the repository root.

## What the IP means

The backend calls `https://api.ipify.org?format=json`. That service reports the public source IPv4 it sees, which comes from Render when deployed there. The browser's IP and the service's incoming/custom-domain IP are not used. The page shows when the lookup happened and repeats it for each login check.

**This cannot prove the exact IP seen by PRONOTE.** Render can send different connections through different addresses in its regional outbound ranges. In Render, open the deployed service's **Connect → Outbound** tab to see those ranges. Confirming the address of a particular PRONOTE request requires the receiving server's logs, or a suitable dedicated egress arrangement. Do not treat this separate IP lookup as that confirmation.

## Behavior and limitations

- Direct PRONOTE credentials only. ENT/EduConnect login, QR login, PIN verification, and device approval are not implemented. Additional verification is reported as an error; it is never bypassed.
- A single manual submission starts a normal `pronotepy.Client` login sequence. The library may make several protocol/initialization requests. There are no password loops or automated credential retries in the app.
- The worker checks `client.logged_in` and returns only a boolean, an error category, and a short message. It does not return cookies, credentials, session IDs, names, grades, or other student records. Errors are sanitized instead of dumping upstream responses.
- Credentials travel over your deployed HTTPS connection to your Render process, then to the fixed PRONOTE server. The app does not write credentials or session tokens to disk, logs, Flask cookies, or browser storage. A signed Flask cookie contains only a CSRF token. Dependencies and the hosting provider still form part of the trust boundary.
- Each login runs in a short-lived subprocess, with a 45-second deadline and per-network-request timeouts. Its local connections close when done. PRONOTE's server-side session may persist until it expires; this app does not retain it for reuse or claim to invalidate it.
- Only one login check runs at a time, and there is a global limit of five checks per minute. Keep the supplied **one Gunicorn worker** setting. The in-memory limit resets on restart and is intended for this small personal tester, not a multi-instance public service.
- The public IP lookup can fail independently of login; that does not block authentication. On a local machine, it reports that machine's outbound IP rather than Render's.
- Hosting-IP restrictions, temporary lockouts, a closed student space, and future PRONOTE protocol changes can cause failures even with valid credentials.

## Run locally

With Python 3.12 installed:

```sh
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux instead: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. For Render use the Gunicorn start command above, not Flask's local development server.

## Checks

```sh
python -m unittest discover -s tests -v
```

Tests mock authentication and IP lookup. They never submit credentials to PRONOTE. A live successful login can only be verified by you with your own account after deployment.

## References

- [Render Flask deployment](https://render.com/docs/deploy-flask)
- [Render Python versions](https://render.com/docs/python-version)
- [Render outbound IP addresses](https://render.com/docs/outbound-ip-addresses)
- [pronotepy login documentation](https://pronotepy.readthedocs.io/en/stable/quickstart.html)
