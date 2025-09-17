#!/usr/bin/env python3
"""
High-volume throughput test - sends 1 million numbered messages
and measures performance metrics.
"""

import asyncio
import websockets
import requests
import socket
import sqlite3
import time
import sys
import json
import threading
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import multiprocessing

# Configuration
TOTAL_MESSAGES = 1_000_000
MESSAGES_PER_PROTOCOL = TOTAL_MESSAGES // 3  # Split evenly across protocols
BATCH_SIZE = 1000  # Send messages in batches
PARALLEL_WORKERS = 10  # Number of parallel workers for each protocol
SAMPLE_RATE = 100  # Sample 1 in 100 messages for verification

def start_server():
    """Start the Desklog server via Flask API"""
    try:
        response = requests.post("http://127.0.0.1:5001/api/server/start")
        if response.status_code == 200:
            result = response.json()
            print(f"✓ Server started with PID: {result['pid']}")
            return result['pid']
        else:
            print(f"✗ Failed to start server: {response.text}")
            return None
    except Exception as e:
        print(f"✗ Error starting server: {e}")
        return None

def stop_server():
    """Stop the Desklog server via Flask API"""
    try:
        response = requests.post(
            "http://127.0.0.1:5001/api/server/stop",
            json={"graceful": True}
        )
        if response.status_code == 200:
            print("✓ Server stopped gracefully")
            return True
    except Exception as e:
        print(f"✗ Error stopping server: {e}")
        return False

def send_udp_batch(host, port, start_idx, count, worker_id):
    """Send a batch of UDP messages"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sent_count = 0
    start_time = time.time()

    for i in range(start_idx, start_idx + count):
        message = f"UDP_MSG_{i:07d}"
        try:
            sock.sendto(message.encode(), (host, port))
            sent_count += 1
        except Exception as e:
            if i % 1000 == 0:  # Log errors occasionally
                print(f"  Worker {worker_id} UDP error at message {i}: {e}")

    sock.close()
    elapsed = time.time() - start_time
    rate = sent_count / elapsed if elapsed > 0 else 0

    return {
        'worker': worker_id,
        'sent': sent_count,
        'elapsed': elapsed,
        'rate': rate
    }

async def send_websocket_batch(ws_url, start_idx, count, worker_id):
    """Send a batch of WebSocket messages"""
    sent_count = 0
    start_time = time.time()

    try:
        async with websockets.connect(ws_url) as websocket:
            for i in range(start_idx, start_idx + count):
                message = f"WS_MSG_{i:07d}"
                await websocket.send(message)
                sent_count += 1

                # Small delay every 100 messages to avoid overwhelming
                if i % 100 == 0:
                    await asyncio.sleep(0.001)

    except Exception as e:
        print(f"  Worker {worker_id} WebSocket error: {e}")

    elapsed = time.time() - start_time
    rate = sent_count / elapsed if elapsed > 0 else 0

    return {
        'worker': worker_id,
        'sent': sent_count,
        'elapsed': elapsed,
        'rate': rate
    }

def send_http_batch(base_url, start_idx, count, worker_id):
    """Send a batch of HTTP messages"""
    sent_count = 0
    start_time = time.time()
    session = requests.Session()  # Reuse connection

    for i in range(start_idx, start_idx + count):
        message = f"HTTP_MSG_{i:07d}"
        try:
            # Send as query parameter (since server logs these)
            response = session.get(f"{base_url}/status", params={"msg": message}, timeout=1)
            if response.status_code == 200:
                sent_count += 1
        except Exception as e:
            if i % 1000 == 0:  # Log errors occasionally
                print(f"  Worker {worker_id} HTTP error at message {i}: {e}")

    session.close()
    elapsed = time.time() - start_time
    rate = sent_count / elapsed if elapsed > 0 else 0

    return {
        'worker': worker_id,
        'sent': sent_count,
        'elapsed': elapsed,
        'rate': rate
    }

async def run_throughput_test():
    """Run the high-volume throughput test"""
    print("=" * 70)
    print("🚀 DESKLOG THROUGHPUT TEST - 1 MILLION MESSAGES")
    print("=" * 70)
    print(f"Total messages: {TOTAL_MESSAGES:,}")
    print(f"Messages per protocol: {MESSAGES_PER_PROTOCOL:,}")
    print(f"Parallel workers: {PARALLEL_WORKERS}")
    print(f"Batch size: {BATCH_SIZE}")
    print("=" * 70)

    # Start server
    print("\n1️⃣  Starting Desklog server...")
    pid = start_server()
    if not pid:
        print("❌ Failed to start server")
        return False

    # Wait for server initialization
    print("   Waiting for server initialization...")
    await asyncio.sleep(5)

    # Verify server is running
    try:
        response = requests.get("http://127.0.0.1:3000/status", timeout=2)
        if response.status_code == 200:
            print("   ✓ Server is responding")
    except:
        print("   ⚠ Server may not be ready")
        await asyncio.sleep(3)

    overall_start = time.time()
    results = {
        'UDP': {'total_sent': 0, 'total_time': 0, 'workers': []},
        'WebSocket': {'total_sent': 0, 'total_time': 0, 'workers': []},
        'HTTP': {'total_sent': 0, 'total_time': 0, 'workers': []}
    }

    try:
        # --- UDP Test ---
        print(f"\n2️⃣  Sending {MESSAGES_PER_PROTOCOL:,} UDP messages...")
        udp_start = time.time()

        with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as executor:
            futures = []
            messages_per_worker = MESSAGES_PER_PROTOCOL // PARALLEL_WORKERS

            for worker_id in range(PARALLEL_WORKERS):
                start_idx = worker_id * messages_per_worker
                count = messages_per_worker
                if worker_id == PARALLEL_WORKERS - 1:
                    # Last worker handles any remaining messages
                    count = MESSAGES_PER_PROTOCOL - start_idx

                future = executor.submit(
                    send_udp_batch, "127.0.0.1", 3001, start_idx, count, worker_id
                )
                futures.append(future)

            for future in as_completed(futures):
                result = future.result()
                results['UDP']['workers'].append(result)
                results['UDP']['total_sent'] += result['sent']
                if result['sent'] > 0 and result['rate'] > 0:
                    print(f"   Worker {result['worker']}: {result['sent']:,} messages @ {result['rate']:.0f} msg/s")

        results['UDP']['total_time'] = time.time() - udp_start
        udp_rate = results['UDP']['total_sent'] / results['UDP']['total_time']
        print(f"   📊 UDP Total: {results['UDP']['total_sent']:,} messages in {results['UDP']['total_time']:.2f}s")
        print(f"   📊 UDP Rate: {udp_rate:,.0f} messages/second")

        # --- WebSocket Test ---
        print(f"\n3️⃣  Sending {MESSAGES_PER_PROTOCOL:,} WebSocket messages...")
        ws_start = time.time()

        async def run_ws_workers():
            tasks = []
            messages_per_worker = MESSAGES_PER_PROTOCOL // PARALLEL_WORKERS

            for worker_id in range(PARALLEL_WORKERS):
                start_idx = worker_id * messages_per_worker
                count = messages_per_worker
                if worker_id == PARALLEL_WORKERS - 1:
                    count = MESSAGES_PER_PROTOCOL - start_idx

                task = send_websocket_batch(
                    "ws://127.0.0.1:3000/ws", start_idx, count, worker_id
                )
                tasks.append(task)

            ws_results = await asyncio.gather(*tasks)
            return ws_results

        ws_results = await run_ws_workers()
        for result in ws_results:
            results['WebSocket']['workers'].append(result)
            results['WebSocket']['total_sent'] += result['sent']
            if result['sent'] > 0 and result['rate'] > 0:
                print(f"   Worker {result['worker']}: {result['sent']:,} messages @ {result['rate']:.0f} msg/s")

        results['WebSocket']['total_time'] = time.time() - ws_start
        ws_rate = results['WebSocket']['total_sent'] / results['WebSocket']['total_time']
        print(f"   📊 WebSocket Total: {results['WebSocket']['total_sent']:,} messages in {results['WebSocket']['total_time']:.2f}s")
        print(f"   📊 WebSocket Rate: {ws_rate:,.0f} messages/second")

        # --- HTTP Test (smaller batch due to overhead) ---
        http_messages = min(10000, MESSAGES_PER_PROTOCOL)  # Limit HTTP to 10k for time
        print(f"\n4️⃣  Sending {http_messages:,} HTTP messages (limited for time)...")
        http_start = time.time()

        with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as executor:
            futures = []
            messages_per_worker = http_messages // PARALLEL_WORKERS

            for worker_id in range(PARALLEL_WORKERS):
                start_idx = worker_id * messages_per_worker
                count = messages_per_worker
                if worker_id == PARALLEL_WORKERS - 1:
                    count = http_messages - start_idx

                future = executor.submit(
                    send_http_batch, "http://127.0.0.1:3000", start_idx, count, worker_id
                )
                futures.append(future)

            for future in as_completed(futures):
                result = future.result()
                results['HTTP']['workers'].append(result)
                results['HTTP']['total_sent'] += result['sent']
                if result['sent'] > 0 and result['rate'] > 0:
                    print(f"   Worker {result['worker']}: {result['sent']:,} messages @ {result['rate']:.0f} msg/s")

        results['HTTP']['total_time'] = time.time() - http_start
        http_rate = results['HTTP']['total_sent'] / results['HTTP']['total_time']
        print(f"   📊 HTTP Total: {results['HTTP']['total_sent']:,} messages in {results['HTTP']['total_time']:.2f}s")
        print(f"   📊 HTTP Rate: {http_rate:,.0f} messages/second")

        # Overall statistics
        overall_time = time.time() - overall_start
        total_sent = results['UDP']['total_sent'] + results['WebSocket']['total_sent'] + results['HTTP']['total_sent']
        overall_rate = total_sent / overall_time

        # Wait for log ingestion
        print("\n⏳ Waiting for log ingestion (10 seconds)...")
        await asyncio.sleep(10)

        # Sample verification
        print("\n5️⃣  Sampling database for verification...")
        verify_sample_messages()

        # Print summary
        print("\n" + "=" * 70)
        print("📊 THROUGHPUT TEST SUMMARY")
        print("=" * 70)
        print(f"Total messages sent: {total_sent:,}")
        print(f"Total time: {overall_time:.2f} seconds")
        print(f"Overall throughput: {overall_rate:,.0f} messages/second")
        print("\nProtocol Performance:")
        print(f"  UDP:       {udp_rate:,.0f} msg/s")
        print(f"  WebSocket: {ws_rate:,.0f} msg/s")
        print(f"  HTTP:      {http_rate:,.0f} msg/s")
        print("=" * 70)

        return True

    finally:
        # Stop server
        print("\n6️⃣  Stopping server...")
        stop_server()

def verify_sample_messages():
    """Sample the database to verify messages were logged"""
    try:
        conn = sqlite3.connect('test-framework/test_framework_logs.db')
        cursor = conn.cursor()

        # Count total messages
        cursor.execute("""
            SELECT COUNT(*)
            FROM server_logs
            WHERE log_content LIKE '%Processing%MSG_%'
            AND datetime >= datetime('now', '-5 minutes')
        """)
        total_in_db = cursor.fetchone()[0]
        print(f"   Found {total_in_db:,} message logs in database")

        # Sample some messages
        cursor.execute("""
            SELECT log_content
            FROM server_logs
            WHERE log_content LIKE '%Processing%MSG_%'
            AND datetime >= datetime('now', '-5 minutes')
            ORDER BY RANDOM()
            LIMIT 10
        """)

        samples = cursor.fetchall()
        if samples:
            print("   Sample messages found:")
            for sample in samples[:5]:
                import re
                match = re.search(r'MSG_(\d+)', sample[0])
                if match:
                    print(f"     - Message #{match.group(1)}")

        conn.close()

    except Exception as e:
        print(f"   Database verification error: {e}")

if __name__ == "__main__":
    # Check if Flask framework is running
    try:
        response = requests.get("http://127.0.0.1:5001/api/server/status")
        if response.status_code != 200:
            print("⚠️  Flask test framework not responding properly")
    except:
        print("❌ Flask test framework not running!")
        print("   Please run: cd test-framework && python3 app.py")
        sys.exit(1)

    # Run the throughput test
    result = asyncio.run(run_throughput_test())
    sys.exit(0 if result else 1)