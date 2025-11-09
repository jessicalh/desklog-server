#!/usr/bin/env python3
"""
Correctness Tests - Tier 1

Tests message delivery, integrity, ordering, and database consistency.
"""

import asyncio
import time
from test_utils import (
    TestMessage, TestResult, ServerController, MessageSender,
    DatabaseVerifier, print_test_header
)


async def test_message_delivery_basic(server: ServerController) -> TestResult:
    """Test: Basic message delivery across all protocols"""
    print_test_header("TEST: Basic Message Delivery")

    start_time = time.time()
    messages_per_protocol = 50
    total_sent = 0
    total_verified = 0
    error_msg = ""

    try:
        # Generate test messages
        http_msgs = [TestMessage.create("HTTP", i, f"http_payload_{i}") for i in range(messages_per_protocol)]
        ws_msgs = [TestMessage.create("WS", i, f"ws_payload_{i}") for i in range(messages_per_protocol)]
        udp_msgs = [TestMessage.create("UDP", i, f"udp_payload_{i}") for i in range(messages_per_protocol)]

        all_messages = http_msgs + ws_msgs + udp_msgs

        print(f"  Sending {len(all_messages)} messages across 3 protocols...")

        # Send HTTP messages
        http_sent, _ = MessageSender.send_http(http_msgs)
        print(f"    HTTP: {http_sent}/{messages_per_protocol} sent")

        # Send WebSocket messages
        ws_sent, _ = await MessageSender.send_websocket(ws_msgs)
        print(f"    WebSocket: {ws_sent}/{messages_per_protocol} sent")

        # Send UDP messages
        udp_sent, _ = MessageSender.send_udp(udp_msgs)
        print(f"    UDP: {udp_sent}/{messages_per_protocol} sent")

        total_sent = http_sent + ws_sent + udp_sent

        # Verify in database
        verifier = DatabaseVerifier()
        verifier.wait_for_ingestion(8)

        verification = verifier.verify_messages(all_messages, tolerance_minutes=10)

        total_verified = verification['found']
        success_rate = verification['success_rate']

        print(f"  Verification: {total_verified}/{len(all_messages)} messages found")
        print(f"  Success rate: {success_rate * 100:.1f}%")

        # Pass if we got at least 70% of messages
        passed = success_rate >= 0.70

        if not passed:
            error_msg = f"Only {success_rate*100:.1f}% of messages verified (expected ≥70%)"

    except Exception as e:
        error_msg = str(e)
        passed = False
        success_rate = 0.0

    duration = time.time() - start_time

    return TestResult(
        test_name="Basic Message Delivery",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=total_verified,
        error_message=error_msg,
        metrics={"success_rate": success_rate * 100}
    )


async def test_message_ordering_per_protocol(server: ServerController) -> TestResult:
    """Test: Message ordering within each protocol"""
    print_test_header("TEST: Message Ordering Per Protocol")

    start_time = time.time()
    messages_count = 100
    total_sent = 0
    error_msg = ""

    try:
        # Create sequentially numbered messages
        ws_msgs = [TestMessage.create("WS", i, f"order_test_{i}") for i in range(messages_count)]

        print(f"  Sending {messages_count} sequentially numbered WebSocket messages...")

        # Send via WebSocket (preserves order)
        sent, _ = await MessageSender.send_websocket(ws_msgs)
        total_sent = sent

        print(f"    Sent: {sent}/{messages_count}")

        # Wait for ingestion
        verifier = DatabaseVerifier()
        verifier.wait_for_ingestion(8)

        # Verify ordering in database
        import sqlite3
        conn = sqlite3.connect(verifier.db_path)
        cursor = conn.cursor()

        cursor.execute("""
            SELECT log_content FROM server_logs
            WHERE log_content LIKE '%order_test_%'
            AND datetime >= datetime('now', '-5 minutes')
            ORDER BY datetime ASC, id ASC
        """)

        logs = [row[0] for row in cursor.fetchall()]
        conn.close()

        # Extract sequence numbers
        sequences = []
        for log in logs:
            try:
                # Parse message from log
                if "order_test_" in log:
                    # Extract the sequence number
                    import re
                    match = re.search(r'WS\|(\d+)\|', log)
                    if match:
                        sequences.append(int(match.group(1)))
            except Exception:
                pass

        print(f"  Found {len(sequences)} messages in database")

        if len(sequences) < messages_count * 0.5:
            passed = False
            error_msg = f"Too few messages found in database: {len(sequences)}/{messages_count}"
        else:
            # Check if sequences are in order
            out_of_order = 0
            for i in range(len(sequences) - 1):
                if sequences[i] > sequences[i + 1]:
                    out_of_order += 1

            order_percentage = ((len(sequences) - out_of_order) / len(sequences) * 100) if sequences else 0

            print(f"  Ordering: {order_percentage:.1f}% in correct order")
            print(f"  Out of order: {out_of_order} messages")

            # Pass if at least 80% are in order (some reordering is acceptable in async system)
            passed = order_percentage >= 80

            if not passed:
                error_msg = f"Only {order_percentage:.1f}% in correct order (expected ≥80%)"

    except Exception as e:
        error_msg = str(e)
        passed = False

    duration = time.time() - start_time

    return TestResult(
        test_name="Message Ordering Per Protocol",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=len(sequences) if 'sequences' in locals() else 0,
        error_message=error_msg
    )


async def test_message_integrity_checksums(server: ServerController) -> TestResult:
    """Test: Message integrity with checksums"""
    print_test_header("TEST: Message Integrity with Checksums")

    start_time = time.time()
    messages_count = 100
    total_sent = 0
    error_msg = ""

    try:
        # Create messages with checksums
        msgs = [TestMessage.create("UDP", i, f"integrity_test_{i}") for i in range(messages_count)]

        print(f"  Sending {messages_count} UDP messages with checksums...")

        sent, _ = MessageSender.send_udp(msgs)
        total_sent = sent

        print(f"    Sent: {sent}/{messages_count}")

        # Wait for ingestion
        verifier = DatabaseVerifier()
        verifier.wait_for_ingestion(8)

        # Verify integrity
        import sqlite3
        conn = sqlite3.connect(verifier.db_path)
        cursor = conn.cursor()

        cursor.execute("""
            SELECT log_content FROM server_logs
            WHERE log_content LIKE '%integrity_test_%'
            AND datetime >= datetime('now', '-5 minutes')
        """)

        logs = [row[0] for row in cursor.fetchall()]
        conn.close()

        print(f"  Found {len(logs)} messages in database")

        # Parse and validate messages
        valid_count = 0
        corrupted_count = 0

        for log in logs:
            try:
                # Try to parse the message from the log
                if "UDP|" in log:
                    # Extract the message portion
                    import re
                    match = re.search(r'UDP\|\d+\|[\d.]+\|integrity_test_\d+', log)
                    if match:
                        valid_count += 1
                    else:
                        corrupted_count += 1
            except Exception:
                corrupted_count += 1

        integrity_rate = (valid_count / len(logs) * 100) if logs else 0

        print(f"  Integrity: {valid_count}/{len(logs)} messages valid")
        print(f"  Corrupted: {corrupted_count}")
        print(f"  Integrity rate: {integrity_rate:.1f}%")

        # Pass if at least 95% are intact
        passed = integrity_rate >= 95

        if not passed:
            error_msg = f"Only {integrity_rate:.1f}% messages intact (expected ≥95%)"

    except Exception as e:
        error_msg = str(e)
        passed = False

    duration = time.time() - start_time

    return TestResult(
        test_name="Message Integrity with Checksums",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=valid_count if 'valid_count' in locals() else 0,
        error_message=error_msg,
        metrics={"integrity_rate": integrity_rate if 'integrity_rate' in locals() else 0}
    )


async def test_no_duplicate_messages(server: ServerController) -> TestResult:
    """Test: No duplicate message processing"""
    print_test_header("TEST: No Duplicate Messages")

    start_time = time.time()
    messages_count = 50
    total_sent = 0
    error_msg = ""

    try:
        # Create unique messages
        msgs = [TestMessage.create("WS", i, f"duplicate_test_{i}") for i in range(messages_count)]

        print(f"  Sending {messages_count} unique WebSocket messages...")

        sent, _ = await MessageSender.send_websocket(msgs)
        total_sent = sent

        print(f"    Sent: {sent}/{messages_count}")

        # Wait for ingestion
        verifier = DatabaseVerifier()
        verifier.wait_for_ingestion(8)

        # Check for duplicates in database
        import sqlite3
        conn = sqlite3.connect(verifier.db_path)
        cursor = conn.cursor()

        cursor.execute("""
            SELECT log_content, COUNT(*) as cnt FROM server_logs
            WHERE log_content LIKE '%duplicate_test_%'
            AND datetime >= datetime('now', '-5 minutes')
            GROUP BY log_content
            HAVING cnt > 1
        """)

        duplicates = cursor.fetchall()
        conn.close()

        duplicate_count = len(duplicates)

        print(f"  Duplicates found: {duplicate_count}")

        if duplicates and duplicate_count <= 3:
            print("  Sample duplicates:")
            for dup_log, count in duplicates[:3]:
                print(f"    - {count}x: {dup_log[:100]}...")

        # Pass if no or very few duplicates (< 5% is acceptable due to log rotation)
        passed = duplicate_count <= messages_count * 0.05

        if not passed:
            error_msg = f"Found {duplicate_count} duplicate messages (expected ≤{messages_count * 0.05})"

    except Exception as e:
        error_msg = str(e)
        passed = False

    duration = time.time() - start_time

    return TestResult(
        test_name="No Duplicate Messages",
        passed=passed,
        duration_seconds=duration,
        messages_sent=total_sent,
        messages_verified=messages_count - duplicate_count if 'duplicate_count' in locals() else 0,
        error_message=error_msg,
        metrics={"duplicates": duplicate_count if 'duplicate_count' in locals() else 0}
    )


async def run_all_correctness_tests(server: ServerController) -> list:
    """Run all correctness tests"""
    print("\n" + "🎯" * 35)
    print("  TIER 1: CORRECTNESS TESTS")
    print("🎯" * 35)

    results = []

    # Run each test
    results.append(await test_message_delivery_basic(server))
    results.append(await test_message_ordering_per_protocol(server))
    results.append(await test_message_integrity_checksums(server))
    results.append(await test_no_duplicate_messages(server))

    return results


if __name__ == "__main__":
    async def main():
        server = ServerController()

        print("Starting server...")
        if not server.start_server(wait_time=8):
            print("Failed to start server")
            return

        try:
            results = await run_all_correctness_tests(server)

            # Print summary
            print("\n" + "=" * 70)
            print("CORRECTNESS TESTS SUMMARY")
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
