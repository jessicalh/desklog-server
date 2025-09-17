# Desklog JavaScript SDK

Lightweight JavaScript SDK for Desklog Server communication. Works in both browser and Node.js environments with minimal dependencies.

## Features

- **Universal**: Works in browsers and Node.js
- **Lightweight**: Minimal dependencies (only `ws` for Node.js WebSockets)
- **Modern**: Uses native Fetch API and WebSocket API
- **Robust**: Built-in reconnection, error handling, and timeouts
- **TypeScript Ready**: Includes TypeScript definitions

## Installation

```bash
npm install desklog-sdk
```

## Quick Start

### ES Modules (Recommended)

```javascript
import DesklogClient from 'desklog-sdk';

const client = new DesklogClient({
    host: '127.0.0.1',
    httpPort: 3000,
    udpPort: 3001
});

// HTTP request
const status = await client.getStatus();
console.log('Server status:', status);

// WebSocket connection
await client.setupWebSocket((message) => {
    console.log('Received:', message);
});

await client.sendWebSocketMessage('Hello server!');

// UDP packet (Node.js only)
await client.sendUdpPacket(Buffer.from('UDP message'));
```

### CommonJS (Node.js)

```javascript
const createDesklogClient = require('desklog-sdk');

const client = createDesklogClient({
    host: '127.0.0.1',
    httpPort: 3000,
    udpPort: 3001
});

// Same API as ES modules
```

### Browser (UMD)

```html
<script src="./browser.js"></script>
<script>
const client = new DesklogClient();

// Note: UDP is not available in browsers
client.getStatus().then(status => {
    console.log('Server status:', status);
});
</script>
```

## API Reference

### Constructor

```javascript
new DesklogClient(config)
```

**Config options:**
- `host` (string): Server hostname (default: '127.0.0.1')
- `httpPort` (number): HTTP port (default: 3000)
- `udpPort` (number): UDP port (default: 3001)
- `timeout` (number): Request timeout in ms (default: 30000)
- `maxReconnectAttempts` (number): WebSocket reconnection attempts (default: 5)
- `reconnectDelay` (number): Base reconnection delay in ms (default: 1000)

### Methods

#### UDP Operations

```javascript
// Send UDP packet (Node.js only)
await client.sendUdpPacket(data);

// Batch send multiple packets (Node.js only)
const results = await client.sendUdpPacketBatch([data1, data2, data3]);
```

#### WebSocket Operations

```javascript
// Setup WebSocket connection
await client.setupWebSocket(messageHandler, options);

// Send WebSocket message
await client.sendWebSocketMessage(message);

// Teardown WebSocket connection
await client.teardownWebSocket();

// Check connection status
const isConnected = client.isWebSocketConnected();
```

**WebSocket options:**
- `autoReconnect` (boolean): Enable auto-reconnection (default: true)
- `keepAlive` (boolean): Enable keep-alive pings (default: true, Node.js only)

#### HTTP Operations

```javascript
// Send HTTP request
const response = await client.sendHttpMessage('/api/data', 'POST', { key: 'value' });

// Receive JSON response
const data = await client.receiveHttpMessage('/api/data');

// Get server status (convenience method)
const status = await client.getStatus();
```

#### Utility Methods

```javascript
// Get connection information
const info = client.getConnectionInfo();

// Clean up resources
await client.cleanup(); // Browser
await client.destroy();  // Node.js
```

## Environment Differences

### Browser Environment
- **UDP**: Not supported due to browser security restrictions
- **WebSocket**: Uses native WebSocket API
- **HTTP**: Uses native Fetch API
- **Bundle size**: ~3KB minified + gzipped (excluding WebSocket library)

### Node.js Environment
- **UDP**: Full support using `dgram` module
- **WebSocket**: Uses `ws` library (only external dependency)
- **HTTP**: Uses native Fetch API (Node.js 18+)
- **Keep-alive**: WebSocket ping/pong support

## Error Handling

The SDK includes comprehensive error handling:

```javascript
try {
    await client.sendUdpPacket(data);
} catch (error) {
    if (error.message.includes('timeout')) {
        console.log('UDP send timeout');
    } else {
        console.log('UDP error:', error.message);
    }
}
```

## WebSocket Reconnection

Automatic reconnection with exponential backoff:

```javascript
await client.setupWebSocket(
    (message) => console.log(message),
    {
        autoReconnect: true,
        maxReconnectAttempts: 10,
        reconnectDelay: 2000
    }
);
```

## TypeScript Support

```typescript
import DesklogClient from 'desklog-sdk';

interface ServerStatus {
    version: string;
    status: string;
}

const client = new DesklogClient();
const status = await client.receiveHttpMessage<ServerStatus>('/status');
```

## License

MIT License - see LICENSE file for details.