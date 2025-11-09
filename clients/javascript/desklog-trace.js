/**
 * Desklog Trace Client - JavaScript/TypeScript Library
 *
 * Universal trace event client for HLS debugging.
 * Works in both browser and Node.js environments.
 *
 * Usage:
 *   const tracer = new DesklogTrace('http://localhost:3000');
 *   await tracer.trace('my_trace_id', 'client', 'hls_player', 'segment_request', {url: '/segment.m3u8'});
 */

(function(root, factory) {
    if (typeof module === 'object' && module.exports) {
        // Node.js
        module.exports = factory();
    } else {
        // Browser
        root.DesklogTrace = factory();
    }
}(typeof self !== 'undefined' ? self : this, function() {
    'use strict';

    // Check if we're in Node.js
    const isNode = typeof process !== 'undefined' && process.versions && process.versions.node;

    /**
     * Generate a random span ID
     */
    function generateSpanId() {
        const hex = '0123456789abcdef';
        let result = '';
        for (let i = 0; i < 16; i++) {
            result += hex[Math.floor(Math.random() * 16)];
        }
        return result;
    }

    /**
     * Get current timestamp in milliseconds
     */
    function currentTimestampMs() {
        return Date.now();
    }

    /**
     * TraceEvent class
     */
    class TraceEvent {
        constructor(trace_id, source, component, event, options = {}) {
            this.trace_id = trace_id;
            this.span_id = options.span_id || generateSpanId();
            this.parent_span_id = options.parent_span_id || null;
            this.timestamp_ms = options.timestamp_ms || currentTimestampMs();
            this.source = source;
            this.component = component;
            this.event = event;
            this.level = options.level || 'info';
            this.data = options.data || {};
        }

        toJSON() {
            const obj = {
                trace_id: this.trace_id,
                span_id: this.span_id,
                timestamp_ms: this.timestamp_ms,
                source: this.source,
                component: this.component,
                event: this.event,
                level: this.level,
                data: this.data
            };

            if (this.parent_span_id) {
                obj.parent_span_id = this.parent_span_id;
            }

            return obj;
        }
    }

    /**
     * HTTP Transport
     */
    class HttpTransport {
        constructor(url) {
            this.url = url;

            if (isNode) {
                // Node.js - try to load http/https module
                try {
                    const urlModule = require('url');
                    const parsedUrl = new urlModule.URL(url);
                    this.protocol = parsedUrl.protocol === 'https:' ? require('https') : require('http');
                    this.hostname = parsedUrl.hostname;
                    this.port = parsedUrl.port || (parsedUrl.protocol === 'https:' ? 443 : 80);
                    this.path = parsedUrl.pathname || '/status';
                } catch (e) {
                    console.error('Failed to initialize HTTP transport:', e);
                }
            }
        }

        async send(message) {
            const jsonStr = JSON.stringify(message);

            if (isNode) {
                // Node.js implementation
                return this._sendNode(jsonStr);
            } else {
                // Browser implementation
                return this._sendBrowser(jsonStr);
            }
        }

        _sendNode(message) {
            return new Promise((resolve) => {
                try {
                    const urlEncodedMsg = encodeURIComponent(message);
                    const path = `${this.path}?msg=${urlEncodedMsg}`;

                    const options = {
                        hostname: this.hostname,
                        port: this.port,
                        path: path,
                        method: 'GET'
                    };

                    const req = this.protocol.request(options, (res) => {
                        res.on('data', () => {}); // Consume response
                        res.on('end', () => resolve(true));
                    });

                    req.on('error', (e) => {
                        console.error('HTTP request error:', e);
                        resolve(false);
                    });

                    req.end();
                } catch (e) {
                    console.error('Send error:', e);
                    resolve(false);
                }
            });
        }

        async _sendBrowser(message) {
            try {
                const urlEncodedMsg = encodeURIComponent(message);
                const fullUrl = `${this.url}?msg=${urlEncodedMsg}`;

                // Use fetch if available, otherwise XMLHttpRequest
                if (typeof fetch !== 'undefined') {
                    const response = await fetch(fullUrl, {
                        method: 'GET',
                        mode: 'cors'
                    });
                    return response.ok;
                } else {
                    // Fallback to XMLHttpRequest
                    return new Promise((resolve) => {
                        const xhr = new XMLHttpRequest();
                        xhr.open('GET', fullUrl, true);
                        xhr.onload = () => resolve(xhr.status >= 200 && xhr.status < 300);
                        xhr.onerror = () => resolve(false);
                        xhr.send();
                    });
                }
            } catch (e) {
                console.error('Browser send error:', e);
                return false;
            }
        }
    }

    /**
     * WebSocket Transport
     */
    class WebSocketTransport {
        constructor(url) {
            // Convert http:// to ws://
            this.url = url.replace(/^http:/, 'ws:').replace(/^https:/, 'wss:');
            if (!this.url.includes('/ws')) {
                this.url += '/ws';
            }
            this.ws = null;
            this.connected = false;
            this.queue = [];
        }

        async connect() {
            if (this.connected && this.ws) {
                return true;
            }

            return new Promise((resolve) => {
                try {
                    const WS = isNode ? require('ws') : WebSocket;
                    this.ws = new WS(this.url);

                    this.ws.onopen = () => {
                        this.connected = true;
                        // Flush queue
                        while (this.queue.length > 0) {
                            const msg = this.queue.shift();
                            this.ws.send(msg);
                        }
                        resolve(true);
                    };

                    this.ws.onerror = (err) => {
                        console.error('WebSocket error:', err);
                        this.connected = false;
                        resolve(false);
                    };

                    this.ws.onclose = () => {
                        this.connected = false;
                    };
                } catch (e) {
                    console.error('WebSocket initialization error:', e);
                    resolve(false);
                }
            });
        }

        async send(message) {
            const jsonStr = JSON.stringify(message);

            if (!this.connected) {
                await this.connect();
            }

            if (this.connected && this.ws) {
                try {
                    this.ws.send(jsonStr);
                    return true;
                } catch (e) {
                    console.error('WebSocket send error:', e);
                    this.queue.push(jsonStr);
                    return false;
                }
            } else {
                this.queue.push(jsonStr);
                return false;
            }
        }

        close() {
            if (this.ws) {
                this.ws.close();
                this.ws = null;
                this.connected = false;
            }
        }
    }

    /**
     * UDP Transport (Node.js only)
     */
    class UdpTransport {
        constructor(host, port) {
            this.host = host;
            this.port = port;
            this.socket = null;

            if (isNode) {
                try {
                    const dgram = require('dgram');
                    this.socket = dgram.createSocket('udp4');
                } catch (e) {
                    console.error('Failed to create UDP socket:', e);
                }
            }
        }

        async send(message) {
            if (!this.socket) {
                console.warn('UDP transport not available (browser environment or dgram module not found)');
                return false;
            }

            const jsonStr = JSON.stringify(message);
            const buffer = Buffer.from(jsonStr);

            return new Promise((resolve) => {
                this.socket.send(buffer, 0, buffer.length, this.port, this.host, (err) => {
                    if (err) {
                        console.error('UDP send error:', err);
                        resolve(false);
                    } else {
                        resolve(true);
                    }
                });
            });
        }

        close() {
            if (this.socket) {
                this.socket.close();
                this.socket = null;
            }
        }
    }

    /**
     * Main DesklogTrace Client
     */
    class DesklogTrace {
        /**
         * Create a new trace client
         * @param {string} serverUrl - Server URL (e.g., 'http://localhost:3000' or 'udp://localhost:9001')
         * @param {string} transport - Transport type: 'http', 'websocket', or 'udp' (default: auto-detect)
         */
        constructor(serverUrl, transport = null) {
            this.serverUrl = serverUrl;

            // Auto-detect transport if not specified
            if (!transport) {
                if (serverUrl.startsWith('udp://')) {
                    transport = 'udp';
                } else if (serverUrl.startsWith('ws://') || serverUrl.startsWith('wss://')) {
                    transport = 'websocket';
                } else {
                    transport = 'websocket'; // Default to WebSocket for real-time
                }
            }

            this.transportType = transport;

            // Initialize transport
            if (transport === 'udp') {
                const [, hostPort] = serverUrl.split('://');
                const [host, port] = hostPort.split(':');
                this.transport = new UdpTransport(host, parseInt(port) || 9001);
            } else if (transport === 'websocket') {
                this.transport = new WebSocketTransport(serverUrl);
            } else {
                this.transport = new HttpTransport(serverUrl);
            }
        }

        /**
         * Send a trace event
         * @param {string} trace_id - Trace ID (correlates multiple events)
         * @param {string} source - Source identifier (e.g., 'client', 'server')
         * @param {string} component - Component name (e.g., 'hls_player')
         * @param {string} event - Event name (e.g., 'segment_request')
         * @param {object} data - Additional event data
         * @param {object} options - Additional options (parent_span_id, level, etc.)
         * @returns {Promise<boolean>} - True if sent successfully
         */
        async trace(trace_id, source, component, event, data = {}, options = {}) {
            const traceEvent = new TraceEvent(trace_id, source, component, event, {
                ...options,
                data: data
            });

            return this.sendEvent(traceEvent);
        }

        /**
         * Send a raw TraceEvent object
         * @param {TraceEvent} event - The trace event to send
         * @returns {Promise<boolean>} - True if sent successfully
         */
        async sendEvent(event) {
            try {
                return await this.transport.send(event.toJSON());
            } catch (e) {
                console.error('Failed to send trace event:', e);
                return false;
            }
        }

        /**
         * Close the transport connection
         */
        close() {
            if (this.transport && this.transport.close) {
                this.transport.close();
            }
        }

        /**
         * Query trace from server
         * @param {string} trace_id - Trace ID to query
         * @returns {Promise<object>} - Trace data
         */
        async getTrace(trace_id) {
            const baseUrl = this.serverUrl.replace(/^ws:/, 'http:').replace(/^wss:/, 'https:');
            const url = `${baseUrl}/api/trace/${encodeURIComponent(trace_id)}`;

            try {
                if (isNode) {
                    // Node.js fetch or http
                    const response = await fetch(url);
                    return await response.json();
                } else {
                    // Browser
                    const response = await fetch(url);
                    return await response.json();
                }
            } catch (e) {
                console.error('Failed to get trace:', e);
                throw e;
            }
        }

        /**
         * Get trace timeline
         * @param {string} trace_id - Trace ID
         * @returns {Promise<object>} - Timeline data
         */
        async getTimeline(trace_id) {
            const baseUrl = this.serverUrl.replace(/^ws:/, 'http:').replace(/^wss:/, 'https:');
            const url = `${baseUrl}/api/trace/${encodeURIComponent(trace_id)}/timeline`;

            try {
                if (isNode) {
                    const response = await fetch(url);
                    return await response.json();
                } else {
                    const response = await fetch(url);
                    return await response.json();
                }
            } catch (e) {
                console.error('Failed to get timeline:', e);
                throw e;
            }
        }
    }

    // Export
    return DesklogTrace;
}));
