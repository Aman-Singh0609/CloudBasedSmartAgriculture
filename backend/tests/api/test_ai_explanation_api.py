"""Language-model explanations: service hardening, reply validation and the API endpoint.

No test talks to a real provider; the HTTP session is replaced by a fake that
records each request and replays a chosen reply.
"""

from __future__ import annotations

import json

import pytest
import requests

from app.config import ConfigError, load_config
from app.services.ai_advisor_service import (
    PROMPT_VERSION,
    AIAdvisorService,
    AIExplanationProviderError,
    parse_reply,
)
from tests.conftest import (
    RICE_INPUTS,
    FakeResponse,
    assert_error,
    assert_success,
    predict_json,
    register_and_login,
)

GOOD_REPLY = {
    "summary": "Rice suits these readings well: warm, humid and wet conditions match the crop.",
    "why": ["Humidity of 82% is typical for rice.", "Rainfall is typical for rice."],
    "risks": ["Waterlogging if drainage is poor."],
    "next_steps": ["Level the field and build bunds.", "Test the soil again next season."],
}


def chat_reply(content, *, model="test/model", status=200):
    body = {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]}
    return FakeResponse(status, body)


class AIFakeSession:
    def __init__(self, result=None):
        self.result = result if result is not None else chat_reply(json.dumps(GOOD_REPLY))
        self.calls: list[dict] = []

    def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_service(session=None, **overrides):
    options = {
        "provider": "openrouter",
        "api_key": "unit-test-openrouter-key",
        "models": ("primary/model:free", "fallback/model:free"),
        "app_url": "https://agri.example.test",
        "session": session or AIFakeSession(),
    }
    options.update(overrides)
    return AIAdvisorService(**options)


@pytest.fixture
def ai_app(app_factory):
    session = AIFakeSession()
    application = app_factory(AI_ADVISOR_SERVICE=make_service(session))
    application.extensions["ai_session"] = session
    return application


# ============================================================ configuration
def test_disabled_by_default_without_a_key():
    config = load_config("development", {"SECRET_KEY": "x" * 40})
    assert config["AI_PROVIDER"] == "disabled"
    assert AIAdvisorService(provider=config["AI_PROVIDER"]).is_configured is False


def test_openrouter_key_enables_openrouter():
    config = load_config("development", {"SECRET_KEY": "x" * 40, "OPENROUTER_API_KEY": "sk-or-realistic-key"})
    assert config["AI_PROVIDER"] == "openrouter"
    assert config["AI_BASE_URL"] == "https://openrouter.ai/api/v1"


def test_placeholder_key_is_ignored():
    config = load_config("development", {"SECRET_KEY": "x" * 40, "OPENROUTER_API_KEY": "your_openrouter_key"})
    assert config["AI_PROVIDER"] == "disabled"


def test_key_is_never_sent_over_plain_http_to_a_remote_host():
    with pytest.raises(ConfigError, match="https"):
        load_config(
            "development",
            {"SECRET_KEY": "x" * 40, "AI_API_KEY": "sk-real-key", "AI_BASE_URL": "http://llm.example.com/v1"},
        )


def test_plain_http_is_allowed_for_a_local_keyless_ollama():
    config = load_config("development", {"SECRET_KEY": "x" * 40, "AI_PROVIDER": "ollama"})
    assert config["AI_BASE_URL"].startswith("http://127.0.0.1")
    assert AIAdvisorService(provider="ollama", base_url=config["AI_BASE_URL"]).is_configured


def test_unknown_provider_is_rejected():
    with pytest.raises(ConfigError, match="AI_PROVIDER"):
        load_config("development", {"SECRET_KEY": "x" * 40, "AI_PROVIDER": "magic"})


def test_openrouter_without_key_is_not_configured():
    assert make_service(api_key=None).is_configured is False


# ============================================================ outbound call
def test_request_uses_fallback_models_json_mode_and_bearer_key():
    session = AIFakeSession()
    make_service(session).explain({"recommended_crop": "Rice"}, ("Rice",))
    call = session.calls[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["allow_redirects"] is False
    assert call["headers"]["Authorization"] == "Bearer unit-test-openrouter-key"
    assert call["headers"]["HTTP-Referer"] == "https://agri.example.test"
    body = call["json"]
    assert body["models"] == ["primary/model:free", "fallback/model:free"]
    assert "model" not in body
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] <= 0.3


def test_single_model_is_sent_as_model():
    session = AIFakeSession()
    make_service(session, models=("only/model",)).explain({}, ("Rice",))
    assert session.calls[0]["json"]["model"] == "only/model"


def test_local_http_app_url_is_not_sent_as_referer():
    session = AIFakeSession()
    make_service(session, app_url="http://localhost:5173").explain({}, ("Rice",))
    assert "HTTP-Referer" not in session.calls[0]["headers"]


def test_actual_model_used_is_recorded():
    session = AIFakeSession(chat_reply(json.dumps(GOOD_REPLY), model="fallback/model:free"))
    assert make_service(session).explain({}, ("Rice",)).model == "fallback/model:free"


@pytest.mark.parametrize(
    "result, code",
    [
        (requests.Timeout(), "AI_TIMEOUT"),
        (requests.ConnectionError(), "AI_PROVIDER_ERROR"),
        (chat_reply("x", status=429), "AI_BUSY"),
        (chat_reply("x", status=401), "AI_PROVIDER_ERROR"),
        (chat_reply("x", status=500), "AI_PROVIDER_ERROR"),
        (FakeResponse(200, text="not json"), "AI_PROVIDER_ERROR"),
        (FakeResponse(200, {"choices": []}), "AI_PROVIDER_ERROR"),
        (chat_reply(""), "AI_PROVIDER_ERROR"),
        (chat_reply("I think you should grow rice."), "AI_PROVIDER_ERROR"),
        (FakeResponse(200, text="{" + " " * 300_000 + "}"), "AI_PROVIDER_ERROR"),
    ],
)
def test_provider_failures_map_to_clean_errors(result, code):
    with pytest.raises(Exception) as caught:
        make_service(AIFakeSession(result)).explain({}, ("Rice",))
    assert getattr(caught.value, "code", None) == code


def test_concurrency_is_bounded():
    service = make_service(max_concurrency=1)
    assert service._slots.acquire(blocking=False)
    try:
        with pytest.raises(Exception) as caught:
            service.explain({}, ("Rice",))
        assert caught.value.code == "AI_BUSY"
    finally:
        service._slots.release()


# ============================================================ reply parsing
def test_reply_in_code_fence_with_markdown_is_cleaned():
    content = "```json\n" + json.dumps({**GOOD_REPLY, "summary": "**Rice** is a fit.\n\nGood."}) + "\n```"
    parsed = parse_reply(content, ("Rice",))
    assert parsed["summary"] == "Rice is a fit. Good."


def test_reply_about_another_crop_is_rejected():
    with pytest.raises(ValueError, match="recommended crop"):
        parse_reply(json.dumps({**GOOD_REPLY, "summary": "Grow maize instead.", "why": ["Maize likes it."]}), ("Rice",))


def test_reply_lists_are_trimmed_and_control_characters_removed():
    long = ["Rice point \x07 number %d " % i + "x" * 500 for i in range(9)]
    parsed = parse_reply(json.dumps({**GOOD_REPLY, "why": long}), ("Rice",))
    assert len(parsed["why"]) == 5
    assert all(len(item) <= 320 and "\x07" not in item for item in parsed["why"])


def test_reply_without_summary_is_rejected():
    with pytest.raises(ValueError):
        parse_reply(json.dumps({"why": ["Rice"]}), ("Rice",))


def test_unusable_reply_raises_provider_error():
    with pytest.raises(AIExplanationProviderError):
        make_service(AIFakeSession(chat_reply('{"summary": 5}'))).explain({}, ("Rice",))


# ============================================================ API endpoint
def test_config_reports_ai_state(client, ai_app):
    assert assert_success(client.get("/api/config"))["ai_explanation"]["enabled"] is False
    data = assert_success(ai_app.test_client().get("/api/config"))
    assert data["ai_explanation"] == {"enabled": True, "provider": "openrouter", "model": "primary/model:free"}


def test_explanation_requires_login(ai_app):
    assert_error(
        ai_app.test_client().post("/api/predictions/0123456789abcdef01234567/explanation"),
        401,
        "AUTHENTICATION_REQUIRED",
    )


def test_explanation_when_disabled_returns_503(auth_client):
    prediction = assert_success(predict_json(auth_client), 201)
    assert_error(auth_client.post(f"/api/predictions/{prediction['id']}/explanation"), 503, "AI_NOT_CONFIGURED")


def test_explanation_is_generated_cached_and_shown_on_the_result(ai_app):
    session = ai_app.extensions["ai_session"]
    client = register_and_login(ai_app)
    prediction = assert_success(predict_json(client), 201)
    assert prediction["ai_explanation"] is None

    first = assert_success(client.post(f"/api/predictions/{prediction['id']}/explanation"), 201)
    assert first["cached"] is False
    assert first["explanation"]["summary"].startswith("Rice suits")
    assert first["explanation"]["model"] == "test/model"

    second = assert_success(client.post(f"/api/predictions/{prediction['id']}/explanation"))
    assert second["cached"] is True
    assert len(session.calls) == 1

    detail = assert_success(client.get(f"/api/predictions/{prediction['id']}"))
    assert detail["ai_explanation"]["summary"] == first["explanation"]["summary"]

    refreshed = assert_success(
        client.post(f"/api/predictions/{prediction['id']}/explanation", json={"refresh": True}), 201
    )
    assert refreshed["cached"] is False
    assert len(session.calls) == 2


def test_fact_sheet_holds_no_personal_data(ai_app):
    session = ai_app.extensions["ai_session"]
    client = register_and_login(ai_app, name="Secret Farmer Name", email="secret.person@example.test")
    prediction = assert_success(predict_json(client), 201)
    assert_success(client.post(f"/api/predictions/{prediction['id']}/explanation"), 201)
    sent = json.dumps(session.calls[0]["json"])
    for private in ("Secret Farmer Name", "secret.person@example.test", prediction["id"]):
        assert private not in sent
    facts = json.loads(session.calls[0]["json"]["messages"][1]["content"].split("\n", 1)[1])
    assert facts["recommended_crop"] == "Rice"
    assert len(facts["readings"]) == 7
    assert all("position" in reading for reading in facts["readings"])


def test_other_users_analysis_cannot_be_explained(ai_app):
    owner = register_and_login(ai_app)
    stranger = register_and_login(ai_app, name="Ravi Kumar", email="ravi@example.test")
    prediction = assert_success(predict_json(owner), 201)
    assert_error(stranger.post(f"/api/predictions/{prediction['id']}/explanation"), 404, "NOT_FOUND")
    assert ai_app.extensions["ai_session"].calls == []


def test_unreliable_result_is_always_flagged_in_the_summary(ai_app):
    client = register_and_login(ai_app)
    odd = dict(
        RICE_INPUTS, nitrogen=8, phosphorus=79, potassium=91, temperature=27, humidity=36.3, ph=5.3, rainfall=294
    )
    prediction = assert_success(predict_json(client, odd), 201)
    assert prediction["confidence_label"].startswith("Unreliable")
    crop_name = prediction["crop"]["name"]
    reply = {**GOOD_REPLY, "summary": f"{crop_name} is a great choice here.", "why": [f"{crop_name} fits."]}
    ai_app.extensions["ai_session"].result = chat_reply(json.dumps(reply))
    data = assert_success(client.post(f"/api/predictions/{prediction['id']}/explanation"), 201)
    assert data["explanation"]["summary"].lower().startswith("treat this result as unreliable")


def test_provider_failure_is_reported_and_nothing_is_cached(ai_app, db):
    client = register_and_login(ai_app)
    prediction = assert_success(predict_json(client), 201)
    ai_app.extensions["ai_session"].result = requests.Timeout()
    assert_error(client.post(f"/api/predictions/{prediction['id']}/explanation"), 504, "AI_TIMEOUT")
    database = ai_app.extensions["database"].db
    assert "ai_explanation" not in database["predictions"].find_one({})


def test_stale_prompt_version_is_regenerated(ai_app):
    client = register_and_login(ai_app)
    prediction = assert_success(predict_json(client), 201)
    assert_success(client.post(f"/api/predictions/{prediction['id']}/explanation"), 201)
    database = ai_app.extensions["database"].db
    database["predictions"].update_one({}, {"$set": {"ai_explanation.prompt_version": PROMPT_VERSION - 1}})
    assert assert_success(client.get(f"/api/predictions/{prediction['id']}"))["ai_explanation"] is None
    assert_success(client.post(f"/api/predictions/{prediction['id']}/explanation"), 201)


def test_refresh_flag_must_be_json(ai_app):
    client = register_and_login(ai_app)
    prediction = assert_success(predict_json(client), 201)
    response = client.post(
        f"/api/predictions/{prediction['id']}/explanation", data="refresh=1", content_type="text/plain"
    )
    assert_error(response, 415, "UNSUPPORTED_MEDIA_TYPE")
