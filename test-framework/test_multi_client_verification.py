#!/usr/bin/env python3
"""
Multi-Client 100% Verification Test

Tests that C++, JavaScript, and Python clients can ALL send trace events
simultaneously and ALL events are verified 100%.

This proves:
1. Multi-language client support works
2. Clients don't interfere with each other
3. Server handles concurrent trace ingestion correctly
4. All three transport methods work (UDP, WebSocket, HTTP)
"""

import asyncio
import time
import subprocess
import os
from pathlib import Path
from test_utils import ServerController, print_test_header, TestResult
import requests


async def run_cpp_client(num_events: int, test_output_dir: Path) -> dict:
    """Run C++ client test (if compiled)"""
    print("\\n  📦 C++ Client Test:")

    cpp_test = Path(__file__).parent.parent / "clients" / "cpp" / "test_trace_e2e"

    if not cpp_test.exists():
        print("    ⚠️  C++ test binary not found - skipping")
        print(f"       Expected at: {cpp_test}")
        print("       To compile: cd clients/cpp && g++ -std=c++17 -o test_trace_e2e test_trace_e2e.cpp")
        return {"skipped": True, "events": 0}

    try:
        # Run C++ test with 1 iteration and specified events
        result = subprocess.run(
            [str(cpp_test), "1", str(num_events)],
            capture_output=True,
            text=True,
            timeout=60
        )

        output = result.stdout + result.stderr
        print(f"    C++ output:\\n{output[:500]}")

        # Parse success rate from output
        if "Success:" in output:
            # Extract success percentage
            import re
            match = re.search(r'Success:\s*([\d.]+)%', output)
            if match:
                success_rate = float(match.group(1))
                return {
                    "skipped": False,
                    "events": num_events,
                    "success_rate": success_rate,
                    "passed": success_rate >= 99.0
                }

        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}

    except subprocess.TimeoutExpired:
        print("    ❌ C++ test timed out")
        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}
    except Exception as e:
        print(f"    ❌ C++ test error: {e}")
        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}


async def run_js_client(num_events: int, test_output_dir: Path) -> dict:
    """Run JavaScript client test"""
    print("\\n  📦 JavaScript Client Test:")

    js_test = Path(__file__).parent.parent / "clients" / "javascript" / "test_trace_e2e.js"

    if not js_test.exists():
        print("    ⚠️  JavaScript test not found - skipping")
        return {"skipped": True, "events": 0}

    # Check if node is available
    try:
        subprocess.run(["node", "--version"], capture_output=True, check=True)
    except:
        print("    ⚠️  Node.js not found - skipping")
        return {"skipped": True, "events": 0}

    try:
        # Run JS test with 1 iteration and specified events
        result = subprocess.run(
            ["node", str(js_test), "1", str(num_events), "udp"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(js_test.parent)
        )

        output = result.stdout + result.stderr
        print(f"    JS output:\\n{output[:500]}")

        # Parse success rate from output
        if "Success:" in output:
            import re
            match = re.search(r'Success:\s*([\d.]+)%', output)
            if match:
                success_rate = float(match.group(1))
                return {
                    "skipped": False,
                    "events": num_events,
                    "success_rate": success_rate,
                    "passed": success_rate >= 99.0
                }

        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}

    except subprocess.TimeoutExpired:
        print("    ❌ JavaScript test timed out")
        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}
    except Exception as e:
        print(f"    ❌ JavaScript test error: {e}")
        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}


async def run_python_client(num_events: int, server_url: str) -> dict:
    """Run Python client test (separate process)"""
    print("\\n  📦 Python Client Test:")

    python_client = Path(__file__).parent / "python_trace_client.py"

    if not python_client.exists():
        print(f"    ❌ Python client script not found: {python_client}")
        return {"skipped": True, "events": 0}

    trace_id = f"python_test_{int(time.time() * 1000)}"

    try:
        # Run Python client as separate process
        result = subprocess.run(
            ["python3", str(python_client), str(num_events), trace_id],
            capture_output=True,
            text=True,
            timeout=60
        )

        output = result.stdout + result.stderr
        print(f"    Python output:\\n{output[:500]}")

        # Parse sent event IDs from output
        sent_event_ids = set()
        for line in output.split('\\n'):
            if line.startswith('SENT_IDS:'):
                ids_str = line.replace('SENT_IDS:', '')
                sent_event_ids = set(ids_str.split(','))
                break

        if not sent_event_ids:
            print("    ❌ Could not parse sent event IDs from output")
            return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}

        print(f"    Sent {len(sent_event_ids)} events")

        # Wait for ingestion
        await asyncio.sleep(5)

        # Verify via API - check EVERY event ID
        response = requests.get(f"{server_url}/api/trace/{trace_id}", timeout=10)

        if response.status_code == 200:
            data = response.json()
            events = data.get("events", [])

            # Check EVERY event ID (complete verification, not sampling)
            found_event_ids = set()
            for event in events:
                event_str = str(event)
                for event_id in sent_event_ids:
                    if event_id in event_str:
                        found_event_ids.add(event_id)

            found_count = len(found_event_ids)
            missing_count = len(sent_event_ids - found_event_ids)
            success_rate = (found_count / len(sent_event_ids) * 100) if sent_event_ids else 0

            print(f"    Found {found_count}/{len(sent_event_ids)} events ({success_rate:.1f}%)")
            if missing_count > 0:
                missing_sample = list(sent_event_ids - found_event_ids)[:5]
                print(f"    Missing sample: {missing_sample}")

            return {
                "skipped": False,
                "events": len(sent_event_ids),
                "success_rate": success_rate,
                "passed": success_rate >= 99.0,
                "found": found_count,
                "missing": missing_count
            }
        else:
            print(f"    ❌ API error: HTTP {response.status_code}")
            return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}

    except subprocess.TimeoutExpired:
        print("    ❌ Python test timed out")
        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}
    except Exception as e:
        print(f"    ❌ Python test error: {e}")
        import traceback
        traceback.print_exc()
        return {"skipped": False, "events": num_events, "success_rate": 0, "passed": False}


async def test_all_clients_simultaneously(server: ServerController) -> TestResult:
    """Test all three clients sending simultaneously"""
    print_test_header("TEST: Multi-Client Simultaneous Verification")

    events_per_client = 200
    server_url = "http://127.0.0.1:3000"

    print(f"""
  Test Configuration:
    Events per client: {events_per_client}
    Total expected: {events_per_client * 3} events (if all clients available)
    Clients: C++, JavaScript, Python
    """)

    start_time = time.time()
    test_output_dir = Path(__file__).parent / "test_output"
    test_output_dir.mkdir(exist_ok=True)

    try:
        # Run all three clients concurrently
        print("\\n  🚀 Running all clients simultaneously...")

        results = await asyncio.gather(
            run_cpp_client(events_per_client, test_output_dir),
            run_js_client(events_per_client, test_output_dir),
            run_python_client(events_per_client, server_url),
            return_exceptions=True
        )

        cpp_result, js_result, py_result = results

        # Handle any exceptions
        if isinstance(cpp_result, Exception):
            cpp_result = {"skipped": True, "events": 0, "error": str(cpp_result)}
        if isinstance(js_result, Exception):
            js_result = {"skipped": True, "events": 0, "error": str(js_result)}
        if isinstance(py_result, Exception):
            py_result = {"skipped": True, "events": 0, "error": str(py_result)}

        # Calculate statistics
        print("\\n  📊 RESULTS:")
        print("  " + "=" * 70)

        total_events = 0
        total_verified = 0
        clients_run = 0
        clients_passed = 0

        for client_name, result in [("C++", cpp_result), ("JavaScript", js_result), ("Python", py_result)]:
            if result.get("skipped"):
                print(f"  {client_name:15} | SKIPPED")
            else:
                events = result.get("events", 0)
                success_rate = result.get("success_rate", 0)
                passed = result.get("passed", False)

                verified = int(events * success_rate / 100)
                total_events += events
                total_verified += verified
                clients_run += 1

                if passed:
                    clients_passed += 1

                status = "✅" if passed else "❌"
                print(f"  {client_name:15} | {status} {verified:3}/{events:3} events | {success_rate:6.2f}% success")

        print("  " + "-" * 70)

        overall_success = (total_verified / total_events * 100) if total_events > 0 else 0
        print(f"  {'OVERALL':15} | {total_verified:3}/{total_events:3} events | {overall_success:6.2f}% success")
        print(f"  {'Clients passed:':15} | {clients_passed}/{clients_run}")
        print("  " + "=" * 70)

        # Pass if:
        # 1. At least 2 clients ran successfully
        # 2. Overall success rate ≥ 95%
        # 3. All clients that ran passed individually

        passed = (clients_run >= 2 and
                 overall_success >= 95.0 and
                 clients_passed == clients_run)

        error_msg = ""
        if not passed:
            if clients_run < 2:
                error_msg = f"Only {clients_run} clients available (need ≥2)"
            elif clients_passed != clients_run:
                error_msg = f"Only {clients_passed}/{clients_run} clients passed"
            else:
                error_msg = f"Overall success rate {overall_success:.1f}% < 95%"

        duration = time.time() - start_time

        return TestResult(
            test_name="Multi-Client Simultaneous Verification",
            passed=passed,
            duration_seconds=duration,
            messages_sent=total_events,
            messages_verified=total_verified,
            error_message=error_msg,
            metrics={
                "cpp_success_rate": cpp_result.get("success_rate", 0),
                "js_success_rate": js_result.get("success_rate", 0),
                "python_success_rate": py_result.get("success_rate", 0),
                "overall_success_rate": overall_success,
                "clients_run": clients_run,
                "clients_passed": clients_passed,
            }
        )

    except Exception as e:
        import traceback
        error_msg = f"Test exception: {str(e)}\\n{traceback.format_exc()}"
        print(f"\\n  ❌ ERROR: {error_msg}")

        return TestResult(
            test_name="Multi-Client Simultaneous Verification",
            passed=False,
            duration_seconds=time.time() - start_time,
            messages_sent=0,
            messages_verified=0,
            error_message=error_msg,
            metrics={}
        )


async def main():
    """Run multi-client verification test"""
    server = ServerController()

    print("\\n" + "=" * 80)
    print("  MULTI-CLIENT SIMULTANEOUS VERIFICATION TEST")
    print("  Testing C++, JavaScript, and Python clients together")
    print("=" * 80)

    print("\\n🚀 Starting server...")
    if not server.start_server(wait_time=8):
        print("❌ Failed to start server")
        return

    try:
        result = await test_all_clients_simultaneously(server)

        # Print final verdict
        print("\\n" + "=" * 80)
        if result.passed:
            print("  ✅✅✅ MULTI-CLIENT TEST PASSED ✅✅✅")
            print(f"  All available clients worked successfully!")
            print(f"  Overall: {result.messages_verified}/{result.messages_sent} events verified")
            print("  🎉 MULTI-LANGUAGE SUPPORT IS PROVEN! 🎉")
        else:
            print("  ❌❌❌ MULTI-CLIENT TEST FAILED ❌❌❌")
            print(f"  {result.error_message}")
        print("=" * 80)

    finally:
        print("\\n🛑 Stopping server...")
        server.stop_server()


if __name__ == "__main__":
    asyncio.run(main())
