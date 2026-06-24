"""
ml/forecaster.py
Time-series forecasting for disk usage using Prophet.
Predicts when disk will hit critical threshold — alerts in advance.
This is the key predictive (not just reactive) feature of InfraGuard.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd

from config.settings import settings
from storage.db import get_recent_metrics

logger = logging.getLogger(__name__)


@dataclass
class DiskForecast:
    server_id: str
    current_disk_percent: float
    predicted_full_at: Optional[datetime]    # When disk will hit threshold
    hours_until_full: Optional[float]        # None if not trending to full
    trend_direction: str                     # 'growing', 'stable', 'shrinking'
    should_alert: bool


class DiskForecaster:
    """
    Uses Prophet to forecast disk usage trend.
    Alerts if disk is predicted to hit 90% within DISK_FORECAST_WARN_HOURS.

    Requires at least 10 data points (10 minutes of collection) to produce a forecast.
    Falls back to linear regression for smaller datasets.
    """

    CRITICAL_THRESHOLD = 90.0   # % disk usage that triggers alert
    MIN_SAMPLES = 10

    def __init__(self, server_id: str):
        self.server_id = server_id

    def forecast(self) -> DiskForecast:
        """Run disk forecast for this server."""
        rows = get_recent_metrics(self.server_id, limit=200)

        if len(rows) < self.MIN_SAMPLES:
            logger.info(f"[{self.server_id}] Insufficient data for disk forecast ({len(rows)} rows).")
            current = rows[0]["disk_percent"] if rows else 0.0
            return DiskForecast(
                server_id=self.server_id,
                current_disk_percent=current,
                predicted_full_at=None,
                hours_until_full=None,
                trend_direction="unknown",
                should_alert=False,
            )

        df = pd.DataFrame(rows)
        df = df[df["collection_error"].isna()].copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp")

        current_disk = df["disk_percent"].iloc[-1]

        try:
            return self._prophet_forecast(df, current_disk)
        except Exception as e:
            logger.warning(f"[{self.server_id}] Prophet failed, using linear: {e}")
            return self._linear_forecast(df, current_disk)

    def _prophet_forecast(self, df: pd.DataFrame, current_disk: float) -> DiskForecast:
        """Prophet-based forecasting."""
        from prophet import Prophet

        prophet_df = df[["timestamp", "disk_percent"]].rename(
            columns={"timestamp": "ds", "disk_percent": "y"}
        )

        model = Prophet(
            yearly_seasonality=False,
            weekly_seasonality=False,
            daily_seasonality=True,
            changepoint_prior_scale=0.05,
        )
        model.fit(prophet_df)

        # Forecast 24 hours ahead
        future = model.make_future_dataframe(periods=24 * 60, freq="T")  # minute intervals
        forecast = model.predict(future)

        # Find when forecast crosses threshold
        future_only = forecast[forecast["ds"] > df["timestamp"].iloc[-1]]
        crossing = future_only[future_only["yhat"] >= self.CRITICAL_THRESHOLD]

        trend = self._get_trend(df)

        if crossing.empty:
            return DiskForecast(
                server_id=self.server_id,
                current_disk_percent=current_disk,
                predicted_full_at=None,
                hours_until_full=None,
                trend_direction=trend,
                should_alert=False,
            )

        crossing_time = crossing["ds"].iloc[0]
        hours_until = (crossing_time - datetime.now()).total_seconds() / 3600
        should_alert = hours_until <= settings.DISK_FORECAST_WARN_HOURS

        return DiskForecast(
            server_id=self.server_id,
            current_disk_percent=current_disk,
            predicted_full_at=crossing_time.to_pydatetime(),
            hours_until_full=round(hours_until, 1),
            trend_direction=trend,
            should_alert=should_alert,
        )

    def _linear_forecast(self, df: pd.DataFrame, current_disk: float) -> DiskForecast:
        """Simple linear regression fallback."""
        import numpy as np

        df = df.tail(50).copy()
        df["t"] = (df["timestamp"] - df["timestamp"].min()).dt.total_seconds()
        X = df["t"].values.reshape(-1, 1)
        y = df["disk_percent"].values

        # Fit linear model
        coeffs = np.polyfit(df["t"].values, y, 1)
        slope = coeffs[0]  # % per second

        trend = "growing" if slope > 0.0001 else ("shrinking" if slope < -0.0001 else "stable")

        if slope <= 0 or current_disk >= self.CRITICAL_THRESHOLD:
            return DiskForecast(
                server_id=self.server_id,
                current_disk_percent=current_disk,
                predicted_full_at=None,
                hours_until_full=None,
                trend_direction=trend,
                should_alert=current_disk >= self.CRITICAL_THRESHOLD,
            )

        # Time to threshold
        seconds_to_full = (self.CRITICAL_THRESHOLD - current_disk) / (slope * 3600)
        hours_to_full = seconds_to_full
        predicted_full_at = datetime.now() + timedelta(hours=hours_to_full)
        should_alert = hours_to_full <= settings.DISK_FORECAST_WARN_HOURS

        return DiskForecast(
            server_id=self.server_id,
            current_disk_percent=current_disk,
            predicted_full_at=predicted_full_at,
            hours_until_full=round(hours_to_full, 1),
            trend_direction=trend,
            should_alert=should_alert,
        )

    def _get_trend(self, df: pd.DataFrame) -> str:
        """Determine overall trend direction from recent data."""
        recent = df["disk_percent"].tail(10)
        if len(recent) < 2:
            return "unknown"
        delta = recent.iloc[-1] - recent.iloc[0]
        if delta > 0.5:
            return "growing"
        if delta < -0.5:
            return "shrinking"
        return "stable"
