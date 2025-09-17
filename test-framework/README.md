# Desklog Test Framework

A Flask-based web dashboard for managing and monitoring the Desklog Server.

## Setup

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. (Optional) Check setup:
```bash
python3 test_setup.py
```

3. Run the Flask server:
```bash
./go.sh
```
Or manually:
```bash
python3 app.py
```

4. Open browser to: http://127.0.0.1:5000

## Features

### Server Control
- Start/stop the Rust server process
- Graceful and force shutdown options
- Real-time process status monitoring

### Monitoring
- CPU and memory usage of the Rust server
- Thread count and uptime tracking
- System-level resource monitoring
- Activity logging

### API Endpoints

- `POST /api/server/start` - Start the Rust server
- `POST /api/server/stop` - Stop the Rust server (with graceful option)
- `GET /api/server/status` - Get server status and metrics
- `GET /api/system/info` - Get system information

## Architecture

- **Flask**: Web framework and API server
- **psutil**: Process monitoring and system information
- **subprocess**: Process spawning and control
- **HTML/CSS/JS**: Dashboard frontend with auto-refresh

## Usage

The dashboard provides a web interface to:
1. Start the Rust server with `cargo run`
2. Monitor its resource usage in real-time
3. Stop it gracefully (SIGTERM) or forcefully (SIGKILL)
4. View activity logs and system metrics