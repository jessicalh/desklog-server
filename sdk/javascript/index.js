/**
 * Desklog SDK - Universal JavaScript client
 * Lightweight SDK for Desklog Server communication
 * Works in both browser and Node.js environments
 */

// Detect environment and load appropriate implementation
const isBrowser = typeof window !== 'undefined' && typeof window.document !== 'undefined';
const isNode = typeof process !== 'undefined' && process.versions != null && process.versions.node != null;

let DesklogClient;

if (isBrowser) {
    // Browser implementation
    DesklogClient = class DesklogClientBrowser {
        constructor(config = {}) {
            this.host = config.host || '127.0.0.1';
            this.httpPort = config.httpPort || 3000;
            this.udpPort = config.udpPort || 3001;
            this.timeout = config.timeout || 30000;
            
            this.websocket = null;
            this.messageHandler = null;
        }

        // UDP is not directly available in browsers due to security restrictions
        async sendUdpPacket(data) {
            throw new Error('UDP packets are not supported in browser environment. Use WebSocket or HTTP instead.');
        }

        async setupWebSocket(messageHandler) {
            if (this.websocket) {
                await this.teardownWebSocket();
            }

            return new Promise((resolve, reject) => {
                const wsUrl = `ws://${this.host}:${this.httpPort}/ws`;
                this.websocket = new WebSocket(wsUrl);
                this.messageHandler = messageHandler;

                this.websocket.onopen = () => {
                    resolve(true);
                };

                this.websocket.onerror = (error) => {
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

                this.websocket.onclose = () => {
                    this.websocket = null;
                };
            });
        }

        async teardownWebSocket() {
            if (this.websocket) {
                return new Promise((resolve) => {
                    if (this.websocket.readyState === WebSocket.OPEN) {
                        this.websocket.onclose = () => {
                            this.websocket = null;
                            resolve(true);
                        };
                        this.websocket.close();
                    } else {
                        this.websocket = null;
                        resolve(true);
                    }
                });
            }
            return true;
        }

        async sendWebSocketMessage(message) {
            if (!this.websocket || this.websocket.readyState !== WebSocket.OPEN) {
                throw new Error('WebSocket connection not established');
            }

            this.websocket.send(message);
            return true;
        }

        async sendHttpMessage(endpoint = '/status', method = 'GET', data = null) {
            const url = `http://${this.host}:${this.httpPort}${endpoint}`;
            
            const options = {
                method: method.toUpperCase(),
                headers: {
                    'Content-Type': 'application/json',
                },
            };

            if (data && (method.toUpperCase() === 'POST' || method.toUpperCase() === 'PUT')) {
                options.body = JSON.stringify(data);
            }

            // Use AbortController for timeout
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), this.timeout);
            options.signal = controller.signal;

            try {
                const response = await fetch(url, options);
                clearTimeout(timeoutId);
                return response;
            } catch (error) {
                clearTimeout(timeoutId);
                throw error;
            }
        }

        async receiveHttpMessage(endpoint = '/status') {
            const response = await this.sendHttpMessage(endpoint, 'GET');
            if (response.ok) {
                return await response.json();
            }
            throw new Error(`HTTP ${response.status}: ${response.statusText}`);
        }
    };

} else if (isNode) {
    // Node.js implementation
    const { createSocket } = await import('dgram');
    const WebSocket = (await import('ws')).default;

    DesklogClient = class DesklogClientNode {
        constructor(config = {}) {
            this.host = config.host || '127.0.0.1';
            this.httpPort = config.httpPort || 3000;
            this.udpPort = config.udpPort || 3001;
            this.timeout = config.timeout || 30000;
            
            this.websocket = null;
            this.messageHandler = null;
        }

        async sendUdpPacket(data) {
            return new Promise((resolve, reject) => {
                const client = createSocket('udp4');
                const buffer = Buffer.isBuffer(data) ? data : Buffer.from(data);

                client.send(buffer, this.udpPort, this.host, (error) => {
                    client.close();
                    if (error) {
                        reject(new Error(`UDP send error: ${error.message}`));
                    } else {
                        resolve(true);
                    }
                });
            });
        }

        async setupWebSocket(messageHandler) {
            if (this.websocket) {
                await this.teardownWebSocket();
            }

            return new Promise((resolve, reject) => {
                const wsUrl = `ws://${this.host}:${this.httpPort}/ws`;
                this.websocket = new WebSocket(wsUrl);
                this.messageHandler = messageHandler;

                this.websocket.on('open', () => {
                    resolve(true);
                });

                this.websocket.on('error', (error) => {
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

                this.websocket.on('close', () => {
                    this.websocket = null;
                });
            });
        }

        async teardownWebSocket() {
            if (this.websocket) {
                return new Promise((resolve) => {
                    if (this.websocket.readyState === WebSocket.OPEN) {
                        this.websocket.on('close', () => {
                            this.websocket = null;
                            resolve(true);
                        });
                        this.websocket.close();
                    } else {
                        this.websocket = null;
                        resolve(true);
                    }
                });
            }
            return true;
        }

        async sendWebSocketMessage(message) {
            if (!this.websocket || this.websocket.readyState !== WebSocket.OPEN) {
                throw new Error('WebSocket connection not established');
            }

            return new Promise((resolve, reject) => {
                this.websocket.send(message, (error) => {
                    if (error) {
                        reject(error);
                    } else {
                        resolve(true);
                    }
                });
            });
        }

        async sendHttpMessage(endpoint = '/status', method = 'GET', data = null) {
            const url = `http://${this.host}:${this.httpPort}${endpoint}`;
            
            const options = {
                method: method.toUpperCase(),
                headers: {
                    'Content-Type': 'application/json',
                },
            };

            if (data && (method.toUpperCase() === 'POST' || method.toUpperCase() === 'PUT')) {
                options.body = JSON.stringify(data);
            }

            // Use AbortController for timeout (Node.js 15+)
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), this.timeout);
            options.signal = controller.signal;

            try {
                const response = await fetch(url, options);
                clearTimeout(timeoutId);
                return response;
            } catch (error) {
                clearTimeout(timeoutId);
                throw error;
            }
        }

        async receiveHttpMessage(endpoint = '/status') {
            const response = await this.sendHttpMessage(endpoint, 'GET');
            if (response.ok) {
                return await response.json();
            }
            throw new Error(`HTTP ${response.status}: ${response.statusText}`);
        }
    };

} else {
    throw new Error('Unsupported environment: neither browser nor Node.js detected');
}

export default DesklogClient;
export { DesklogClient };