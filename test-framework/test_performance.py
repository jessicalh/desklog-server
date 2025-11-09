#!/usr/bin/env python3
"""
Performance Tests - Tier 2

Tests throughput, latency, concurrent protocols, and connection scaling.
"""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from test_utils import (
    TestMessage, TestResult, ServerController, MessageSender,
    LatencyMeasurer, print_test_header
)


async def test_throughput_per_protocol(server: ServerController) -> TestResult:
    """Test: Throughput measurement for each protocol"""
    print_test_header("TEST: Throughput Per Protocol")

    start_time = time.time()
    messages_count = 10000
    error_msg = ""
    total_sent = 0

    try:
        results = {}

        # Test UDP throughput
        print(f"\n  Testing UDP throughput ({messages_count} messages)...")
        udp_msgs = [TestMessage.create("UDP", i) for i in range(messages_count)]
        udp_sent, udp_duration = MessageSender.send_udp(udp_msgs)
        udp_throughput = udp_sent / udp_duration if udp_duration > 0 else 0
        results['UDP'] = {
            'sent': udp_sent,
            'duration': udp_duration,
            'throughput': udp_throughput
        }
        print(f"    UDP: {udp_throughput:,.0f} msg/s ({udp_sent} in {udp_duration:.2f}s)")
        total_sent += udp_sent

        # Test WebSocket throughput
        print(f"\n  Testing WebSocket throughput ({messages_count} messages)...")
        ws_msgs = [TestMessage.create("WS", i) for i in range(messages_count)]
        ws_sent, ws_duration = await MessageSender.send_websocket(ws_msgs)
        ws_throughput = ws_sent / ws_duration if ws_duration > 0 else 0
        results['WebSocket'] = {
            'sent': ws_sent,
            'duration': ws_duration,
            'throughput': ws_throughput
        }
        print(f"    WebSocket: {ws_throughput:,.0f} msg/s ({ws_sent} in {ws_duration:.2f}s)")
        total_sent += ws_sent

        # Test HTTP throughput (smaller batch due to overhead)
        http_count = 1000
        print(f"\n  Testing HTTP throughput ({http_count} messages)...")
        http_msgs = [TestMessage.create("HTTP", i) for i in range(http_count)]
        http_sent, http_duration = MessageSender.send_http(http_msgs)
        http_throughput = http_sent / http_duration if http_duration > 0 else 0
        results['HTTP'] = {
            'sent': http_sent,
            'duration': http_duration,
            'throughput': http_throughput
        }
        print(f"    HTTP: {http_throughput:,.0f} msg/s ({http_sent} in {http_duration:.2f}s)")
        total_sent += http_sent

        # Pass if we meet minimum throughput thresholds
        passed = (
            udp_throughput >= 10000 and  # At least 10K msg/s for UDP
            ws_throughput >= 5000  # At least 5K msg/s for WebSocket
        )

        if not passed:
            error_msg = f"Throughput below thresholds (UDP: {udp_throughput:.0f}, WS: {ws_throughput:.0f})"

        metrics = {
            'udp_throughput': udp_throughput,
            'websocket_throughput': ws_throughput,
            'http_throughput': http_throughput
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Throughput Per Protocol",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,  # No verification for throughput test
        error_message=error_msg,
        metrics=metrics
    )


async def test_latency_percentiles(server: ServerController) -> TestResult:
    """Test: Latency percentiles for WebSocket and UDP"""
    print_test_header("TEST: Latency Percentiles")

    start_time = time.time()
    sample_size = 500
    total_sent = 0
    error_msg = ""

    try:
        # Measure WebSocket latency
        print(f"\n  Measuring WebSocket latency ({sample_size} samples)...")
        ws_latencies = await LatencyMeasurer.measure_websocket_latency(sample_size)
        ws_stats = LatencyMeasurer.calculate_percentiles(ws_latencies)
        total_sent += len(ws_latencies)

        print(f"    WebSocket latency:")
        print(f"      Mean: {ws_stats['mean']:.2f}ms")
        print(f"      p50:  {ws_stats['p50']:.2f}ms")
        print(f"      p90:  {ws_stats['p90']:.2f}ms")
        print(f"      p95:  {ws_stats['p95']:.2f}ms")
        print(f"      p99:  {ws_stats['p99']:.2f}ms")

        # Measure UDP latency
        print(f"\n  Measuring UDP latency ({sample_size} samples)...")
        udp_latencies = LatencyMeasurer.measure_udp_latency(sample_size)
        udp_stats = LatencyMeasurer.calculate_percentiles(udp_latencies)
        total_sent += len(udp_latencies)

        print(f"    UDP latency:")
        print(f"      Mean: {udp_stats['mean']:.2f}ms")
        print(f"      p50:  {udp_stats['p50']:.2f}ms")
        print(f"      p90:  {udp_stats['p90']:.2f}ms")
        print(f"      p95:  {udp_stats['p95']:.2f}ms")
        print(f"      p99:  {udp_stats['p99']:.2f}ms")

        # Pass if p99 latency is reasonable (< 100ms for local test)
        passed = ws_stats['p99'] < 100 and udp_stats['p99'] < 100

        if not passed:
            error_msg = f"p99 latency too high (WS: {ws_stats['p99']:.2f}ms, UDP: {udp_stats['p99']:.2f}ms)"

        metrics = {
            'ws_mean_latency': ws_stats['mean'],
            'ws_p50': ws_stats['p50'],
            'ws_p95': ws_stats['p95'],
            'ws_p99': ws_stats['p99'],
            'udp_mean_latency': udp_stats['mean'],
            'udp_p50': udp_stats['p50'],
            'udp_p95': udp_stats['p95'],
            'udp_p99': udp_stats['p99'],
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Latency Percentiles",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_concurrent_protocol_load(server: ServerController) -> TestResult:
    """Test: Concurrent load across all protocols simultaneously"""
    print_test_header("TEST: Concurrent Protocol Load")

    start_time = time.time()
    messages_per_protocol = 5000
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Sending {messages_per_protocol} messages per protocol concurrently...")

        # Prepare messages
        http_msgs = [TestMessage.create("HTTP", i) for i in range(messages_per_protocol // 10)]  # HTTP is slower
        ws_msgs = [TestMessage.create("WS", i) for i in range(messages_per_protocol)]
        udp_msgs = [TestMessage.create("UDP", i) for i in range(messages_per_protocol)]

        # Launch concurrent senders
        async def send_all():
            tasks = [
                MessageSender.send_websocket(ws_msgs),
                asyncio.to_thread(MessageSender.send_udp, udp_msgs),
                asyncio.to_thread(MessageSender.send_http, http_msgs),
            ]
            return await asyncio.gather(*tasks)

        results = await send_all()

        ws_sent, ws_duration = results[0]
        udp_sent, udp_duration = results[1]
        http_sent, http_duration = results[2]

        total_sent = ws_sent + udp_sent + http_sent
        max_duration = max(ws_duration, udp_duration, http_duration)

        print(f"    WebSocket: {ws_sent} messages in {ws_duration:.2f}s")
        print(f"    UDP: {udp_sent} messages in {udp_duration:.2f}s")
        print(f"    HTTP: {http_sent} messages in {http_duration:.2f}s")
        print(f"    Total: {total_sent} messages")
        print(f"    Overall duration: {max_duration:.2f}s")

        overall_throughput = total_sent / max_duration if max_duration > 0 else 0
        print(f"    Overall throughput: {overall_throughput:,.0f} msg/s")

        # Check resource usage during test
        resources = server.get_resource_usage()
        print(f"    Server CPU: {resources.get('cpu_percent', 0):.1f}%")
        print(f"    Server Memory: {resources.get('memory_mb', 0):.1f} MB")

        # Pass if all protocols handled the load
        passed = (
            ws_sent >= messages_per_protocol * 0.95 and
            udp_sent >= messages_per_protocol * 0.95 and
            overall_throughput >= 5000
        )

        if not passed:
            error_msg = "Concurrent load test did not meet throughput or delivery requirements"

        metrics = {
            'total_sent': total_sent,
            'overall_throughput': overall_throughput,
            'cpu_percent': resources.get('cpu_percent', 0),
            'memory_mb': resources.get('memory_mb', 0)
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Concurrent Protocol Load",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_connection_scaling(server: ServerController) -> TestResult:
    """Test: Multiple concurrent connections"""
    print_test_header("TEST: Connection Scaling")

    start_time = time.time()
    num_connections = 50
    messages_per_conn = 100
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Opening {num_connections} concurrent WebSocket connections...")
        print(f"  Each sending {messages_per_conn} messages...")

        async def single_connection(conn_id: int):
            """Single WebSocket connection sending messages"""
            try:
                msgs = [TestMessage.create("WS", i, f"conn_{conn_id}_msg_{i}") for i in range(messages_per_conn)]
                sent, duration = await MessageSender.send_websocket(msgs)
                return sent, duration
            except Exception as e:
                print(f"    Connection {conn_id} error: {e}")
                return 0, 0

        # Launch all connections concurrently
        tasks = [single_connection(i) for i in range(num_connections)]
        results = await asyncio.gather(*tasks)

        successful_connections = sum(1 for sent, _ in results if sent > 0)
        total_sent = sum(sent for sent, _ in results)

        print(f"    Successful connections: {successful_connections}/{num_connections}")
        print(f"    Total messages sent: {total_sent}")

        # Check resource usage
        resources = server.get_resource_usage()
        print(f"    Server connections: {resources.get('connections', 0)}")
        print(f"    Server threads: {resources.get('num_threads', 0)}")
        print(f"    Server memory: {resources.get('memory_mb', 0):.1f} MB")

        # Pass if at least 90% of connections succeeded
        success_rate = successful_connections / num_connections
        passed = success_rate >= 0.90

        if not passed:
            error_msg = f"Only {success_rate*100:.1f}% of connections succeeded (expected ≥90%)"

        metrics = {
            'successful_connections': successful_connections,
            'total_connections': num_connections,
            'success_rate': success_rate * 100,
            'server_connections': resources.get('connections', 0),
            'server_threads': resources.get('num_threads', 0)
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Connection Scaling",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def run_all_performance_tests(server: ServerController) -> list:
    """Run all performance tests"""
    print("\n" + "⚡" * 35)
    print("  TIER 2: PERFORMANCE TESTS")
    print("⚡" * 35)

    results = []

    # Run each test
    results.append(await test_throughput_per_protocol(server))
    results.append(await test_latency_percentiles(server))
    results.append(await test_concurrent_protocol_load(server))
    results.append(await test_connection_scaling(server))

    return results


if __name__ == "__main__":
    async def main():
        server = ServerController()

        print("Starting server...")
        if not server.start_server(wait_time=8):
            print("Failed to start server")
            return

        try:
            results = await run_all_performance_tests(server)

            # Print summary
            print("\n" + "=" * 70)
            print("PERFORMANCE TESTS SUMMARY")
            print("=" * 70)

            passed = sum(1 for r in results if r.passed)
            total = len(results)

            for result in results:
                status = "✅" if result.passed else "❌"
                print(f"{status} {result.test_name}: {result.duration_seconds:.1f}s")

            print(f"\nPassed: {passed}/{total}")

        finally:
            print("\nStopping server...")
            server.stop_server()

    asyncio.run(main())
