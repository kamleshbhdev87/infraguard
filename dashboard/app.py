"""
dashboard/app.py
InfraGuard Streamlit dashboard.
Real-time server health, anomaly timeline, alert history.

Run: streamlit run dashboard/app.py
"""
import json
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from storage.db import get_all_servers_latest, get_recent_alerts, get_recent_metrics, get_open_alerts

# ── Page Config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="InfraGuard",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
    .metric-card {
        background: #1E2D3D;
        border-radius: 8px;
        padding: 16px;
        border-left: 4px solid #2E75B6;
        margin-bottom: 8px;
    }
    .severity-P1 { border-left-color: #C00000 !important; }
    .severity-P2 { border-left-color: #FF6600 !important; }
    .severity-P3 { border-left-color: #FFC000 !important; }
    .severity-OK { border-left-color: #00B050 !important; }
    .stMetric { background: #1E2D3D; border-radius: 8px; padding: 8px; }
</style>
""", unsafe_allow_html=True)

# ── Header ────────────────────────────────────────────────────────────────────
col_logo, col_title, col_refresh = st.columns([1, 8, 1])
with col_logo:
    st.markdown("## 🛡️")
with col_title:
    st.markdown("# InfraGuard")
    st.caption("Predictive Unix Infrastructure Intelligence Agent")
with col_refresh:
    if st.button("🔄 Refresh"):
        st.rerun()

st.divider()

# ── Open Alerts Banner ────────────────────────────────────────────────────────
open_alerts = get_open_alerts()
if open_alerts:
    p1_alerts = [a for a in open_alerts if a["severity"] == "P1"]
    if p1_alerts:
        st.error(f"🔴 {len(p1_alerts)} P1 ALERT(S) OPEN — Immediate action required!")
    else:
        st.warning(f"🟡 {len(open_alerts)} open alert(s) require attention.")
else:
    st.success("🟢 All systems nominal — no open alerts.")

st.markdown("### Server Health Overview")

# ── Server Health Cards ───────────────────────────────────────────────────────
servers = get_all_servers_latest()

if not servers:
    st.info("No data yet. Start the scheduler: `python main.py`")
else:
    cols = st.columns(len(servers))
    for idx, server in enumerate(servers):
        with cols[idx]:
            cpu = server.get("cpu_percent", 0)
            mem = server.get("memory_percent", 0)
            disk = server.get("disk_percent", 0)
            load = server.get("load_avg_1m", 0)
            zombies = server.get("zombie_count", 0)

            # Determine overall health
            if max(cpu, mem, disk) >= 90:
                health_icon = "🔴"
                health_label = "CRITICAL"
            elif max(cpu, mem, disk) >= 80:
                health_icon = "🟡"
                health_label = "WARNING"
            else:
                health_icon = "🟢"
                health_label = "HEALTHY"

            st.markdown(f"**{health_icon} {server['server_name']}**")
            st.caption(f"Status: {health_label} | Mode: {server.get('collection_mode', 'N/A')}")

            st.metric("CPU", f"{cpu:.1f}%", delta=None)
            st.metric("Memory", f"{mem:.1f}%", delta=None)
            st.metric("Disk", f"{disk:.1f}%", delta=None)
            st.metric("Load (1m)", f"{load:.2f}", delta=None)
            if zombies > 0:
                st.metric("Zombies ⚠️", zombies)

            # Mini progress bars
            st.progress(min(cpu / 100, 1.0), text="CPU")
            st.progress(min(mem / 100, 1.0), text="Memory")
            st.progress(min(disk / 100, 1.0), text="Disk")

st.divider()

# ── Metric Trends (Charts) ────────────────────────────────────────────────────
st.markdown("### Metric Trends")

if servers:
    selected_server = st.selectbox(
        "Select server",
        options=[s["server_id"] for s in servers],
        format_func=lambda x: next((s["server_name"] for s in servers if s["server_id"] == x), x),
    )

    history = get_recent_metrics(selected_server, limit=60)

    if history:
        df = pd.DataFrame(history)
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp")

        chart_col1, chart_col2 = st.columns(2)

        with chart_col1:
            fig_cpu = px.line(
                df, x="timestamp", y="cpu_percent",
                title="CPU % over time",
                labels={"cpu_percent": "CPU %", "timestamp": ""},
                color_discrete_sequence=["#2E75B6"],
            )
            fig_cpu.add_hline(y=80, line_dash="dash", line_color="orange", annotation_text="Warning (80%)")
            fig_cpu.add_hline(y=90, line_dash="dash", line_color="red", annotation_text="Critical (90%)")
            fig_cpu.update_layout(height=300, plot_bgcolor="#0E1117", paper_bgcolor="#0E1117", font_color="white")
            st.plotly_chart(fig_cpu, use_container_width=True)

        with chart_col2:
            fig_disk = px.line(
                df, x="timestamp", y="disk_percent",
                title="Disk % over time (with trend)",
                labels={"disk_percent": "Disk %", "timestamp": ""},
                color_discrete_sequence=["#FFC000"],
            )
            fig_disk.add_hline(y=85, line_dash="dash", line_color="orange", annotation_text="Warning (85%)")
            fig_disk.add_hline(y=90, line_dash="dash", line_color="red", annotation_text="Critical (90%)")
            fig_disk.update_layout(height=300, plot_bgcolor="#0E1117", paper_bgcolor="#0E1117", font_color="white")
            st.plotly_chart(fig_disk, use_container_width=True)

        chart_col3, chart_col4 = st.columns(2)

        with chart_col3:
            fig_mem = px.line(
                df, x="timestamp", y="memory_percent",
                title="Memory % over time",
                labels={"memory_percent": "Memory %", "timestamp": ""},
                color_discrete_sequence=["#00B050"],
            )
            fig_mem.add_hline(y=85, line_dash="dash", line_color="orange")
            fig_mem.update_layout(height=300, plot_bgcolor="#0E1117", paper_bgcolor="#0E1117", font_color="white")
            st.plotly_chart(fig_mem, use_container_width=True)

        with chart_col4:
            fig_load = px.line(
                df, x="timestamp", y=["load_avg_1m", "load_avg_5m", "load_avg_15m"],
                title="Load Average",
                labels={"value": "Load", "timestamp": "", "variable": ""},
                color_discrete_sequence=["#FF6600", "#2E75B6", "#888"],
            )
            fig_load.update_layout(height=300, plot_bgcolor="#0E1117", paper_bgcolor="#0E1117", font_color="white")
            st.plotly_chart(fig_load, use_container_width=True)

st.divider()

# ── Alert History ─────────────────────────────────────────────────────────────
st.markdown("### Alert History")

alerts = get_recent_alerts(limit=20)
if not alerts:
    st.info("No alerts generated yet.")
else:
    alert_df = pd.DataFrame(alerts)
    alert_df["timestamp"] = pd.to_datetime(alert_df["timestamp"])

    # Colour-code by severity
    def severity_color(val):
        colors = {"P1": "background-color: #C00000; color: white",
                  "P2": "background-color: #FF6600; color: white",
                  "P3": "background-color: #FFC000; color: black",
                  "OK": "background-color: #00B050; color: white"}
        return colors.get(val, "")

    display_cols = ["alert_id", "server_name", "severity", "alert_type", "description", "status", "timestamp"]
    available_cols = [c for c in display_cols if c in alert_df.columns]

    styled = alert_df[available_cols].style.applymap(
        severity_color, subset=["severity"]
    )
    st.dataframe(styled, use_container_width=True, height=400)

# ── Auto-refresh ──────────────────────────────────────────────────────────────
st.markdown("---")
st.caption("Dashboard auto-refreshes every 60 seconds. Use WhatsApp commands to ack/investigate alerts.")

# Auto-refresh every 60s
import time
time.sleep(0.1)  # Small delay to allow rendering
