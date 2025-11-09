# Trace Correlation System - Test Plan

## Goal
Prove the trace correlation system works with 100% confidence BEFORE attempting integration with real-world tight protocols (WebRTC, etc.)

## Test Tiers

### Tier 1: Core Functionality ✓ (Basic)
**Status**: Implemented but needs verification

- [x] Trace events can be sent and stored
- [x] API endpoints exist (GET /api/trace/:id, /api/trace/:id/timeline, /api/traces)
- [x] Timeline generation logic exists
- [ ] **CRITICAL**: Verify 100% of sent trace events are stored and retrievable

### Tier 2: High-Integrity Verification (Like message delivery tests)
**Status**: Needs implementation

**Required Tests**:

1. **100% Trace Event Verification** (5 minutes sustained)
   - Send identifiable trace events continuously
   - Verify EVERY SINGLE ONE is stored in traces.db
   - Success criteria: ≥99.5% found (like message test)
   - **This is the proof in the pudding for traces**

2. **Multi-Trace Concurrent Verification**
   - 10+ concurrent traces from different "clients"
   - Each trace has 100+ events
   - Verify 100% of events for ALL traces
   - No cross-contamination between traces

3. **High-Throughput Trace Test**
   - Send 1000+ trace events/second
   - Sustained for 3+ minutes
   - Verify all events stored correctly
   - Measure: throughput, latency, resource usage

### Tier 3: Timing Precision & Correctness
**Status**: Not implemented - CRITICAL for tight protocols

**Required Tests**:

1. **Millisecond Timestamp Accuracy**
   - Send events with known timestamps
   - Verify stored timestamps match exactly
   - Verify timeline calculations are accurate
   - Test: Duration between events is correct

2. **Event Ordering Verification**
   - Send sequentially numbered events
   - Verify they appear in correct order in timeline
   - Test with multiple sources sending to same trace
   - Success: 100% correct ordering

3. **Cross-Source Time Correlation**
   - Client sends event at T=0ms
   - Server sends response at T=50ms
   - Client receives at T=100ms
   - Verify timeline shows: 0ms → 50ms → 100ms correctly
   - **This is the core value proposition!**

### Tier 4: Multi-Client Integration
**Status**: Clients exist but not tested end-to-end

**Required Tests**:

1. **C++ Client 100% Verification**
   - C++ client sends 500 events
   - Verify 100% stored and retrievable
   - Test UDP and HTTP transports

2. **JavaScript Client 100% Verification**
   - JS/Node client sends 500 events
   - Verify 100% stored and retrievable
   - Test WebSocket and HTTP transports

3. **Python Client 100% Verification**
   - Python client sends 500 events
   - Verify 100% stored and retrievable

4. **ALL THREE SIMULTANEOUSLY**
   - C++, JavaScript, and Python sending concurrently
   - Each to different traces
   - Verify 100% for all three
   - **Critical: Proves multi-language support works**

### Tier 5: Real-World Protocol Simulation
**Status**: Not implemented - Needed before real integration

**Required Tests**:

1. **Request-Response Pattern**
   - Simulate: client request → server process → client response
   - With realistic timing (10-100ms between events)
   - Verify timeline shows complete flow
   - Verify parent-child span relationships work

2. **Nested Spans Test**
   - Parent span contains child spans
   - Child spans have correct parent_span_id
   - Timeline shows nesting correctly
   - Example: segment_request → (parse_header → decode_video → render)

3. **Multi-Session Concurrent Test**
   - 5 concurrent "protocol sessions" (5 traces)
   - Each simulates realistic request-response pattern
   - Run for 2 minutes
   - Verify all traces are complete and correct

4. **Realistic Timing Intervals**
   - Not rapid-fire, but realistic delays
   - Simulate network latency (10-50ms)
   - Simulate processing time (5-20ms)
   - Verify timing is captured accurately

### Tier 6: API Reliability
**Status**: APIs exist but not stress tested

**Required Tests**:

1. **Query API Correctness**
   - Send N events to trace
   - Query API must return exactly N events
   - All fields must be correct
   - Test with various N (1, 100, 1000)

2. **Timeline API Correctness**
   - Send events with known timing
   - Timeline must calculate correct:
     - start_time_ms
     - end_time_ms
     - duration_ms
     - span relationships

3. **List Traces API**
   - Create traces in time ranges
   - Verify list API returns correct traces
   - Test filtering by source
   - Test time range queries

4. **Concurrent API Access**
   - Multiple clients querying simultaneously
   - While traces are being written
   - No errors, no data corruption

### Tier 7: Stress & Resilience
**Status**: Not implemented

**Required Tests**:

1. **1000 Events/Second Sustained**
   - High throughput for 5 minutes
   - Verify 100% stored
   - Memory stays stable
   - CPU stays reasonable

2. **100 Concurrent Traces**
   - 100 different trace_ids active
   - Each receiving events
   - Verify all are stored correctly
   - Test database doesn't slow down

3. **Long-Running Stability**
   - Run for 30+ minutes
   - Continuous trace events
   - No memory leaks
   - No performance degradation

4. **Database Size Management**
   - What happens with 1M+ trace events?
   - Query performance still good?
   - Need cleanup/archival strategy?

## Priority Order for Implementation

### MUST HAVE (before any real-world integration):

1. **100% Trace Event Verification Test** (Tier 2.1)
   - This is the most critical test
   - If this doesn't pass, nothing else matters
   - Like test_sustained_verification.py but for traces

2. **Multi-Client 100% Verification** (Tier 4.4)
   - Proves all three clients work
   - Proves they can work simultaneously
   - Proves multi-language support is real

3. **Timing Precision Test** (Tier 3.3)
   - THE core value: cross-source time correlation
   - Must prove millisecond accuracy
   - Must prove we can see client ↔ server timing

4. **API Correctness Tests** (Tier 6.1, 6.2)
   - If queries don't return correct data, system is useless
   - Must prove we can retrieve what we sent
   - Must prove timeline calculations are correct

### SHOULD HAVE (for production readiness):

5. **Real-World Protocol Simulation** (Tier 5)
   - Proves it works for realistic use cases
   - Not just rapid-fire test data

6. **High-Throughput Test** (Tier 2.3)
   - Proves it scales

7. **Stress Tests** (Tier 7)
   - Proves it's robust

## Success Criteria

Before attempting WebRTC or other real protocol integration:

- ✅ 100% trace event verification test PASSES (≥99.5%)
- ✅ All three client libraries verified working (≥99% each)
- ✅ All three clients simultaneously verified (≥99%)
- ✅ Timing precision test shows <5ms error
- ✅ API correctness tests all pass
- ✅ At least one realistic protocol simulation passes

## Current Status

### Implemented:
- ✅ Rust server with trace storage (traces.db)
- ✅ REST API endpoints (/api/trace/*, /api/traces)
- ✅ C++ client library (desklog_trace.hpp)
- ✅ JavaScript client library (desklog-trace.js)
- ✅ Python test framework integration
- ⚠️  Basic trace correlation test (needs 100% verification)
- ⚠️  Sustained trace correlation test (needs 100% verification)

### Missing (CRITICAL):
- ❌ 100% verification of trace events (the proof in the pudding!)
- ❌ Multi-client simultaneous test
- ❌ Timing precision verification
- ❌ API correctness verification
- ❌ Realistic protocol simulation
- ❌ Nested spans test

### Missing (Important):
- ❌ High-throughput stress test
- ❌ Long-running stability test
- ❌ Database size management strategy

## Next Steps

1. **Implement the MUST HAVE tests first**
2. **Run them "over and over" until we have confidence**
3. **Only then** attempt real-world protocol integration
4. **Use the proven test framework** as the model (test_sustained_verification.py achieved 100%)

## Why This Matters

If we try to integrate with WebRTC now:
- We'll be debugging TWO things at once (our traces + WebRTC)
- We won't know if failures are our fault or WebRTC's fault
- We'll waste time on a shaky foundation

If we get 100% confidence first:
- We KNOW our trace system works
- WebRTC integration is just "add trace calls"
- Any issues are clearly in the integration, not the trace system
- We can share trace timelines with coding assistant with confidence
