"""
AI farming assistant: provider-agnostic scaffold.

Nothing is ever invented. If no provider is configured, or the provider fails, or it reports low
confidence, the API returns available/confident = False and the UI sends the farmer to the Farmers'
Community instead (human experience stays the fallback).

Enable with  AI_PROVIDER=anthropic  AI_API_KEY=...  (AI_MODEL optional). Add other providers by
subclassing Provider. The anthropic provider is NOT tested against the live API in this repository
(no key was available) - only its request/response handling is unit-tested with a mocked HTTP layer.
"""
import json

import requests

SYSTEM = (
    "You are a careful agricultural assistant for small farmers in India. Answer only what you can "
    "support. Never invent chemical doses or brand names. Respond ONLY with JSON: "
    '{"answer": string, "confident": boolean, "reason": string}. '
    "Set confident=false when the question depends on local conditions you cannot verify, needs a "
    "field inspection, or you are unsure. Keep the answer under 180 words, plain language."
)


class Provider:
    name = "none"

    def available(self):
        return False

    def ask(self, question, context):
        raise NotImplementedError


class NullProvider(Provider):
    pass


class AnthropicProvider(Provider):
    name = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key, model):
        self.api_key, self.model = api_key, model

    def available(self):
        return bool(self.api_key)

    def ask(self, question, context):
        user = question if not context else f"Context: {context}\n\nQuestion: {question}"
        r = requests.post(
            self.URL, timeout=30,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": self.model, "max_tokens": 600, "system": SYSTEM, "messages": [{"role": "user", "content": user}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return parse_reply(text)


def parse_reply(text):
    """Parse the model's JSON reply; anything malformed counts as 'not confident'."""
    try:
        start, end = text.index("{"), text.rindex("}") + 1
        data = json.loads(text[start:end])
        answer = str(data.get("answer", "")).strip()
        return {"answer": answer or None, "confident": bool(data.get("confident")) and bool(answer),
                "reason": str(data.get("reason", ""))[:300]}
    except (ValueError, TypeError):
        return {"answer": None, "confident": False, "reason": "The reply could not be understood."}


def get_provider(cfg):
    if cfg.get("AI_PROVIDER") == "anthropic" and cfg.get("AI_API_KEY"):
        return AnthropicProvider(cfg["AI_API_KEY"], cfg["AI_MODEL"])
    return NullProvider()


def ask(provider, question, context=""):
    base = {"available": provider.available(), "provider": provider.name, "answer": None,
            "confident": False, "reason": "", "handoff": True}
    if not provider.available():
        base["reason"] = "No AI provider is configured on this server."
        return base
    try:
        r = provider.ask(question, context)
    except Exception as exc:  # noqa: BLE001
        base["reason"] = f"The AI service could not be reached: {type(exc).__name__}"
        return base
    base.update(answer=r["answer"] if r["confident"] else None, confident=r["confident"],
                reason=r["reason"], handoff=not r["confident"])
    return base
