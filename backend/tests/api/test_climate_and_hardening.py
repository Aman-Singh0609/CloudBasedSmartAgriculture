"""Climate lookup endpoint, rainfall advice, and regression tests for security fixes."""

import threading
import time

import pytest
import requests

from app.extensions import limiter
from app.services import agronomy_service
from app.services.auth_service import AuthService
from app.services.mail_service import MailDeliveryError, Mailer, OutgoingEmail, SmtpMailer
from app.utils.security import SESSION_STARTED
from tests.climate_fakes import ClimateFakeSession
from tests.conftest import (
    RICE_INPUTS,
    TEST_PASSWORD,
    FakeResponse,
    assert_error,
    assert_success,
    login,
    predict_json,
    register_and_login,
    reset_rate_limits,
    signup,
)


@pytest.fixture
def fake_climate(app):
    """Replace the climate provider's HTTP session with a controllable fake."""
    service = app.extensions["services"].climate
    session = ClimateFakeSession()
    service._session = session
    service._cache.clear()
    return session


# ==================================================================== climate
def test_climate_lookup_returns_averages_for_all_three_readings(auth_client, fake_climate):
    data = assert_success(auth_client.get("/api/climate?city=Pune&start_month=6"))
    assert data["location"] == "Pune, Maharashtra, India"
    assert (data["temperature"], data["humidity"]) == (28.0, 80.0)
    assert data["rainfall"] == pytest.approx(data["annual_rainfall"] / 12, abs=0.1)
    assert data["period"] == "June to September" and data["start_month"] == 6
    assert data["source"] == "climate_api" and data["provider"] == "open-meteo"
    assert "Open-Meteo" in data["attribution"]
    assert "divided by twelve" in data["rainfall_note"]


def test_climate_lookup_defaults_to_the_whole_year(auth_client, fake_climate):
    data = assert_success(auth_client.get("/api/climate?city=Pune"))
    assert data["period"] == "Whole year" and data["start_month"] is None


def test_climate_requires_login(client, fake_climate):
    assert_error(client.get("/api/climate?city=Pune"), 401, "AUTHENTICATION_REQUIRED")
    assert fake_climate.calls == []


@pytest.mark.parametrize(
    "query",
    [
        "",
        "city=",
        "city=A",
        "city=" + "a" * 81,
        "city=Pune%3Cscript%3E",
        "city=http://169.254.169.254/",
        "city=Pune%0d%0aX: 1",
        "city=Pune&start_month=0",
        "city=Pune&start_month=13",
        "city=Pune&start_month=6.5",
        "city=Pune&start_month=-1",
        "city=Pune&start_month=%D9%A6",  # an Arabic-Indic digit
        "city=Pune&start_month=006",
    ],
)
def test_climate_rejects_bad_input_without_calling_the_provider(auth_client, fake_climate, query):
    assert_error(auth_client.get(f"/api/climate?{query}"), 422, "INVALID_INPUT")
    assert fake_climate.calls == []


@pytest.mark.parametrize(
    "result,status,code",
    [
        (requests.Timeout("boom"), 504, "CLIMATE_TIMEOUT"),
        (requests.ConnectionError("boom"), 503, "CLIMATE_UNAVAILABLE"),
        (FakeResponse(429, {}), 503, "CLIMATE_UNAVAILABLE"),
        (FakeResponse(500, {}), 502, "CLIMATE_PROVIDER_ERROR"),
        (FakeResponse(200, text="nope"), 502, "CLIMATE_PROVIDER_ERROR"),
    ],
)
def test_climate_failures_map_to_clear_errors_and_are_audited(auth_client, fake_climate, db, result, status, code):
    fake_climate.archive = result
    error = assert_error(auth_client.get("/api/climate?city=Pune"), status, code)
    assert "yourself" in error["message"]
    assert db["audit_logs"].find_one({"event": "climate.provider_failure"})["details"]["error_code"] == code


def test_climate_unknown_place_is_a_404_not_a_server_failure(auth_client, fake_climate, db):
    fake_climate.geocode = FakeResponse(200, {})
    assert_error(auth_client.get("/api/climate?city=Zzzzqq"), 404, "CLIMATE_LOCATION_NOT_FOUND")
    assert db["audit_logs"].find_one({"event": "climate.provider_failure"}) is None


def test_climate_can_be_switched_off(app_factory):
    application = app_factory(CLIMATE_LOOKUP_ENABLED=False)
    client = register_and_login(application)
    assert_error(client.get("/api/climate?city=Pune"), 503, "CLIMATE_NOT_CONFIGURED")
    assert assert_success(client.get("/api/config"))["climate_enabled"] is False


def test_config_reports_climate_lookup(client):
    assert assert_success(client.get("/api/config"))["climate_enabled"] is True


def test_server_attributes_all_three_readings_to_the_climate_lookup(auth_client, fake_climate):
    climate = assert_success(auth_client.get("/api/climate?city=Pune&start_month=6"))
    data = assert_success(
        predict_json(
            auth_client,
            temperature=climate["temperature"],
            humidity=climate["humidity"],
            rainfall=climate["rainfall"],
        ),
        201,
    )
    assert {data["input_sources"][k] for k in ("temperature", "humidity", "rainfall")} == {"climate_api"}
    assert data["input_sources"]["nitrogen"] == "manual"
    assert data["weather"]["provider"] == "open-meteo" and data["weather"]["source"] == "climate_api"
    assert data["weather"]["period"] == "June to September, 2023–2025 average"


def test_edited_climate_values_count_as_manual(auth_client, fake_climate):
    climate = assert_success(auth_client.get("/api/climate?city=Pune"))
    data = assert_success(
        predict_json(
            auth_client,
            temperature=climate["temperature"],
            humidity=climate["humidity"],
            rainfall=climate["rainfall"] + 30,
        ),
        201,
    )
    assert data["input_sources"]["rainfall"] == "manual"
    assert data["input_sources"]["temperature"] == "climate_api"


def test_a_client_cannot_claim_the_climate_source(auth_client):
    data = assert_success(
        predict_json(auth_client, input_sources={"rainfall": "climate_api"}, source="climate_api"), 201
    )
    assert set(data["input_sources"].values()) == {"manual"} and data["weather"] is None


def test_prediction_still_works_when_climate_is_down(auth_client, fake_climate):
    fake_climate.geocode = requests.ConnectionError("down")
    assert_error(auth_client.get("/api/climate?city=Pune"), 503, "CLIMATE_UNAVAILABLE")
    assert_success(predict_json(auth_client), 201)


@pytest.fixture
def limited_app(app_factory):
    app = app_factory(RATELIMIT_ENABLED=True)
    limiter.enabled = True
    reset_rate_limits()
    yield app
    reset_rate_limits()
    limiter.enabled = False


def test_climate_lookups_are_rate_limited(limited_app):
    client = register_and_login(limited_app)
    limited_app.extensions["services"].climate._session = ClimateFakeSession()
    statuses = [client.get("/api/climate?city=Pune").status_code for _ in range(22)]
    assert statuses[:20] == [200] * 20 and statuses[20:] == [429, 429]


# ============================================================ rainfall advice
def test_rainfall_advice_uses_the_annual_figure():
    # rice: FAO absolute 1000-4000 mm a year
    assert agronomy_service.rainfall_advice("rice", {"rainfall": 200}) is None  # 2400 mm a year
    low = agronomy_service.rainfall_advice("rice", {"rainfall": 40})
    assert low["direction"] == "below" and low["annual"] == 480 and low["limit_low"] == 1000
    high = agronomy_service.rainfall_advice("grapes", {"rainfall": 250})
    assert high["direction"] == "above" and high["annual"] == 3000


def test_rainfall_advice_ignores_unknown_crops_and_bad_values():
    assert agronomy_service.rainfall_advice("wheat", {"rainfall": 1}) is None
    assert agronomy_service.rainfall_advice("rice", {"rainfall": None}) is None
    assert agronomy_service.rainfall_advice("rice", {"rainfall": True}) is None


def test_low_rainfall_is_reported_as_an_irrigation_need_not_as_unreliable(auth_client, prediction_service, monkeypatch):
    from app.models.schemas import CropProbability, ModelPrediction

    monkeypatch.setattr(
        prediction_service,
        "predict",
        lambda inputs: ModelPrediction("rice", 0.95, (CropProbability("maize", 0.03),)),
    )
    monkeypatch.setattr(prediction_service, "is_unusual_combination", lambda inputs: False)
    data = assert_success(predict_json(auth_client, rainfall=40), 201)
    assert data["agronomic_check"]["rainfall"]["direction"] == "below"
    assert data["agronomic_check"]["violations"] == []
    assert data["confidence_band"] == "high"  # advice only: irrigation can make up the difference
    assert any("would need irrigation" in warning and "480 mm a year" in warning for warning in data["warnings"])


def test_rainfall_help_text_states_the_scale(client):
    features = assert_success(client.get("/api/config"))["features"]
    rainfall = next(spec for spec in features if spec["key"] == "rainfall")
    assert "divided by 12" in rainfall["help"]


# ========================================================== security fixes
def test_deeply_nested_json_is_a_400_not_a_500(client, auth_client):
    body = "[" * 20000 + "]" * 20000
    for target, path in ((client, "/api/auth/login"), (client, "/api/auth/signup"), (auth_client, "/api/predictions")):
        response = target.post(path, data=body, content_type="application/json")
        assert_error(response, 400, "BAD_REQUEST")


def test_deeply_nested_json_does_not_break_the_login_rate_limit_key(limited_app):
    client = limited_app.test_client()
    response = client.post("/api/auth/login", data="[" * 20000 + "]" * 20000, content_type="application/json")
    assert_error(response, 400, "BAD_REQUEST")


@pytest.mark.parametrize("digits", [400, 1000, 4000])
def test_enormous_integers_are_a_validation_error_not_a_500(auth_client, digits):
    body = '{"nitrogen": %s, "phosphorus": 42, "potassium": 43, "temperature": 20.8, "humidity": 82, "ph": 6.5, "rainfall": 202.9}'
    response = auth_client.post("/api/predictions", data=body % ("9" * digits), content_type="application/json")
    error = assert_error(response, 422, "INVALID_INPUT")
    assert "nitrogen" in error["details"]


class _CountingHash:
    """Wraps werkzeug's check_password_hash to count how often a hash is verified."""

    def __init__(self, monkeypatch):
        from app.services import auth_service

        self.calls = 0
        original = auth_service.check_password_hash

        def counting(stored, candidate):
            self.calls += 1
            return original(stored, candidate)

        monkeypatch.setattr(auth_service, "check_password_hash", counting)


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "asha@example.test"},  # password missing
        {"email": "asha@example.test", "password": ""},
        {"email": "asha@example.test", "password": "x" * 500},  # too long to be valid
        {"email": "asha@example.test", "password": 12345},
        {"email": "asha@example.test", "password": "Wrong-Passw0rd"},
        {"email": "nobody@example.test"},
        {"email": "nobody@example.test", "password": "Wrong-Passw0rd"},
        {"email": "not-an-email", "password": "Wrong-Passw0rd"},
        {},
    ],
)
def test_every_failed_login_costs_one_hash_whether_or_not_the_account_exists(client, monkeypatch, payload):
    """Timing must not reveal which emails are registered (the known-email path used to skip the hash)."""
    signup(client)
    counter = _CountingHash(monkeypatch)
    assert_error(client.post("/api/auth/login", json=payload), 401, "INVALID_CREDENTIALS")
    assert counter.calls == 1


def test_a_missing_password_never_logs_in(client):
    signup(client)
    assert_error(client.post("/api/auth/login", json={"email": "asha@example.test"}), 401, "INVALID_CREDENTIALS")
    assert_error(
        client.post("/api/auth/login", json={"email": "asha@example.test", "password": None}),
        401,
        "INVALID_CREDENTIALS",
    )
    assert assert_success(client.get("/api/auth/me"))["authenticated"] is False


def test_session_has_an_absolute_lifetime(app, auth_client):
    assert assert_success(auth_client.get("/api/auth/me"))["authenticated"] is True
    with auth_client.session_transaction() as session:
        assert isinstance(session[SESSION_STARTED], int)
        session[SESSION_STARTED] = int(time.time()) - app.config["SESSION_ABSOLUTE_LIFETIME_SECONDS"] - 5
    assert assert_success(auth_client.get("/api/auth/me"))["authenticated"] is False
    assert_error(auth_client.get("/api/predictions"), 401, "AUTHENTICATION_REQUIRED")


def test_a_session_without_a_start_time_is_not_trusted(auth_client):
    with auth_client.session_transaction() as session:
        del session[SESSION_STARTED]
    assert assert_success(auth_client.get("/api/auth/me"))["authenticated"] is False


def test_recent_sessions_keep_working(app, auth_client):
    with auth_client.session_transaction() as session:
        session[SESSION_STARTED] = int(time.time()) - app.config["SESSION_ABSOLUTE_LIFETIME_SECONDS"] + 3600
    assert assert_success(auth_client.get("/api/auth/me"))["authenticated"] is True


def test_isolation_headers_are_sent(client):
    for path in ("/health", "/api/config", "/api/does-not-exist"):
        headers = client.get(path).headers
        assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert headers["X-Permitted-Cross-Domain-Policies"] == "none"


def test_analyses_have_a_daily_cap_per_account(limited_app):
    client = register_and_login(limited_app)
    limits = (
        [str(item.limit) for item in limiter.limit_manager.resolve_limits(limited_app, "predictions.create")[1]]
        if hasattr(limiter, "limit_manager")
        else []
    )
    if limits:
        assert any("500 per 1 day" in text for text in limits), limits
    # Behavioural check of the short window (the daily one shares the same key).
    statuses = [predict_json(client).status_code for _ in range(31)]
    assert statuses[:30] == [201] * 30 and statuses[30] == 429


class _SlowFailingMailer(Mailer):
    can_send = True
    deliver_in_background = True

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    def send(self, message: OutgoingEmail) -> None:
        self.started.set()
        self.release.wait(5)
        try:
            raise MailDeliveryError("smtp down")
        finally:
            self.finished.set()


def test_smtp_delivery_does_not_delay_the_reset_response(app, db):
    """A slow mail server must not make 'account exists' answers slower than 'no such account'."""
    assert SmtpMailer.deliver_in_background is True
    client = app.test_client()
    signup(client)
    repositories = app.extensions["repositories"]
    mailer = _SlowFailingMailer()
    service = AuthService(
        repositories.users,
        repositories.reset_tokens,
        mailer,
        app_base_url="http://localhost",
        reset_token_ttl_minutes=30,
    )
    with app.app_context():
        started = time.perf_counter()
        assert service.request_password_reset("asha@example.test") is True
        elapsed = time.perf_counter() - started
        assert elapsed < 1.0  # returned while the mail server was still "busy"
        assert mailer.started.wait(2)
        assert db["password_reset_tokens"].count_documents({}) == 1
        mailer.release.set()
        assert mailer.finished.wait(2)
        deadline = time.time() + 2
        while db["password_reset_tokens"].count_documents({}) and time.time() < deadline:
            time.sleep(0.02)
        # delivery failed, so the unusable token was withdrawn
        assert db["password_reset_tokens"].count_documents({}) == 0


def test_login_still_works_after_the_fixes(client):
    signup(client)
    assert_success(login(client))
    assert assert_success(client.get("/api/auth/me"))["user"]["email"] == "asha@example.test"
    assert TEST_PASSWORD and RICE_INPUTS
