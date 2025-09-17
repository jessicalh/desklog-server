/**
 * Desklog SDK - Browser-specific implementation
 * Lightweight browser client using native Web APIs
 */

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
    }

    /**
     * UDP is not available in browsers due to security restrictions
     * This method throws an error to make the limitation clear
     */
    async sendUdpPacket(data) {
        throw new Error('UDP packets are not supported in browser environment due to security restrictions. Use WebSocket or HTTP instead.');
    }

    /**
     * Set up WebSocket connection with automatic reconnection
     */
    async setupWebSocket(messageHandler, options = {}) {
        if (this.websocket) {
            await this.teardownWebSocket();
        }

        this.messageHandler = messageHandler;
        const autoReconnect = options.autoReconnect !== false;

        return new Promise((resolve, reject) => {
            const wsUrl = `ws://${this.host}:${this.httpPort}/ws`;
            
            try {
                this.websocket = new WebSocket(wsUrl);
                
                const connectTimeout = setTimeout(() => {
                    if (this.websocket.readyState !== WebSocket.OPEN) {
                        this.websocket.close();
                        reject(new Error('WebSocket connection timeout'));
                    }
                }, this.timeout);

                this.websocket.onopen = (event) => {
                    clearTimeout(connectTimeout);
                    this.reconnectAttempts = 0;
                    console.log('WebSocket connected');
                    resolve(true);
                };

                this.websocket.onerror = (error) => {
                    clearTimeout(connectTimeout);
                    console.error('WebSocket error:', error);
                    reject(new Error(`WebSocket connection error: ${error}`));
                };

                this.websocket.onmessage = (event) => {
                    if (this.messageHandler) {
                        try {
                            this.messageHandler(event.data);
                        } catch (error) {
                            console.error('Message handler error:', error);
                        }
                    }
                };

                this.websocket.onclose = (event) => {
                    console.log('WebSocket closed:', event.code, event.reason);
                    this.websocket = null;
                    
                    // Auto-reconnect logic
                    if (autoReconnect && 
                        this.reconnectAttempts < this.maxReconnectAttempts && 
                        event.code !== 1000) { // Not a normal closure
                        
                        this.reconnectAttempts++;
                        const delay = this.reconnectDelay * Math.pow(2, this.reconnectAttempts - 1); // Exponential backoff
                        
                        console.log(`Attempting to reconnect in ${delay}ms (attempt ${this.reconnectAttempts}/${this.maxReconnectAttempts})`);
                        
                        setTimeout(() => {
                            this.setupWebSocket(this.messageHandler, options).catch(console.error);
                        }, delay);
                    }
                };

            } catch (error) {
                clearTimeout(connectTimeout);
                reject(new Error(`Failed to create WebSocket: ${error.message}`));
            }
        });
    }

    /**
     * Tear down WebSocket connection gracefully
     */
    async teardownWebSocket() {
        if (this.websocket) {
            return new Promise((resolve) => {
                const cleanup = () => {
                    this.websocket = null;
                    this.messageHandler = null;
                    resolve(true);
                };

                if (this.websocket.readyState === WebSocket.OPEN) {
                    this.websocket.onclose = cleanup;
                    this.websocket.close(1000, 'Normal closure');
                } else {
                    cleanup();
                }
            });
        }
        return true;
    }

    /**
     * Send message through WebSocket
     */
    async sendWebSocketMessage(message) {
        if (!this.websocket || this.websocket.readyState !== WebSocket.OPEN) {
            throw new Error('WebSocket connection not established or not ready');
        }

        try {
            this.websocket.send(message);
            return true;
        } catch (error) {
            throw new Error(`Failed to send WebSocket message: ${error.message}`);
        }
    }

    /**
     * Send HTTP request using native Fetch API
     */
    async sendHttpMessage(endpoint = '/status', method = 'GET', data = null, options = {}) {
        const url = `http://${this.host}:${this.httpPort}${endpoint}`;
        
        const fetchOptions = {
            method: method.toUpperCase(),
            headers: {
                'Content-Type': 'application/json',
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
        
        throw new Error(`HTTP ${response.status}: ${response.statusText}`);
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
     * Check WebSocket connection status
     */
    isWebSocketConnected() {
        return this.websocket && this.websocket.readyState === WebSocket.OPEN;
    }

    /**
     * Get connection info
     */
    getConnectionInfo() {
        return {
            host: this.host,
            httpPort: this.httpPort,
            udpPort: this.udpPort,
            websocketConnected: this.isWebSocketConnected(),
            reconnectAttempts: this.reconnectAttempts
        };
    }

    /**
     * Clean up all connections
     */
    async cleanup() {
        await this.teardownWebSocket();
    }
}

// Export for both ES modules and UMD
if (typeof module !== 'undefined' && module.exports) {
    module.exports = DesklogClient;
} else if (typeof window !== 'undefined') {
    window.DesklogClient = DesklogClient;
}

export default DesklogClient;