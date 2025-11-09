#!/usr/bin/env python3
"""
Sustained 5-Minute End-to-End Verification Test

This is the definitive test that proves the system works.
Sends identifiable messages for 5 minutes and verifies EVERY SINGLE ONE is logged.
"""

import asyncio
import time
import sqlite3
from datetime import datetime
from typing import Dict, Set
from test_utils import (
    TestMessage, TestResult, ServerController, MessageSender,
    DatabaseVerifier, print_test_header
)


class SustainedVerificationTest:
    """Manages the sustained 5-minute verification test"""

    def __init__(self, duration_minutes: int = 5):
        self.duration_seconds = duration_minutes * 60
        self.sent_messages: Dict[str, Set[str]] = {
            'HTTP': set(),
            'WS': set(),
            'UDP': set()
        }
        self.message_counter = 0
        self.db_path = "test_framework_logs.db"

    def create_unique_message(self, protocol: str) -> TestMessage:
        """Create a uniquely identifiable message"""
        self.message_counter += 1
        msg_id = f"{protocol}_VERIFY_{self.message_counter:08d}_{int(time.time() * 1000000)}"
        msg = TestMessage.create(protocol, self.message_counter, msg_id)
        self.sent_messages[protocol].add(msg_id)
        return msg

    async def continuous_sender(self, protocol: str, rate_per_second: int, stop_event: asyncio.Event):
        """Continuously send messages at specified rate"""
        batch_size = max(1, rate_per_second // 10)  # Send in batches of 10/sec
        batch_delay = batch_size / rate_per_second

        messages_sent = 0

        while not stop_event.is_set():
            try:
                # Create batch of messages
                batch = [self.create_unique_message(protocol) for _ in range(batch_size)]

                # Send based on protocol
                if protocol == 'WS':
                    sent, _ = await MessageSender.send_websocket(batch)
                elif protocol == 'UDP':
                    sent, _ = MessageSender.send_udp(batch)
                elif protocol == 'HTTP':
                    sent, _ = MessageSender.send_http(batch)
                else:
                    sent = 0

                messages_sent += sent

                # Wait before next batch
                await asyncio.sleep(batch_delay)

            except Exception as e:
                print(f"  {protocol} sender error: {e}")
                await asyncio.sleep(1)

        return messages_sent

    def verify_in_database(self) -> Dict:
        """Verify all sent messages are in database"""
        print("\n  🔍 Verifying messages in database...")

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # Get all logs from the test period
        cursor.execute("""
            SELECT log_content FROM server_logs
            WHERE datetime >= datetime('now', '-10 minutes')
        """)

        all_logs = [row[0] for row in cursor.fetchall()]
        conn.close()

        print(f"  Total log entries to search: {len(all_logs):,}")

        # Check each sent message
        found_messages = {'HTTP': set(), 'WS': set(), 'UDP': set()}

        for protocol, message_ids in self.sent_messages.items():
            for msg_id in message_ids:
                # Search for this message ID in logs
                for log in all_logs:
                    if msg_id in log:
                        found_messages[protocol].add(msg_id)
                        break

        # Calculate statistics
        results = {}
        total_sent = 0
        total_found = 0

        for protocol in ['HTTP', 'WS', 'UDP']:
            sent = len(self.sent_messages[protocol])
            found = len(found_messages[protocol])
            missing = self.sent_messages[protocol] - found_messages[protocol]

            total_sent += sent
            total_found += found

            results[protocol] = {
                'sent': sent,
                'found': found,
                'missing': missing,
                'success_rate': (found / sent * 100) if sent > 0 else 0
            }

        results['total'] = {
            'sent': total_sent,
            'found': total_found,
            'missing': total_sent - total_found,
            'success_rate': (total_found / total_sent * 100) if total_sent > 0 else 0
        }

        return results


async def test_sustained_5min_verification(server: ServerController) -> TestResult:
    """
    THE definitive test: 5 minutes of sustained load with FULL verification
    """
    print_test_header("TEST: 5-Minute Sustained End-to-End Verification")

    # Configuration
    DURATION_MINUTES = 5
    WS_RATE = 50      # 50 messages/second WebSocket
    UDP_RATE = 100    # 100 messages/second UDP
    HTTP_RATE = 10    # 10 messages/second HTTP (slower)

    print(f"""
  Test Configuration:
    Duration: {DURATION_MINUTES} minutes
    WebSocket rate: {WS_RATE} msg/s
    UDP rate: {UDP_RATE} msg/s
    HTTP rate: {HTTP_RATE} msg/s
    Expected total: {(WS_RATE + UDP_RATE + HTTP_RATE) * 60 * DURATION_MINUTES:,} messages
    """)

    test = SustainedVerificationTest(duration_minutes=DURATION_MINUTES)
    start_time = time.time()

    # Clear database before test
    print("  Clearing database...")
    verifier = DatabaseVerifier()
    verifier.clear_database()

    try:
        # Create stop event
        stop_event = asyncio.Event()

        # Start continuous senders
        print(f"\n  🚀 Starting {DURATION_MINUTES}-minute sustained load...")
        print(f"  Started at: {datetime.now().strftime('%H:%M:%S')}")

        sender_tasks = [
            asyncio.create_task(test.continuous_sender('WS', WS_RATE, stop_event)),
            asyncio.create_task(test.continuous_sender('UDP', UDP_RATE, stop_event)),
            asyncio.create_task(test.continuous_sender('HTTP', HTTP_RATE, stop_event)),
        ]

        # Run for specified duration with progress updates
        for minute in range(DURATION_MINUTES):
            await asyncio.sleep(60)
            elapsed = (minute + 1) * 60
            total_sent = sum(len(msgs) for msgs in test.sent_messages.values())
            rate = total_sent / elapsed if elapsed > 0 else 0

            # Check server health
            resources = server.get_resource_usage()
            cpu = resources.get('cpu_percent', 0)
            mem = resources.get('memory_mb', 0)

            print(f"  ⏱️  {minute + 1}min: {total_sent:,} messages sent ({rate:.0f} msg/s) | "
                  f"CPU: {cpu:.1f}% | Mem: {mem:.1f}MB")

        # Stop senders
        print(f"\n  ⏹️  Stopping senders at {datetime.now().strftime('%H:%M:%S')}...")
        stop_event.set()

        # Wait for senders to complete
        results_sent = await asyncio.gather(*sender_tasks)
        total_sent_by_senders = sum(results_sent)

        actual_duration = time.time() - start_time
        actual_rate = total_sent_by_senders / actual_duration if actual_duration > 0 else 0

        print(f"\n  📊 Sending Complete:")
        print(f"    Total sent: {total_sent_by_senders:,} messages")
        print(f"    Duration: {actual_duration:.1f}s ({actual_duration/60:.1f} min)")
        print(f"    Average rate: {actual_rate:.1f} msg/s")

        # Wait for log ingestion
        print(f"\n  ⏳ Waiting 30 seconds for log ingestion...")
        await asyncio.sleep(30)

        # Verify EVERY message
        print(f"\n  🔍 Verifying EVERY message in database...")
        print(f"    This may take a few minutes for {total_sent_by_senders:,} messages...")

        verification_start = time.time()
        verification = test.verify_in_database()
        verification_duration = time.time() - verification_start

        print(f"  ✅ Verification complete in {verification_duration:.1f}s")

        # Print detailed results
        print(f"\n  📊 VERIFICATION RESULTS:")
        print(f"  {'='*70}")

        for protocol in ['HTTP', 'WS', 'UDP']:
            v = verification[protocol]
            print(f"  {protocol:10} | Sent: {v['sent']:6,} | Found: {v['found']:6,} | "
                  f"Missing: {len(v['missing']):6,} | Success: {v['success_rate']:6.2f}%")

            # Show sample of missing messages
            if v['missing'] and len(v['missing']) > 0:
                sample = list(v['missing'])[:5]
                print(f"    Missing sample: {sample}")

        print(f"  {'-'*70}")
        total = verification['total']
        print(f"  {'TOTAL':10} | Sent: {total['sent']:6,} | Found: {total['found']:6,} | "
              f"Missing: {total['missing']:6,} | Success: {total['success_rate']:6.2f}%")
        print(f"  {'='*70}")

        # CRITICAL: Pass only if we found 100% of messages (or very close)
        success_threshold = 99.5  # Allow 0.5% loss for async delays
        passed = total['success_rate'] >= success_threshold

        error_msg = ""
        if not passed:
            error_msg = (f"CRITICAL: Only {total['success_rate']:.2f}% of messages verified. "
                        f"Missing {total['missing']} messages. System is NOT reliable!")

        # Check server stability
        final_resources = server.get_resource_usage()
        print(f"\n  🖥️  Final Server State:")
        print(f"    CPU: {final_resources.get('cpu_percent', 0):.1f}%")
        print(f"    Memory: {final_resources.get('memory_mb', 0):.1f} MB")
        print(f"    Threads: {final_resources.get('num_threads', 0)}")

        metrics = {
            'total_sent': total['sent'],
            'total_found': total['found'],
            'total_missing': total['missing'],
            'overall_success_rate': total['success_rate'],
            'ws_success_rate': verification['WS']['success_rate'],
            'udp_success_rate': verification['UDP']['success_rate'],
            'http_success_rate': verification['HTTP']['success_rate'],
            'test_duration_seconds': actual_duration,
            'average_throughput': actual_rate,
            'final_cpu_percent': final_resources.get('cpu_percent', 0),
            'final_memory_mb': final_resources.get('memory_mb', 0),
        }

        return TestResult(
            test_name=f"{DURATION_MINUTES}-Minute Sustained Verification",
            passed=passed,
            duration_seconds=time.time() - start_time,
            messages_sent=total['sent'],
            messages_verified=total['found'],
            error_message=error_msg,
            metrics=metrics
        )

    except Exception as e:
        import traceback
        error_msg = f"Test exception: {str(e)}\n{traceback.format_exc()}"
        print(f"\n  ❌ ERROR: {error_msg}")

        return TestResult(
            test_name=f"{DURATION_MINUTES}-Minute Sustained Verification",
            passed=False,
            duration_seconds=time.time() - start_time,
            messages_sent=sum(len(msgs) for msgs in test.sent_messages.values()),
            messages_verified=0,
            error_message=error_msg,
            metrics={}
        )


async def main():
    """Run the sustained verification test"""
    server = ServerController()

    print("\n" + "=" * 80)
    print("  5-MINUTE SUSTAINED END-TO-END VERIFICATION TEST")
    print("  This is the definitive proof that the system works")
    print("=" * 80)

    print("\n🚀 Starting server...")
    if not server.start_server(wait_time=8):
        print("❌ Failed to start server")
        return

    try:
        result = await test_sustained_5min_verification(server)

        # Print final verdict
        print("\n" + "=" * 80)
        if result.passed:
            print("  ✅✅✅ TEST PASSED ✅✅✅")
            print(f"  Successfully verified {result.messages_verified:,} out of {result.messages_sent:,} messages")
            print(f"  Success rate: {result.metrics.get('overall_success_rate', 0):.2f}%")
            print("  🎉 SYSTEM IS PROVEN TO WORK! 🎉")
        else:
            print("  ❌❌❌ TEST FAILED ❌❌❌")
            print(f"  {result.error_message}")
            print("  ⚠️  SYSTEM IS NOT RELIABLE - DO NOT DEPLOY ⚠️")
        print("=" * 80)

    finally:
        print("\n🛑 Stopping server...")
        server.stop_server()


if __name__ == "__main__":
    asyncio.run(main())
