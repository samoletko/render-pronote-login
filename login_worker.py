"""Perform one direct PRONOTE login; write only a small sanitized result."""

import contextlib
import io
import json
import logging
import sys

import pronotepy
from pronotepy.exceptions import PronoteAPIError
import requests


TARGET_URL = "https://4010004a.index-education.net/pronote/eleve.html"


class TimeoutAdapter(requests.adapters.HTTPAdapter):
    def send(self, request, **kwargs):
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = (5, 15)
        return super().send(request, **kwargs)


def attempt(username, password):
    # The pinned library creates requests.Session objects internally.
    # Patch only inside this isolated process, never in the web server.
    original_init = requests.Session.__init__
    sessions = []

    def bounded_session(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.mount("https://", TimeoutAdapter(max_retries=0))
        self.mount("http://", TimeoutAdapter(max_retries=0))
        sessions.append(self)

    requests.Session.__init__ = bounded_session
    try:
        client = pronotepy.Client(TARGET_URL, username=username, password=password)
        if client.logged_in:
            return {"success": True, "code": "ok", "message": "Login successful."}
        return {
            "success": False, "code": "login_failed",
            "message": "PRONOTE did not accept the login. Check your direct PRONOTE credentials.",
        }
    except requests.Timeout:
        return {"success": False, "code": "timeout", "message": "PRONOTE took too long to respond. Try again later."}
    except requests.RequestException:
        return {"success": False, "code": "network_error", "message": "The server could not connect to PRONOTE."}
    except PronoteAPIError as error:
        if type(error).__name__ == "MFAError":
            return {
                "success": False, "code": "verification_required",
                "message": "This account requires additional verification. Continue on the official PRONOTE website.",
            }
        code = getattr(error, "pronote_error_code", None)
        suffix = f" (PRONOTE code {code})" if isinstance(code, int) else ""
        return {
            "success": False, "code": "pronote_error",
            "message": "PRONOTE could not complete the login" + suffix + ". The service may be unavailable or incompatible with this client.",
        }
    except Exception:
        # Raw exception messages can contain protocol responses or credentials.
        return {
            "success": False, "code": "protocol_error",
            "message": "The PRONOTE response could not be read. Its student space may be unavailable, or the protocol may have changed.",
        }
    finally:
        requests.Session.__init__ = original_init
        for connection in sessions:
            connection.close()


def main():
    logging.disable(logging.CRITICAL)
    try:
        body = json.loads(sys.stdin.read(8192))
        # Suppress accidental dependency output, including protocol details.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = attempt(body["username"], body["password"])
    except Exception:
        result = {"success": False, "code": "worker_error", "message": "The login check could not be completed."}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
