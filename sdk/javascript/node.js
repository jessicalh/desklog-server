/**
 * Desklog SDK - Node.js-specific implementation
 * Lightweight Node.js client using minimal dependencies
 */

import { createSocket } from 'dgram';
import WebSocket from 'ws';

class DesklogClient {
    constructor(config = {}) {
        this.host = config.host || '127.0.0.1';
        this.httpPort = config.httpPort || 3000;
        this.udpPort = config.udpPort || 3001;
        this.timeout = config.timeout || 30000;
        
        this.websocket = null;
        this.messageHandler = null;
        this.reconnectAttempts = 0;
        this.maxReconnectAttempts = config.maxReconnectAttempts || 5;
        this.reconnectDelay = config.reconnectDelay || 1000;
        this.keepAliveTimer = null;
    }

    /**
     * Send UDP packet using Node.js dgram module
     */
    async sendUdpPacket(data) {
        return new Promise((resolve, reject) => {
            const client = createSocket('udp4');
            const buffer = Buffer.isBuffer(data) ? data : Buffer.from(data);

            // Set timeout for UDP operation
            const timeout = setTimeout(() => {
                client.close();
                reject(new Error('UDP send timeout'));
            }, this.timeout);

            client.send(buffer, 0, buffer.length, this.udpPort, this.host, (error) => {
                clearTimeout(timeout);
                client.close();
                
                if (error) {
                    reject(new Error(`UDP send error: ${error.message}`));
                } else {
                    resolve(true);
                }
            });

            client.on('error', (error) => {
                clearTimeout(timeout);
                client.close();
                reject(new Error(`UDP socket error: ${error.message}`));
            });
        });
    }

    /**
     * Set up WebSocket connection with keep-alive and reconnection
     */
    async setupWebSocket(messageHandler, options = {}) {
        if (this.websocket) {
            await this.teardownWebSocket();
        }

        this.messageHandler = messageHandler;
        const autoReconnect = options.autoReconnect !== false;
        const keepAlive = options.keepAlive !== false;

        return new Promise((resolve, reject) => {
            const wsUrl = `ws://${this.host}:${this.httpPort}/ws`;
            
            try {
                this.websocket = new WebSocket(wsUrl, {
                    handshakeTimeout: this.timeout,
                    perMessageDeflate: false, // Disable compression for lightweight operation
                });

                const connectTimeout = setTimeout(() => {
                    if (this.websocket.readyState !== WebSocket.OPEN) {
                        this.websocket.terminate();
                        reject(new Error('WebSocket connection timeout'));
                    }
                }, this.timeout);

                this.websocket.on('open', () => {
                    clearTimeout(connectTimeout);
                    this.reconnectAttempts = 0;
                    
                    // Set up keep-alive ping
                    if (keepAlive) {
                        this.setupKeepAlive();
                    }
                    
                    console.log('WebSocket connected');
                    resolve(true);
                });

                this.websocket.on('error', (error) => {
                    clearTimeout(connectTimeout);
                    console.error('WebSocket error:', error);
                    reject(new Error(`WebSocket connection error: ${error.message}`));
                });

                this.websocket.on('message', (data) => {
                    if (this.messageHandler) {
                        try {
                            this.messageHandler(data.toString());
                        } catch (error) {
                            console.error('Message handler error:', error);
                        }
                    }
                });

                this.websocket.on('close', (code, reason) => {
                    console.log('WebSocket closed:', code, reason.toString());
                    this.cleanup();
                    
                    // Auto-reconnect logic
                    if (autoReconnect && 
                        this.reconnectAttempts < this.maxReconnectAttempts && 
                        code !== 1000) { // Not a normal closure
                        
                        this.reconnectAttempts++;
                        const delay = this.reconnectDelay * Math.pow(2, this.reconnectAttempts - 1); // Exponential backoff
                        
                        console.log(`Attempting to reconnect in ${delay}ms (attempt ${this.reconnectAttempts}/${this.maxReconnectAttempts})`);
                        
                        setTimeout(() => {
                            this.setupWebSocket(this.messageHandler, options).catch(console.error);
                        }, delay);
                    }
                });

                this.websocket.on('pong', () => {
                    // Keep-alive pong received
                });

            } catch (error) {
                clearTimeout(connectTimeout);
                reject(new Error(`Failed to create WebSocket: ${error.message}`));
            }
        });
    }

    /**
     * Set up WebSocket keep-alive mechanism
     */
    setupKeepAlive() {
        if (this.keepAliveTimer) {
            clearInterval(this.keepAliveTimer);
        }

        this.keepAliveTimer = setInterval(() => {
            if (this.websocket && this.websocket.readyState === WebSocket.OPEN) {
                this.websocket.ping();
            }
        }, 30000); // Ping every 30 seconds
    }

    /**
     * Tear down WebSocket connection gracefully
     */
    async teardownWebSocket() {
        if (this.websocket) {
            return new Promise((resolve) => {
                const cleanup = () => {
                    this.cleanup();
                    resolve(true);
                };

                if (this.websocket.readyState === WebSocket.OPEN) {
                    this.websocket.on('close', cleanup);
                    this.websocket.close(1000, 'Normal closure');
                } else {
                    cleanup();
                }
            });
        }
        return true;
    }

    /**
     * Clean up WebSocket resources
     */
    cleanup() {
        if (this.keepAliveTimer) {
            clearInterval(this.keepAliveTimer);
            this.keepAliveTimer = null;
        }
        this.websocket = null;
        this.messageHandler = null;
    }

    /**
     * Send message through WebSocket
     */
    async sendWebSocketMessage(message) {
        if (!this.websocket || this.websocket.readyState !== WebSocket.OPEN) {
            throw new Error('WebSocket connection not established or not ready');
        }

        return new Promise((resolve, reject) => {
            this.websocket.send(message, (error) => {
                if (error) {
                    reject(new Error(`Failed to send WebSocket message: ${error.message}`));
                } else {
                    resolve(true);
                }
            });
        });
    }

    /**
     * Send HTTP request using native Node.js fetch (Node.js 18+)
     */
    async sendHttpMessage(endpoint = '/status', method = 'GET', data = null, options = {}) {
        const url = `http://${this.host}:${this.httpPort}${endpoint}`;
        
        const fetchOptions = {
            method: method.toUpperCase(),
            headers: {
                'Content-Type': 'application/json',
                'User-Agent': 'Desklog-SDK-Node',
                ...options.headers
            },
            ...options
        };

        if (data && ['POST', 'PUT', 'PATCH'].includes(method.toUpperCase())) {
            fetchOptions.body = typeof data === 'string' ? data : JSON.stringify(data);
        }

        // Use AbortController for timeout
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), options.timeout || this.timeout);
        fetchOptions.signal = controller.signal;

        try {
            const response = await fetch(url, fetchOptions);
            clearTimeout(timeoutId);
            return response;
        } catch (error) {
            clearTimeout(timeoutId);
            if (error.name === 'AbortError') {
                throw new Error(`HTTP request timeout after ${options.timeout || this.timeout}ms`);
            }
            throw new Error(`HTTP request failed: ${error.message}`);
        }
    }

    /**
     * Receive HTTP response as JSON
     */
    async receiveHttpMessage(endpoint = '/status', options = {}) {
        const response = await this.sendHttpMessage(endpoint, 'GET', null, options);
        
        if (response.ok) {
            const contentType = response.headers.get('content-type');
            if (contentType && contentType.includes('application/json')) {
                return await response.json();
            } else {
                return await response.text();
            }
        }
        
        const errorText = await response.text().catch(() => response.statusText);
        throw new Error(`HTTP ${response.status}: ${errorText}`);
    }

    /**
     * Get server status - convenience method
     */
    async getStatus() {
        try {
            return await this.receiveHttpMessage('/status');
        } catch (error) {
            throw new Error(`Failed to get server status: ${error.message}`);
        }
    }

    /**
     * Send multiple UDP packets efficiently
     */
    async sendUdpPacketBatch(packets) {
        const results = await Promise.allSettled(
            packets.map(packet => this.sendUdpPacket(packet))
        );
        
        return results.map((result, index) => ({
            index,
            success: result.status === 'fulfilled',
            error: result.status === 'rejected' ? result.reason.message : null
        }));
    }

    /**
     * Check WebSocket connection status
     */
    isWebSocketConnected() {
        return this.websocket && this.websocket.readyState === WebSocket.OPEN;
    }

    /**
     * Get connection info with Node.js specific details
     */
    getConnectionInfo() {
        return {
            host: this.host,
            httpPort: this.httpPort,
            udpPort: this.udpPort,
            websocketConnected: this.isWebSocketConnected(),
            reconnectAttempts: this.reconnectAttempts,
            keepAliveActive: this.keepAliveTimer !== null,
            nodeVersion: process.version,
            platform: process.platform
        };
    }

    /**
     * Clean up all connections and resources
     */
    async destroy() {
        await this.teardownWebSocket();
        if (this.keepAliveTimer) {
            clearInterval(this.keepAliveTimer);
            this.keepAliveTimer = null;
        }
    }
}

export default DesklogClient;