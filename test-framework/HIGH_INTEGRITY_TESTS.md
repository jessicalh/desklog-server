# Desklog High-Integrity Test Framework

A comprehensive, multi-tier testing framework designed to thoroughly validate the Desklog server before production deployment.

## Overview

This test framework provides **four tiers** of testing to ensure the Desklog server meets production-grade quality standards:

### 🎯 Tier 1: Correctness Tests
- **Message Delivery**: Validates all messages are received across HTTP, WebSocket, and UDP
- **Ordering**: Ensures messages maintain proper sequence within each protocol
- **Integrity**: Verifies message content is not corrupted using checksums
- **No Duplicates**: Confirms each message is processed exactly once

### ⚡ Tier 2: Performance Tests
- **Throughput Per Protocol**: Measures messages/second for each transport
- **Latency Percentiles**: Measures p50, p90, p95, p99 latency
- **Concurrent Protocol Load**: Tests all protocols running simultaneously
- **Connection Scaling**: Validates handling of multiple concurrent connections

### 💪 Tier 3: Stress & Resilience Tests
- **Sustained Load**: Continuous message sending over 60+ seconds with leak detection
- **Connection Churn**: Rapid connect/disconnect cycles
- **Memory Leak Detection**: Monitors memory usage patterns over multiple iterations
- **Graceful Degradation**: Server behavior under extreme overload

### 🔥 Tier 4: Edge Cases & Error Handling
- **Malformed Messages**: Null bytes, invalid UTF-8, malformed JSON
- **Oversized Messages**: Messages exceeding configured limits
- **WebSocket Reconnection**: Connection resilience
- **Shutdown Under Load**: Graceful shutdown while processing messages
- **Rapid HTTP Requests**: Burst request handling

## Quick Start

### Prerequisites

1. **Flask test framework must be running:**
   ```bash
   cd test-framework
   python3 app.py
   ```

2. **Required Python packages:**
   ```bash
   pip install -r requirements.txt
   ```

### Running Tests

**Run complete test suite:**
```bash
cd test-framework
python3 run_all_tests.py
```

**Quick mode (skip long-running tests):**
```bash
python3 run_all_tests.py --quick
```

**Skip specific tiers:**
```bash
python3 run_all_tests.py --skip stress edge_cases
```

**Run individual test tiers:**
```bash
python3 test_correctness.py
python3 test_performance.py
python3 test_stress.py
python3 test_edge_cases.py
```

## Test Results

After running tests, you'll find:

- **test_results.json** - Machine-readable JSON results
- **test_report.html** - Beautiful HTML report (open in browser)
- **Console output** - Real-time test progress and summary

## Architecture

### Test Utilities (`test_utils.py`)
- `TestMessage`: Structured message with integrity checking
- `ServerController`: Server lifecycle management
- `MessageSender`: Protocol-specific message sending
- `DatabaseVerifier`: SQLite-based message verification
- `LatencyMeasurer`: Latency measurement tools

### Test Modules
Each tier is self-contained and can run independently:
- `test_correctness.py` - Tier 1 tests
- `test_performance.py` - Tier 2 tests
- `test_stress.py` - Tier 3 tests
- `test_edge_cases.py` - Tier 4 tests

### Master Runner (`run_all_tests.py`)
Orchestrates all tiers, generates reports, and provides final verdict.

## Success Criteria

### Production Ready ✅
- **100% pass rate** across all tiers
- No memory leaks detected
- Throughput meets benchmarks
- Graceful handling of all edge cases

### Needs Review ⚠️
- **90-99% pass rate**
- Review failed tests before deployment
- May be acceptable depending on failed test types

### Not Ready ❌
- **< 90% pass rate**
- Memory leaks detected
- Poor performance metrics
- Server crashes or hangs

## Performance Benchmarks

Expected minimum performance (local testing):

| Metric | Minimum | Target |
|--------|---------|--------|
| UDP Throughput | 10,000 msg/s | 100,000+ msg/s |
| WebSocket Throughput | 5,000 msg/s | 50,000+ msg/s |
| HTTP Throughput | 500 msg/s | 2,000+ msg/s |
| p99 Latency | < 100ms | < 10ms |
| Memory Growth | < 20% | < 5% |
| Connection Success Rate | > 90% | > 99% |

## Troubleshooting

**"Flask test framework not running"**
- Start Flask: `cd test-framework && python3 app.py`

**"Server failed to start"**
- Check port 3000 and 3001 are available
- Ensure `cargo build --release` succeeds
- Check logs in `test-framework/test_framework_logs.db`

**High failure rate**
- Ensure your machine has sufficient resources (CPU, memory)
- Close other applications that may be using network resources
- Try `--quick` mode first

**Database verification failures**
- Log ingestion may need more time
- Increase wait times in `DatabaseVerifier.wait_for_ingestion()`
- Check SQLite database is not locked

## Extending Tests

To add new tests:

1. Add test function to appropriate tier module
2. Follow the pattern: `async def test_your_feature(server: ServerController) -> TestResult`
3. Add to `run_all_*_tests()` function in the module
4. Run and verify

Example:
```python
async def test_your_feature(server: ServerController) -> TestResult:
    print_test_header("TEST: Your Feature")

    start_time = time.time()
    # ... your test logic ...

    return TestResult(
        test_name="Your Feature",
        passed=True,
        duration_seconds=time.time() - start_time,
        messages_sent=100,
        messages_verified=100,
        metrics={"custom_metric": 42}
    )
```

## Contributing

When adding tests:
- Use `TestMessage` for structured messages
- Always clean up resources in `finally` blocks
- Include meaningful metrics in `TestResult`
- Add appropriate timeouts to prevent hangs
- Document expected behavior

## License

Part of the Desklog Server project.
