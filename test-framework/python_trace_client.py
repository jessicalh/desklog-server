#!/usr/bin/env python3
"""
Standalone Python Trace Client for Multi-Client Testing

This runs as a separate process to test multi-client scenarios.
"""

import json
import socket
import time
import random
import sys


def send_trace_events(num_events, trace_id, server_host="127.0.0.1", server_port=3001):
    """Send trace events and return list of event IDs sent"""
    sent_event_ids = []

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    for i in range(num_events):
        event_id = f"python_event_{i}_{int(time.time() * 1000000)}"
        sent_event_ids.append(event_id)

        event = {
            "trace_id": trace_id,
            "span_id": f"{random.randint(0, 2**64-1):016x}",
            "timestamp_ms": int(time.time() * 1000),
            "source": "python_client",
            "component": "test_harness",
            "event": f"event_{i}",
            "level": "info",
            "data": {
                "event_id": event_id,
                "sequence": i
            }
        }

        sock.sendto(json.dumps(event).encode(), (server_host, server_port))

        # Small delay to simulate realistic timing
        if i % 10 == 0:
            time.sleep(0.001)

    sock.close()

    # Print event IDs to stdout for verification
    print(f"SENT_COUNT:{num_events}")
    print(f"SENT_IDS:{','.join(sent_event_ids)}")

    return sent_event_ids


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python_trace_client.py <num_events> <trace_id>")
        sys.exit(1)

    num_events = int(sys.argv[1])
    trace_id = sys.argv[2]

    print(f"Python client sending {num_events} events to trace {trace_id}")

    send_trace_events(num_events, trace_id)

    print("Python client done")
