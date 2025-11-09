#!/usr/bin/env python3
"""
100% Trace Event Verification Test

This is THE definitive test for trace correlation.
Modeled after test_sustained_verification.py which achieved 100% message verification.

This test:
1. Sends identifiable trace events for 5 minutes
2. Tracks EVERY SINGLE event sent
3. Queries the API to verify EVERY event was stored
4. Reports detailed statistics
5. PASSES only if ≥99.5% of events are found

This is the "proof in the pudding" for trace correlation.
"""

import asyncio
import time
import json
import requests
from datetime import datetime
from typing import Dict, Set, List
from test_utils import (
    TestResult, ServerController, MessageSender,
    print_test_header
)


class TraceEvent:
    """Identifiable trace event"""

    def __init__(self, trace_id: str, event_id: str, source: str, component: str, event_name: str):
        self.trace_id = trace_id
        self.event_id = event_id  # UNIQUE identifier we can search for
        self.span_id = self.generate_span_id()
        self.timestamp_ms = int(time.time() * 1000)
        self.source = source
        self.component = component
        self.event = event_name
        self.level = "info"
        self.data = {"event_id": event_id}  # Store event_id in data too

    @staticmethod
    def generate_span_id() -> str:
        import random
        return f"{random.randint(0, 2**64-1):016x}"

    def to_json(self) -> str:
        return json.dumps({
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "timestamp_ms": self.timestamp_ms,
            "source": self.source,
            "component": self.component,
            "event": self.event,
            "level": self.level,
            "data": self.data
        })


class TraceVerification100Test:
    """Manages 100% trace verification test"""

    def __init__(self, duration_minutes: int = 5):
        self.duration_seconds = duration_minutes * 60
        self.sent_events: Dict[str, Set[str]] = {
            'client_cpp': set(),
            'client_js': set(),
            'server': set(),
        }
        self.event_counter = 0
        self.server_url = "http://127.0.0.1:3000"

    def create_unique_event(self, source: str, trace_id: str) -> TraceEvent:
        """Create a uniquely identifiable trace event"""
        self.event_counter += 1
        event_id = f"TRACE_VERIFY_{source}_{self.event_counter:08d}_{int(time.time() * 1000000)}"

        event = TraceEvent(
            trace_id=trace_id,
            event_id=event_id,
            source=source,
            component="test_harness",
            event_name=f"{source}_event_{self.event_counter}"
        )

        self.sent_events[source].add(event_id)
        return event

    async def continuous_sender(self, source: str, trace_id: str, rate_per_second: int, stop_event: asyncio.Event):
        """Continuously send trace events at specified rate"""
        batch_size = max(1, rate_per_second // 10)
        batch_delay = batch_size / rate_per_second

        events_sent = 0

        while not stop_event.is_set():
            try:
                # Create batch of events
                for _ in range(batch_size):
                    event = self.create_unique_event(source, trace_id)
                    sent, _ = MessageSender.send_udp_raw(event.to_json())

                    if sent:
                        events_sent += 1

                # Wait before next batch
                await asyncio.sleep(batch_delay)

            except Exception as e:
                print(f"  {source} sender error: {e}")
                await asyncio.sleep(1)

        return events_sent

    def query_trace_api(self, trace_id: str) -> List[dict]:
        """Query all events for a trace from API"""
        try:
            response = requests.get(
                f"{self.server_url}/api/trace/{trace_id}",
                timeout=15
            )

            if response.status_code == 200:
                data = response.json()
                return data.get("events", [])
            else:
                print(f"  API error: HTTP {response.status_code}")
                return []

        except Exception as e:
            print(f"  API query failed: {e}")
            return []

    def verify_all_events(self, trace_id: str) -> Dict:
        """Verify all sent events are retrievable via API"""
        print("\\n  🔍 Querying trace from API...")

        # Get all events from API
        api_events = self.query_trace_api(trace_id)

        print(f"  API returned {len(api_events):,} events")

        # Extract event_ids from API response
        found_event_ids = set()
        for event in api_events:
            # Check in event name
            if "event_id" in event.get("data", {}):
                found_event_ids.add(event["data"]["event_id"])
            # Also check in event field itself
            event_str = str(event)
            for source_events in self.sent_events.values():
                for event_id in source_events:
                    if event_id in event_str:
                        found_event_ids.add(event_id)

        # Calculate per-source statistics
        results = {}
        total_sent = 0
        total_found = 0

        for source, event_ids in self.sent_events.items():
            sent = len(event_ids)
            found = len(event_ids & found_event_ids)
            missing = event_ids - found_event_ids

            total_sent += sent
            total_found += found

            results[source] = {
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


async def test_100_percent_trace_verification(server: ServerController) -> TestResult:
    """
    THE definitive test: 100% trace event verification
    """
    print_test_header("TEST: 100% Trace Event Verification")

    # Configuration
    DURATION_MINUTES = 5
    CLIENT_CPP_RATE = 30      # 30 events/second from "C++ client"
    CLIENT_JS_RATE = 30       # 30 events/second from "JS client"
    SERVER_RATE = 40          # 40 events/second from "server"
    TOTAL_RATE = CLIENT_CPP_RATE + CLIENT_JS_RATE + SERVER_RATE

    print(f"""
  Test Configuration:
    Duration: {DURATION_MINUTES} minutes
    C++ client rate: {CLIENT_CPP_RATE} events/s
    JS client rate: {CLIENT_JS_RATE} events/s
    Server rate: {SERVER_RATE} events/s
    Expected total: {TOTAL_RATE * 60 * DURATION_MINUTES:,} trace events
    """)

    # Use a single trace ID for all events (simulates one protocol session)
    trace_id = f"verification_100_{int(time.time() * 1000)}"
    print(f"  Trace ID: {trace_id}")

    test = TraceVerification100Test(duration_minutes=DURATION_MINUTES)
    start_time = time.time()

    try:
        # Create stop event
        stop_event = asyncio.Event()

        # Start continuous senders
        print(f"\\n  🚀 Starting {DURATION_MINUTES}-minute sustained trace event load...")
        print(f"  Started at: {datetime.now().strftime('%H:%M:%S')}")

        sender_tasks = [
            asyncio.create_task(test.continuous_sender('client_cpp', trace_id, CLIENT_CPP_RATE, stop_event)),
            asyncio.create_task(test.continuous_sender('client_js', trace_id, CLIENT_JS_RATE, stop_event)),
            asyncio.create_task(test.continuous_sender('server', trace_id, SERVER_RATE, stop_event)),
        ]

        # Run for specified duration with progress updates
        for minute in range(DURATION_MINUTES):
            await asyncio.sleep(60)
            elapsed = (minute + 1) * 60
            total_sent = sum(len(events) for events in test.sent_events.values())
            rate = total_sent / elapsed if elapsed > 0 else 0

            # Check server health
            resources = server.get_resource_usage()
            cpu = resources.get('cpu_percent', 0)
            mem = resources.get('memory_mb', 0)

            print(f"  ⏱️  {minute + 1}min: {total_sent:,} events sent ({rate:.0f} evt/s) | "
                  f"CPU: {cpu:.1f}% | Mem: {mem:.1f}MB")

        # Stop senders
        print(f"\\n  ⏹️  Stopping senders at {datetime.now().strftime('%H:%M:%S')}...")
        stop_event.set()

        # Wait for senders to complete
        results_sent = await asyncio.gather(*sender_tasks)
        total_sent_by_senders = sum(results_sent)

        actual_duration = time.time() - start_time
        actual_rate = total_sent_by_senders / actual_duration if actual_duration > 0 else 0

        print(f"\\n  📊 Sending Complete:")
        print(f"    Total sent: {total_sent_by_senders:,} trace events")
        print(f"    Duration: {actual_duration:.1f}s ({actual_duration/60:.1f} min)")
        print(f"    Average rate: {actual_rate:.1f} evt/s")

        # Wait for trace ingestion
        print(f"\\n  ⏳ Waiting 15 seconds for trace ingestion...")
        await asyncio.sleep(15)

        # Verify EVERY event via API
        print(f"\\n  🔍 Verifying EVERY trace event via API...")
        print(f"    This may take a minute for {total_sent_by_senders:,} events...")

        verification_start = time.time()
        verification = test.verify_all_events(trace_id)
        verification_duration = time.time() - verification_start

        print(f"  ✅ Verification complete in {verification_duration:.1f}s")

        # Print detailed results
        print(f"\\n  📊 VERIFICATION RESULTS:")
        print(f"  {'='*70}")

        for source in ['client_cpp', 'client_js', 'server']:
            v = verification[source]
            print(f"  {source:15} | Sent: {v['sent']:6,} | Found: {v['found']:6,} | "
                  f"Missing: {len(v['missing']):6,} | Success: {v['success_rate']:6.2f}%")

            # Show sample of missing events
            if v['missing'] and len(v['missing']) > 0:
                sample = list(v['missing'])[:3]
                print(f"    Missing sample: {', '.join(sample[:3])}")

        print(f"  {'-'*70}")
        total = verification['total']
        print(f"  {'TOTAL':15} | Sent: {total['sent']:6,} | Found: {total['found']:6,} | "
              f"Missing: {total['missing']:6,} | Success: {total['success_rate']:6.2f}%")
        print(f"  {'='*70}")

        # CRITICAL: Pass only if we found ≥99.5% of events
        success_threshold = 99.5
        passed = total['success_rate'] >= success_threshold

        error_msg = ""
        if not passed:
            error_msg = (f"CRITICAL: Only {total['success_rate']:.2f}% of trace events verified. "
                        f"Missing {total['missing']} events. Trace system is NOT reliable!")

        # Check server stability
        final_resources = server.get_resource_usage()
        print(f"\\n  🖥️  Final Server State:")
        print(f"    CPU: {final_resources.get('cpu_percent', 0):.1f}%")
        print(f"    Memory: {final_resources.get('memory_mb', 0):.1f} MB")
        print(f"    Threads: {final_resources.get('num_threads', 0)}")

        metrics = {
            'total_sent': total['sent'],
            'total_found': total['found'],
            'total_missing': total['missing'],
            'overall_success_rate': total['success_rate'],
            'cpp_success_rate': verification['client_cpp']['success_rate'],
            'js_success_rate': verification['client_js']['success_rate'],
            'server_success_rate': verification['server']['success_rate'],
            'test_duration_seconds': actual_duration,
            'average_throughput': actual_rate,
            'final_cpu_percent': final_resources.get('cpu_percent', 0),
            'final_memory_mb': final_resources.get('memory_mb', 0),
        }

        return TestResult(
            test_name=f"{DURATION_MINUTES}-Minute 100% Trace Verification",
            passed=passed,
            duration_seconds=time.time() - start_time,
            messages_sent=total['sent'],
            messages_verified=total['found'],
            error_message=error_msg,
            metrics=metrics
        )

    except Exception as e:
        import traceback
        error_msg = f"Test exception: {str(e)}\\n{traceback.format_exc()}"
        print(f"\\n  ❌ ERROR: {error_msg}")

        return TestResult(
            test_name=f"{DURATION_MINUTES}-Minute 100% Trace Verification",
            passed=False,
            duration_seconds=time.time() - start_time,
            messages_sent=sum(len(events) for events in test.sent_events.values()),
            messages_verified=0,
            error_message=error_msg,
            metrics={}
        )


async def main():
    """Run the 100% verification test"""
    server = ServerController()

    print("\\n" + "=" * 80)
    print("  100% TRACE EVENT VERIFICATION TEST")
    print("  This is the definitive proof that trace correlation works")
    print("=" * 80)

    print("\\n🚀 Starting server...")
    if not server.start_server(wait_time=8):
        print("❌ Failed to start server")
        return

    try:
        result = await test_100_percent_trace_verification(server)

        # Print final verdict
        print("\\n" + "=" * 80)
        if result.passed:
            print("  ✅✅✅ TEST PASSED ✅✅✅")
            print(f"  Successfully verified {result.messages_verified:,} out of {result.messages_sent:,} trace events")
            print(f"  Success rate: {result.metrics.get('overall_success_rate', 0):.2f}%")
            print("  🎉 TRACE CORRELATION IS PROVEN TO WORK! 🎉")
        else:
            print("  ❌❌❌ TEST FAILED ❌❌❌")
            print(f"  {result.error_message}")
            print("  ⚠️  TRACE SYSTEM IS NOT RELIABLE - DO NOT PROCEED ⚠️")
        print("=" * 80)

    finally:
        print("\\n🛑 Stopping server...")
        server.stop_server()


if __name__ == "__main__":
    asyncio.run(main())
