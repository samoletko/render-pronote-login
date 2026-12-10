"""Also applies the correct settings when Render runs only gunicorn app:app."""

import os

bind = "0.0.0.0:" + os.environ.get("PORT", "10000")
workers = 1
threads = 4
timeout = 90
