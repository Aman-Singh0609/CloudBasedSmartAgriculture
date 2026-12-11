"""End-to-end smoke test for a running deployment (used by CI after `docker compose up`).

Usage::

    python backend/scripts/docker_smoke_test.py http://127.0.0.1:8080

Signs up a throwaway account, logs in, runs one analysis, reads it back, lists
the history, deletes the analysis and logs out - all through the public
entry point (nginx), exactly as a browser would. Standard library only.

Session cookies are marked Secure; Python's cookie jar will not send those
over plain HTTP, so the cookie is carried by hand here.
"""

from __future__ import annotations

import json
import secrets
import sys
import urllib.error
import urllib.request
from http.cookies import SimpleCookie

RICE = {
    "nitrogen": 90,
    "phosphorus": 42,
    "potassium": 43,
    "temperature": 20.8,
    "humidity": 82,
    "ph": 6.5,
    "rainfall": 202.9,
}


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.cookies: dict[str, str] = {}
        self.csrf: str | None = None

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        headers = {"Accept": "application/json"}
        data = None
        if method != "GET":
            if self.csrf is None:
                self.csrf = self.call("GET", "/api/csrf-token")[1]["data"]["csrf_token"]
            headers["X-CSRFToken"] = self.csrf
            headers["Content-Type"] = "application/json"
            data = json.dumps(body or {}).encode()
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - URL given by the operator
                status, raw, set_cookies = response.status, response.read(), response.headers.get_all("Set-Cookie")
        except urllib.error.HTTPError as error:
            status, raw, set_cookies = error.code, error.read(), error.headers.get_all("Set-Cookie")
        for header in set_cookies or []:
            cookie = SimpleCookie()
            cookie.load(header)
            for name, morsel in cookie.items():
                self.cookies[name] = morsel.value
        return status, json.loads(raw) if raw else {}


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"FAIL: {message}")
    print(f"ok   {message}")


def main(base: str) -> None:
    client = Client(base)
    email = f"smoke.{secrets.token_hex(4)}@example.test"
    password = f"Field-{secrets.token_hex(6)}-9a"  # must not contain the account name

    status, health = client.call("GET", "/health")
    expect(status == 200 and health["data"]["status"] in ("ok", "degraded"), "health check passes")

    status, body = client.call(
        "POST", "/api/auth/signup", {"name": "Smoke Test", "email": email, "password": password,
                                     "confirm_password": password}
    )  # fmt: skip
    expect(status == 201, f"sign up {body.get('error', '')}")

    status, _ = client.call("POST", "/api/auth/login", {"email": email, "password": password})
    expect(status == 200, "log in")
    client.csrf = None  # a new session was started

    status, body = client.call("POST", "/api/predictions", RICE)
    expect(status == 201 and body["data"]["recommended_crop"] == "rice", "rice readings give rice")
    prediction_id = body["data"]["id"]

    status, body = client.call("GET", f"/api/predictions/{prediction_id}")
    expect(status == 200 and body["data"]["id"] == prediction_id, "analysis can be read back")

    status, body = client.call("GET", "/api/predictions")
    expect(status == 200 and body["data"]["pagination"]["total"] == 1, "history lists one analysis")

    status, _ = client.call("DELETE", f"/api/predictions/{prediction_id}")
    expect(status == 200, "analysis can be deleted")

    status, _ = client.call("POST", "/api/auth/logout")
    expect(status == 200, "log out")
    client.csrf = None

    status, _ = client.call("GET", "/api/predictions")
    expect(status == 401, "history needs a session after logout")
    print("smoke test passed")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080")
