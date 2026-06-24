"""
agent/nodes.py
Individual node functions for the LangGraph agent graph.
Each node takes state dict, calls Claude, updates state, returns state.

Flow: classify → investigate → recommend → format_alert → send_alerts
"""
import json
import logging
import uuid
from datetime import datetime
from typing import Any

import anthropic

from agent.prompts import (
    ALERT_MESSAGE_PROMPT,
    CLASSIFY_PROMPT,
    INVESTIGATE_PROMPT,
    RECOMMEND_PROMPT,
)
from config.settings import settings

logger = logging.getLogger(__name__)
client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)


def _call_claude(prompt: str, node_name: str) -> dict:
    """Call Claude API and parse JSON response."""
    try:
        response = client.messages.create(
            model=settings.CLAUDE_MODEL,
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()

        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]

        return json.loads(raw)

    except json.JSONDecodeError as e:
        logger.error(f"[{node_name}] JSON parse error: {e}\nRaw: {raw[:200]}")
        return {"error": str(e), "raw": raw}
    except Exception as e:
        logger.error(f"[{node_name}] Claude API error: {e}")
        return {"error": str(e)}


# ── Node 1: CLASSIFY ──────────────────────────────────────────────────────────
def classify_node(state: dict) -> dict:
    """
    Classify the anomaly type and severity using Claude.
    Input: raw metrics + anomaly detection result
    Output: classification, severity, likely_cause, urgency
    """
    logger.info(f"[CLASSIFY] Processing anomaly for {state['server_id']}")

    metrics = state["metrics"]
    anomaly = state["anomaly_result"]
    forecast = state.get("disk_forecast", {})
    server_config = state.get("server_config", {})

    prompt = CLASSIFY_PROMPT.format(
        server_name=metrics["server_name"],
        server_id=metrics["server_id"],
        environment=server_config.get("environment", "production"),
        tags=", ".join(server_config.get("tags", [])),
        timestamp=metrics["timestamp"],
        cpu_percent=metrics["cpu_percent"],
        memory_percent=metrics["memory_percent"],
        memory_used_gb=metrics["memory_used_gb"],
        memory_total_gb=metrics["memory_total_gb"],
        disk_percent=metrics["disk_percent"],
        disk_used_gb=metrics["disk_used_gb"],
        disk_total_gb=metrics["disk_total_gb"],
        load_avg_1m=metrics["load_avg_1m"],
        load_avg_5m=metrics["load_avg_5m"],
        load_avg_15m=metrics["load_avg_15m"],
        swap_percent=metrics["swap_percent"],
        disk_read_mbps=metrics["disk_read_mbps"],
        disk_write_mbps=metrics["disk_write_mbps"],
        tcp_connections=metrics["tcp_connections"],
        zombie_count=metrics["zombie_count"],
        alert_type=anomaly.get("alert_type", "unknown"),
        severity=anomaly.get("severity", "P3"),
        anomaly_score=anomaly.get("anomaly_score", 0),
        triggered_metrics=", ".join(anomaly.get("triggered_metrics", [])),
        detection_method=anomaly.get("method", "threshold"),
        disk_trend=forecast.get("trend_direction", "unknown"),
        hours_until_full=f"{forecast.get('hours_until_full', 'N/A')} hours" if forecast.get("hours_until_full") else "Not trending to full",
    )

    result = _call_claude(prompt, "classify")
    state["classification"] = result
    logger.info(f"[CLASSIFY] Result: {result.get('classification')} | {result.get('severity')} | confidence: {result.get('confidence')}")
    return state


# ── Node 2: INVESTIGATE ───────────────────────────────────────────────────────
def investigate_node(state: dict) -> dict:
    """
    Generate diagnostic commands to investigate the anomaly.
    In a real deployment, these commands would be executed via SSH.
    For demo: commands are included in the alert as recommendations.
    """
    logger.info(f"[INVESTIGATE] Generating diagnostics for {state['server_id']}")

    classification = state.get("classification", {})
    metrics = state["metrics"]

    prompt = INVESTIGATE_PROMPT.format(
        server_name=metrics["server_name"],
        server_id=metrics["server_id"],
        classification=classification.get("classification", "unknown"),
        primary_metric=classification.get("primary_metric", "unknown"),
        likely_cause=classification.get("likely_cause", "unknown"),
    )

    result = _call_claude(prompt, "investigate")
    state["investigation"] = result
    logger.info(f"[INVESTIGATE] Generated {len(result.get('diagnostic_commands', []))} diagnostic commands.")
    return state


# ── Node 3: RECOMMEND ─────────────────────────────────────────────────────────
def recommend_node(state: dict) -> dict:
    """
    Generate remediation recommendations for the on-call engineer.
    """
    logger.info(f"[RECOMMEND] Generating recommendations for {state['server_id']}")

    metrics = state["metrics"]
    classification = state.get("classification", {})
    investigation = state.get("investigation", {})
    server_config = state.get("server_config", {})

    metrics_summary = (
        f"CPU: {metrics['cpu_percent']}% | "
        f"Memory: {metrics['memory_percent']}% | "
        f"Disk: {metrics['disk_percent']}% | "
        f"Load: {metrics['load_avg_1m']} | "
        f"Swap: {metrics['swap_percent']}% | "
        f"Zombies: {metrics['zombie_count']}"
    )

    prompt = RECOMMEND_PROMPT.format(
        server_name=metrics["server_name"],
        server_id=metrics["server_id"],
        environment=server_config.get("environment", "production"),
        classification=classification.get("classification", "unknown"),
        severity=classification.get("severity", "P3"),
        likely_cause=classification.get("likely_cause", "unknown"),
        diagnostic_commands=json.dumps(investigation.get("diagnostic_commands", []), indent=2),
        metrics_summary=metrics_summary,
    )

    result = _call_claude(prompt, "recommend")
    state["recommendation"] = result
    logger.info(f"[RECOMMEND] Immediate action: {result.get('immediate_action', 'N/A')[:80]}")
    return state


# ── Node 4: FORMAT ALERT ──────────────────────────────────────────────────────
def format_alert_node(state: dict) -> dict:
    """
    Format alert messages for WhatsApp, Slack, and Email.
    Generates appropriate message for each channel.
    """
    logger.info(f"[FORMAT_ALERT] Formatting messages for {state['server_id']}")

    alert_id = f"IG-{datetime.now().strftime('%Y%m%d%H%M%S')}-{state['server_id'][:8].upper()}"
    state["alert_id"] = alert_id

    metrics = state["metrics"]
    classification = state.get("classification", {})
    recommendation = state.get("recommendation", {})
    forecast = state.get("disk_forecast", {})

    prompt = ALERT_MESSAGE_PROMPT.format(
        server_name=metrics["server_name"],
        severity=classification.get("severity", "P3"),
        classification=classification.get("classification", "anomaly"),
        immediate_action=recommendation.get("immediate_action", "Investigate immediately"),
        rca_hypothesis=recommendation.get("rca_hypothesis", "Under investigation"),
        hours_until_full=forecast.get("hours_until_full", "N/A"),
        alert_id=alert_id,
    )

    result = _call_claude(prompt, "format_alert")
    state["alert_messages"] = result

    # Build the full alert record for DB storage
    state["alert_record"] = {
        "alert_id": alert_id,
        "server_id": state["server_id"],
        "server_name": metrics["server_name"],
        "timestamp": datetime.now().isoformat(),
        "severity": classification.get("severity", "P3"),
        "alert_type": classification.get("classification", "unknown"),
        "title": result.get("email_subject", f"Alert: {state['server_id']}"),
        "description": classification.get("likely_cause", "Anomaly detected"),
        "recommendation": recommendation.get("immediate_action", ""),
        "anomaly_score": state.get("anomaly_result", {}).get("anomaly_score", 0),
        "status": "open",
        "channels_sent": [],
    }

    logger.info(f"[FORMAT_ALERT] Alert ID: {alert_id}")
    return state


# ── Node 5: SEND ALERTS ───────────────────────────────────────────────────────
def send_alerts_node(state: dict) -> dict:
    """
    Dispatch formatted alerts to all channels.
    Imports alert senders lazily to avoid circular imports.
    """
    from alerts.whatsapp import send_whatsapp_alert
    from alerts.slack import send_slack_alert
    from alerts.email_alert import send_email_alert
    from storage.db import save_alert

    messages = state.get("alert_messages", {})
    alert_record = state.get("alert_record", {})
    channels_sent = []

    # WhatsApp
    try:
        send_whatsapp_alert(messages.get("whatsapp_message", "InfraGuard Alert"))
        channels_sent.append("whatsapp")
        logger.info("[SEND_ALERTS] WhatsApp sent.")
    except Exception as e:
        logger.error(f"[SEND_ALERTS] WhatsApp failed: {e}")

    # Slack
    try:
        send_slack_alert(messages.get("slack_message", "InfraGuard Alert"))
        channels_sent.append("slack")
        logger.info("[SEND_ALERTS] Slack sent.")
    except Exception as e:
        logger.error(f"[SEND_ALERTS] Slack failed: {e}")

    # Email
    try:
        send_email_alert(
            subject=messages.get("email_subject", "InfraGuard Alert"),
            body=messages.get("email_body", "Alert details unavailable"),
        )
        channels_sent.append("email")
        logger.info("[SEND_ALERTS] Email sent.")
    except Exception as e:
        logger.error(f"[SEND_ALERTS] Email failed: {e}")

    # Save to DB
    alert_record["channels_sent"] = channels_sent
    save_alert(alert_record)

    state["channels_sent"] = channels_sent
    logger.info(f"[SEND_ALERTS] Alert dispatched to: {channels_sent}")
    return state
