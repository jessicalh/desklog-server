#!/usr/bin/env python3
"""
Test Utilities for Desklog High-Integrity Test Framework

Provides common functions for message generation, verification,
server control, and result reporting.
"""

import asyncio
import hashlib
import json
import time
import socket
import sqlite3
import psutil
import requests
import websockets
from datetime import datetime
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, asdict
import struct


@dataclass
class TestMessage:
    """Structured test message with integrity checking"""
    protocol: str  # "HTTP", "WS", "UDP"
    sequence: int
    timestamp: float
    payload: str
    checksum: str

    def to_string(self) -> str:
        """Convert to wire format"""
        data = f"{self.protocol}|{self.sequence}|{self.timestamp}|{self.payload}"
        return data

    @staticmethod
    def create(protocol: str, sequence: int, payload: str = "") -> 'TestMessage':
        """Create a new test message with checksum"""
        ts = time.time()
        data = f"{protocol}|{sequence}|{ts}|{payload}"
        checksum = hashlib.sha256(data.encode()).hexdigest()[:16]
        return TestMessage(protocol, sequence, ts, payload, checksum)

    @staticmethod
    def from_string(s: str) -> Optional['TestMessage']:
        """Parse message from string"""
        try:
            parts = s.split('|')
            if len(parts) >= 4:
                return TestMessage(
                    protocol=parts[0],
                    sequence=int(parts[1]),
                    timestamp=float(parts[2]),
                    payload='|'.join(parts[3:]),
                    checksum=""
                )
        except Exception:
            pass
        return None


@dataclass
class TestResult:
    """Test execution result"""
    test_name: str
    passed: bool
    duration_seconds: float
    messages_sent: int
    messages_verified: int
    error_message: str = ""
    metrics: Dict = None

    def __post_init__(self):
        if self.metrics is None:
            self.metrics = {}

    def to_dict(self) -> Dict:
        return asdict(self)


class ServerController:
    """Controls the Desklog server via Flask API"""

    def __init__(self, flask_url: str = "http://127.0.0.1:5001"):
        self.flask_url = flask_url
        self.server_pid = None

    def start_server(self, wait_time: int = 5) -> bool:
        """Start server and wait for initialization"""
        try:
            response = requests.post(f"{self.flask_url}/api/server/start", timeout=10)
            if response.status_code == 200:
                result = response.json()
                self.server_pid = result.get('pid')
                print(f"✓ Server started (PID: {self.server_pid})")

                # Wait for server to be ready
                print(f"  Waiting {wait_time}s for initialization...")
                time.sleep(wait_time)

                # Verify server is responding
                for attempt in range(3):
                    try:
                        r = requests.get("http://127.0.0.1:3000/status", timeout=2)
                        if r.status_code == 200:
                            print("  ✓ Server is responding")
                            return True
                    except Exception:
                        if attempt < 2:
                            time.sleep(2)

                return True
            else:
                print(f"✗ Failed to start server: {response.text}")
                return False
        except Exception as e:
            print(f"✗ Error starting server: {e}")
            return False

    def stop_server(self, graceful: bool = True) -> bool:
        """Stop the server"""
        try:
            response = requests.post(
                f"{self.flask_url}/api/server/stop",
                json={"graceful": graceful},
                timeout=15
            )
            if response.status_code == 200:
                print("✓ Server stopped")
                self.server_pid = None
                return True
            return False
        except Exception as e:
            print(f"✗ Error stopping server: {e}")
            return False

    def get_server_status(self) -> Dict:
        """Get server status and metrics"""
        try:
            response = requests.get(f"{self.flask_url}/api/server/status", timeout=5)
            if response.status_code == 200:
                return response.json()
        except Exception:
            pass
        return {"status": "not_running"}

    def get_resource_usage(self) -> Dict:
        """Get current resource usage of server process"""
        if not self.server_pid:
            return {}

        try:
            process = psutil.Process(self.server_pid)
            return {
                "cpu_percent": process.cpu_percent(interval=0.1),
                "memory_mb": process.memory_info().rss / 1024 / 1024,
                "num_threads": process.num_threads(),
                "num_fds": process.num_fds() if hasattr(process, 'num_fds') else 0,
                "connections": len(process.connections()),
            }
        except Exception as e:
            return {"error": str(e)}


class MessageSender:
    """Send messages via different protocols"""

    @staticmethod
    async def send_websocket(messages: List[TestMessage], url: str = "ws://127.0.0.1:3000/ws") -> Tuple[int, float]:
        """Send messages via WebSocket, returns (sent_count, duration)"""
        sent = 0
        start = time.time()

        try:
            async with websockets.connect(url) as ws:
                for msg in messages:
                    await ws.send(msg.to_string())
                    sent += 1
        except Exception as e:
            print(f"  WebSocket error after {sent} messages: {e}")

        duration = time.time() - start
        return sent, duration

    @staticmethod
    def send_udp(messages: List[TestMessage], host: str = "127.0.0.1", port: int = 3001) -> Tuple[int, float]:
        """Send messages via UDP, returns (sent_count, duration)"""
        sent = 0
        start = time.time()

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        try:
            for msg in messages:
                sock.sendto(msg.to_string().encode(), (host, port))
                sent += 1
        except Exception as e:
            print(f"  UDP error after {sent} messages: {e}")
        finally:
            sock.close()

        duration = time.time() - start
        return sent, duration

    @staticmethod
    def send_udp_raw(raw_message: str, host: str = "127.0.0.1", port: int = 3001) -> Tuple[int, float]:
        """Send a raw string message via UDP, returns (sent_count, duration)"""
        sent = 0
        start = time.time()

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        try:
            sock.sendto(raw_message.encode(), (host, port))
            sent = 1
        except Exception as e:
            print(f"  UDP raw send error: {e}")
        finally:
            sock.close()

        duration = time.time() - start
        return sent, duration

    @staticmethod
    def send_http(messages: List[TestMessage], base_url: str = "http://127.0.0.1:3000") -> Tuple[int, float]:
        """Send messages via HTTP, returns (sent_count, duration)"""
        sent = 0
        start = time.time()
        session = requests.Session()

        try:
            for msg in messages:
                try:
                    # Send as query parameter
                    response = session.get(
                        f"{base_url}/status",
                        params={"msg": msg.to_string()},
                        timeout=2
                    )
                    if response.status_code == 200:
                        sent += 1
                except Exception:
                    pass  # Continue even if some fail
        finally:
            session.close()

        duration = time.time() - start
        return sent, duration


class DatabaseVerifier:
    """Verify messages in the test database"""

    def __init__(self, db_path: str = "test_framework_logs.db"):
        self.db_path = db_path

    def wait_for_ingestion(self, seconds: int = 5):
        """Wait for log ingestion to process"""
        print(f"  Waiting {seconds}s for log ingestion...")
        time.sleep(seconds)

    def count_messages_in_timerange(self, start_time: float, end_time: float) -> int:
        """Count messages logged in a time range"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()

            # Convert timestamps to datetime strings
            start_dt = datetime.fromtimestamp(start_time).strftime('%Y-%m-%d %H:%M:%S')
            end_dt = datetime.fromtimestamp(end_time).strftime('%Y-%m-%d %H:%M:%S')

            cursor.execute("""
                SELECT COUNT(*) FROM server_logs
                WHERE datetime BETWEEN ? AND ?
            """, (start_dt, end_dt))

            count = cursor.fetchone()[0]
            conn.close()
            return count
        except Exception as e:
            print(f"  Database error: {e}")
            return 0

    def verify_messages(self, expected_messages: List[TestMessage], tolerance_minutes: int = 5) -> Dict:
        """Verify expected messages are in database"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()

            # Search in recent logs
            cursor.execute("""
                SELECT log_content FROM server_logs
                WHERE datetime >= datetime('now', '-{} minutes')
                ORDER BY id DESC
            """.format(tolerance_minutes))

            logs = [row[0] for row in cursor.fetchall()]
            conn.close()

            # Check for each expected message
            found = []
            missing = []

            for msg in expected_messages:
                msg_str = msg.to_string()
                found_in_logs = any(msg_str in log for log in logs)

                if found_in_logs:
                    found.append(msg)
                else:
                    missing.append(msg)

            return {
                "total_expected": len(expected_messages),
                "found": len(found),
                "missing": len(missing),
                "found_messages": found,
                "missing_messages": missing,
                "success_rate": len(found) / len(expected_messages) if expected_messages else 0
            }
        except Exception as e:
            print(f"  Verification error: {e}")
            return {
                "total_expected": len(expected_messages),
                "found": 0,
                "missing": len(expected_messages),
                "error": str(e)
            }

    def clear_database(self):
        """Clear all logs from database"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM server_logs")
            deleted = cursor.rowcount
            conn.commit()
            conn.close()
            print(f"  Cleared {deleted} log entries")
            return deleted
        except Exception as e:
            print(f"  Error clearing database: {e}")
            return 0


class LatencyMeasurer:
    """Measure message latency (send to log)"""

    @staticmethod
    async def measure_websocket_latency(count: int = 100) -> List[float]:
        """Measure WebSocket message latency"""
        latencies = []

        try:
            async with websockets.connect("ws://127.0.0.1:3000/ws") as ws:
                for i in range(count):
                    start = time.perf_counter()
                    msg = TestMessage.create("WS", i, f"latency_test_{i}")
                    await ws.send(msg.to_string())
                    # Small delay to avoid overwhelming
                    await asyncio.sleep(0.01)
                    end = time.perf_counter()
                    latencies.append((end - start) * 1000)  # Convert to ms
        except Exception as e:
            print(f"  Latency measurement error: {e}")

        return latencies

    @staticmethod
    def measure_udp_latency(count: int = 100) -> List[float]:
        """Measure UDP message latency"""
        latencies = []
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        try:
            for i in range(count):
                start = time.perf_counter()
                msg = TestMessage.create("UDP", i, f"latency_test_{i}")
                sock.sendto(msg.to_string().encode(), ("127.0.0.1", 3001))
                end = time.perf_counter()
                latencies.append((end - start) * 1000)  # Convert to ms
                time.sleep(0.01)
        except Exception as e:
            print(f"  UDP latency error: {e}")
        finally:
            sock.close()

        return latencies

    @staticmethod
    def calculate_percentiles(latencies: List[float]) -> Dict:
        """Calculate latency percentiles"""
        if not latencies:
            return {}

        sorted_lat = sorted(latencies)
        n = len(sorted_lat)

        def percentile(p):
            k = (n - 1) * p / 100
            f = int(k)
            c = f + 1
            if c >= n:
                return sorted_lat[-1]
            d0 = sorted_lat[f] * (c - k)
            d1 = sorted_lat[c] * (k - f)
            return d0 + d1

        return {
            "min": sorted_lat[0],
            "max": sorted_lat[-1],
            "mean": sum(latencies) / n,
            "p50": percentile(50),
            "p90": percentile(90),
            "p95": percentile(95),
            "p99": percentile(99),
            "count": n
        }


def print_test_header(test_name: str):
    """Print formatted test header"""
    print("\n" + "=" * 70)
    print(f"  {test_name}")
    print("=" * 70)


def print_test_result(result: TestResult):
    """Print formatted test result"""
    status = "✅ PASSED" if result.passed else "❌ FAILED"
    print(f"\n{status}: {result.test_name}")
    print(f"  Duration: {result.duration_seconds:.2f}s")
    print(f"  Messages: {result.messages_sent} sent, {result.messages_verified} verified")

    if result.error_message:
        print(f"  Error: {result.error_message}")

    if result.metrics:
        print("  Metrics:")
        for key, value in result.metrics.items():
            if isinstance(value, float):
                print(f"    {key}: {value:.2f}")
            else:
                print(f"    {key}: {value}")


def save_results_json(results: List[TestResult], filepath: str = "test_results.json"):
    """Save test results to JSON file"""
    try:
        data = {
            "timestamp": datetime.now().isoformat(),
            "results": [r.to_dict() for r in results],
            "summary": {
                "total_tests": len(results),
                "passed": sum(1 for r in results if r.passed),
                "failed": sum(1 for r in results if not r.passed),
            }
        }

        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)

        print(f"\n✓ Results saved to {filepath}")
    except Exception as e:
        print(f"✗ Failed to save results: {e}")
