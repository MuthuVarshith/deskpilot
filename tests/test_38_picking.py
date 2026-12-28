"""Choosing a model without reading a list. Invented services only, nothing is sent anywhere."""

import pytest

from deskpilot.model_gateway.connecting import Connecting
from deskpilot.model_gateway.gateway import ProviderError
from deskpilot.model_gateway.picking import fitting

GOOGLE = ["antigravity-preview-05-2026", "antigravity-preview-latest", "aqa",
          "deep-research-max-preview-04-2026", "deep-research-preview-04-2026",
          "gemini-2.5-computer-use-preview-10-2025", "gemini-2.5-flash", "gemini-2.5-flash-image",
          "gemini-2.5-pro", "gemini-3-flash-preview", "gemini-3.1-flash-live-preview",
          "gemini-3.1-flash-tts-preview", "gemini-3.5-flash", "gemini-3.5-flash-lite",
          "gemini-3.10-flash", "gemini-3.8-flash", "gemini-embedding-2", "gemini-flash-latest",
          "gemini-robotics-er-1.6-preview", "gemma-4-31b-it", "imagen-4.0-generate-001",
          "lyria-3-pro-preview", "nano-banana-pro-preview", "veo-3.1-generate-preview"]


def test_only_fitting_models_and_the_newest_quick_one_first():
    fits, first = fitting("gemini", GOOGLE)
    assert fits[:6] == ["gemini-3.10-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash",
                        "gemini-3.5-flash", "gemini-2.5-flash", "gemini-3-flash-preview"]
    assert first == 6 and set(fits[first:]) == {"gemini-2.5-pro", "gemini-flash-latest",
                                                "gemma-4-31b-it"}


@pytest.mark.parametrize("service, listed, best", [
    ("nvidia", ["nvidia/nemotron-3-super-120b-a12b", "nvidia/nemotron-3.5-super-vl-120b-a12b",
                "nvidia/nemotron-3.5-content-safety", "qwen/qwen4-35b-a3b", "baai/bge-m3"],
     "nvidia/nemotron-3.5-super-vl-120b-a12b"),
    ("openai", ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna", "gpt-transcribe", "gpt-image-2"],
     "gpt-6.2-sol"),
    ("anthropic", ["claude-opus-5-6", "claude-sonnet-4-5-20250929", "claude-sonnet-5-6"],
     "claude-sonnet-5-6"),
    ("groq", ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "openai/gpt-oss-safeguard-20b",
              "whisper-large-v3"], "openai/gpt-oss-120b"),
    ("mistral", ["mistral-5-0-flash", "mistral-5-flash", "mistral-large-latest", "mistral-ocr-4"],
     "mistral-5-flash"),
    ("deepseek", ["deepseek-flash", "deepseek-v4-pro"], "deepseek-flash"),
    ("ollama", ["one-model:7b"], "one-model:7b")])
def test_what_is_suggested(service, listed, best):
    fits, first = fitting(service, listed)
    assert first and fits[0] == best


def test_unknown_names_are_not_guessed():
    assert fitting("my-service", ["a-1", "b-2", "b-embed"]) == (["a-1", "b-2"], 0)


class Service:
    hosted = True

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def probe(self, model):
        self.asked.append(model)
        a = self.answers[model]
        if a == "REFUSES_A_TASK":
            return {"text": True, "structured": False, "error": "REJECTED"}
        return {"text": True, "structured": a} if isinstance(a, bool) \
            else {"text": False, "structured": False, "error": a}


@pytest.mark.parametrize("answers, chosen", [
    ({"a": "RATE_LIMITED", "b": True}, "b"),       # not open to a free key, so the next family
    ({"a": "REFUSES_A_TASK", "b": False}, "b"),   # it answered the short question only
    ({"a": False, "b": "REJECTED", "c": True}, "c"), ({"a": False, "b": "REJECTED"}, "a")])
def test_the_first_model_that_works_is_taken(answers, chosen):
    s = Service(answers)
    assert Connecting.first_that_works(s, list(answers))[0] == chosen
    assert s.asked == list(answers)


@pytest.mark.parametrize("answers, why", [({"a": "KEY_REFUSED", "b": "REJECTED"}, "KEY_REFUSED"),
                                          ({"a": "REFUSES_A_TASK"}, "REJECTED"),
                                          ({}, "NO_MODEL_NAME")])
def test_if_none_works_the_reason_of_the_suggested_one_is_told(answers, why):
    with pytest.raises(ProviderError) as e:
        Connecting.first_that_works(Service(answers), list(answers))
    assert e.value.kind == why


def test_a_stable_model_comes_before_a_preview_and_a_picture_model_never():
    fits, first = fitting("gemini", ["gemini-3.1-flash-image-preview", "gemini-3.9-flash-preview",
                                     "gemini-3.5-flash-lite"])
    assert fits == ["gemini-3.5-flash-lite", "gemini-3.9-flash-preview"] and first == 2
