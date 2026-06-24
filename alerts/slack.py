"""
alerts/slack.py
Slack webhook alert delivery.
"""
import json
import logging

import requests

from config.settings import settings

logger = logging.getLogger(__name__)

SEVERITY_COLORS = {
    "P1": "#C00000",   # Red
    "P2": "#FF6600",   # Orange
    "P3": "#FFC000",   # Yellow
    "OK": "#00B050",   # Green
}


def send_slack_alert(message: str, severity: str = "P2", server_name: str = "") -> bool:
    """
    Send a formatted Slack alert via webhook.
    Uses Slack Block Kit for rich formatting.
    """
    if not settings.SLACK_WEBHOOK_URL:
        logger.warning("Slack webhook not configured — skipping Slack alert.")
        return False

    color = SEVERITY_COLORS.get(severity, "#FF6600")
    emoji = "🔴" if severity == "P1" else ("🟡" if severity == "P2" else "🔵")

    payload = {
        "channel": settings.SLACK_CHANNEL,
        "attachments": [
            {
                "color": color,
                "blocks": [
                    {
                        "type": "header",
                        "text": {
                            "type": "plain_text",
                            "text": f"{emoji} InfraGuard Alert — {severity}",
                        },
                    },
                    {
                        "type": "section",
                        "text": {"type": "mrkdwn", "text": message},
                    },
                    {
                        "type": "context",
                        "elements": [
                            {"type": "mrkdwn", "text": f"Server: *{server_name}* | Reply via WhatsApp to ack/investigate"}
                        ],
                    },
                ],
            }
        ],
    }

    try:
        response = requests.post(
            settings.SLACK_WEBHOOK_URL,
            data=json.dumps(payload),
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        response.raise_for_status()
        logger.info(f"Slack alert sent. Status: {response.status_code}")
        return True
    except Exception as e:
        logger.error(f"Slack send failed: {e}")
        raise
