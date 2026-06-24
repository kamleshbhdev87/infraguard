"""
storage/db.py
SQLite storage for metrics history and alert tracking.
Two tables: metrics (time-series) and alerts (incident history).
"""
import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from collector.base import ServerMetrics

logger = logging.getLogger(__name__)

DB_PATH = Path("infraguard.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create tables if they don't exist."""
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS metrics (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                server_id   TEXT NOT NULL,
                server_name TEXT NOT NULL,
                timestamp   TEXT NOT NULL,
                cpu_percent REAL,
                load_avg_1m REAL,
                load_avg_5m REAL,
                load_avg_15m REAL,
                memory_percent REAL,
                memory_used_gb REAL,
                memory_total_gb REAL,
                swap_percent REAL,
                disk_percent REAL,
                disk_used_gb REAL,
                disk_total_gb REAL,
                disk_read_mbps REAL,
                disk_write_mbps REAL,
                net_sent_mbps REAL,
                net_recv_mbps REAL,
                tcp_connections INTEGER,
                process_count INTEGER,
                zombie_count INTEGER,
                collection_mode TEXT,
                collection_error TEXT
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id        TEXT UNIQUE NOT NULL,
                server_id       TEXT NOT NULL,
                server_name     TEXT NOT NULL,
                timestamp       TEXT NOT NULL,
                severity        TEXT NOT NULL,   -- P1, P2, P3
                alert_type      TEXT NOT NULL,   -- cpu_spike, disk_full, memory_high, etc.
                title           TEXT NOT NULL,
                description     TEXT NOT NULL,
                recommendation  TEXT,
                anomaly_score   REAL,
                status          TEXT DEFAULT 'open',  -- open, acked, snoozed, resolved
                acked_at        TEXT,
                resolved_at     TEXT,
                channels_sent   TEXT             -- JSON list of channels alerted
            );

            CREATE INDEX IF NOT EXISTS idx_metrics_server_time
                ON metrics(server_id, timestamp);

            CREATE INDEX IF NOT EXISTS idx_alerts_status
                ON alerts(status, timestamp);
        """)
    logger.info("Database initialised.")


def save_metrics(metrics: ServerMetrics):
    """Persist a ServerMetrics snapshot to the database."""
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO metrics (
                server_id, server_name, timestamp,
                cpu_percent, load_avg_1m, load_avg_5m, load_avg_15m,
                memory_percent, memory_used_gb, memory_total_gb, swap_percent,
                disk_percent, disk_used_gb, disk_total_gb,
                disk_read_mbps, disk_write_mbps,
                net_sent_mbps, net_recv_mbps,
                tcp_connections, process_count, zombie_count,
                collection_mode, collection_error
            ) VALUES (
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?,
                ?, ?,
                ?, ?, ?,
                ?, ?
            )
        """, (
            metrics.server_id, metrics.server_name, metrics.timestamp.isoformat(),
            metrics.cpu_percent, metrics.load_avg_1m, metrics.load_avg_5m, metrics.load_avg_15m,
            metrics.memory_percent, metrics.memory_used_gb, metrics.memory_total_gb, metrics.swap_percent,
            metrics.disk_percent, metrics.disk_used_gb, metrics.disk_total_gb,
            metrics.disk_read_mbps, metrics.disk_write_mbps,
            metrics.net_bytes_sent_mbps, metrics.net_bytes_recv_mbps,
            metrics.tcp_connections, metrics.process_count, metrics.zombie_count,
            metrics.collection_mode, metrics.collection_error,
        ))


def get_recent_metrics(server_id: str, limit: int = 100) -> List[dict]:
    """Get the last N metrics rows for a server."""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT * FROM metrics
            WHERE server_id = ?
            ORDER BY timestamp DESC
            LIMIT ?
        """, (server_id, limit)).fetchall()
    return [dict(row) for row in rows]


def get_all_servers_latest() -> List[dict]:
    """Get the most recent metrics row for each server."""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT m.* FROM metrics m
            INNER JOIN (
                SELECT server_id, MAX(timestamp) as max_ts
                FROM metrics
                GROUP BY server_id
            ) latest ON m.server_id = latest.server_id
                       AND m.timestamp = latest.max_ts
        """).fetchall()
    return [dict(row) for row in rows]


def save_alert(alert: dict):
    """Save a new alert to the database."""
    with get_connection() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO alerts (
                alert_id, server_id, server_name, timestamp,
                severity, alert_type, title, description,
                recommendation, anomaly_score, status, channels_sent
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            alert["alert_id"],
            alert["server_id"],
            alert["server_name"],
            alert["timestamp"],
            alert["severity"],
            alert["alert_type"],
            alert["title"],
            alert["description"],
            alert.get("recommendation", ""),
            alert.get("anomaly_score", 0.0),
            alert.get("status", "open"),
            json.dumps(alert.get("channels_sent", [])),
        ))


def update_alert_status(alert_id: str, status: str):
    """Update alert status (acked, snoozed, resolved)."""
    now = datetime.now().isoformat()
    with get_connection() as conn:
        if status == "resolved":
            conn.execute(
                "UPDATE alerts SET status=?, resolved_at=? WHERE alert_id=?",
                (status, now, alert_id)
            )
        elif status == "acked":
            conn.execute(
                "UPDATE alerts SET status=?, acked_at=? WHERE alert_id=?",
                (status, now, alert_id)
            )
        else:
            conn.execute(
                "UPDATE alerts SET status=? WHERE alert_id=?",
                (status, alert_id)
            )


def get_recent_alerts(limit: int = 20) -> List[dict]:
    """Get recent alerts across all servers."""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT * FROM alerts
            ORDER BY timestamp DESC
            LIMIT ?
        """, (limit,)).fetchall()
    return [dict(row) for row in rows]


def get_open_alerts() -> List[dict]:
    """Get all currently open (unacknowledged) alerts."""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT * FROM alerts
            WHERE status = 'open'
            ORDER BY timestamp DESC
        """).fetchall()
    return [dict(row) for row in rows]
