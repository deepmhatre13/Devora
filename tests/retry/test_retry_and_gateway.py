import pytest

from app.core.models import (
    AllProvidersFailedError,
    ModelGateway,
    NonRetryableProviderError,
    RetryableProviderError,
)
from app.core.retry_policy import RetryDecision, RetryPolicy
from tests.fakes.fake_model import FakeModelOutput, ScriptedFakeModel


def test_retry_policy_terminal_conditions():
    policy = RetryPolicy(max_generations=3, max_format_repairs=2, max_tokens=1000, max_wall_clock_seconds=60.0)

    assert (
        policy.evaluate(
            succeeded=True,
            attempts=1,
            format_repairs=0,
            tokens_used=100,
            elapsed_seconds=1.0,
            recent_signatures=[],
        )
        == RetryDecision.APPROVE
    )

    assert (
        policy.evaluate(
            succeeded=False,
            attempts=1,
            format_repairs=0,
            tokens_used=1000,
            elapsed_seconds=1.0,
            recent_signatures=["sig1"],
        )
        == RetryDecision.BUDGET_EXCEEDED
    )

    assert (
        policy.evaluate(
            succeeded=False,
            attempts=2,
            format_repairs=0,
            tokens_used=200,
            elapsed_seconds=2.0,
            recent_signatures=["sig1", "sig1"],
        )
        == RetryDecision.NO_PROGRESS
    )

    assert (
        policy.evaluate(
            succeeded=False,
            attempts=3,
            format_repairs=0,
            tokens_used=200,
            elapsed_seconds=2.0,
            recent_signatures=["sig1", "sig2", "sig3"],
        )
        == RetryDecision.FAILED_EXHAUSTED
    )


def test_gateway_fallback_on_retryable_error():
    primary = ScriptedFakeModel([RetryableProviderError("429 rate limit")])
    fallback = ScriptedFakeModel([FakeModelOutput(content='{"ok": true}', tokens_in=50, tokens_out=25)])
    gw = ModelGateway([("primary", primary), ("fallback", fallback)])

    res = gw.invoke("build app")
    assert res.model_id == "fallback"
    assert res.tokens_in == 50
    assert len(res.attempts) == 2
    assert res.attempts[0].outcome == "retryable_error"
    assert res.attempts[1].outcome == "ok"


def test_gateway_fails_loudly_on_non_retryable_error():
    primary = ScriptedFakeModel([NonRetryableProviderError("401 invalid api key")])
    fallback = ScriptedFakeModel([FakeModelOutput(content="should not run")])
    gw = ModelGateway([("primary", primary), ("fallback", fallback)])

    with pytest.raises(NonRetryableProviderError):
        gw.invoke("build app")
    assert len(fallback.calls) == 0


def test_gateway_all_providers_failed():
    p1 = ScriptedFakeModel([RetryableProviderError("503")])
    p2 = ScriptedFakeModel([RetryableProviderError("timeout")])
    gw = ModelGateway([("p1", p1), ("p2", p2)])

    with pytest.raises(AllProvidersFailedError):
        gw.invoke("build app")
