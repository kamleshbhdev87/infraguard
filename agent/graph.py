"""
agent/graph.py
LangGraph graph definition for InfraGuard.
Defines the 5-node pipeline: classify → investigate → recommend → format → send

State flows through all nodes sequentially.
Each node enriches the state with its output.
"""
import logging
from typing import TypedDict, Optional, Any

from langgraph.graph import StateGraph, END

from agent.nodes import (
    classify_node,
    investigate_node,
    recommend_node,
    format_alert_node,
    send_alerts_node,
)

logger = logging.getLogger(__name__)


# ── Agent State Schema ────────────────────────────────────────────────────────
class AgentState(TypedDict):
    # Input
    server_id: str
    server_config: dict
    metrics: dict                    # ServerMetrics.to_dict()
    anomaly_result: dict             # AnomalyResult fields
    disk_forecast: dict              # DiskForecast fields

    # Populated by nodes
    classification: Optional[dict]
    investigation: Optional[dict]
    recommendation: Optional[dict]
    alert_messages: Optional[dict]
    alert_record: Optional[dict]
    alert_id: Optional[str]
    channels_sent: Optional[list]


# ── Build Graph ───────────────────────────────────────────────────────────────
def build_agent_graph() -> StateGraph:
    """
    Build and compile the InfraGuard LangGraph agent.

    Graph flow:
    classify → investigate → recommend → format_alert → send_alerts → END

    To add a new node:
    1. Write the function in nodes.py
    2. Add graph.add_node("name", function)
    3. Add graph.add_edge("previous", "name")
    4. Add graph.add_edge("name", "next")
    """
    graph = StateGraph(AgentState)

    # Register nodes
    graph.add_node("classify", classify_node)
    graph.add_node("investigate", investigate_node)
    graph.add_node("recommend", recommend_node)
    graph.add_node("format_alert", format_alert_node)
    graph.add_node("send_alerts", send_alerts_node)

    # Wire edges — linear pipeline
    graph.set_entry_point("classify")
    graph.add_edge("classify", "investigate")
    graph.add_edge("investigate", "recommend")
    graph.add_edge("recommend", "format_alert")
    graph.add_edge("format_alert", "send_alerts")
    graph.add_edge("send_alerts", END)

    return graph.compile()


# Singleton compiled graph — import this in scheduler
infraguard_agent = build_agent_graph()


def run_agent(
    server_id: str,
    server_config: dict,
    metrics: dict,
    anomaly_result: dict,
    disk_forecast: dict,
) -> dict:
    """
    Run the full InfraGuard agent pipeline for one anomaly event.

    Args:
        server_id: Server identifier
        server_config: Config from servers.yaml
        metrics: ServerMetrics.to_dict()
        anomaly_result: AnomalyResult as dict
        disk_forecast: DiskForecast as dict

    Returns:
        Final state dict with all node outputs
    """
    initial_state: AgentState = {
        "server_id": server_id,
        "server_config": server_config,
        "metrics": metrics,
        "anomaly_result": anomaly_result,
        "disk_forecast": disk_forecast,
        "classification": None,
        "investigation": None,
        "recommendation": None,
        "alert_messages": None,
        "alert_record": None,
        "alert_id": None,
        "channels_sent": None,
    }

    logger.info(f"[AGENT] Starting pipeline for {server_id}")
    final_state = infraguard_agent.invoke(initial_state)
    logger.info(f"[AGENT] Pipeline complete. Alert ID: {final_state.get('alert_id')}")
    return final_state
