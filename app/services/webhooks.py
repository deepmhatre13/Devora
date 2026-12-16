from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger("devora.webhooks")


def send_webhook_event(url: Optional[str], event_type: str, payload: Dict[str, Any]) -> bool:
    """Send a best-effort JSON webhook notification for run lifecycle events."""
    if not url:
        return False
    try:
        res = requests.post(
            url,
            json={"event": event_type, "payload": payload},
            timeout=5,
        )
        return res.status_code < 400
    except Exception as exc:
        logger.warning("Webhook delivery failed (%s): %s", event_type, exc)
        return False
