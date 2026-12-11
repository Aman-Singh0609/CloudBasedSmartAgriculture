"""Gunicorn settings for the production container (values can be overridden by env)."""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"

# Threads suit this workload: requests mostly wait on MongoDB or an outside
# API (climate, AI), and the model predicts in about a millisecond.
worker_class = "gthread"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))

# The AI explanation call may wait up to AI_TIMEOUT_SECONDS (45 s by default).
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "75"))
graceful_timeout = 30
keepalive = 5

# Recycle workers now and then so a slow leak can never grow without bound.
max_requests = 2000
max_requests_jitter = 200

# Not preloaded: every worker opens its own MongoDB client after the fork,
# which is what PyMongo requires.
preload_app = False

# The application writes one structured JSON line per request itself.
accesslog = None
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")

# Small request line/header limits; the app caps bodies at 64 KB itself.
limit_request_line = 4094
limit_request_fields = 60
limit_request_field_size = 8190

# Hide the server banner.
proc_name = "agricloud-api"
