"""The provider adapter.

The translation between Ollama's idiom and the OpenAI wire format is the part
that breaks silently: a tool result missing ``tool_call_id`` makes the provider
reject the whole request, and tool arguments arrive as a dict from one and a
JSON string from the other.
"""

import json

import pytest

from app.agent import llm


# --- argument normalisation ------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ({"a": 1}, {"a": 1}),
    ('{"a": 1}', {"a": 1}),
    ("", {}),
    (None, {}),
    ("not json at all", {}),
    ("[1,2,3]", {}),          # valid JSON, wrong shape
    ("null", {}),
])
def test_arguments_always_normalise_to_a_dict(raw, expected):
    assert llm._as_dict(raw) == expected


# --- outgoing message translation -----------------------------------------

def test_openai_tool_messages_carry_a_tool_call_id():
    """Without it the provider rejects the request, not just the message."""
    out = llm._openai_messages([
        {"role": "tool", "name": "list_appointments",
         "tool_call_id": "call_abc", "content": "[]"},
    ])
    assert out[0]["tool_call_id"] == "call_abc"
    assert "name" not in out[0]


def test_openai_tool_message_falls_back_to_a_usable_id():
    out = llm._openai_messages([
        {"role": "tool", "name": "list_appointments", "content": "[]"},
    ])
    assert out[0]["tool_call_id"] == "list_appointments"


def test_openai_tool_call_arguments_are_serialised_to_a_string():
    out = llm._openai_messages([
        {"role": "assistant", "content": "",
         "tool_calls": [{"id": "c1", "function":
                         {"name": "list_appointments",
                          "arguments": {"when": "upcoming"}}}]},
    ])
    args = out[0]["tool_calls"][0]["function"]["arguments"]
    assert isinstance(args, str)
    assert json.loads(args) == {"when": "upcoming"}
    assert out[0]["tool_calls"][0]["type"] == "function"


def test_ollama_messages_drop_tool_call_id_and_keep_dict_arguments():
    out = llm._ollama_messages([
        {"role": "tool", "name": "t", "tool_call_id": "c1", "content": "[]"},
        {"role": "assistant", "content": "",
         "tool_calls": [{"id": "c1", "function":
                         {"name": "t", "arguments": {"a": 1}}}]},
    ])
    assert "tool_call_id" not in out[0]
    assert out[1]["tool_calls"][0]["function"]["arguments"] == {"a": 1}
    assert "id" not in out[1]["tool_calls"][0]


# --- failure modes ---------------------------------------------------------

def test_unknown_provider_raises_rather_than_guessing(monkeypatch):
    monkeypatch.setattr(llm.settings, "model_provider", "anthropic-ish")
    with pytest.raises(llm.ModelUnavailable):
        llm.chat(model="m", messages=[])


def test_openai_without_an_api_key_raises(monkeypatch):
    monkeypatch.setattr(llm.settings, "model_provider", "openai")
    monkeypatch.setattr(llm.settings, "openai_api_key", "")
    with pytest.raises(llm.ModelUnavailable):
        llm.chat(model="m", messages=[{"role": "user", "content": "hi"}])


def test_openai_http_error_raises_model_unavailable(monkeypatch):
    monkeypatch.setattr(llm.settings, "model_provider", "openai")
    monkeypatch.setattr(llm.settings, "openai_api_key", "k")

    class Reply:
        status_code = 429
        def json(self):  # pragma: no cover - not reached
            return {}

    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: Reply())
    with pytest.raises(llm.ModelUnavailable):
        llm.chat(model="m", messages=[{"role": "user", "content": "hi"}])


def test_openai_empty_choices_raises(monkeypatch):
    monkeypatch.setattr(llm.settings, "model_provider", "openai")
    monkeypatch.setattr(llm.settings, "openai_api_key", "k")

    class Reply:
        status_code = 200
        def json(self):
            return {"choices": []}

    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: Reply())
    with pytest.raises(llm.ModelUnavailable):
        llm.chat(model="m", messages=[{"role": "user", "content": "hi"}])


# --- incoming normalisation ------------------------------------------------

def test_openai_reply_is_normalised_to_the_ollama_shape(monkeypatch):
    monkeypatch.setattr(llm.settings, "model_provider", "openai")
    monkeypatch.setattr(llm.settings, "openai_api_key", "k")

    class Reply:
        status_code = 200
        def json(self):
            return {"choices": [{"message": {
                "content": "",
                "tool_calls": [{
                    "id": "call_9",
                    "type": "function",
                    "function": {"name": "list_appointments",
                                 "arguments": '{"when": "upcoming"}'},
                }],
            }}]}

    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: Reply())
    reply = llm.chat(model="m", messages=[{"role": "user", "content": "hi"}])
    call = reply["message"]["tool_calls"][0]
    assert call["id"] == "call_9"
    assert call["function"]["name"] == "list_appointments"
    # The string became a dict, so the orchestrator never sees the difference.
    assert call["function"]["arguments"] == {"when": "upcoming"}


def test_guardrail_still_fails_closed_on_the_openai_path(monkeypatch):
    """The provider changed; the fail-closed behaviour did not."""
    from app.agent import guardrails

    monkeypatch.setattr(llm.settings, "model_provider", "openai")
    monkeypatch.setattr(llm.settings, "openai_api_key", "k")

    def boom(*a, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(llm.httpx, "post", boom)
    verdict = guardrails._classify([{"role": "user", "content": "anything"}])
    assert verdict.decision == "refuse"
    assert not verdict.allowed
    assert verdict.unavailable
