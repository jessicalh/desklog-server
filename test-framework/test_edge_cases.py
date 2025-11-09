#!/usr/bin/env python3
"""
Edge Case Tests - Tier 4

Tests malformed messages, oversized payloads, network interruptions, and error handling.
"""

import asyncio
import time
import socket
import websockets
import requests
from test_utils import (
    TestMessage, TestResult, ServerController, print_test_header
)


async def test_malformed_messages(server: ServerController) -> TestResult:
    """Test: Server handling of malformed messages"""
    print_test_header("TEST: Malformed Message Handling")

    start_time = time.time()
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Sending various malformed messages...")

        malformed_payloads = [
            b"\x00\x00\x00\x00",  # Null bytes
            b"\xff\xfe\xfd",  # Invalid UTF-8
            b"",  # Empty
            b"x" * 100000,  # Very long
            b"\x1b[31m\x1b[0m",  # ANSI codes
            b"{'unclosed': 'json",  # Malformed JSON
            b"A" * 1000 + b"\x00" + b"B" * 1000,  # Embedded nulls
        ]

        # Test UDP with malformed messages
        print(f"\n    Testing UDP with malformed messages...")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for payload in malformed_payloads:
            try:
                sock.sendto(payload, ("127.0.0.1", 3001))
                total_sent += 1
            except Exception:
                pass
        sock.close()

        # Test WebSocket with malformed messages
        print(f"    Testing WebSocket with malformed messages...")
        try:
            async with websockets.connect("ws://127.0.0.1:3000/ws") as ws:
                for payload in malformed_payloads:
                    try:
                        # Try to send as text (some will fail, that's okay)
                        try:
                            await ws.send(payload.decode('utf-8', errors='replace'))
                        except:
                            # Try as binary
                            await ws.send(payload)
                        total_sent += 1
                        await asyncio.sleep(0.1)
                    except Exception:
                        pass
        except Exception as e:
            print(f"    WebSocket connection issue (expected): {e}")

        # Wait a bit
        await asyncio.sleep(2)

        # Check if server is still responsive after malformed input
        try:
            response = requests.get("http://127.0.0.1:3000/status", timeout=5)
            server_responsive = response.status_code == 200
        except Exception:
            server_responsive = False

        print(f"\n  Server Status After Malformed Input:")
        print(f"    Responsive: {'Yes' if server_responsive else 'No'}")

        # Now send a valid message to confirm server still works
        valid_msg = TestMessage.create("UDP", 0, "valid_after_malformed")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(valid_msg.to_string().encode(), ("127.0.0.1", 3001))
        sock.close()

        await asyncio.sleep(1)

        # Pass if server is still responsive
        passed = server_responsive

        if not passed:
            error_msg = "Server became unresponsive after malformed messages"

        metrics = {'server_responsive': server_responsive}

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Malformed Message Handling",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_oversized_messages(server: ServerController) -> TestResult:
    """Test: Server handling of oversized messages"""
    print_test_header("TEST: Oversized Message Handling")

    start_time = time.time()
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Testing server limits with oversized messages...")

        # Try to send messages larger than max_message_size (65536 bytes per config)
        sizes = [
            65536,   # At limit
            65537,   # Just over
            100000,  # Moderately over
            500000,  # Very large
        ]

        for size in sizes:
            print(f"\n    Testing {size:,} byte message...")

            # Test WebSocket
            try:
                payload = "X" * size
                msg = f"WS|0|{time.time()}|{payload}"

                async with websockets.connect("ws://127.0.0.1:3000/ws") as ws:
                    await ws.send(msg)
                    total_sent += 1
                    print(f"      WebSocket: Accepted {size:,} bytes")
            except Exception as e:
                print(f"      WebSocket: Rejected {size:,} bytes (expected)")

            # Test UDP
            try:
                payload = "Y" * size
                msg = f"UDP|0|{time.time()}|{payload}"
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.sendto(msg.encode(), ("127.0.0.1", 3001))
                sock.close()
                total_sent += 1
                print(f"      UDP: Sent {size:,} bytes")
            except Exception as e:
                print(f"      UDP: Error with {size:,} bytes: {e}")

            await asyncio.sleep(0.5)

        # Check if server is still responsive
        try:
            response = requests.get("http://127.0.0.1:3000/status", timeout=5)
            server_responsive = response.status_code == 200
        except Exception:
            server_responsive = False

        print(f"\n  Server Status After Oversized Messages:")
        print(f"    Responsive: {'Yes' if server_responsive else 'No'}")

        # Pass if server is still responsive
        passed = server_responsive

        if not passed:
            error_msg = "Server became unresponsive after oversized messages"

        metrics = {'server_responsive': server_responsive}

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Oversized Message Handling",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_websocket_reconnection(server: ServerController) -> TestResult:
    """Test: WebSocket reconnection after disconnect"""
    print_test_header("TEST: WebSocket Reconnection")

    start_time = time.time()
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Testing WebSocket reconnection resilience...")

        num_reconnects = 10
        successful_reconnects = 0

        for i in range(num_reconnects):
            try:
                # Connect
                async with websockets.connect("ws://127.0.0.1:3000/ws") as ws:
                    # Send a few messages
                    for j in range(5):
                        msg = TestMessage.create("WS", total_sent + j, f"reconnect_{i}_{j}")
                        await ws.send(msg.to_string())
                        total_sent += 1

                    # Gracefully close
                    await ws.close()

                successful_reconnects += 1

                if (i + 1) % 3 == 0:
                    print(f"    Reconnect {i + 1}/{num_reconnects} successful")

                # Small delay between reconnections
                await asyncio.sleep(0.2)

            except Exception as e:
                print(f"    Reconnect {i + 1} failed: {e}")

        success_rate = successful_reconnects / num_reconnects

        print(f"\n  Reconnection Results:")
        print(f"    Successful: {successful_reconnects}/{num_reconnects}")
        print(f"    Success rate: {success_rate * 100:.1f}%")
        print(f"    Messages sent: {total_sent}")

        # Pass if at least 90% of reconnections succeeded
        passed = success_rate >= 0.90

        if not passed:
            error_msg = f"Only {success_rate*100:.1f}% reconnections succeeded (expected ≥90%)"

        metrics = {
            'successful_reconnects': successful_reconnects,
            'success_rate': success_rate * 100
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="WebSocket Reconnection",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_shutdown_under_load(server: ServerController) -> TestResult:
    """Test: Graceful shutdown while under load"""
    print_test_header("TEST: Shutdown Under Load")

    start_time = time.time()
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Starting continuous message sending...")

        # Start sending messages continuously in background
        shutdown_triggered = False
        send_task_running = True

        async def continuous_sender():
            nonlocal total_sent, send_task_running
            try:
                while send_task_running:
                    msgs = [TestMessage.create("UDP", total_sent + i) for i in range(100)]
                    sent, _ = MessageSender.send_udp(msgs)
                    total_sent += sent
                    await asyncio.sleep(0.05)
            except Exception:
                pass

        # Start background sender
        from test_utils import MessageSender
        sender_task = asyncio.create_task(continuous_sender())

        # Let it run for a bit
        await asyncio.sleep(3)

        print(f"  Sent {total_sent:,} messages before shutdown")
        print(f"  Initiating graceful shutdown while under load...")

        # Trigger shutdown
        shutdown_start = time.time()
        shutdown_success = server.stop_server(graceful=True)
        shutdown_duration = time.time() - shutdown_start

        # Stop the sender task
        send_task_running = False
        await sender_task

        print(f"\n  Shutdown Results:")
        print(f"    Shutdown successful: {'Yes' if shutdown_success else 'No'}")
        print(f"    Shutdown duration: {shutdown_duration:.2f}s")
        print(f"    Total messages sent: {total_sent:,}")

        # Restart server for subsequent tests
        print(f"\n  Restarting server for subsequent tests...")
        restart_success = server.start_server(wait_time=5)

        # Pass if shutdown succeeded gracefully and restart worked
        passed = shutdown_success and restart_success and shutdown_duration < 35  # Should be < 30s per config + buffer

        if not passed:
            if not shutdown_success:
                error_msg = "Graceful shutdown failed"
            elif not restart_success:
                error_msg = "Server restart after shutdown failed"
            else:
                error_msg = f"Shutdown took too long: {shutdown_duration:.2f}s"

        metrics = {
            'shutdown_duration': shutdown_duration,
            'shutdown_success': shutdown_success,
            'restart_success': restart_success
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}
        send_task_running = False

    duration = time.time() - start_time

    return TestResult(
        test_name="Shutdown Under Load",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def test_rapid_http_requests(server: ServerController) -> TestResult:
    """Test: Rapid HTTP request handling"""
    print_test_header("TEST: Rapid HTTP Request Handling")

    start_time = time.time()
    total_sent = 0
    error_msg = ""

    try:
        print(f"  Sending rapid HTTP requests...")

        num_requests = 500
        successful = 0
        failed = 0

        import requests
        session = requests.Session()

        for i in range(num_requests):
            try:
                response = session.get(
                    "http://127.0.0.1:3000/status",
                    params={"id": i},
                    timeout=2
                )
                if response.status_code == 200:
                    successful += 1
                else:
                    failed += 1
                total_sent += 1
            except Exception:
                failed += 1

            if (i + 1) % 100 == 0:
                print(f"    {i + 1}/{num_requests} requests sent")

        session.close()

        success_rate = successful / num_requests if num_requests > 0 else 0

        print(f"\n  Results:")
        print(f"    Successful: {successful}/{num_requests}")
        print(f"    Failed: {failed}")
        print(f"    Success rate: {success_rate * 100:.1f}%")

        # Pass if at least 95% succeeded
        passed = success_rate >= 0.95

        if not passed:
            error_msg = f"Only {success_rate*100:.1f}% requests succeeded (expected ≥95%)"

        metrics = {
            'successful': successful,
            'failed': failed,
            'success_rate': success_rate * 100
        }

    except Exception as e:
        error_msg = str(e)
        passed = False
        metrics = {}

    duration = time.time() - start_time

    return TestResult(
        test_name="Rapid HTTP Request Handling",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=0,
        error_message=error_msg,
        metrics=metrics
    )


async def run_all_edge_case_tests(server: ServerController) -> list:
    """Run all edge case tests"""
    print("\n" + "🔥" * 35)
    print("  TIER 4: EDGE CASES & ERROR HANDLING")
    print("🔥" * 35)

    results = []

    # Run each test
    results.append(await test_malformed_messages(server))
    results.append(await test_oversized_messages(server))
    results.append(await test_websocket_reconnection(server))
    results.append(await test_rapid_http_requests(server))
    results.append(await test_shutdown_under_load(server))

    return results


if __name__ == "__main__":
    async def main():
        server = ServerController()

        print("Starting server...")
        if not server.start_server(wait_time=8):
            print("Failed to start server")
            return

        try:
            results = await run_all_edge_case_tests(server)

            # Print summary
            print("\n" + "=" * 70)
            print("EDGE CASE TESTS SUMMARY")
            print("=" * 70)

            passed = sum(1 for r in results if r.passed)
            total = len(results)

            for result in results:
                status = "✅" if result.passed else "❌"
                print(f"{status} {result.test_name}: {result.duration_seconds:.1f}s")

            print(f"\nPassed: {passed}/{total}")

        finally:
            # Only stop if it's still running
            status = server.get_server_status()
            if status.get('status') == 'running':
                print("\nStopping server...")
                server.stop_server()

    asyncio.run(main())
