#!/usr/bin/env python3
"""
Master Test Runner for Desklog High-Integrity Test Suite

Orchestrates all test tiers and generates comprehensive reports.
"""

import asyncio
import sys
import time
import json
from datetime import datetime
from typing import List

# Import test modules
from test_utils import TestResult, ServerController, save_results_json, print_test_result
from test_correctness import run_all_correctness_tests
from test_performance import run_all_performance_tests
from test_stress import run_all_stress_tests
from test_edge_cases import run_all_edge_case_tests


def print_banner():
    """Print test suite banner"""
    print("\n" + "=" * 80)
    print(" " * 20 + "DESKLOG HIGH-INTEGRITY TEST SUITE")
    print("=" * 80)
    print("\n  A comprehensive, multi-tier testing framework for the Desklog Server")
    print("\n  Test Tiers:")
    print("    🎯 Tier 1: Correctness - Message delivery, ordering, integrity")
    print("    ⚡ Tier 2: Performance - Throughput, latency, scalability")
    print("    💪 Tier 3: Stress - Sustained load, resource leaks, resilience")
    print("    🔥 Tier 4: Edge Cases - Error handling, malformed input, recovery")
    print("\n" + "=" * 80)


def print_tier_summary(tier_name: str, results: List[TestResult]):
    """Print summary for a test tier"""
    passed = sum(1 for r in results if r.passed)
    total = len(results)
    total_messages = sum(r.messages_sent for r in results)
    total_duration = sum(r.duration_seconds for r in results)

    print(f"\n{'='*80}")
    print(f"  {tier_name} - SUMMARY")
    print(f"{'='*80}")
    print(f"  Tests Passed: {passed}/{total} ({passed/total*100:.1f}%)")
    print(f"  Total Messages: {total_messages:,}")
    print(f"  Total Duration: {total_duration:.1f}s")
    print(f"{'='*80}\n")

    # Print individual results
    for result in results:
        status = "✅" if result.passed else "❌"
        print(f"  {status} {result.test_name:<45} {result.duration_seconds:>6.1f}s")

        if result.error_message:
            print(f"     └─ Error: {result.error_message}")

        # Print key metrics
        if result.metrics:
            key_metrics = []
            for key, value in result.metrics.items():
                if isinstance(value, float):
                    key_metrics.append(f"{key}: {value:.2f}")
                elif isinstance(value, int):
                    key_metrics.append(f"{key}: {value:,}")
                else:
                    key_metrics.append(f"{key}: {value}")

            if key_metrics and len(key_metrics) <= 3:
                print(f"     └─ {', '.join(key_metrics)}")


def generate_html_report(all_results: dict, output_path: str = "test_report.html"):
    """Generate HTML test report"""
    try:
        total_tests = sum(len(results) for results in all_results.values())
        total_passed = sum(sum(1 for r in results if r.passed) for results in all_results.values())
        overall_pass_rate = (total_passed / total_tests * 100) if total_tests > 0 else 0

        html = f"""<!DOCTYPE html>
<html>
<head>
    <title>Desklog Test Report - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
        .container {{ max-width: 1200px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; }}
        h1 {{ color: #333; border-bottom: 3px solid #4CAF50; padding-bottom: 10px; }}
        h2 {{ color: #555; margin-top: 30px; }}
        .summary {{ background: #e8f5e9; padding: 20px; border-radius: 5px; margin: 20px 0; }}
        .summary-stat {{ display: inline-block; margin: 10px 20px 10px 0; }}
        .summary-stat label {{ font-weight: bold; color: #555; }}
        .summary-stat value {{ font-size: 24px; color: #2e7d32; margin-left: 10px; }}
        table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        th {{ background: #4CAF50; color: white; padding: 12px; text-align: left; }}
        td {{ padding: 10px; border-bottom: 1px solid #ddd; }}
        tr:hover {{ background: #f5f5f5; }}
        .passed {{ color: #4CAF50; font-weight: bold; }}
        .failed {{ color: #f44336; font-weight: bold; }}
        .tier {{ background: #e3f2fd; padding: 15px; margin: 20px 0; border-left: 4px solid #2196F3; }}
        .metrics {{ color: #666; font-size: 0.9em; margin-top: 5px; }}
        .error {{ color: #f44336; font-style: italic; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>🧪 Desklog High-Integrity Test Report</h1>
        <p><strong>Generated:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>

        <div class="summary">
            <h2>Overall Summary</h2>
            <div class="summary-stat">
                <label>Total Tests:</label>
                <value>{total_tests}</value>
            </div>
            <div class="summary-stat">
                <label>Passed:</label>
                <value class="passed">{total_passed}</value>
            </div>
            <div class="summary-stat">
                <label>Failed:</label>
                <value class="failed">{total_tests - total_passed}</value>
            </div>
            <div class="summary-stat">
                <label>Pass Rate:</label>
                <value>{overall_pass_rate:.1f}%</value>
            </div>
        </div>
"""

        # Add each tier
        tier_names = {
            'correctness': '🎯 Tier 1: Correctness Tests',
            'performance': '⚡ Tier 2: Performance Tests',
            'stress': '💪 Tier 3: Stress & Resilience Tests',
            'edge_cases': '🔥 Tier 4: Edge Cases & Error Handling'
        }

        for tier_key, tier_title in tier_names.items():
            if tier_key not in all_results:
                continue

            results = all_results[tier_key]
            tier_passed = sum(1 for r in results if r.passed)
            tier_total = len(results)

            html += f"""
        <div class="tier">
            <h2>{tier_title}</h2>
            <p><strong>Passed:</strong> {tier_passed}/{tier_total} ({tier_passed/tier_total*100:.1f}%)</p>

            <table>
                <tr>
                    <th>Test Name</th>
                    <th>Status</th>
                    <th>Duration</th>
                    <th>Messages</th>
                    <th>Details</th>
                </tr>
"""

            for result in results:
                status_class = "passed" if result.passed else "failed"
                status_text = "✅ PASSED" if result.passed else "❌ FAILED"

                metrics_html = ""
                if result.metrics:
                    metrics_items = []
                    for key, value in list(result.metrics.items())[:3]:  # Show top 3 metrics
                        if isinstance(value, float):
                            metrics_items.append(f"{key}: {value:.2f}")
                        else:
                            metrics_items.append(f"{key}: {value}")
                    metrics_html = f'<div class="metrics">{", ".join(metrics_items)}</div>'

                error_html = ""
                if result.error_message:
                    error_html = f'<div class="error">Error: {result.error_message}</div>'

                html += f"""
                <tr>
                    <td>{result.test_name}</td>
                    <td class="{status_class}">{status_text}</td>
                    <td>{result.duration_seconds:.1f}s</td>
                    <td>{result.messages_sent:,}</td>
                    <td>{metrics_html}{error_html}</td>
                </tr>
"""

            html += """
            </table>
        </div>
"""

        html += """
    </div>
</body>
</html>
"""

        with open(output_path, 'w') as f:
            f.write(html)

        print(f"\n✅ HTML report saved to: {output_path}")

    except Exception as e:
        print(f"\n⚠️  Failed to generate HTML report: {e}")


async def run_complete_test_suite(
    skip_tiers: List[str] = None,
    quick_mode: bool = False
) -> dict:
    """
    Run the complete test suite

    Args:
        skip_tiers: List of tier names to skip (e.g., ['stress', 'edge_cases'])
        quick_mode: If True, runs shortened versions of long tests
    """
    skip_tiers = skip_tiers or []

    print_banner()

    # Check if Flask test framework is running
    print("\n🔍 Pre-flight checks...")
    try:
        import requests
        response = requests.get("http://127.0.0.1:5001/api/server/status", timeout=5)
        if response.status_code == 200:
            print("  ✅ Flask test framework is running")
        else:
            print("  ⚠️  Flask test framework not responding properly")
    except Exception:
        print("\n❌ Flask test framework not running!")
        print("   Please run: cd test-framework && python3 app.py")
        print("   Then run this test suite again.")
        return {}

    # Initialize server controller
    server = ServerController()

    # Start server
    print("\n🚀 Starting Desklog server...")
    if not server.start_server(wait_time=8):
        print("❌ Failed to start server. Aborting tests.")
        return {}

    all_results = {}
    start_time = time.time()

    try:
        # Tier 1: Correctness
        if 'correctness' not in skip_tiers:
            results = await run_all_correctness_tests(server)
            all_results['correctness'] = results
            print_tier_summary("TIER 1: CORRECTNESS", results)
            await asyncio.sleep(2)  # Brief pause between tiers

        # Tier 2: Performance
        if 'performance' not in skip_tiers:
            results = await run_all_performance_tests(server)
            all_results['performance'] = results
            print_tier_summary("TIER 2: PERFORMANCE", results)
            await asyncio.sleep(2)

        # Tier 3: Stress
        if 'stress' not in skip_tiers:
            if not quick_mode:
                results = await run_all_stress_tests(server)
                all_results['stress'] = results
                print_tier_summary("TIER 3: STRESS & RESILIENCE", results)
                await asyncio.sleep(2)
            else:
                print("\n⏭️  Skipping stress tests (quick mode)")

        # Tier 4: Edge Cases
        if 'edge_cases' not in skip_tiers:
            results = await run_all_edge_case_tests(server)
            all_results['edge_cases'] = results
            print_tier_summary("TIER 4: EDGE CASES", results)

    finally:
        # Stop server
        print("\n🛑 Stopping server...")
        status = server.get_server_status()
        if status.get('status') == 'running':
            server.stop_server()

    total_duration = time.time() - start_time

    # Print final summary
    print("\n" + "=" * 80)
    print(" " * 25 + "🏁 FINAL TEST SUMMARY")
    print("=" * 80)

    total_tests = sum(len(results) for results in all_results.values())
    total_passed = sum(sum(1 for r in results if r.passed) for results in all_results.values())
    total_failed = total_tests - total_passed
    total_messages = sum(sum(r.messages_sent for r in results) for results in all_results.values())

    print(f"\n  Total Tests:          {total_tests}")
    print(f"  Passed:               {total_passed} ✅")
    print(f"  Failed:               {total_failed} ❌")
    print(f"  Pass Rate:            {total_passed/total_tests*100:.1f}%" if total_tests > 0 else "N/A")
    print(f"  Total Messages Sent:  {total_messages:,}")
    print(f"  Total Duration:       {total_duration:.1f}s ({total_duration/60:.1f} minutes)")

    print("\n  Tier Breakdown:")
    for tier_name, results in all_results.items():
        tier_passed = sum(1 for r in results if r.passed)
        tier_total = len(results)
        tier_rate = tier_passed / tier_total * 100 if tier_total > 0 else 0
        status = "✅" if tier_rate == 100 else "⚠️" if tier_rate >= 80 else "❌"
        print(f"    {status} {tier_name.capitalize():<20} {tier_passed}/{tier_total} ({tier_rate:.0f}%)")

    print("\n" + "=" * 80)

    # Save results
    all_results_flat = []
    for tier_name, results in all_results.items():
        all_results_flat.extend(results)

    save_results_json(all_results_flat, "test_results.json")
    generate_html_report(all_results, "test_report.html")

    # Final verdict
    print("\n" + "=" * 80)
    if total_failed == 0:
        print(" " * 25 + "✅ ALL TESTS PASSED!")
        print(" " * 20 + "Server is READY for production")
    elif total_passed / total_tests >= 0.90:
        print(" " * 20 + "⚠️  MOST TESTS PASSED (≥90%)")
        print(" " * 15 + "Review failed tests before production")
    else:
        print(" " * 25 + "❌ TESTS FAILED")
        print(" " * 15 + "Significant issues found - DO NOT deploy")
    print("=" * 80 + "\n")

    return all_results


async def main():
    """Main entry point"""
    import argparse

    parser = argparse.ArgumentParser(
        description="Desklog High-Integrity Test Suite",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        '--skip',
        nargs='+',
        choices=['correctness', 'performance', 'stress', 'edge_cases'],
        help='Skip specific test tiers'
    )

    parser.add_argument(
        '--quick',
        action='store_true',
        help='Run in quick mode (skip long-running tests)'
    )

    args = parser.parse_args()

    results = await run_complete_test_suite(
        skip_tiers=args.skip or [],
        quick_mode=args.quick
    )

    # Exit with appropriate code
    if not results:
        sys.exit(2)  # Setup error

    total_tests = sum(len(r) for r in results.values())
    total_passed = sum(sum(1 for t in r if t.passed) for r in results.values())

    if total_passed == total_tests:
        sys.exit(0)  # All passed
    elif total_passed / total_tests >= 0.80:
        sys.exit(1)  # Some failures but mostly working
    else:
        sys.exit(2)  # Significant failures


if __name__ == "__main__":
    asyncio.run(main())
