from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import requests

logger = logging.getLogger("devora.webhooks")


class WebhookSecurityError(ValueError):
    """Raised when a webhook URL fails SSRF or HTTPS validation."""


def validate_webhook_url(url: str, require_https: bool = False) -> str:
    """Validate webhook URL against SSRF (private IPs, localhost, metadata) and scheme rules."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise WebhookSecurityError(f"Unsupported webhook scheme: {parsed.scheme!r}")
    if require_https and parsed.scheme != "https":
        raise WebhookSecurityError("HTTPS is required for webhook URLs in production")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        raise WebhookSecurityError(f"Disallowed webhook host: {host!r}")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise WebhookSecurityError(f"Disallowed private/reserved IP: {host!r}")
    except ValueError:
        try:
            resolved = socket.gethostbyname(host)
            ip = ipaddress.ip_address(resolved)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise WebhookSecurityError(f"Hostname {host!r} resolves to disallowed IP {resolved}")
        except socket.gaierror:
            pass

    return url


def sign_webhook_payload(secret: str, timestamp: int, body_bytes: bytes) -> str:
    """Compute HMAC-SHA256 signature over '<timestamp>.<body>'."""
    msg = f"{timestamp}.".encode("utf-8") + body_bytes
    digest = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_webhook_signature(secret: str, signature_header: str, body_bytes: bytes, tolerance_seconds: int = 300) -> bool:
    """Verify HMAC-SHA256 webhook signature and timestamp replay window."""
    try:
        parts = dict(item.split("=", 1) for item in signature_header.split(","))
        ts = int(parts["t"])
        sig = parts["v1"]
    except Exception:
        return False
    if abs(int(time.time()) - ts) > tolerance_seconds:
        return False
    expected = sign_webhook_payload(secret, ts, body_bytes).split("v1=", 1)[1]
    return hmac.compare_digest(expected, sig)


def send_webhook_event(
    url: Optional[str],
    event_type: str,
    payload: Dict[str, Any],
    secret: Optional[str] = None,
    require_https: bool = False,
) -> bool:
    """Send a signed, SSRF-validated JSON webhook notification."""
    if not url:
        return False
    try:
        validate_webhook_url(url, require_https=require_https)
        body_bytes = json.dumps({"event": event_type, "payload": payload}, separators=(",", ":")).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if secret:
            headers["X-Devora-Signature"] = sign_webhook_payload(secret, int(time.time()), body_bytes)
        res = requests.post(url, data=body_bytes, headers=headers, timeout=5, allow_redirects=False)
        return res.status_code < 400
    except Exception as exc:
        logger.warning("Webhook delivery failed (%s): %s", event_type, exc)
        return False
