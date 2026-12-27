import time

import pytest

from app.services.webhooks import (
    WebhookSecurityError,
    sign_webhook_payload,
    verify_webhook_signature,
    validate_webhook_url,
)


def test_webhook_hmac_signature_and_replay_protection():
    secret = "whsec_test_secret_123"
    body = b'{"event":"run.completed"}'
    ts = int(time.time())
    sig = sign_webhook_payload(secret, ts, body)

    assert verify_webhook_signature(secret, sig, body) is True
    assert verify_webhook_signature(secret, sig, b'{"event":"tampered"}') is False

    old_sig = sign_webhook_payload(secret, ts - 600, body)
    assert verify_webhook_signature(secret, old_sig, body, tolerance_seconds=300) is False


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://localhost:8000/hook",
        "http://127.0.0.1:8080/hook",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "ftp://example.com/hook",
    ],
)
def test_webhook_ssrf_blocks_internal_and_metadata_urls(bad_url):
    with pytest.raises(WebhookSecurityError):
        validate_webhook_url(bad_url)


def test_webhook_https_required_in_production():
    with pytest.raises(WebhookSecurityError, match="HTTPS"):
        validate_webhook_url("http://example.com/hook", require_https=True)
    assert validate_webhook_url("https://example.com/hook", require_https=True) == "https://example.com/hook"
