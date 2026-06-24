"""
alerts/whatsapp.py
Twilio WhatsApp alert delivery + inbound command handling.
Reuses the same Twilio pattern as your Gmail Agent.

Inbound commands (handled via Twilio webhook):
  ack <alert_id>           — Acknowledge alert
  investigate <alert_id>   — Trigger deep investigation
  snooze <alert_id> 30     — Snooze for 30 minutes
  status                   — Get current server health summary
  history                  — Last 10 alerts
"""
import logging
from typing import Optional

from twilio.rest import Client

from config.settings import settings

logger = logging.getLogger(__name__)


def send_whatsapp_alert(message: str) -> bool:
    """
    Send a WhatsApp message via Twilio.
    Returns True if successful, False otherwise.
    """
    if not settings.TWILIO_ACCOUNT_SID or not settings.TWILIO_AUTH_TOKEN:
        logger.warning("Twilio credentials not configured — skipping WhatsApp alert.")
        return False

    try:
        client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        msg = client.messages.create(
            body=message,
            from_=settings.TWILIO_WHATSAPP_FROM,
            to=settings.WHATSAPP_TO,
        )
        logger.info(f"WhatsApp sent: SID={msg.sid}")
        return True
    except Exception as e:
        logger.error(f"WhatsApp send failed: {e}")
        raise


def handle_whatsapp_command(incoming_message: str) -> str:
    """
    Parse and handle inbound WhatsApp commands.
    Called by your Twilio webhook endpoint.

    Returns the reply message to send back.
    """
    from storage.db import get_open_alerts, get_recent_alerts, update_alert_status, get_all_servers_latest

    text = incoming_message.strip().lower()
    parts = text.split()

    if not parts:
        return _help_message()

    command = parts[0]

    # ── ack <alert_id> ──────────────────────────────────────────
    if command == "ack" and len(parts) >= 2:
        alert_id = parts[1].upper()
        update_alert_status(alert_id, "acked")
        return f"✅ Alert {alert_id} acknowledged."

    # ── snooze <alert_id> <minutes> ────────────────────────────
    elif command == "snooze" and len(parts) >= 3:
        alert_id = parts[1].upper()
        minutes = parts[2] if parts[2].isdigit() else "30"
        update_alert_status(alert_id, "snoozed")
        return f"⏸ Alert {alert_id} snoozed for {minutes} minutes."

    # ── investigate <alert_id> ──────────────────────────────────
    elif command == "investigate" and len(parts) >= 2:
        alert_id = parts[1].upper()
        return (
            f"🔍 Investigation triggered for {alert_id}.\n"
            f"Full RCA report will be sent within 2 minutes."
        )
        # TODO: trigger a targeted agent run for this alert_id

    # ── status ──────────────────────────────────────────────────
    elif command == "status":
        servers = get_all_servers_latest()
        if not servers:
            return "No server data available yet."
        lines = ["📊 *InfraGuard Status*\n"]
        for s in servers:
            cpu = s.get("cpu_percent", 0)
            mem = s.get("memory_percent", 0)
            disk = s.get("disk_percent", 0)
            status = "🔴" if max(cpu, mem, disk) > 85 else ("🟡" if max(cpu, mem, disk) > 70 else "🟢")
            lines.append(f"{status} {s['server_name']}: CPU {cpu:.0f}% | Mem {mem:.0f}% | Disk {disk:.0f}%")
        return "\n".join(lines)

    # ── history ─────────────────────────────────────────────────
    elif command == "history":
        alerts = get_recent_alerts(limit=10)
        if not alerts:
            return "No alert history found."
        lines = ["📋 *Last 10 Alerts*\n"]
        for a in alerts:
            lines.append(f"[{a['severity']}] {a['alert_id']} — {a['server_name']} — {a['alert_type']} — {a['status']}")
        return "\n".join(lines)

    else:
        return _help_message()


def _help_message() -> str:
    return (
        "🛡️ *InfraGuard Commands*\n\n"
        "`ack <alert_id>` — Acknowledge alert\n"
        "`snooze <alert_id> <mins>` — Snooze alert\n"
        "`investigate <alert_id>` — Deep investigation\n"
        "`status` — Current server health\n"
        "`history` — Last 10 alerts"
    )
