"""Guards on the container deployment files that live next to the code.

These read the files as text, so they run anywhere without Docker.
"""

import re
from pathlib import Path

import pytest

from app.utils.security import CONTENT_SECURITY_POLICY

REPO = Path(__file__).resolve().parents[3]
NGINX = REPO / "frontend" / "nginx"
COMPOSE = REPO / "docker-compose.yml"

pytestmark = pytest.mark.skipif(not NGINX.is_dir(), reason="deployment files not present")


def _nginx_header(name: str) -> str:
    text = (NGINX / "security-headers.conf").read_text(encoding="utf-8")
    match = re.search(rf'add_header {re.escape(name)} "([^"]+)" always;', text)
    assert match, f"{name} missing from nginx security headers"
    return match.group(1)


def test_nginx_csp_matches_the_api_csp():
    assert _nginx_header("Content-Security-Policy") == CONTENT_SECURITY_POLICY


def test_nginx_replaces_forwarded_for_instead_of_appending():
    proxy = (NGINX / "proxy-api.conf").read_text(encoding="utf-8")
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in proxy
    assert "$proxy_add_x_forwarded_for" not in proxy


def test_nginx_redacts_reset_tokens_and_hides_version():
    conf = (NGINX / "nginx.conf").read_text(encoding="utf-8")
    assert "server_tokens off;" in conf
    assert "/api/auth/reset-password/[redacted]" in conf
    assert '"path":"$loggable_uri"' in conf


def test_compose_publishes_only_the_web_port_and_keeps_data_internal():
    text = COMPOSE.read_text(encoding="utf-8")
    assert len(re.findall(r"^\s+ports:", text, flags=re.M)) == 1
    assert re.search(r"data:\s*\n\s+internal: true", text)
    # Secrets come from the environment and are required, never defaulted.
    for name in ("SECRET_KEY", "MONGO_APP_PASSWORD", "MONGO_ROOT_PASSWORD", "REDIS_PASSWORD"):
        assert f"${{{name}:?" in text
