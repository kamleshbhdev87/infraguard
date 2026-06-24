"""
scripts/scheduler.py
Main collection and detection loop.
Runs every 60 seconds (configurable) via APScheduler.

For each server:
  1. Collect metrics (simulated or SSH)
  2. Save to SQLite
  3. Run anomaly detection (IsolationForest + threshold)
  4. Run disk forecast (Prophet)
  5. If anomaly detected → trigger LangGraph agent
"""
import logging
import time
import yaml
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Dict

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from config.settings import settings
from collector.base import BaseCollector
from collector.simulated import SimulatedCollector
from collector.ssh_collector import SSHCollector
from ml.anomaly import AnomalyDetector
from ml.forecaster import DiskForecaster
from storage.db import init_db, save_metrics

logger = logging.getLogger(__name__)

# In-memory registry of detectors and forecasters per server
_detectors: Dict[str, AnomalyDetector] = {}
_forecasters: Dict[str, DiskForecaster] = {}
_collectors: Dict[str, BaseCollector] = {}
_server_configs: Dict[str, dict] = {}

# Track last alert time per server to avoid alert storms
_last_alert_time: Dict[str, datetime] = {}
ALERT_COOLDOWN_MINUTES = 10


def load_server_config() -> list:
    """Load server inventory from servers.yaml."""
    config_path = Path("config/servers.yaml")
    with open(config_path) as f:
        config = yaml.safe_load(f)
    return config.get("servers", [])


def init_collectors(servers: list):
    """Initialise one collector per server based on mode."""
    for server in servers:
        server_id = server["id"]
        mode = server.get("mode", "simulated")

        if mode == "ssh":
            _collectors[server_id] = SSHCollector(server)
            logger.info(f"[INIT] SSH collector: {server_id} → {server['ssh']['host']}")
        else:
            _collectors[server_id] = SimulatedCollector(server)
            logger.info(f"[INIT] Simulated collector: {server_id}")

        _detectors[server_id] = AnomalyDetector(server_id, server)
        _forecasters[server_id] = DiskForecaster(server_id)
        _server_configs[server_id] = server


def retrain_models():
    """Retrain all ML models on latest data. Call hourly."""
    logger.info("[RETRAIN] Retraining anomaly detection models...")
    for server_id, detector in _detectors.items():
        detector.train()
    logger.info("[RETRAIN] Done.")


def collection_cycle():
    """
    One full collection cycle — runs every COLLECTION_INTERVAL_SECONDS.
    Collect → Save → Detect → Forecast → Alert if needed.
    """
    logger.info(f"[CYCLE] Starting collection cycle at {datetime.now().strftime('%H:%M:%S')}")

    for server_id, collector in _collectors.items():
        try:
            # 1. Collect
            metrics = collector.collect()
            if not metrics.is_healthy:
                logger.warning(f"[{server_id}] Collection error: {metrics.collection_error}")
                continue

            # 2. Save
            save_metrics(metrics)

            # 3. Anomaly detection
            detector = _detectors[server_id]
            anomaly = detector.detect(metrics)

            # 4. Disk forecast
            forecaster = _forecasters[server_id]
            forecast = forecaster.forecast()

            # 5. Log current state
            logger.info(
                f"[{server_id}] CPU={metrics.cpu_percent:.1f}% "
                f"MEM={metrics.memory_percent:.1f}% "
                f"DISK={metrics.disk_percent:.1f}% "
                f"ANOMALY={anomaly.is_anomaly} "
                f"SCORE={anomaly.anomaly_score:.2f}"
            )

            # 6. Trigger agent if anomaly detected and cooldown passed
            should_alert = anomaly.is_anomaly or forecast.should_alert
            if should_alert and _check_cooldown(server_id):
                logger.info(f"[{server_id}] Triggering InfraGuard agent...")
                _trigger_agent(server_id, metrics, anomaly, forecast)
                _last_alert_time[server_id] = datetime.now()

        except Exception as e:
            logger.error(f"[{server_id}] Cycle error: {e}", exc_info=True)


def _check_cooldown(server_id: str) -> bool:
    """Return True if enough time has passed since last alert."""
    last = _last_alert_time.get(server_id)
    if last is None:
        return True
    elapsed_minutes = (datetime.now() - last).total_seconds() / 60
    return elapsed_minutes >= ALERT_COOLDOWN_MINUTES


def _trigger_agent(server_id: str, metrics, anomaly, forecast):
    """Launch the LangGraph agent in response to an anomaly."""
    from agent.graph import run_agent

    anomaly_dict = {
        "is_anomaly": anomaly.is_anomaly,
        "anomaly_score": anomaly.anomaly_score,
        "method": anomaly.method,
        "triggered_metrics": anomaly.triggered_metrics,
        "severity": anomaly.severity,
        "alert_type": anomaly.alert_type,
    }

    forecast_dict = {
        "current_disk_percent": forecast.current_disk_percent,
        "predicted_full_at": forecast.predicted_full_at.isoformat() if forecast.predicted_full_at else None,
        "hours_until_full": forecast.hours_until_full,
        "trend_direction": forecast.trend_direction,
        "should_alert": forecast.should_alert,
    }

    run_agent(
        server_id=server_id,
        server_config=_server_configs.get(server_id, {}),
        metrics=metrics.to_dict(),
        anomaly_result=anomaly_dict,
        disk_forecast=forecast_dict,
    )


def start():
    """Start the InfraGuard scheduler."""
    logging.basicConfig(
        level=getattr(logging, settings.LOG_LEVEL, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    logger.info("=" * 60)
    logger.info("  InfraGuard Starting...")
    logger.info("=" * 60)

    # Initialise DB
    init_db()

    # Load servers and init collectors
    servers = load_server_config()
    logger.info(f"Loaded {len(servers)} server(s) from config.")
    init_collectors(servers)

    # Initial model training (will use threshold rules until data accumulates)
    retrain_models()

    # Run one cycle immediately on startup
    collection_cycle()

    # Schedule recurring jobs
    scheduler = BlockingScheduler()

    scheduler.add_job(
        collection_cycle,
        trigger=IntervalTrigger(seconds=settings.COLLECTION_INTERVAL_SECONDS),
        id="collection_cycle",
        name="Metric Collection + Anomaly Detection",
        max_instances=1,
        coalesce=True,
    )

    scheduler.add_job(
        retrain_models,
        trigger=IntervalTrigger(minutes=60),
        id="model_retrain",
        name="ML Model Retraining",
        max_instances=1,
    )

    logger.info(f"Scheduler started. Collection every {settings.COLLECTION_INTERVAL_SECONDS}s.")
    logger.info("Press Ctrl+C to stop.")

    try:
        scheduler.start()
    except KeyboardInterrupt:
        logger.info("InfraGuard stopped.")
