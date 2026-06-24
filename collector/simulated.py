"""
collector/simulated.py
Simulates multiple Unix servers using psutil on localhost.
Each server gets slightly different multipliers to simulate variance.
For demo: runs anywhere without needing real Linux hosts.
For production: swap with SSHCollector.
"""
import random
import time
import logging
from datetime import datetime
from typing import Optional

import psutil

from collector.base import BaseCollector, ServerMetrics

logger = logging.getLogger(__name__)


# Simulation profiles — each "server" has different load characteristics
SIMULATION_PROFILES = {
    "prod-server-01": {
        "cpu_base": 35.0,       # baseline CPU %
        "cpu_variance": 20.0,   # random variance range
        "mem_base": 60.0,
        "disk_base": 45.0,
        "disk_growth_rate": 0.02,   # % growth per collection (simulates filling disk)
        "spike_probability": 0.05,  # 5% chance of a spike event per collection
    },
    "prod-server-02": {
        "cpu_base": 55.0,
        "cpu_variance": 15.0,
        "mem_base": 75.0,
        "disk_base": 70.0,
        "disk_growth_rate": 0.05,   # Growing faster — will trigger disk alert
        "spike_probability": 0.08,
    },
    "uat-server-01": {
        "cpu_base": 20.0,
        "cpu_variance": 30.0,
        "mem_base": 40.0,
        "disk_base": 30.0,
        "disk_growth_rate": 0.01,
        "spike_probability": 0.02,
    },
}

# Track disk growth across collections (persists in memory)
_disk_state: dict = {}


class SimulatedCollector(BaseCollector):
    """
    Simulates a Unix server by reading localhost metrics via psutil
    and applying per-server profiles to create realistic variance.

    Includes:
    - Random load spikes (simulates batch jobs, incidents)
    - Gradual disk growth (simulates filling /var logs)
    - Zombie process simulation
    - Occasional collection errors (simulates unreachable hosts)
    """

    def __init__(self, server_config: dict):
        super().__init__(server_config)
        self.profile = SIMULATION_PROFILES.get(
            self.server_id,
            SIMULATION_PROFILES["uat-server-01"]  # default profile
        )
        # Initialise disk state for this server
        if self.server_id not in _disk_state:
            _disk_state[self.server_id] = self.profile["disk_base"]

    def test_connection(self) -> bool:
        """Simulated servers are always reachable (psutil is local)."""
        return True

    def collect(self) -> ServerMetrics:
        try:
            return self._collect_metrics()
        except Exception as e:
            logger.error(f"Collection error for {self.server_id}: {e}")
            return self._error_metrics(str(e))

    def _collect_metrics(self) -> ServerMetrics:
        # ── Real psutil reads (actual localhost metrics) ────────
        cpu_real = psutil.cpu_percent(interval=1)
        mem = psutil.virtual_memory()
        disk_real = psutil.disk_usage("/")
        net_before = psutil.net_io_counters()
        time.sleep(0.5)
        net_after = psutil.net_io_counters()
        disk_io_before = psutil.disk_io_counters()
        time.sleep(0.5)
        disk_io_after = psutil.disk_io_counters()
        swap = psutil.swap_memory()
        load = psutil.getloadavg()
        connections = psutil.net_connections()
        processes = list(psutil.process_iter(["status"]))

        # ── Apply simulation profile on top of real metrics ────
        profile = self.profile
        is_spike = random.random() < profile["spike_probability"]

        # CPU — blend real + simulated profile
        cpu_simulated = profile["cpu_base"] + random.uniform(
            -profile["cpu_variance"] / 2,
            profile["cpu_variance"] / 2
        )
        if is_spike:
            cpu_simulated = min(95.0, cpu_simulated + random.uniform(30, 50))
            logger.info(f"[{self.server_id}] Simulating CPU spike: {cpu_simulated:.1f}%")

        cpu_final = (cpu_real * 0.3 + cpu_simulated * 0.7)  # weighted blend
        cpu_final = max(0.0, min(100.0, cpu_final))

        # Memory — profile-based
        mem_percent = profile["mem_base"] + random.uniform(-5, 5)
        if is_spike:
            mem_percent = min(95.0, mem_percent + random.uniform(10, 20))
        mem_percent = max(0.0, min(100.0, mem_percent))

        # Disk — grows gradually over time to simulate log buildup
        _disk_state[self.server_id] = min(
            98.0,
            _disk_state[self.server_id] + profile["disk_growth_rate"]
        )
        disk_percent = _disk_state[self.server_id]

        # Network throughput (MB/s)
        net_sent_mbps = (net_after.bytes_sent - net_before.bytes_sent) / 0.5 / 1024 / 1024
        net_recv_mbps = (net_after.bytes_recv - net_before.bytes_recv) / 0.5 / 1024 / 1024

        # Disk I/O (MB/s)
        disk_read_mbps = (disk_io_after.read_bytes - disk_io_before.read_bytes) / 0.5 / 1024 / 1024
        disk_write_mbps = (disk_io_after.write_bytes - disk_io_before.write_bytes) / 0.5 / 1024 / 1024

        # Processes
        process_count = len(processes)
        zombie_count = sum(1 for p in processes if p.info.get("status") == psutil.STATUS_ZOMBIE)
        # Occasionally simulate zombie processes
        if is_spike:
            zombie_count += random.randint(1, 3)

        # TCP connections
        tcp_count = len([c for c in connections if c.type.name == "SOCK_STREAM"])

        # Load average — profile-based
        load_multiplier = 1.0 + (cpu_simulated / 100.0)
        if is_spike:
            load_multiplier *= 2.5

        total_gb = disk_real.total / (1024 ** 3)
        used_gb = total_gb * (disk_percent / 100)

        return ServerMetrics(
            server_id=self.server_id,
            server_name=self.server_name,
            timestamp=datetime.now(),
            cpu_percent=round(cpu_final, 2),
            load_avg_1m=round(load[0] * load_multiplier, 2),
            load_avg_5m=round(load[1] * load_multiplier, 2),
            load_avg_15m=round(load[2] * load_multiplier, 2),
            memory_total_gb=round(mem.total / (1024 ** 3), 2),
            memory_used_gb=round(mem.total * mem_percent / 100 / (1024 ** 3), 2),
            memory_percent=round(mem_percent, 2),
            swap_percent=round(swap.percent, 2),
            disk_total_gb=round(total_gb, 2),
            disk_used_gb=round(used_gb, 2),
            disk_percent=round(disk_percent, 2),
            disk_read_mbps=round(disk_read_mbps, 3),
            disk_write_mbps=round(disk_write_mbps, 3),
            net_bytes_sent_mbps=round(net_sent_mbps, 3),
            net_bytes_recv_mbps=round(net_recv_mbps, 3),
            tcp_connections=tcp_count,
            process_count=process_count,
            zombie_count=zombie_count,
            collection_mode="simulated",
        )

    def _error_metrics(self, error: str) -> ServerMetrics:
        """Return a metrics object indicating collection failure."""
        return ServerMetrics(
            server_id=self.server_id,
            server_name=self.server_name,
            timestamp=datetime.now(),
            cpu_percent=0, load_avg_1m=0, load_avg_5m=0, load_avg_15m=0,
            memory_total_gb=0, memory_used_gb=0, memory_percent=0, swap_percent=0,
            disk_total_gb=0, disk_used_gb=0, disk_percent=0,
            disk_read_mbps=0, disk_write_mbps=0,
            net_bytes_sent_mbps=0, net_bytes_recv_mbps=0,
            tcp_connections=0, process_count=0, zombie_count=0,
            collection_mode="simulated",
            collection_error=error,
        )
