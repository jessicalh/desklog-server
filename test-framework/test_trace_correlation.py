#!/usr/bin/env python3
"""
Trace Correlation End-to-End Test

This test proves the trace correlation system works by:
1. Sending identifiable trace events from Python client
2. Verifying EVERY event is stored in the server
3. Querying the trace API to retrieve and validate traces
4. Testing trace timeline generation
5. Running "over and over" to prove reliability

This is the definitive test for trace correlation, similar to
test_sustained_verification.py for message delivery.
"""

import asyncio
import time
import json
import sqlite3
import requests
from datetime import datetime
from typing import Dict, List, Set
from test_utils import (
    TestResult, ServerController, MessageSender,
    print_test_header
)


class TraceEvent:
    """Represents a trace event"""

    def __init__(self, trace_id: str, source: str, component: str, event: str,
                 span_id: str = None, parent_span_id: str = None, data: dict = None):
        self.trace_id = trace_id
        self.span_id = span_id or self.generate_span_id()
        self.parent_span_id = parent_span_id
        self.timestamp_ms = int(time.time() * 1000)
        self.source = source
        self.component = component
        self.event = event
        self.level = "info"
        self.data = data or {}

    @staticmethod
    def generate_span_id() -> str:
        """Generate a unique span ID"""
        import random
        return f"{random.randint(0, 2**64-1):016x}"

    def to_json(self) -> str:
        """Convert to JSON string"""
        obj = {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "timestamp_ms": self.timestamp_ms,
            "source": self.source,
            "component": self.component,
            "event": self.event,
            "level": self.level,
            "data": self.data
        }

        if self.parent_span_id:
            obj["parent_span_id"] = self.parent_span_id

        return json.dumps(obj)


class TraceVerificationTest:
    """Manages trace correlation verification tests"""

    def __init__(self, duration_minutes: int = 3):
        self.duration_seconds = duration_minutes * 60
        self.sent_traces: Dict[str, List[TraceEvent]] = {}
        self.event_counter = 0
        self.server_url = "http://127.0.0.1:3000"

    def create_trace_event(self, trace_id: str, source: str,
                          component: str, event_name: str, data: dict = None) -> TraceEvent:
        """Create a unique trace event"""
        self.event_counter += 1

        if data is None:
            data = {}

        data["sequence"] = self.event_counter
        data["test_timestamp"] = int(time.time() * 1000)

        event = TraceEvent(trace_id, source, component, event_name, data=data)

        # Track it
        if trace_id not in self.sent_traces:
            self.sent_traces[trace_id] = []
        self.sent_traces[trace_id].append(event)

        return event

    async def continuous_trace_sender(self, trace_id: str, source: str,
                                     events_per_second: int, stop_event: asyncio.Event):
        """Continuously send trace events at specified rate"""
        delay = 1.0 / events_per_second
        events_sent = 0

        while not stop_event.is_set():
            try:
                # Create a trace event
                event = self.create_trace_event(
                    trace_id,
                    source,
                    "test_component",
                    f"event_{events_sent}",
                    {"iteration": events_sent}
                )

                # Send via UDP (fastest)
                sent, _ = MessageSender.send_udp_raw(event.to_json())

                if sent:
                    events_sent += 1

                await asyncio.sleep(delay)

            except Exception as e:
                print(f"  {source} trace sender error: {e}")
                await asyncio.sleep(1)

        return events_sent

    def query_trace(self, trace_id: str) -> dict:
        """Query trace from server API"""
        try:
            response = requests.get(
                f"{self.server_url}/api/trace/{trace_id}",
                timeout=10
            )

            if response.status_code == 200:
                return response.json()
            else:
                print(f"  API returned status {response.status_code}")
                return None

        except Exception as e:
            print(f"  Failed to query trace: {e}")
            return None

    def query_timeline(self, trace_id: str) -> dict:
        """Query trace timeline from server API"""
        try:
            response = requests.get(
                f"{self.server_url}/api/trace/{trace_id}/timeline",
                timeout=10
            )

            if response.status_code == 200:
                return response.json()
            else:
                return None

        except Exception as e:
            print(f"  Failed to query timeline: {e}")
            return None

    def verify_trace(self, trace_id: str) -> Dict:
        """Verify all sent events for a trace are in the database"""
        if trace_id not in self.sent_traces:
            return {"sent": 0, "found": 0, "missing": [], "success_rate": 0}

        sent_events = self.sent_traces[trace_id]
        sent_count = len(sent_events)

        # Query from API
        response = self.query_trace(trace_id)

        if not response:
            return {
                "sent": sent_count,
                "found": 0,
                "missing": [e.event for e in sent_events],
                "success_rate": 0
            }

        # Extract events from response
        found_events = response.get("events", [])
        found_event_names = {evt.get("event") for evt in found_events}

        # Check which events were found
        found_count = 0
        missing_events = []

        for sent_event in sent_events:
            if sent_event.event in found_event_names:
                found_count += 1
            else:
                missing_events.append(sent_event.event)

        success_rate = (found_count / sent_count * 100) if sent_count > 0 else 0

        return {
            "sent": sent_count,
            "found": found_count,
            "missing": missing_events,
            "success_rate": success_rate
        }


async def test_trace_basic_correlation(server: ServerController) -> TestResult:
    """Test: Basic trace correlation across client and server"""
    print_test_header("TEST: Basic Trace Correlation")

    start_time = time.time()
    test = TraceVerificationTest()

    try:
        # Create a unique trace ID
        trace_id = f"basic_test_{int(time.time() * 1000)}"
        print(f"  Trace ID: {trace_id}")

        # Simulate client-server protocol exchange
        print("  Simulating protocol exchange...")

        # Client events
        events = [
            ("client", "hls_player", "request_manifest", {"url": "/playlist.m3u8"}),
            ("client", "hls_player", "parse_manifest", {"segments": 10}),
            ("client", "segment_loader", "request_segment", {"segment": 0}),
            ("server", "http_handler", "serve_manifest", {"size": 1024}),
            ("server", "segment_handler", "serve_segment", {"segment": 0, "size": 2048}),
            ("client", "decoder", "decode_segment", {"segment": 0, "frames": 60}),
            ("client", "player", "playback_started", {"position": 0}),
        ]

        total_sent = 0
        for source, component, event_name, data in events:
            event = test.create_trace_event(trace_id, source, component, event_name, data)
            sent, _ = MessageSender.send_udp_raw(event.to_json())
            if sent:
                total_sent += 1
            await asyncio.sleep(0.01)  # Small delay

        print(f"  Sent {total_sent} trace events")

        # Wait for ingestion
        print("  Waiting 3 seconds for ingestion...")
        await asyncio.sleep(3)

        # Verify
        print("  Verifying trace...")
        verification = test.verify_trace(trace_id)

        print(f"\n  📊 Results:")
        print(f"    Sent:     {verification['sent']} events")
        print(f"    Found:    {verification['found']} events")
        print(f"    Missing:  {len(verification['missing'])} events")
        print(f"    Success:  {verification['success_rate']:.1f}%")

        if verification['missing']:
            print(f"    Missing events: {verification['missing']}")

        # Test timeline API
        print("\n  Testing timeline API...")
        timeline = test.query_timeline(trace_id)

        if timeline:
            print(f"    Timeline duration: {timeline.get('duration_ms', 0)}ms")
            print(f"    Timeline sources: {timeline.get('sources', [])}")
            print(f"    Timeline spans: {len(timeline.get('spans', []))}")
        else:
            print("    Warning: Timeline API returned no data")

        # Pass if we got at least 95% of events
        passed = verification['success_rate'] >= 95.0
        error_msg = "" if passed else f"Only {verification['success_rate']:.1f}% verified"

        duration = time.time() - start_time

        return TestResult(
            test_name="Basic Trace Correlation",
            passed=passed,
            duration_seconds=duration,
            messages_sent=total_sent,
            messages_verified=verification['found'],
            error_message=error_msg,
            metrics={
                "success_rate": verification['success_rate'],
                "timeline_available": timeline is not None
            }
        )

    except Exception as e:
        import traceback
        error_msg = f"Test exception: {str(e)}\n{traceback.format_exc()}"
        print(f"\n  ❌ ERROR: {error_msg}")

        return TestResult(
            test_name="Basic Trace Correlation",
            passed=False,
            duration_seconds=time.time() - start_time,
            messages_sent=0,
            messages_verified=0,
            error_message=error_msg,
            metrics={}
        )


async def test_sustained_trace_correlation(server: ServerController,
                                          duration_minutes: int = 3) -> TestResult:
    """
    THE definitive trace test: Sustained load with FULL verification

    This proves the trace correlation system works "over and over" as requested.
    """
    print_test_header(f"TEST: {duration_minutes}-Minute Sustained Trace Correlation")

    # Configuration
    TRACES_COUNT = 10  # Multiple concurrent traces
    EVENTS_PER_SECOND = 20  # Per trace

    print(f"""
  Test Configuration:
    Duration: {duration_minutes} minutes
    Concurrent traces: {TRACES_COUNT}
    Events per trace: {EVENTS_PER_SECOND}/second
    Expected total: {TRACES_COUNT * EVENTS_PER_SECOND * 60 * duration_minutes:,} events
    """)

    test = TraceVerificationTest(duration_minutes=duration_minutes)
    start_time = time.time()

    try:
        # Create stop event
        stop_event = asyncio.Event()

        # Generate unique trace IDs
        trace_ids = [f"sustained_{i}_{int(time.time())}" for i in range(TRACES_COUNT)]

        print(f"  🚀 Starting {duration_minutes}-minute sustained trace load...")
        print(f"  Started at: {datetime.now().strftime('%H:%M:%S')}")
        print(f"  Trace IDs: {trace_ids[:3]}... (showing first 3)")

        # Start continuous senders for each trace
        sender_tasks = []
        for i, trace_id in enumerate(trace_ids):
            source = f"client_{i % 3}"  # Simulate 3 clients
            task = asyncio.create_task(
                test.continuous_trace_sender(trace_id, source, EVENTS_PER_SECOND, stop_event)
            )
            sender_tasks.append(task)

        # Run for specified duration with progress updates
        for minute in range(duration_minutes):
            await asyncio.sleep(60)
            elapsed = (minute + 1) * 60
            total_sent = sum(len(events) for events in test.sent_traces.values())
            rate = total_sent / elapsed if elapsed > 0 else 0

            # Check server health
            resources = server.get_resource_usage()
            cpu = resources.get('cpu_percent', 0)
            mem = resources.get('memory_mb', 0)

            print(f"  ⏱️  {minute + 1}min: {total_sent:,} events sent ({rate:.0f} evt/s) | "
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
        print(f"    Total sent: {total_sent_by_senders:,} events")
        print(f"    Duration: {actual_duration:.1f}s ({actual_duration/60:.1f} min)")
        print(f"    Average rate: {actual_rate:.1f} evt/s")

        # Wait for ingestion
        print(f"\n  ⏳ Waiting 10 seconds for trace ingestion...")
        await asyncio.sleep(10)

        # Verify EVERY trace
        print(f"\n  🔍 Verifying ALL {len(trace_ids)} traces...")

        verification_start = time.time()
        all_verifications = {}
        total_sent = 0
        total_found = 0

        for trace_id in trace_ids:
            verification = test.verify_trace(trace_id)
            all_verifications[trace_id] = verification
            total_sent += verification['sent']
            total_found += verification['found']

        verification_duration = time.time() - verification_start

        print(f"  ✅ Verification complete in {verification_duration:.1f}s")

        # Calculate statistics
        overall_success_rate = (total_found / total_sent * 100) if total_sent > 0 else 0

        # Print detailed results
        print(f"\n  📊 VERIFICATION RESULTS:")
        print(f"  {'='*70}")

        for i, (trace_id, v) in enumerate(all_verifications.items()):
            if i < 5 or v['success_rate'] < 95:  # Show first 5 and any failures
                print(f"  {trace_id[:30]:30} | Sent: {v['sent']:5} | Found: {v['found']:5} | "
                      f"Success: {v['success_rate']:6.2f}%")

        if len(all_verifications) > 5:
            print(f"  ... ({len(all_verifications) - 5} more traces)")

        print(f"  {'-'*70}")
        print(f"  {'TOTAL':30} | Sent: {total_sent:5} | Found: {total_found:5} | "
              f"Success: {overall_success_rate:6.2f}%")
        print(f"  {'='*70}")

        # Test timeline for one trace
        print(f"\n  📈 Testing timeline for sample trace...")
        sample_trace = trace_ids[0]
        timeline = test.query_timeline(sample_trace)

        if timeline:
            print(f"    Duration: {timeline.get('duration_ms', 0)}ms")
            print(f"    Sources: {timeline.get('sources', [])}")
            print(f"    Spans: {len(timeline.get('spans', []))}")

        # CRITICAL: Pass only if we found ≥99% of events
        success_threshold = 99.0
        passed = overall_success_rate >= success_threshold

        error_msg = ""
        if not passed:
            error_msg = (f"CRITICAL: Only {overall_success_rate:.2f}% of trace events verified. "
                        f"Missing {total_sent - total_found} events. System is NOT reliable!")

        metrics = {
            'total_sent': total_sent,
            'total_found': total_found,
            'total_missing': total_sent - total_found,
            'overall_success_rate': overall_success_rate,
            'num_traces': len(trace_ids),
            'test_duration_seconds': actual_duration,
            'average_throughput': actual_rate,
            'timeline_available': timeline is not None,
        }

        return TestResult(
            test_name=f"{duration_minutes}-Minute Sustained Trace Correlation",
            passed=passed,
            duration_seconds=time.time() - start_time,
            messages_sent=total_sent,
            messages_verified=total_found,
            error_message=error_msg,
            metrics=metrics
        )

    except Exception as e:
        import traceback
        error_msg = f"Test exception: {str(e)}\n{traceback.format_exc()}"
        print(f"\n  ❌ ERROR: {error_msg}")

        return TestResult(
            test_name=f"{duration_minutes}-Minute Sustained Trace Correlation",
            passed=False,
            duration_seconds=time.time() - start_time,
            messages_sent=0,
            messages_verified=0,
            error_message=error_msg,
            metrics={}
        )


async def main():
    """Run trace correlation tests"""
    server = ServerController()

    print("\n" + "=" * 80)
    print("  TRACE CORRELATION END-TO-END VERIFICATION TEST")
    print("  Proving the trace correlation system works 'over and over'")
    print("=" * 80)

    print("\n🚀 Starting server...")
    if not server.start_server(wait_time=8):
        print("❌ Failed to start server")
        return

    try:
        # Test 1: Basic correlation
        result1 = await test_trace_basic_correlation(server)

        print("\n" + "="*80)
        if result1.passed:
            print("  ✅ Basic Trace Correlation: PASSED")
        else:
            print(f"  ❌ Basic Trace Correlation: FAILED - {result1.error_message}")
        print("="*80)

        # Brief pause
        await asyncio.sleep(3)

        # Test 2: Sustained correlation (the definitive test)
        result2 = await test_sustained_trace_correlation(server, duration_minutes=3)

        # Print final verdict
        print("\n" + "=" * 80)
        if result2.passed:
            print("  ✅✅✅ SUSTAINED TRACE CORRELATION: PASSED ✅✅✅")
            print(f"  Successfully verified {result2.messages_verified:,} out of {result2.messages_sent:,} trace events")
            print(f"  Success rate: {result2.metrics.get('overall_success_rate', 0):.2f}%")
            print("  🎉 TRACE CORRELATION SYSTEM IS PROVEN TO WORK! 🎉")
            print("\n  You can now use this to debug ANY tightly-timed protocol:")
            print("    1. Instrument client and server with trace events")
            print("    2. Run your protocol")
            print("    3. Query the trace timeline via API")
            print("    4. Share the timeline with your coding assistant")
        else:
            print("  ❌❌❌ SUSTAINED TRACE CORRELATION: FAILED ❌❌❌")
            print(f"  {result2.error_message}")
            print("  ⚠️  TRACE SYSTEM IS NOT RELIABLE - DO NOT DEPLOY ⚠️")
        print("=" * 80)

    finally:
        print("\n🛑 Stopping server...")
        server.stop_server()


if __name__ == "__main__":
    asyncio.run(main())
