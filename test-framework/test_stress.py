#!/usr/bin/env python3
"""
Stress Tests - Tier 3

Tests sustained load, resource leaks, connection churn, and graceful degradation.
"""

import asyncio
import time
import psutil
from test_utils import (
    TestMessage, TestResult, ServerController, MessageSender,
    print_test_header
)


async def test_sustained_load(server: ServerController, duration_seconds: int = 60) -> TestResult:
    """Test: Sustained load over time"""
    print_test_header(f"TEST: Sustained Load ({duration_seconds}s)")

    start_time = time.time()
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Running sustained load for {duration_seconds} seconds...")
        print(f"  Sending messages continuously via WebSocket and UDP...")

        end_time = start_time + duration_seconds
        batch_size = 500
        batch_count = 0

        # Track resource usage over time
        resource_samples = []

        while time.time() < end_time:
            batch_count += 1

            # Send batch of messages
            ws_msgs = [TestMessage.create("WS", total_sent + i) for i in range(batch_size)]
            udp_msgs = [TestMessage.create("UDP", total_sent + i) for i in range(batch_size)]

            # Send concurrently
            ws_task = MessageSender.send_websocket(ws_msgs)
            udp_task = asyncio.to_thread(MessageSender.send_udp, udp_msgs)

            results = await asyncio.gather(ws_task, udp_task)
            ws_sent, _ = results[0]
            udp_sent, _ = results[1]

            total_sent += ws_sent + udp_sent

            # Sample resource usage
            if batch_count % 5 == 0:
                resources = server.get_resource_usage()
                resource_samples.append({
                    'time': time.time() - start_time,
                    'cpu': resources.get('cpu_percent', 0),
                    'memory_mb': resources.get('memory_mb', 0),
                    'threads': resources.get('num_threads', 0),
                    'fds': resources.get('num_fds', 0)
                })

            # Progress update
            elapsed = time.time() - start_time
            if batch_count % 10 == 0:
                rate = total_sent / elapsed if elapsed > 0 else 0
                print(f"    {elapsed:.0f}s: {total_sent:,} messages ({rate:,.0f} msg/s)")

            # Small delay between batches
            await asyncio.sleep(0.1)

        duration = time.time() - start_time
        avg_throughput = total_sent / duration if duration > 0 else 0

        print(f"\n  Completed: {total_sent:,} messages in {duration:.1f}s")
        print(f"  Average throughput: {avg_throughput:,.0f} msg/s")

        # Analyze resource usage
        if resource_samples:
            initial_mem = resource_samples[0]['memory_mb']
            final_mem = resource_samples[-1]['memory_mb']
            max_mem = max(s['memory_mb'] for s in resource_samples)
            avg_cpu = sum(s['cpu'] for s in resource_samples) / len(resource_samples)

            mem_growth = final_mem - initial_mem
            mem_growth_pct = (mem_growth / initial_mem * 100) if initial_mem > 0 else 0

            print(f"\n  Resource Usage:")
            print(f"    Initial memory: {initial_mem:.1f} MB")
            print(f"    Final memory: {final_mem:.1f} MB")
            print(f"    Max memory: {max_mem:.1f} MB")
            print(f"    Memory growth: {mem_growth:+.1f} MB ({mem_growth_pct:+.1f}%)")
            print(f"    Average CPU: {avg_cpu:.1f}%")

            # Pass if no significant memory leak (< 20% growth)
            passed = mem_growth_pct < 20 and total_sent >= duration_seconds * 100

            if not passed:
                if mem_growth_pct >= 20:
                    error_msg = f"Possible memory leak: {mem_growth_pct:.1f}% growth"
                else:
                    error_msg = f"Insufficient throughput during sustained load"

            metrics = {
                'avg_throughput': avg_throughput,
                'memory_growth_mb': mem_growth,
                'memory_growth_pct': mem_growth_pct,
                'avg_cpu': avg_cpu,
                'max_memory_mb': max_mem
            }
        else:
            passed = total_sent >= duration_seconds * 100
            metrics = {'avg_throughput': avg_throughput}

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name=f"Sustained Load ({duration_seconds}s)",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_connection_churn(server: ServerController) -> TestResult:
    """Test: Rapid connect/disconnect cycles"""
    print_test_header("TEST: Connection Churn")

    start_time = time.time()
    num_cycles = 100
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Testing {num_cycles} rapid connect/disconnect cycles...")

        successful_cycles = 0
        failed_cycles = 0

        for i in range(num_cycles):
            try:
                # Connect, send a few messages, disconnect
                msgs = [TestMessage.create("WS", j, f"churn_{i}_{j}") for j in range(10)]

                import websockets
                async with websockets.connect("ws://127.0.0.1:3000/ws") as ws:
                    for msg in msgs:
                        await ws.send(msg.to_string())
                        total_sent += 1
                    # Immediately close (no graceful delay)

                successful_cycles += 1

                if (i + 1) % 20 == 0:
                    print(f"    {i + 1}/{num_cycles} cycles completed")

            except Exception as e:
                failed_cycles += 1
                if failed_cycles <= 3:  # Only print first few errors
                    print(f"    Cycle {i} failed: {e}")

            # Very small delay between cycles
            await asyncio.sleep(0.01)

        success_rate = successful_cycles / num_cycles

        print(f"\n  Results:")
        print(f"    Successful cycles: {successful_cycles}/{num_cycles}")
        print(f"    Failed cycles: {failed_cycles}")
        print(f"    Success rate: {success_rate * 100:.1f}%")
        print(f"    Messages sent: {total_sent}")

        # Check for resource leaks
        resources = server.get_resource_usage()
        print(f"    Server connections: {resources.get('connections', 0)}")
        print(f"    Server threads: {resources.get('num_threads', 0)}")

        # Pass if at least 90% of cycles succeeded and no resource buildup
        passed = success_rate >= 0.90 and resources.get('connections', 0) < 20

        if not passed:
            if success_rate < 0.90:
                error_msg = f"Only {success_rate*100:.1f}% cycles succeeded (expected ≥90%)"
            else:
                error_msg = f"Too many lingering connections: {resources.get('connections', 0)}"

        metrics = {
            'successful_cycles': successful_cycles,
            'failed_cycles': failed_cycles,
            'success_rate': success_rate * 100,
            'lingering_connections': resources.get('connections', 0)
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Connection Churn",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_memory_leak_detection(server: ServerController) -> TestResult:
    """Test: Memory leak detection over multiple iterations"""
    print_test_header("TEST: Memory Leak Detection")

    start_time = time.time()
    num_iterations = 20
    messages_per_iteration = 1000
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Running {num_iterations} iterations of {messages_per_iteration} messages...")
        print(f"  Monitoring memory usage for leaks...")

        memory_readings = []

        for iteration in range(num_iterations):
            # Send batch of messages
            msgs = [TestMessage.create("UDP", total_sent + i) for i in range(messages_per_iteration)]
            sent, _ = MessageSender.send_udp(msgs)
            total_sent += sent

            # Wait a bit for processing
            await asyncio.sleep(0.5)

            # Record memory usage
            resources = server.get_resource_usage()
            memory_mb = resources.get('memory_mb', 0)
            memory_readings.append(memory_mb)

            if (iteration + 1) % 5 == 0:
                print(f"    Iteration {iteration + 1}/{num_iterations}: {memory_mb:.1f} MB")

        # Analyze memory trend
        initial_mem = memory_readings[0]
        final_mem = memory_readings[-1]
        max_mem = max(memory_readings)
        min_mem = min(memory_readings)

        mem_growth = final_mem - initial_mem
        mem_growth_pct = (mem_growth / initial_mem * 100) if initial_mem > 0 else 0

        # Calculate if there's a consistent upward trend
        # Simple linear regression check
        n = len(memory_readings)
        x_vals = list(range(n))
        y_vals = memory_readings

        mean_x = sum(x_vals) / n
        mean_y = sum(y_vals) / n

        slope = sum((x_vals[i] - mean_x) * (y_vals[i] - mean_y) for i in range(n)) / \
                sum((x_vals[i] - mean_x) ** 2 for i in range(n))

        print(f"\n  Memory Analysis:")
        print(f"    Initial: {initial_mem:.1f} MB")
        print(f"    Final: {final_mem:.1f} MB")
        print(f"    Min: {min_mem:.1f} MB")
        print(f"    Max: {max_mem:.1f} MB")
        print(f"    Growth: {mem_growth:+.1f} MB ({mem_growth_pct:+.1f}%)")
        print(f"    Trend slope: {slope:.3f} MB/iteration")

        # Pass if memory growth is < 15% and slope is not steep
        passed = mem_growth_pct < 15 and slope < 0.5

        if not passed:
            if mem_growth_pct >= 15:
                error_msg = f"Significant memory growth: {mem_growth_pct:.1f}%"
            else:
                error_msg = f"Steep memory growth trend: {slope:.3f} MB/iteration"

        metrics = {
            'memory_growth_mb': mem_growth,
            'memory_growth_pct': mem_growth_pct,
            'trend_slope': slope,
            'initial_mb': initial_mem,
            'final_mb': final_mem
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Memory Leak Detection",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_graceful_degradation(server: ServerController) -> TestResult:
    """Test: Server behavior under extreme overload"""
    print_test_header("TEST: Graceful Degradation Under Overload")

    start_time = time.time()
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Generating extreme overload...")
        print(f"  Sending messages faster than server can process...")

        # Record initial state
        initial_resources = server.get_resource_usage()

        # Flood with messages
        overload_duration = 10  # seconds
        end_time = time.time() + overload_duration

        while time.time() < end_time:
            # Send large batches without waiting
            msgs = [TestMessage.create("UDP", total_sent + i) for i in range(1000)]
            sent, _ = MessageSender.send_udp(msgs)
            total_sent += sent

            # No delay - send as fast as possible

        print(f"  Sent {total_sent:,} messages during overload period")

        # Check if server is still responsive
        await asyncio.sleep(2)

        try:
            import requests
            response = requests.get("http://127.0.0.1:3000/status", timeout=5)
            server_responsive = response.status_code == 200
        except Exception:
            server_responsive = False

        # Check resource usage
        final_resources = server.get_resource_usage()

        print(f"\n  Server Status:")
        print(f"    Responsive: {'Yes' if server_responsive else 'No'}")
        print(f"    CPU: {final_resources.get('cpu_percent', 0):.1f}%")
        print(f"    Memory: {final_resources.get('memory_mb', 0):.1f} MB")
        print(f"    Threads: {final_resources.get('num_threads', 0)}")

        # Pass if server is still responsive after overload
        passed = server_responsive

        if not passed:
            error_msg = "Server became unresponsive under extreme load"

        metrics = {
            'server_responsive': server_responsive,
            'cpu_percent': final_resources.get('cpu_percent', 0),
            'memory_mb': final_resources.get('memory_mb', 0),
            'messages_sent': total_sent
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Graceful Degradation Under Overload",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def run_all_stress_tests(server: ServerController) -> list:
    """Run all stress tests"""
    print("\n" + "💪" * 35)
    print("  TIER 3: STRESS & RESILIENCE TESTS")
    print("💪" * 35)

    results = []

    # Run each test
    results.append(await test_sustained_load(server, duration_seconds=60))
    results.append(await test_connection_churn(server))
    results.append(await test_memory_leak_detection(server))
    results.append(await test_graceful_degradation(server))

    return results


if __name__ == "__main__":
    async def main():
        server = ServerController()

        print("Starting server...")
        if not server.start_server(wait_time=8):
            print("Failed to start server")
            return

        try:
            results = await run_all_stress_tests(server)

            # Print summary
            print("\n" + "=" * 70)
            print("STRESS TESTS SUMMARY")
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
