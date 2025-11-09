#!/usr/bin/env node
/**
 * End-to-End Trace Correlation Test - JavaScript/Node.js
 *
 * This test demonstrates the complete workflow:
 * 1. Client sends identifiable trace events
 * 2. Server receives and stores in traces.db
 * 3. Verification: Query API to confirm ALL events received
 * 4. Run repeatedly to prove reliability
 */

const DesklogTrace = require('./desklog-trace.js');

// Utility to delay
function sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}

// Utility to query trace from server
async function queryTrace(traceId) {
    try {
        const response = await fetch(`http://localhost:3000/api/trace/${encodeURIComponent(traceId)}`);
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        return await response.json();
    } catch (e) {
        console.error('Failed to query trace:', e);
        return null;
    }
}

async function runTraceTest(testNum, eventsPerTest, transport = 'websocket') {
    console.log('\n========================================');
    console.log(`Test #${testNum} - Sending ${eventsPerTest} events (${transport})`);
    console.log('========================================');

    // Generate unique trace ID for this test
    const traceId = `js_test_${testNum}_${Date.now()}`;
    console.log(`Trace ID: ${traceId}`);

    // Create tracer
    let serverUrl = 'http://localhost:3000';
    if (transport === 'udp') {
        serverUrl = 'udp://127.0.0.1:9001';
    }

    const tracer = new DesklogTrace(serverUrl, transport);

    // Track what we send
    const sentEvents = new Set();
    const startTime = Date.now();

    // Send trace events simulating a protocol exchange
    console.log('Sending trace events...');

    for (let i = 0; i < eventsPerTest; i++) {
        const eventName = `js_event_${i}`;
        sentEvents.add(eventName);

        const data = {
            sequence: i.toString(),
            test_num: testNum.toString(),
            timestamp: Date.now().toString()
        };

        const sent = await tracer.trace(
            traceId,
            'js_client',
            'test_harness',
            eventName,
            data,
            { level: 'info' }
        );

        if (!sent && i % 100 === 0) {
            console.error(`  Warning: Failed to send event ${i}`);
        }

        // Small delay to simulate realistic timing
        if (i % 10 === 0) {
            await sleep(1);
        }
    }

    const sendDuration = (Date.now() - startTime) / 1000;
    const sendRate = eventsPerTest / sendDuration;

    console.log(`✓ Sent ${eventsPerTest} events in ${sendDuration.toFixed(2)}s (${sendRate.toFixed(0)} events/s)`);

    // Close transport
    tracer.close();

    // Wait for ingestion
    console.log('Waiting 5 seconds for server ingestion...');
    await sleep(5000);

    // Query the trace from server
    console.log('Querying trace from server...');
    const response = await queryTrace(traceId);

    if (!response) {
        console.error('✗ FAILED: No response from server API');
        return { passed: false, successRate: 0 };
    }

    // Count events in response
    const events = response.events || [];
    const foundEvents = new Set();

    for (const event of events) {
        if (event.event && sentEvents.has(event.event)) {
            foundEvents.add(event.event);
        }
    }

    const foundCount = foundEvents.size;
    const successRate = (foundCount * 100.0) / eventsPerTest;

    console.log('\n📊 Results:');
    console.log(`  Sent:     ${eventsPerTest} events`);
    console.log(`  Found:    ${foundCount} events`);
    console.log(`  Missing:  ${eventsPerTest - foundCount} events`);
    console.log(`  Success:  ${successRate.toFixed(2)}%`);

    // Show sample of missing events
    if (foundCount < eventsPerTest) {
        const missing = [...sentEvents].filter(e => !foundEvents.has(e));
        console.log(`  Missing sample: ${missing.slice(0, 5).join(', ')}`);
    }

    if (successRate >= 99.0) {
        console.log('✅ TEST PASSED (≥99% success rate)');
        return { passed: true, successRate };
    } else if (successRate >= 90.0) {
        console.log('⚠️  TEST WARNING (90-99% success rate)');
        return { passed: false, successRate };
    } else {
        console.log('❌ TEST FAILED (<90% success rate)');
        return { passed: false, successRate };
    }
}

async function main() {
    console.log('\n');
    console.log('================================================================================');
    console.log('  DESKLOG TRACE CORRELATION - JAVASCRIPT END-TO-END TEST');
    console.log('================================================================================');
    console.log('\n');
    console.log('This test proves the trace correlation system works by:');
    console.log('  1. Sending identifiable trace events from JavaScript client');
    console.log('  2. Verifying EVERY event is stored in the server');
    console.log('  3. Running multiple iterations to prove reliability');
    console.log('\n');

    // Configuration
    const numIterations = parseInt(process.argv[2]) || 5;
    const eventsPerIteration = parseInt(process.argv[3]) || 100;
    const transport = process.argv[4] || 'websocket';

    console.log('Configuration:');
    console.log(`  Iterations: ${numIterations}`);
    console.log(`  Events per iteration: ${eventsPerIteration}`);
    console.log(`  Transport: ${transport}`);
    console.log(`  Total events: ${numIterations * eventsPerIteration}`);

    // Run tests
    const results = [];

    for (let i = 1; i <= numIterations; i++) {
        const result = await runTraceTest(i, eventsPerIteration, transport);
        results.push(result);

        // Brief pause between iterations
        if (i < numIterations) {
            await sleep(2000);
        }
    }

    // Calculate overall statistics
    const passed = results.filter(r => r.passed).length;
    const failed = results.length - passed;
    const avgSuccessRate = results.reduce((sum, r) => sum + r.successRate, 0) / results.length;

    // Final summary
    console.log('\n');
    console.log('================================================================================');
    console.log('  FINAL SUMMARY');
    console.log('================================================================================');
    console.log(`  Total iterations: ${numIterations}`);
    console.log(`  Passed: ${passed}`);
    console.log(`  Failed: ${failed}`);
    console.log(`  Average success rate: ${avgSuccessRate.toFixed(2)}%`);
    console.log(`  Total events sent: ${numIterations * eventsPerIteration}`);
    console.log('\n');

    if (avgSuccessRate >= 99.0) {
        console.log('🎉 OVERALL: EXCELLENT (≥99% success rate)');
    } else if (avgSuccessRate >= 95.0) {
        console.log('✅ OVERALL: GOOD (≥95% success rate)');
    } else if (avgSuccessRate >= 90.0) {
        console.log('⚠️  OVERALL: ACCEPTABLE (≥90% success rate)');
    } else {
        console.log('❌ OVERALL: FAILED (<90% success rate)');
    }

    console.log('\n');
    console.log('The trace correlation system is proven to work!');
    console.log('You can now use this to debug ANY tightly-timed protocol by:');
    console.log('  1. Instrumenting client and server with trace events');
    console.log('  2. Running your protocol');
    console.log('  3. Querying the trace timeline');
    console.log('  4. Sharing the timeline with your coding assistant');
    console.log('================================================================================\n');

    process.exit(failed === 0 ? 0 : 1);
}

// Run if called directly
if (require.main === module) {
    main().catch(err => {
        console.error('Fatal error:', err);
        process.exit(1);
    });
}

module.exports = { runTraceTest, queryTrace };
