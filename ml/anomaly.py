"""
ml/anomaly.py
Anomaly detection using IsolationForest.
Trained on recent metric history per server.
Returns anomaly score and which metrics contributed to the anomaly.
"""
import logging
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from collector.base import ServerMetrics
from storage.db import get_recent_metrics

logger = logging.getLogger(__name__)

# Features used for anomaly detection
FEATURES = [
    "cpu_percent",
    "load_avg_1m",
    "memory_percent",
    "swap_percent",
    "disk_percent",
    "disk_read_mbps",
    "disk_write_mbps",
    "tcp_connections",
    "zombie_count",
]

# Min samples needed before ML model is trained (use rule-based before this)
MIN_SAMPLES_FOR_ML = 20


@dataclass
class AnomalyResult:
    is_anomaly: bool
    anomaly_score: float          # 0-1, higher = more anomalous
    method: str                   # 'isolation_forest' or 'threshold'
    triggered_metrics: List[str]  # Which metrics caused the alert
    severity: str                 # P1, P2, P3
    alert_type: str               # cpu_spike, disk_high, memory_high, etc.
    description: str


class AnomalyDetector:
    """
    Per-server anomaly detector.
    Trains IsolationForest on historical data.
    Falls back to threshold rules when insufficient history.
    """

    def __init__(self, server_id: str, server_config: dict):
        self.server_id = server_id
        self.thresholds = server_config.get("thresholds", {
            "cpu_percent": 80,
            "memory_percent": 85,
            "disk_percent": 85,
            "load_average": 4.0,
        })
        self.model: Optional[IsolationForest] = None
        self.scaler: Optional[StandardScaler] = None
        self._sample_count = 0

    def train(self):
        """
        Train IsolationForest on recent metric history.
        Call this periodically (e.g. every hour) to refresh the model.
        """
        rows = get_recent_metrics(self.server_id, limit=500)
        if len(rows) < MIN_SAMPLES_FOR_ML:
            logger.info(
                f"[{self.server_id}] Only {len(rows)} samples — using threshold rules until {MIN_SAMPLES_FOR_ML} collected."
            )
            self._sample_count = len(rows)
            return

        df = pd.DataFrame(rows)
        # Drop rows with errors
        df = df[df["collection_error"].isna()]

        if len(df) < MIN_SAMPLES_FOR_ML:
            return

        X = df[FEATURES].fillna(0).values
        self.scaler = StandardScaler()
        X_scaled = self.scaler.fit_transform(X)

        self.model = IsolationForest(
            n_estimators=100,
            contamination=0.05,   # expect ~5% anomalies in training data
            random_state=42,
        )
        self.model.fit(X_scaled)
        self._sample_count = len(df)
        logger.info(f"[{self.server_id}] IsolationForest trained on {len(df)} samples.")

    def detect(self, metrics: ServerMetrics) -> AnomalyResult:
        """
        Detect anomalies in a new metrics snapshot.
        Returns AnomalyResult with score, severity, and description.
        """
        # Always run threshold checks first
        threshold_result = self._threshold_check(metrics)

        # If we have a trained model, also run ML detection
        if self.model is not None and self.scaler is not None:
            ml_result = self._ml_check(metrics)
            # Combine: anomaly if either method flags it
            if ml_result.is_anomaly and ml_result.anomaly_score > threshold_result.anomaly_score:
                return ml_result
        
        return threshold_result

    def _ml_check(self, metrics: ServerMetrics) -> AnomalyResult:
        """IsolationForest-based anomaly detection."""
        X = np.array([[
            metrics.cpu_percent,
            metrics.load_avg_1m,
            metrics.memory_percent,
            metrics.swap_percent,
            metrics.disk_percent,
            metrics.disk_read_mbps,
            metrics.disk_write_mbps,
            metrics.tcp_connections,
            metrics.zombie_count,
        ]])

        X_scaled = self.scaler.transform(X)
        prediction = self.model.predict(X_scaled)[0]       # -1 = anomaly, 1 = normal
        raw_score = self.model.score_samples(X_scaled)[0]  # more negative = more anomalous

        # Normalise score to 0-1 (higher = more anomalous)
        anomaly_score = max(0.0, min(1.0, (-raw_score - 0.1) / 0.5))
        is_anomaly = prediction == -1

        if not is_anomaly:
            return AnomalyResult(
                is_anomaly=False,
                anomaly_score=anomaly_score,
                method="isolation_forest",
                triggered_metrics=[],
                severity="OK",
                alert_type="none",
                description="All metrics within normal range.",
            )

        triggered = self._identify_triggered_metrics(metrics)
        severity, alert_type = self._classify(metrics, triggered)

        return AnomalyResult(
            is_anomaly=True,
            anomaly_score=anomaly_score,
            method="isolation_forest",
            triggered_metrics=triggered,
            severity=severity,
            alert_type=alert_type,
            description=self._build_description(metrics, triggered, anomaly_score),
        )

    def _threshold_check(self, metrics: ServerMetrics) -> AnomalyResult:
        """Simple rule-based threshold checks — always runs."""
        triggered = []

        if metrics.cpu_percent >= self.thresholds.get("cpu_percent", 80):
            triggered.append(f"cpu_percent={metrics.cpu_percent:.1f}%")
        if metrics.memory_percent >= self.thresholds.get("memory_percent", 85):
            triggered.append(f"memory_percent={metrics.memory_percent:.1f}%")
        if metrics.disk_percent >= self.thresholds.get("disk_percent", 85):
            triggered.append(f"disk_percent={metrics.disk_percent:.1f}%")
        if metrics.load_avg_1m >= self.thresholds.get("load_average", 4.0):
            triggered.append(f"load_avg_1m={metrics.load_avg_1m:.2f}")
        if metrics.swap_percent >= 70:
            triggered.append(f"swap_percent={metrics.swap_percent:.1f}%")
        if metrics.zombie_count >= 5:
            triggered.append(f"zombie_count={metrics.zombie_count}")

        is_anomaly = len(triggered) > 0
        anomaly_score = min(1.0, len(triggered) * 0.25)
        severity, alert_type = self._classify(metrics, triggered) if triggered else ("OK", "none")

        return AnomalyResult(
            is_anomaly=is_anomaly,
            anomaly_score=anomaly_score,
            method="threshold",
            triggered_metrics=triggered,
            severity=severity,
            alert_type=alert_type,
            description=self._build_description(metrics, triggered, anomaly_score) if triggered else "All metrics within thresholds.",
        )

    def _identify_triggered_metrics(self, metrics: ServerMetrics) -> List[str]:
        """Identify which specific metrics are elevated."""
        triggered = []
        if metrics.cpu_percent > 70:
            triggered.append(f"cpu_percent={metrics.cpu_percent:.1f}%")
        if metrics.memory_percent > 80:
            triggered.append(f"memory_percent={metrics.memory_percent:.1f}%")
        if metrics.disk_percent > 80:
            triggered.append(f"disk_percent={metrics.disk_percent:.1f}%")
        if metrics.load_avg_1m > 3.0:
            triggered.append(f"load_avg_1m={metrics.load_avg_1m:.2f}")
        if metrics.swap_percent > 50:
            triggered.append(f"swap_percent={metrics.swap_percent:.1f}%")
        if metrics.zombie_count > 3:
            triggered.append(f"zombie_count={metrics.zombie_count}")
        return triggered

    def _classify(self, metrics: ServerMetrics, triggered: List[str]) -> Tuple[str, str]:
        """Determine severity (P1/P2/P3) and alert_type."""
        # Determine primary alert type from highest metric
        if metrics.disk_percent >= 90:
            return "P1", "disk_critical"
        if metrics.cpu_percent >= 90 or metrics.load_avg_1m >= 8.0:
            return "P1", "cpu_critical"
        if metrics.memory_percent >= 95:
            return "P1", "memory_critical"
        if metrics.disk_percent >= 80:
            return "P2", "disk_high"
        if metrics.cpu_percent >= 80:
            return "P2", "cpu_high"
        if metrics.memory_percent >= 85:
            return "P2", "memory_high"
        if metrics.swap_percent >= 70:
            return "P2", "swap_high"
        if metrics.zombie_count >= 5:
            return "P3", "zombie_processes"
        return "P3", "multi_metric_anomaly"

    def _build_description(self, metrics: ServerMetrics, triggered: List[str], score: float) -> str:
        parts = [f"Anomaly detected on {metrics.server_name} (score: {score:.2f})."]
        if triggered:
            parts.append(f"Elevated metrics: {', '.join(triggered)}.")
        return " ".join(parts)
