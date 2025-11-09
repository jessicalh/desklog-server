/**
 * Desklog Trace Client - TypeScript Definitions
 */

export interface TraceEventData {
    [key: string]: any;
}

export interface TraceEventOptions {
    span_id?: string;
    parent_span_id?: string;
    timestamp_ms?: number;
    level?: 'debug' | 'info' | 'warn' | 'error';
    data?: TraceEventData;
}

export interface TraceEventJSON {
    trace_id: string;
    span_id: string;
    parent_span_id?: string;
    timestamp_ms: number;
    source: string;
    component: string;
    event: string;
    level: string;
    data: TraceEventData;
}

export class TraceEvent {
    trace_id: string;
    span_id: string;
    parent_span_id: string | null;
    timestamp_ms: number;
    source: string;
    component: string;
    event: string;
    level: string;
    data: TraceEventData;

    constructor(
        trace_id: string,
        source: string,
        component: string,
        event: string,
        options?: TraceEventOptions
    );

    toJSON(): TraceEventJSON;
}

export type TransportType = 'http' | 'websocket' | 'udp';

export interface TraceResponse {
    trace_id: string;
    events: TraceEventJSON[];
    count: number;
}

export interface TimelineSpan {
    span_id: string;
    parent_span_id: string | null;
    source: string;
    component: string;
    event: string;
    start_time_ms: number;
    duration_ms: number | null;
    data: TraceEventData;
}

export interface TraceTimeline {
    trace_id: string;
    start_time_ms: number;
    end_time_ms: number;
    duration_ms: number;
    event_count: number;
    sources: string[];
    spans: TimelineSpan[];
}

export default class DesklogTrace {
    constructor(serverUrl: string, transport?: TransportType | null);

    /**
     * Send a trace event
     * @param trace_id - Trace ID (correlates multiple events)
     * @param source - Source identifier (e.g., 'client', 'server')
     * @param component - Component name (e.g., 'hls_player')
     * @param event - Event name (e.g., 'segment_request')
     * @param data - Additional event data
     * @param options - Additional options (parent_span_id, level, etc.)
     * @returns True if sent successfully
     */
    trace(
        trace_id: string,
        source: string,
        component: string,
        event: string,
        data?: TraceEventData,
        options?: TraceEventOptions
    ): Promise<boolean>;

    /**
     * Send a raw TraceEvent object
     * @param event - The trace event to send
     * @returns True if sent successfully
     */
    sendEvent(event: TraceEvent): Promise<boolean>;

    /**
     * Close the transport connection
     */
    close(): void;

    /**
     * Query trace from server
     * @param trace_id - Trace ID to query
     * @returns Trace data
     */
    getTrace(trace_id: string): Promise<TraceResponse>;

    /**
     * Get trace timeline
     * @param trace_id - Trace ID
     * @returns Timeline data
     */
    getTimeline(trace_id: string): Promise<TraceTimeline>;
}
