"""Plain-language explanation of a saved analysis, written by a large language model.

What the language model is and is not used for
----------------------------------------------
The crop recommendation always comes from the trained model
(``PredictionService``). A language model was tested as the predictor and
scored at chance level (see ``docs/MODEL_CARD.md``), so it is never asked
*which* crop to grow. It is only asked to explain, in farmer-friendly words,
a result that has already been computed, using a fact sheet this server
builds itself.

Any OpenAI-compatible chat-completions endpoint works:

* **OpenRouter** (``AI_PROVIDER=openrouter``) - hosted models, one API key,
  automatic fallback across a list of models.
* **Ollama** (``AI_PROVIDER=ollama``) - a model running on your own machine;
  no key and no data leaves the network.

Safety
------
* The API key stays on the server and is only ever sent over HTTPS (plain
  HTTP is allowed solely for a key-less endpoint such as a local Ollama).
* The fact sheet holds numbers and text written by this application. Nothing
  a user typed (names, emails, place names) is sent, so a user cannot inject
  instructions into the prompt, and no personal data reaches the provider.
* The reply must be a small JSON object. It is parsed, size-limited, stripped
  of control characters and must name the crop the model recommended;
  anything else is rejected rather than shown. The browser renders it as
  plain text, never as HTML.
* Redirects are refused, the response size is capped, calls time out, and a
  per-process semaphore bounds how many calls run at once.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime

import requests

from app.errors import ExternalServiceError, ServiceUnavailableError

logger = logging.getLogger(__name__)

# Bump when the prompt or the reply format changes: cached explanations made
# with an older version are regenerated on request.
PROMPT_VERSION = 1

PROVIDERS = ("disabled", "openrouter", "ollama", "openai_compatible")
DEFAULT_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://127.0.0.1:11434/v1",
}
DEFAULT_MODELS = {
    # Free models first; OpenRouter falls through the list when one is busy.
    "openrouter": ("google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free"),
    "ollama": ("llama3.2:3b",),
}

_MAX_RESPONSE_BYTES = 256 * 1024
_MAX_SUMMARY_CHARS = 700
_MAX_ITEM_CHARS = 320
_MAX_ITEMS = 5
_LIST_KEYS = ("why", "risks", "next_steps")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

SYSTEM_PROMPT = (
    "You are an experienced agronomist writing for a small-scale farmer. You receive a fact sheet "
    "produced by a crop-recommendation system. Explain the result in plain, practical language.\n"
    "Rules:\n"
    "- The recommended crop is already decided. Never recommend a different crop; you may mention "
    "the listed alternatives as things to compare.\n"
    "- Use only the numbers in the fact sheet. Do not invent measurements, prices, yields or dates.\n"
    "- If 'reliability' starts with 'Unreliable', the first sentence of the summary must say the result "
    "is unreliable and why.\n"
    "- Describe each reading only by its 'position' field (typical, below typical, above typical).\n"
    "- Keep sentences short. No markdown, no headings, no emojis.\n"
    "Reply with one JSON object and nothing else, with exactly these keys:\n"
    '{"summary": "2-3 sentences that start with the crop name",'
    ' "why": ["up to 4 short reasons tied to the readings"],'
    ' "risks": ["up to 4 short risks or things to watch"],'
    ' "next_steps": ["up to 5 short practical actions"]}'
)


class AIExplanationNotConfiguredError(ServiceUnavailableError):
    code = "AI_NOT_CONFIGURED"
    default_message = "AI explanations are switched off on this server."


class AIExplanationBusyError(ServiceUnavailableError):
    code = "AI_BUSY"
    default_message = "The AI explanation service is busy. Please try again in a minute."


class AIExplanationTimeoutError(ExternalServiceError):
    status_code = 504
    code = "AI_TIMEOUT"
    default_message = "The AI explanation took too long. Please try again."


class AIExplanationProviderError(ExternalServiceError):
    status_code = 502
    code = "AI_PROVIDER_ERROR"
    default_message = "The AI service could not produce a usable explanation. Please try again later."


@dataclass(frozen=True)
class AIExplanation:
    summary: str
    why: tuple[str, ...]
    risks: tuple[str, ...]
    next_steps: tuple[str, ...]
    model: str
    provider: str
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    prompt_version: int = PROMPT_VERSION

    def to_document(self) -> dict:
        return {
            "summary": self.summary,
            "why": list(self.why),
            "risks": list(self.risks),
            "next_steps": list(self.next_steps),
            "model": self.model,
            "provider": self.provider,
            "generated_at": self.generated_at.replace(microsecond=(self.generated_at.microsecond // 1000) * 1000),
            "prompt_version": self.prompt_version,
        }


def _clean_text(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = _CONTROL_CHARS.sub("", value)
    text = " ".join(text.replace("\n", " ").split())
    # Light markdown the model may add despite the instructions.
    text = text.strip("*#- ").replace("**", "")
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _clean_list(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return ()
    items = [_clean_text(item, _MAX_ITEM_CHARS) for item in value[:_MAX_ITEMS]]
    return tuple(item for item in items if item)


def parse_reply(content: str, crop_names: tuple[str, ...]) -> dict:
    """Validate the model's reply. Raises ``ValueError`` when it is not usable."""
    text = _CODE_FENCE.sub("", content.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("reply has no JSON object")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")

    summary = _clean_text(data.get("summary"), _MAX_SUMMARY_CHARS)
    if summary is None:
        raise ValueError("reply has no summary")
    parsed = {"summary": summary, **{key: _clean_list(data.get(key)) for key in _LIST_KEYS}}
    if not parsed["why"] and not parsed["next_steps"]:
        raise ValueError("reply has no reasons or next steps")

    # Grounding check: the explanation must be about the crop the model chose.
    lowered = (summary + " " + " ".join(parsed["why"])).lower()
    if not any(name.lower() in lowered for name in crop_names if name):
        raise ValueError("reply does not mention the recommended crop")
    return parsed


class AIAdvisorService:
    def __init__(
        self,
        *,
        provider: str = "disabled",
        base_url: str | None = None,
        api_key: str | None = None,
        models: tuple[str, ...] = (),
        timeout_seconds: float = 45.0,
        max_tokens: int = 700,
        max_concurrency: int = 4,
        app_url: str | None = None,
        app_title: str = "AgricultureCloud",
        session: requests.Session | None = None,
    ) -> None:
        self.provider = provider if provider in PROVIDERS else "disabled"
        self._base_url = (base_url or DEFAULT_BASE_URLS.get(self.provider, "")).rstrip("/")
        self._api_key = api_key or None
        self.models = tuple(model for model in models if model) or DEFAULT_MODELS.get(self.provider, ())
        self._timeout = (5.0, float(timeout_seconds))
        self._max_tokens = int(max_tokens)
        self._slots = threading.BoundedSemaphore(max(1, int(max_concurrency)))
        self._app_url = app_url if app_url and app_url.startswith("https://") else None
        self._app_title = app_title
        self._session = session or requests.Session()

    @property
    def is_configured(self) -> bool:
        if self.provider == "disabled" or not self._base_url or not self.models:
            return False
        return self.provider != "openrouter" or bool(self._api_key)

    @property
    def model_label(self) -> str | None:
        return self.models[0] if self.is_configured else None

    # ---------------------------------------------------------------- public
    def explain(self, facts: dict, crop_names: tuple[str, ...]) -> AIExplanation:
        """Ask the language model to explain one analysis described by ``facts``."""
        if not self.is_configured:
            raise AIExplanationNotConfiguredError()
        if not self._slots.acquire(blocking=False):
            raise AIExplanationBusyError()
        try:
            reply, model_used = self._complete(facts)
        finally:
            self._slots.release()
        try:
            parsed = parse_reply(reply, crop_names)
        except (ValueError, RecursionError) as exc:
            self._log_failure("unusable_reply", detail=str(exc)[:120])
            raise AIExplanationProviderError() from None
        return AIExplanation(
            summary=parsed["summary"],
            why=parsed["why"],
            risks=parsed["risks"],
            next_steps=parsed["next_steps"],
            model=model_used,
            provider=self.provider,
        )

    # --------------------------------------------------------------- private
    def _request_body(self, facts: dict) -> dict:
        body: dict = {
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "Fact sheet:\n" + json.dumps(facts, ensure_ascii=False, indent=1)},
            ],
            "temperature": 0.2,
            "max_tokens": self._max_tokens,
            "response_format": {"type": "json_object"},
        }
        if self.provider == "openrouter" and len(self.models) > 1:
            # OpenRouter tries each model in turn when one is down or rate limited.
            body["models"] = list(self.models)
        else:
            body["model"] = self.models[0]
        return body

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        if self.provider == "openrouter":
            headers["X-Title"] = self._app_title
            if self._app_url:
                headers["HTTP-Referer"] = self._app_url
        return headers

    def _complete(self, facts: dict) -> tuple[str, str]:
        try:
            response = self._session.post(
                f"{self._base_url}/chat/completions",
                json=self._request_body(facts),
                headers=self._headers(),
                timeout=self._timeout,
                allow_redirects=False,
            )
        except requests.Timeout:
            self._log_failure("timeout")
            raise AIExplanationTimeoutError() from None
        except requests.RequestException as exc:
            self._log_failure("network_error", detail=type(exc).__name__)
            raise AIExplanationProviderError() from None

        status = response.status_code
        if status == 429:
            self._log_failure("rate_limited", status=status)
            raise AIExplanationBusyError()
        if status in (401, 403):
            # Wrong or revoked key: an operator problem, not the user's.
            self._log_failure("unauthorised", status=status)
            raise AIExplanationProviderError()
        if status != 200:
            self._log_failure("http_error", status=status)
            raise AIExplanationProviderError()
        if len(response.content) > _MAX_RESPONSE_BYTES:
            self._log_failure("oversized_response", status=status)
            raise AIExplanationProviderError()
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, RecursionError, KeyError, IndexError, TypeError):
            self._log_failure("unexpected_shape", status=status)
            raise AIExplanationProviderError() from None
        if not isinstance(content, str) or not content.strip():
            self._log_failure("empty_reply", status=status)
            raise AIExplanationProviderError()
        model_used = payload.get("model") if isinstance(payload.get("model"), str) else self.models[0]
        return content, model_used[:120]

    def _log_failure(self, reason: str, *, status: int | None = None, detail: str | None = None) -> None:
        # Never logs the prompt, the reply or the key.
        logger.warning(
            "AI explanation failed: %s",
            reason,
            extra={
                "event": "ai_explanation_failed",
                "reason": reason,
                "status": status,
                "detail": detail,
                "provider": self.provider,
            },
        )
