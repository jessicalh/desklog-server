/**
 * Desklog SDK - CommonJS compatibility wrapper
 * For Node.js projects still using require() syntax
 */

const { createRequire } = require('module');
const require = createRequire(import.meta.url);

// Dynamic import for ES modules
async function loadDesklogClient() {
    try {
        const module = await import('./index.js');
        return module.default || module.DesklogClient;
    } catch (error) {
        throw new Error(`Failed to load Desklog SDK: ${error.message}`);
    }
}

// Create a class that loads the ES module dynamically
class DesklogClientWrapper {
    constructor(config) {
        this.config = config;
        this._client = null;
        this._clientPromise = null;
    }

    async _getClient() {
        if (this._client) {
            return this._client;
        }

        if (!this._clientPromise) {
            this._clientPromise = this._initializeClient();
        }

        return await this._clientPromise;
    }

    async _initializeClient() {
        const DesklogClient = await loadDesklogClient();
        this._client = new DesklogClient(this.config);
        return this._client;
    }

    async sendUdpPacket(data) {
        const client = await this._getClient();
        return client.sendUdpPacket(data);
    }

    async setupWebSocket(messageHandler, options) {
        const client = await this._getClient();
        return client.setupWebSocket(messageHandler, options);
    }

    async teardownWebSocket() {
        const client = await this._getClient();
        return client.teardownWebSocket();
    }

    async sendWebSocketMessage(message) {
        const client = await this._getClient();
        return client.sendWebSocketMessage(message);
    }

    async sendHttpMessage(endpoint, method, data, options) {
        const client = await this._getClient();
        return client.sendHttpMessage(endpoint, method, data, options);
    }

    async receiveHttpMessage(endpoint, options) {
        const client = await this._getClient();
        return client.receiveHttpMessage(endpoint, options);
    }

    async getStatus() {
        const client = await this._getClient();
        return client.getStatus();
    }

    isWebSocketConnected() {
        if (!this._client) return false;
        return this._client.isWebSocketConnected();
    }

    getConnectionInfo() {
        if (!this._client) {
            return {
                host: this.config?.host || '127.0.0.1',
                httpPort: this.config?.httpPort || 3000,
                udpPort: this.config?.udpPort || 3001,
                websocketConnected: false,
                loading: true
            };
        }
        return this._client.getConnectionInfo();
    }

    async cleanup() {
        if (this._client && typeof this._client.cleanup === 'function') {
            await this._client.cleanup();
        } else if (this._client && typeof this._client.destroy === 'function') {
            await this._client.destroy();
        }
    }
}

// Factory function for creating instances
function createDesklogClient(config) {
    return new DesklogClientWrapper(config);
}

// Export for CommonJS
module.exports = createDesklogClient;
module.exports.DesklogClient = DesklogClientWrapper;
module.exports.createDesklogClient = createDesklogClient;
module.exports.default = createDesklogClient;