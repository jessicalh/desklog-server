# Multi-Server Rust Application

A Rust application that runs three concurrent servers (HTTP, WebSocket, and UDP) with all data flowing through a shared, unbounded channel for background processing. The application is fully configurable via TOML configuration files.

## Features

- **HTTP Server**: Provides a `/status` endpoint returning version information
- **WebSocket Server**: Accepts WebSocket connections with configurable timeouts and message size limits
- **UDP Server**: Listens for UDP packets with configurable buffer sizes and timeouts
- **Shared Channel**: All servers write to the same unbounded, thread-safe channel
- **Background Processing**: A simple loop processes each message individually from the shared channel
- **TOML Configuration**: All server settings (ports, timeouts, buffer sizes) are configurable

## Architecture

The application follows Rust best practices for 2024-2025:

- **HTTP/WebSocket**: Built with Axum framework (recommended for modern Rust web development)
- **UDP**: Uses Tokio's async UDP socket implementation
- **Concurrency**: All servers run concurrently using Tokio's async runtime
- **Channel**: Uses `tokio::sync::mpsc::unbounded_channel` for thread-safe message passing

## Usage

### Running the Server

```bash
cargo run
```

The application will read `config.toml` and start all three servers using the configured addresses and ports:
- HTTP server: http://[bind_ip]:[port] (default: http://127.0.0.1:3000)
- WebSocket server: ws://[bind_ip]:[port]/ws (default: ws://127.0.0.1:3000/ws)  
- UDP server: [bind_ip]:[port] (default: 127.0.0.1:3001)

**Note**: The `config.toml` file must be present in the same directory as the executable.

### Testing

#### HTTP Endpoint
```bash
curl http://127.0.0.1:3000/status
```

Response (version comes from `config.toml`):
```json
{
  "version": "1.0.0",
  "status": "running"
}
```

#### WebSocket
Connect to `ws://127.0.0.1:3000/ws` and send text or binary messages. Messages larger than `max_message_size` will be rejected.

#### UDP
Send UDP packets to `127.0.0.1:3001`:
```bash
echo "test message" | nc -u 127.0.0.1 3001
```

#### Automated Testing
Run the configuration-aware Python test script:
```bash
python3 test_servers.py
```

The test script reads `config.toml` to determine the correct server addresses and ports.

### Shutdown Testing
Test graceful shutdown behavior:
```bash
./test_shutdown.sh
```

Or manually test:
```bash
# Start server
RUST_LOG=info cargo run &

# Send some requests
curl http://127.0.0.1:3000/status
echo "test" | nc -u 127.0.0.1 3001

# Send SIGTERM for graceful shutdown
kill -TERM $!

# Or send SIGINT (Ctrl+C)
kill -INT $!
```

#### Shutdown Behavior
1. **Signal Reception**: Server catches SIGTERM or SIGINT (Ctrl+C)
2. **Shutdown Broadcast**: All server components receive shutdown signal via broadcast channel
3. **Graceful Termination**: 
   - HTTP server stops accepting new connections and finishes current requests
   - UDP server exits its receive loop
   - WebSocket connections are closed gracefully
   - Message processor completes current message and exits
4. **Timeout Handling**: If graceful shutdown exceeds `graceful_shutdown_timeout_ms`, tasks are aborted
5. **Force Shutdown**: If abort doesn't complete within `force_shutdown_timeout_ms`, process terminates

The shutdown process ensures no data loss by allowing the current message to complete processing.

## Configuration

The application uses a `config.toml` file for all settings. Here's the configuration structure:

```toml
[server]
version = "1.0.0"

[http]
bind_ip = "127.0.0.1"
port = 3000
request_timeout_ms = 30000
shutdown_timeout_ms = 10000

[websocket]
ping_interval_ms = 30000
connection_timeout_ms = 300000
max_message_size = 65536

[udp]
bind_ip = "127.0.0.1"
port = 3001
buffer_size = 1024
socket_timeout_ms = 5000

[shutdown]
graceful_shutdown_timeout_ms = 30000
force_shutdown_timeout_ms = 10000
```

### Configuration Sections

#### `[server]`
- `version`: Application version returned by the `/status` endpoint

#### `[http]`
- `bind_ip`: IP address to bind the HTTP server
- `port`: Port for the HTTP server
- `request_timeout_ms`: Request timeout in milliseconds
- `shutdown_timeout_ms`: Graceful shutdown timeout in milliseconds

#### `[websocket]`
- `ping_interval_ms`: WebSocket ping interval
- `connection_timeout_ms`: WebSocket connection timeout
- `max_message_size`: Maximum WebSocket message size in bytes

#### `[udp]`
- `bind_ip`: IP address to bind the UDP server
- `port`: Port for the UDP server
- `buffer_size`: UDP receive buffer size
- `socket_timeout_ms`: UDP socket timeout in milliseconds

#### `[shutdown]`
- `graceful_shutdown_timeout_ms`: Maximum time to wait for graceful shutdown
- `force_shutdown_timeout_ms`: Maximum time to wait for forced shutdown after graceful timeout

## Dependencies

- `tokio`: Async runtime with full features including signal handling
- `axum`: Modern web framework with native WebSocket support and graceful shutdown
- `tower-http`: HTTP middleware (CORS)
- `serde` & `serde_json`: JSON serialization
- `config`: Configuration management library
- `toml`: TOML parsing support
- `tracing` & `tracing-subscriber`: Structured logging with configurable levels

## Data Flow

1. HTTP requests, WebSocket messages, and UDP packets are received by their respective servers
2. All data is converted to a `ServerMessage` enum and sent to the shared unbounded channel
3. A background processing loop handles each message individually as it arrives
4. The processor uses `tokio::select!` to handle both messages and shutdown signals
5. Currently, the processor logs received data, but can be extended for any processing logic

## Code Structure

- **Configuration structs**: Full TOML-based configuration with validation
- `ServerMessage` enum: Represents data from different server types
- `start_http_server()`: HTTP and WebSocket server using Axum with configurable timeouts
- `start_udp_server()`: UDP server with configurable buffer sizes and timeouts
- **Background processor**: Simple loop that processes messages individually
- **Error handling**: Comprehensive timeout and error handling throughout
- All servers run concurrently using `tokio::select!`

## Key Features

### Graceful Shutdown (SIGTERM/SIGINT Handling)
- **Cross-platform signal handling**: Supports both SIGTERM and SIGINT (Ctrl+C)
- **Coordinated shutdown**: Uses broadcast channels to signal all components simultaneously
- **Configurable timeouts**: Graceful shutdown timeout followed by force shutdown timeout
- **Inner loop integration**: UDP server loop and message processor respond to shutdown signals
- **Task completion tracking**: Uses mpsc channels to ensure all tasks complete before exit
- **Axum integration**: HTTP server uses Axum's built-in graceful shutdown support

### Timeouts and Resilience
- WebSocket connections have configurable timeouts
- UDP sockets use timeout for non-blocking operation  
- Message size limits prevent resource exhaustion
- Comprehensive error handling and structured logging with `tracing`

### Performance Optimizations
- Simple single-message processing loop
- Unbounded channel for high throughput
- SO_REUSEPORT ready (can be extended for multi-core scaling)
- Efficient async I/O throughout