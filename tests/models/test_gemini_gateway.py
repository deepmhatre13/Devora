import sys
from types import ModuleType, SimpleNamespace

import pytest

from app.core.config import ConfigValidationError, Settings
from app.core.models import (
    AllProvidersFailedError,
    NonRetryableProviderError,
    create_model_gateway,
)


def test_create_model_gateway_requires_google_api_key():
    cfg = Settings(google_api_key=None)
    with pytest.raises(ConfigValidationError, match="GOOGLE_API_KEY"):
        create_model_gateway(cfg)


def test_create_model_gateway_invokes_gemini_and_extracts_usage(monkeypatch):
    class FakeChatGoogleGenerativeAI:
        def __init__(self, model, google_api_key, **kwargs):
            self.model = model
            self.google_api_key = google_api_key

        def invoke(self, prompt):
            return SimpleNamespace(
                content=[{"text": '{"ok": true}'}],
                usage_metadata={"input_tokens": 120, "output_tokens": 45},
                response_metadata={"finish_reason": "STOP"},
            )

    fake_mod = ModuleType("langchain_google_genai")
    fake_mod.ChatGoogleGenerativeAI = FakeChatGoogleGenerativeAI
    monkeypatch.setitem(sys.modules, "langchain_google_genai", fake_mod)

    cfg = Settings(google_api_key="AIza_test_key_123456", model_name="gemini-2.5-flash")
    gw = create_model_gateway(cfg)
    res = gw.invoke("hello")

    assert res.model_id == "gemini-2.5-flash"
    assert res.content == '{"ok": true}'
    assert res.tokens_in == 120
    assert res.tokens_out == 45
    assert res.finish_reason == "STOP"


@pytest.mark.parametrize(
    "exc_msg,expected_exc",
    [
        ("401 API_KEY_INVALID", NonRetryableProviderError),
        ("429 ResourceExhausted rate limit", AllProvidersFailedError),
    ],
)
def test_create_model_gateway_classifies_errors(monkeypatch, exc_msg, expected_exc):
    class FailingChat:
        def __init__(self, **kwargs):
            pass

        def invoke(self, prompt):
            raise RuntimeError(exc_msg)

    fake_mod = ModuleType("langchain_google_genai")
    fake_mod.ChatGoogleGenerativeAI = FailingChat
    monkeypatch.setitem(sys.modules, "langchain_google_genai", fake_mod)

    cfg = Settings(google_api_key="AIza_test_key_123456")
    gw = create_model_gateway(cfg)
    with pytest.raises(expected_exc):
        gw.invoke("hello")
