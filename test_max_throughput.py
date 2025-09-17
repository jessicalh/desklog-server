#!/usr/bin/env python3
"""
Maximum throughput test - Send messages as fast as possible
without logging overhead to test true buffering capability.
"""

import asyncio
import websockets
import socket
import time
import sys
from concurrent.futures import ThreadPoolExecutor

async def blast_websocket(total_messages=1_000_000):
    """Send messages as fast as possible via WebSocket"""
    print(f"🚀 Sending {total_messages:,} WebSocket messages at maximum speed...")

    start_time = time.time()
    sent = 0

    try:
        async with websockets.connect("ws://127.0.0.1:3000/ws") as websocket:
            # Send messages in chunks without any delay
            for i in range(total_messages):
                msg = f"WS_{i:08d}"
                await websocket.send(msg)
                sent += 1

                # Progress update every 100k messages
                if sent % 100_000 == 0:
                    elapsed = time.time() - start_time
                    rate = sent / elapsed if elapsed > 0 else 0
                    print(f"   Sent {sent:,} messages @ {rate:,.0f} msg/s")

    except Exception as e:
        print(f"   WebSocket error: {e}")

    elapsed = time.time() - start_time
    rate = sent / elapsed if elapsed > 0 else 0

    print(f"✅ WebSocket: {sent:,} messages in {elapsed:.2f}s = {rate:,.0f} msg/s")
    return sent, elapsed

def blast_udp(total_messages=1_000_000):
    """Send messages as fast as possible via UDP"""
    print(f"🚀 Sending {total_messages:,} UDP messages at maximum speed...")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    start_time = time.time()
    sent = 0

    try:
        for i in range(total_messages):
            msg = f"UDP_{i:08d}".encode()
            sock.sendto(msg, ("127.0.0.1", 3001))
            sent += 1

            # Progress update every 100k messages
            if sent % 100_000 == 0:
                elapsed = time.time() - start_time
                rate = sent / elapsed if elapsed > 0 else 0
                print(f"   Sent {sent:,} messages @ {rate:,.0f} msg/s")

    except Exception as e:
        print(f"   UDP error: {e}")

    sock.close()
    elapsed = time.time() - start_time
    rate = sent / elapsed if elapsed > 0 else 0

    print(f"✅ UDP: {sent:,} messages in {elapsed:.2f}s = {rate:,.0f} msg/s")
    return sent, elapsed

def blast_udp_multithread(total_messages=1_000_000, workers=10):
    """Send UDP messages using multiple threads"""
    print(f"🚀 Sending {total_messages:,} UDP messages with {workers} threads...")

    def worker(start_idx, count):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for i in range(start_idx, start_idx + count):
            msg = f"UDP_{i:08d}".encode()
            sock.sendto(msg, ("127.0.0.1", 3001))
        sock.close()
        return count

    start_time = time.time()
    messages_per_worker = total_messages // workers

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = []
        for w in range(workers):
            start_idx = w * messages_per_worker
            count = messages_per_worker
            if w == workers - 1:
                count = total_messages - start_idx
            futures.append(executor.submit(worker, start_idx, count))

        total_sent = sum(f.result() for f in futures)

    elapsed = time.time() - start_time
    rate = total_sent / elapsed if elapsed > 0 else 0

    print(f"✅ UDP Multithread: {total_sent:,} messages in {elapsed:.2f}s = {rate:,.0f} msg/s")
    return total_sent, elapsed

async def main():
    print("=" * 70)
    print("🏎️  MAXIMUM THROUGHPUT TEST - NO LOGGING OVERHEAD")
    print("=" * 70)
    print("Server should be running with RUST_LOG=warn or lower")
    print("=" * 70)

    # Test server is running
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    result = sock.connect_ex(('127.0.0.1', 3000))
    sock.close()
    if result != 0:
        print("❌ Server not running on port 3000")
        return False

    print("✅ Server is running\n")

    # Test different protocols
    results = {}

    # WebSocket test
    ws_sent, ws_time = await blast_websocket(1_000_000)
    results['WebSocket'] = (ws_sent, ws_time)
    print()

    # UDP single thread test
    udp_sent, udp_time = blast_udp(1_000_000)
    results['UDP Single'] = (udp_sent, udp_time)
    print()

    # UDP multi-thread test
    udp_mt_sent, udp_mt_time = blast_udp_multithread(1_000_000, 10)
    results['UDP Multi'] = (udp_mt_sent, udp_mt_time)

    # Summary
    print("\n" + "=" * 70)
    print("📊 THROUGHPUT SUMMARY")
    print("=" * 70)

    for protocol, (sent, elapsed) in results.items():
        if elapsed > 0:
            rate = sent / elapsed
            print(f"{protocol:15} {rate:>12,.0f} msg/s   ({sent:,} in {elapsed:.2f}s)")

    # Calculate total
    total_sent = sum(s for s, _ in results.values())
    total_time = sum(t for _, t in results.values())

    print("-" * 70)
    print(f"{'TOTAL':15} {total_sent:>12,} messages processed")
    print("=" * 70)

    # Check if server is still responsive
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    result = sock.connect_ex(('127.0.0.1', 3000))
    sock.close()
    if result == 0:
        print("✅ Server still responsive after load test")
    else:
        print("⚠️  Server may have issues after load test")

    return True

if __name__ == "__main__":
    result = asyncio.run(main())
    sys.exit(0 if result else 1)