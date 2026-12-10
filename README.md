# PRONOTE login tester — files-only version

All files live at the repository root. The HTML, CSS, and browser JavaScript are embedded in `app.py`, which serves its assets at `/assets/`. **No `templates`, `static`, or `tests` folders are needed.**

## Update your existing deployment

1. Extract `render-pronote-login-flat.zip` on your computer.
2. Open your existing GitHub repository and click **Add file → Upload files**.
3. Click **choose your files**, then select the individual files from the extracted folder. Upload all of them. `app.py` and `login_worker.py` must appear at the repository root. Do not upload the ZIP itself.
4. Commit the changes to `main`. Replace the existing files when prompted. Old `templates` or `static` folders, if present, can remain; this version does not use them.
5. In Render, open the existing service. Keep the Build Command as `pip install -r requirements.txt`. Set the Start Command to `gunicorn app:app` and Health Check Path to `/healthz`. The included `gunicorn.conf.py` configures one worker, four threads, the Render port, and a 90-second timeout.
6. Keep your existing `SECRET_KEY` environment variable. If it has not been configured, add a random secret value. The included `render.yaml` generates it automatically for new Blueprint deployments.
7. Select **Manual Deploy → Deploy latest commit**, then open the service URL after deployment completes.

The original full Gunicorn command also works:

```sh
gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 90
```

## What it does

The page tests your own direct PRONOTE student credentials against:

https://4010004a.index-education.net/pronote/eleve.html

The backend uses `pronotepy`. It returns a short success or error, plus an IPv4 lookup from the hosting server using `https://api.ipify.org?format=json`. On Render, this is a Render outbound address, not your browser's IP. Render can use different addresses for different connections, so the separate IP lookup does **not** confirm the exact address seen by PRONOTE. See the service's **Connect → Outbound** tab for its possible outbound ranges.

Direct PRONOTE credentials only: ENT/EduConnect, QR login, PIN verification, and device approval are not implemented. Additional verification is not bypassed.

The app does not save or log credentials or return student records/session tokens. Credentials pass through your Render process to PRONOTE. The browser clears the password field after submission. The worker closes local connections and exits after the check; a remote PRONOTE session may remain until it expires.

There is a 45-second authentication deadline, per-request network timeouts, one simultaneous login check, and a global five-checks-per-minute limit. Keep one Gunicorn worker. The limit resets on restart and is intended for a small personal tester.

Hosting IP restrictions, a temporary lockout, a closed student space, or library/protocol incompatibility can cause errors even with correct credentials. Raw upstream errors are sanitized to avoid exposing private protocol data. IP lookup failure does not block the login check.

## Local use and offline checks

With Python 3.12 installed, install dependencies with `python -m pip install -r requirements.txt`, then run `python app.py` and open http://127.0.0.1:5000. Use Gunicorn on Render.

Run the offline tests with:

```sh
python -m unittest discover -s . -p test_app.py -v
```

The tests mock authentication and IP lookup. They never send credentials to PRONOTE. A live successful login needs to be checked by you with your own account after deployment.

## References

- [GitHub file uploads](https://docs.github.com/en/repositories/working-with-files/managing-files/adding-a-file-to-a-repository)
- [Render Flask deployment](https://render.com/docs/deploy-flask)
- [Render outbound IP addresses](https://render.com/docs/outbound-ip-addresses)
- [Render manual deployment](https://render.com/docs/deploys#manual-deploys)
- [pronotepy login documentation](https://pronotepy.readthedocs.io/en/stable/quickstart.html)
