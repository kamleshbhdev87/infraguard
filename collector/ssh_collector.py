"""
collector/ssh_collector.py
Real SSH-based metric collection from Linux/Unix hosts.
Uses paramiko to SSH in and run standard Unix commands.
Parses output into the same ServerMetrics dataclass as SimulatedCollector.
"""
import logging
import re
from datetime import datetime
from typing import Optional, Tuple

import paramiko

from collector.base import BaseCollector, ServerMetrics

logger = logging.getLogger(__name__)

# Commands to run on the remote server
COMMANDS = {
    "cpu":      "top -bn1 | grep 'Cpu(s)' | awk '{print $2}'",
    "load":     "cat /proc/loadavg",
    "memory":   "free -b",
    "disk":     "df -B1 /",
    "disk_io":  "iostat -d -k 1 1 2>/dev/null | tail -2 | head -1 || echo 'N/A'",
    "net":      "cat /proc/net/dev | grep -E 'eth0|ens|bond0' | head -1",
    "procs":    "ps aux | wc -l",
    "zombies":  "ps aux | awk '{print $8}' | grep -c Z || echo 0",
    "tcp":      "ss -t | grep -c ESTAB || echo 0",
    "swap":     "free -b | grep Swap",
}


class SSHCollector(BaseCollector):
    """
    Collects metrics from real Linux/Unix hosts via SSH.
    Runs standard Unix commands and parses output.

    SSH authentication supports:
    - Private key (recommended for production)
    - Password (for testing only)

    To add a new metric:
    1. Add command to COMMANDS dict above
    2. Add parsing in _parse_outputs()
    3. Add field to ServerMetrics in base.py
    """

    def __init__(self, server_config: dict):
        super().__init__(server_config)
        self.ssh_config = server_config.get("ssh", {})
        self.host = self.ssh_config.get("host", "")
        self.port = self.ssh_config.get("port", 22)
        self.username = self.ssh_config.get("username", "")
        self.key_path = self.ssh_config.get("key_path", "~/.ssh/id_rsa")
        self.password = self.ssh_config.get("password", None)  # use key auth in prod

    def test_connection(self) -> bool:
        """Test SSH connectivity. Returns True if successful."""
        try:
            client = self._get_client()
            client.close()
            return True
        except Exception as e:
            logger.warning(f"[{self.server_id}] Connection test failed: {e}")
            return False

    def collect(self) -> ServerMetrics:
        client = None
        try:
            client = self._get_client()
            outputs = self._run_commands(client)
            return self._parse_outputs(outputs)
        except Exception as e:
            logger.error(f"[{self.server_id}] SSH collection failed: {e}")
            return self._error_metrics(str(e))
        finally:
            if client:
                client.close()

    def _get_client(self) -> paramiko.SSHClient:
        """Create and return an authenticated SSH client."""
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        connect_kwargs = {
            "hostname": self.host,
            "port": self.port,
            "username": self.username,
            "timeout": 10,
        }

        if self.password:
            connect_kwargs["password"] = self.password
        else:
            # Expand ~ in key path
            import os
            key_path = os.path.expanduser(self.key_path)
            connect_kwargs["key_filename"] = key_path

        client.connect(**connect_kwargs)
        return client

    def _run_commands(self, client: paramiko.SSHClient) -> dict:
        """Run all metric commands and return raw outputs."""
        outputs = {}
        for name, command in COMMANDS.items():
            try:
                _, stdout, stderr = client.exec_command(command, timeout=10)
                outputs[name] = stdout.read().decode().strip()
            except Exception as e:
                logger.warning(f"[{self.server_id}] Command '{name}' failed: {e}")
                outputs[name] = ""
        return outputs

    def _parse_outputs(self, outputs: dict) -> ServerMetrics:
        """Parse raw command outputs into ServerMetrics."""

        # CPU
        try:
            cpu_percent = float(outputs.get("cpu", "0").split()[0].replace(",", "."))
        except (ValueError, IndexError):
            cpu_percent = 0.0

        # Load average
        try:
            load_parts = outputs.get("load", "0 0 0").split()
            load_1m = float(load_parts[0])
            load_5m = float(load_parts[1])
            load_15m = float(load_parts[2])
        except (ValueError, IndexError):
            load_1m = load_5m = load_15m = 0.0

        # Memory: free -b output
        # Line format: Mem: total used free shared buff/cache available
        try:
            mem_lines = outputs.get("memory", "").split("\n")
            mem_line = [l for l in mem_lines if l.startswith("Mem:")][0].split()
            mem_total = int(mem_line[1])
            mem_used = int(mem_line[2])
            mem_percent = (mem_used / mem_total * 100) if mem_total > 0 else 0
            mem_total_gb = mem_total / (1024 ** 3)
            mem_used_gb = mem_used / (1024 ** 3)
        except (ValueError, IndexError):
            mem_total_gb = mem_used_gb = mem_percent = 0.0

        # Swap
        try:
            swap_line = outputs.get("swap", "Swap: 0 0 0").split()
            swap_total = int(swap_line[1])
            swap_used = int(swap_line[2])
            swap_percent = (swap_used / swap_total * 100) if swap_total > 0 else 0.0
        except (ValueError, IndexError):
            swap_percent = 0.0

        # Disk: df -B1 / output
        # Line: Filesystem 1B-blocks Used Available Use% Mounted
        try:
            disk_lines = outputs.get("disk", "").split("\n")
            disk_line = [l for l in disk_lines if "/" in l and "Filesystem" not in l][0].split()
            disk_total_gb = int(disk_line[1]) / (1024 ** 3)
            disk_used_gb = int(disk_line[2]) / (1024 ** 3)
            disk_percent = float(disk_line[4].replace("%", ""))
        except (ValueError, IndexError):
            disk_total_gb = disk_used_gb = disk_percent = 0.0

        # Disk I/O from iostat (simplified — kB/s)
        try:
            io_line = outputs.get("disk_io", "").split()
            disk_read_mbps = float(io_line[2]) / 1024 if len(io_line) > 2 else 0.0
            disk_write_mbps = float(io_line[3]) / 1024 if len(io_line) > 3 else 0.0
        except (ValueError, IndexError):
            disk_read_mbps = disk_write_mbps = 0.0

        # Network I/O from /proc/net/dev
        # Format: interface: r_bytes r_packets ... t_bytes t_packets ...
        try:
            net_parts = outputs.get("net", "").split(":")[-1].split()
            net_recv_mbps = float(net_parts[0]) / (1024 ** 2) if net_parts else 0.0
            net_sent_mbps = float(net_parts[8]) / (1024 ** 2) if len(net_parts) > 8 else 0.0
        except (ValueError, IndexError):
            net_recv_mbps = net_sent_mbps = 0.0

        # Process counts
        try:
            process_count = int(outputs.get("procs", "0")) - 1  # subtract header line
        except ValueError:
            process_count = 0

        try:
            zombie_count = int(outputs.get("zombies", "0"))
        except ValueError:
            zombie_count = 0

        try:
            tcp_connections = int(outputs.get("tcp", "0"))
        except ValueError:
            tcp_connections = 0

        return ServerMetrics(
            server_id=self.server_id,
            server_name=self.server_name,
            timestamp=datetime.now(),
            cpu_percent=round(cpu_percent, 2),
            load_avg_1m=round(load_1m, 2),
            load_avg_5m=round(load_5m, 2),
            load_avg_15m=round(load_15m, 2),
            memory_total_gb=round(mem_total_gb, 2),
            memory_used_gb=round(mem_used_gb, 2),
            memory_percent=round(mem_percent, 2),
            swap_percent=round(swap_percent, 2),
            disk_total_gb=round(disk_total_gb, 2),
            disk_used_gb=round(disk_used_gb, 2),
            disk_percent=round(disk_percent, 2),
            disk_read_mbps=round(disk_read_mbps, 3),
            disk_write_mbps=round(disk_write_mbps, 3),
            net_bytes_sent_mbps=round(net_sent_mbps, 3),
            net_bytes_recv_mbps=round(net_recv_mbps, 3),
            tcp_connections=tcp_connections,
            process_count=process_count,
            zombie_count=zombie_count,
            collection_mode="ssh",
        )

    def _error_metrics(self, error: str) -> ServerMetrics:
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
            collection_mode="ssh",
            collection_error=error,
        )
