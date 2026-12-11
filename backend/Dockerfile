# syntax=docker/dockerfile:1.7
# AgricultureCloud API: Flask served by gunicorn, as an unprivileged user.

ARG PYTHON_VERSION=3.12

# ---- build: install dependencies into a virtual environment -----------------
FROM python:${PYTHON_VERSION}-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --upgrade pip \
 && /opt/venv/bin/pip install -r requirements.txt \
 # The installer is not needed at runtime: leave it out of the final image.
 && /opt/venv/bin/pip uninstall -y pip

# ---- runtime ----------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime

LABEL org.opencontainers.image.title="agricloud-api" \
      org.opencontainers.image.description="AgricultureCloud crop advisor JSON API" \
      org.opencontainers.image.source="https://github.com/Aman-Singh0609/CloudBasedSmartAgriculture"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    FLASK_ENV=production \
    PORT=8000 \
    BACKUP_DIR=/app/backups \
    FRONTEND_DIST=

# Apply Debian security updates published after the base image was built.
RUN apt-get update \
 && apt-get -y upgrade --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=build /opt/venv /opt/venv
# Code is owned by root and read-only for the app user.
COPY app ./app
COPY migrations ./migrations
COPY scripts ./scripts
COPY run.py gunicorn.conf.py crop_recommendation_model.pkl ./
RUN mkdir -p /app/backups && chown app:app /app/backups \
 && python -m compileall -q app migrations

USER app
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3).status == 200 else 1)"]

CMD ["gunicorn", "--config", "gunicorn.conf.py", "run:app"]
