#!/usr/bin/env python3
"""
End-to-end test that sends numbered messages to all servers
and verifies they are properly stored in the database.
"""

import asyncio
import websockets
import requests
import socket
import sqlite3
import time
import json
import sys
from datetime import datetime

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
        else:
            print(f"✗ Failed to stop server: {response.text}")
            return False
    except Exception as e:
        print(f"✗ Error stopping server: {e}")
        return False

def send_http_messages(base_url, count=10):
    """Send numbered messages via HTTP POST"""
    print(f"\n📡 Sending {count} HTTP messages...")
    sent = []

    for i in range(1, count + 1):
        message = f"HTTP_MESSAGE_{i:03d}"
        try:
            # Try to send as JSON body (if server accepts POST)
            response = requests.post(
                f"{base_url}/log",
                json={"message": message, "id": i},
                timeout=2
            )
            if response.status_code in [200, 201, 204]:
                sent.append(message)
                print(f"  ✓ Sent: {message}")
            else:
                # Fallback to GET with query params
                response = requests.get(
                    f"{base_url}/status",
                    params={"message": message}
                )
                if response.status_code == 200:
                    sent.append(message)
                    print(f"  ✓ Sent via GET: {message}")
        except Exception as e:
            print(f"  ⚠ HTTP message {i} failed: {e}")

    print(f"HTTP: Sent {len(sent)}/{count} messages")
    return sent

async def send_websocket_messages(ws_url, count=10):
    """Send numbered messages via WebSocket"""
    print(f"\n📡 Sending {count} WebSocket messages...")
    sent = []

    try:
        async with websockets.connect(ws_url) as websocket:
            for i in range(1, count + 1):
                message = f"WS_MESSAGE_{i:03d}"
                await websocket.send(message)
                sent.append(message)
                print(f"  ✓ Sent: {message}")
                await asyncio.sleep(0.1)  # Small delay between messages
    except Exception as e:
        print(f"  ✗ WebSocket error: {e}")

    print(f"WebSocket: Sent {len(sent)}/{count} messages")
    return sent

def send_udp_messages(host, port, count=10):
    """Send numbered messages via UDP"""
    print(f"\n📡 Sending {count} UDP messages...")
    sent = []

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    for i in range(1, count + 1):
        message = f"UDP_MESSAGE_{i:03d}"
        try:
            sock.sendto(message.encode(), (host, port))
            sent.append(message)
            print(f"  ✓ Sent: {message}")
            time.sleep(0.05)  # Small delay between messages
        except Exception as e:
            print(f"  ⚠ UDP message {i} failed: {e}")

    sock.close()
    print(f"UDP: Sent {len(sent)}/{count} messages")
    return sent

def verify_messages_in_database(expected_messages):
    """Query the SQLite database to verify messages were logged"""
    print("\n🔍 Verifying messages in database...")

    db_path = "test-framework/test_framework_logs.db"

    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # Get recent logs (last 5 minutes)
        query = """
        SELECT datetime, log_content, log_level, stream
        FROM server_logs
        WHERE datetime >= datetime('now', '-5 minutes')
        ORDER BY id DESC
        LIMIT 1000
        """

        cursor.execute(query)
        logs = cursor.fetchall()

        print(f"  Found {len(logs)} recent log entries")

        # Check for each expected message in the logs
        found_messages = {}
        for protocol in ["HTTP", "WS", "UDP"]:
            found_messages[protocol] = []

        for log_entry in logs:
            log_content = log_entry[1]

            # Check each expected message
            for msg in expected_messages:
                if msg in log_content:
                    protocol = msg.split("_")[0]
                    if msg not in found_messages[protocol]:
                        found_messages[protocol].append(msg)

        # Report results
        print("\n📊 Verification Results:")
        total_expected = len(expected_messages)
        total_found = sum(len(msgs) for msgs in found_messages.values())

        for protocol in ["HTTP", "WS", "UDP"]:
            protocol_msgs = [m for m in expected_messages if m.startswith(protocol)]
            found = found_messages[protocol]
            print(f"  {protocol}: {len(found)}/{len(protocol_msgs)} messages found")

            # Show missing messages
            missing = set(protocol_msgs) - set(found)
            if missing:
                print(f"    Missing: {sorted(missing)[:5]}...")

        print(f"\n  Total: {total_found}/{total_expected} messages verified")

        # Check message ordering
        print("\n📐 Message Ordering:")
        for protocol in ["HTTP", "WS", "UDP"]:
            if found_messages[protocol]:
                # Extract message numbers
                numbers = []
                for msg in found_messages[protocol]:
                    try:
                        num = int(msg.split("_")[-1])
                        numbers.append(num)
                    except:
                        pass

                if numbers:
                    is_ordered = all(numbers[i] <= numbers[i+1] for i in range(len(numbers)-1))
                    status = "✓ Correct order" if is_ordered else "✗ Out of order"
                    print(f"  {protocol}: {status} (found sequence: {numbers[:10]}...)")

        conn.close()

        # Return success if we found at least 50% of messages
        success_rate = (total_found / total_expected) * 100 if total_expected > 0 else 0
        return success_rate >= 50

    except Exception as e:
        print(f"  ✗ Database error: {e}")
        return False

async def run_e2e_test():
    """Run the complete end-to-end test"""
    print("=" * 60)
    print("🧪 DESKLOG END-TO-END TEST - NUMBERED MESSAGES")
    print("=" * 60)

    # Configuration
    messages_per_protocol = 10

    # Start server
    print("\n1️⃣  Starting Desklog server...")
    pid = start_server()
    if not pid:
        print("❌ Failed to start server. Is Flask framework running?")
        return False

    # Wait for server to initialize
    print("   Waiting for server initialization...")
    await asyncio.sleep(5)

    # Verify server is actually running
    try:
        response = requests.get("http://127.0.0.1:3000/status", timeout=2)
        if response.status_code == 200:
            print("   ✓ Server is responding")
    except:
        print("   ⚠ Server may not be fully initialized yet")
        await asyncio.sleep(3)

    all_messages = []

    try:
        # Send HTTP messages
        http_messages = send_http_messages("http://127.0.0.1:3000", messages_per_protocol)
        all_messages.extend(http_messages)

        # Send WebSocket messages
        ws_messages = await send_websocket_messages("ws://127.0.0.1:3000/ws", messages_per_protocol)
        all_messages.extend(ws_messages)

        # Send UDP messages
        udp_messages = send_udp_messages("127.0.0.1", 3001, messages_per_protocol)
        all_messages.extend(udp_messages)

        # Wait for log ingestion
        print("\n⏳ Waiting for log ingestion (5 seconds)...")
        await asyncio.sleep(5)

        # Verify messages in database
        success = verify_messages_in_database(all_messages)

        # Print summary
        print("\n" + "=" * 60)
        if success:
            print("✅ END-TO-END TEST PASSED")
        else:
            print("❌ END-TO-END TEST FAILED")
        print("=" * 60)

        return success

    finally:
        # Stop server
        print("\n2️⃣  Stopping server...")
        stop_server()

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

    # Run the test
    result = asyncio.run(run_e2e_test())
    sys.exit(0 if result else 1)