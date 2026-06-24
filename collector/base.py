"""
collector/base.py
Abstract interface that all collectors must implement.
Both SimulatedCollector and SSHCollector inherit from this.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class ServerMetrics:
    """
    Standard metrics snapshot for one server at one point in time.
    This is the contract between the collector layer and the ML layer.
    """
    server_id: str
    server_name: str
    timestamp: datetime

    # CPU
    cpu_percent: float              # 0-100
    load_avg_1m: float              # 1-minute load average
    load_avg_5m: float              # 5-minute load average
    load_avg_15m: float             # 15-minute load average

    # Memory
    memory_total_gb: float
    memory_used_gb: float
    memory_percent: float           # 0-100
    swap_percent: float             # 0-100

    # Disk (root filesystem)
    disk_total_gb: float
    disk_used_gb: float
    disk_percent: float             # 0-100
    disk_read_mbps: float           # MB/s read
    disk_write_mbps: float          # MB/s write

    # Network
    net_bytes_sent_mbps: float
    net_bytes_recv_mbps: float
    tcp_connections: int

    # Process
    process_count: int
    zombie_count: int

    # Collector metadata
    collection_mode: str            # 'simulated' or 'ssh'
    collection_error: Optional[str] = None   # None if successful

    def to_dict(self) -> dict:
        return {
            "server_id": self.server_id,
            "server_name": self.server_name,
            "timestamp": self.timestamp.isoformat(),
            "cpu_percent": self.cpu_percent,
            "load_avg_1m": self.load_avg_1m,
            "load_avg_5m": self.load_avg_5m,
            "load_avg_15m": self.load_avg_15m,
            "memory_total_gb": self.memory_total_gb,
            "memory_used_gb": self.memory_used_gb,
            "memory_percent": self.memory_percent,
            "swap_percent": self.swap_percent,
            "disk_total_gb": self.disk_total_gb,
            "disk_used_gb": self.disk_used_gb,
            "disk_percent": self.disk_percent,
            "disk_read_mbps": self.disk_read_mbps,
            "disk_write_mbps": self.disk_write_mbps,
            "net_bytes_sent_mbps": self.net_bytes_sent_mbps,
            "net_bytes_recv_mbps": self.net_bytes_recv_mbps,
            "tcp_connections": self.tcp_connections,
            "process_count": self.process_count,
            "zombie_count": self.zombie_count,
            "collection_mode": self.collection_mode,
            "collection_error": self.collection_error,
        }

    @property
    def is_healthy(self) -> bool:
        return self.collection_error is None


class BaseCollector(ABC):
    """Abstract base — all collectors must implement collect()."""

    def __init__(self, server_config: dict):
        self.server_id = server_config["id"]
        self.server_name = server_config["name"]
        self.config = server_config

    @abstractmethod
    def collect(self) -> ServerMetrics:
        """
        Collect metrics from the target server.
        Must return a ServerMetrics instance even on failure
        (set collection_error field instead of raising).
        """
        pass

    @abstractmethod
    def test_connection(self) -> bool:
        """Test connectivity to the server. Returns True if reachable."""
        pass
