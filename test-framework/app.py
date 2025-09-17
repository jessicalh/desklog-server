#!/usr/bin/env python3

from flask import Flask, render_template, jsonify, request, redirect, url_for
import psutil
import subprocess
import os
import signal
import atexit
import logging
import threading
import queue
import time
import socket
import sys
from datetime import datetime

# Import our configuration management system
try:
    from config_manager import create_test_manager, TEST_SCENARIOS
except ImportError as e:
    print(f"Error importing config_manager: {e}")
    print("Please ensure config_manager.py is in the same directory and all dependencies are installed")
    print("Run: python3 -m pip install -r requirements.txt")
    exit(1)

# Import log ingestion system
try:
    from log_ingestion import get_log_ingestion_manager
except ImportError as e:
    print(f"Error importing log_ingestion: {e}")
    exit(1)

app = Flask(__name__)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global test configuration manager
test_config_manager = None

# Global log ingestion manager
log_ingestion_manager = None

class ProcessManager:
    def __init__(self):
        self.rust_server_process = None
        self.rust_server_pid = None
        self.log_queue = queue.Queue(maxsize=1000)  # Store last 1000 log entries
        self.log_threads = []
        self.is_capturing_logs = False
        self.log_lock = threading.Lock()
        # Register cleanup on exit
        atexit.register(self.cleanup_on_exit)
    
    def _log_reader_thread(self, stream, stream_name):
        """Thread function to read logs from stdout/stderr"""
        try:
            while self.is_capturing_logs and self.rust_server_process and self.rust_server_process.poll() is None:
                line = stream.readline()
                if line:
                    # Decode if bytes, strip whitespace
                    if isinstance(line, bytes):
                        line = line.decode('utf-8', errors='replace')
                    line = line.strip()
                    
                    if line:  # Only log non-empty lines
                        timestamp = datetime.now().isoformat()
                        log_entry = {
                            'timestamp': timestamp,
                            'stream': stream_name,
                            'message': line,
                            'level': self._extract_log_level(line)
                        }
                        
                        with self.log_lock:
                            try:
                                # Add to queue, removing old entries if full
                                if self.log_queue.full():
                                    try:
                                        self.log_queue.get_nowait()
                                    except queue.Empty:
                                        pass
                                self.log_queue.put_nowait(log_entry)
                            except queue.Full:
                                pass  # Skip if queue is full
                else:
                    time.sleep(0.1)  # Small delay to prevent busy waiting
        except Exception as e:
            logger.error(f"Error in log reader thread for {stream_name}: {e}")
    
    def _extract_log_level(self, line):
        """Extract log level from log line"""
        line_lower = line.lower()
        if 'error' in line_lower or 'err' in line_lower:
            return 'error'
        elif 'warn' in line_lower:
            return 'warn'
        elif 'info' in line_lower:
            return 'info'
        elif 'debug' in line_lower:
            return 'debug'
        elif 'trace' in line_lower:
            return 'trace'
        else:
            return 'info'  # Default level
    
    def _start_log_capture(self):
        """Start capturing logs from the server process"""
        if not self.rust_server_process or self.is_capturing_logs:
            return
        
        self.is_capturing_logs = True
        
        # Start threads to read stdout and stderr
        stdout_thread = threading.Thread(
            target=self._log_reader_thread,
            args=(self.rust_server_process.stdout, 'stdout'),
            daemon=True
        )
        stderr_thread = threading.Thread(
            target=self._log_reader_thread,
            args=(self.rust_server_process.stderr, 'stderr'),
            daemon=True
        )
        
        self.log_threads = [stdout_thread, stderr_thread]
        stdout_thread.start()
        stderr_thread.start()
        
        logger.info("Started log capture threads")
    
    def _stop_log_capture(self):
        """Stop capturing logs"""
        self.is_capturing_logs = False
        self.log_threads = []
        logger.info("Stopped log capture")
    
    def get_recent_logs(self, limit=100):
        """Get recent log entries"""
        logs = []
        temp_queue = queue.Queue()
        
        with self.log_lock:
            # Get all items from queue
            while not self.log_queue.empty():
                try:
                    log_entry = self.log_queue.get_nowait()
                    logs.append(log_entry)
                    temp_queue.put(log_entry)
                except queue.Empty:
                    break
            
            # Put items back in queue
            while not temp_queue.empty():
                try:
                    self.log_queue.put_nowait(temp_queue.get_nowait())
                except queue.Full:
                    break
        
        # Return most recent entries (up to limit)
        return logs[-limit:] if len(logs) > limit else logs
    
    def clear_logs(self):
        """Clear the log queue"""
        with self.log_lock:
            while not self.log_queue.empty():
                try:
                    self.log_queue.get_nowait()
                except queue.Empty:
                    break
    
    def cleanup_on_exit(self):
        """Cleanup running processes when Flask shuts down"""
        self._stop_log_capture()
        if self.rust_server_process and self.rust_server_pid:
            try:
                print(f"\n🧹 Cleaning up Rust server process (PID: {self.rust_server_pid})...")
                os.kill(self.rust_server_pid, signal.SIGTERM)
                self.rust_server_process.wait(timeout=5)
                print("✓ Rust server stopped gracefully")
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.kill(self.rust_server_pid, signal.SIGKILL)
                    print("✓ Rust server force stopped")
                except ProcessLookupError:
                    pass
            except Exception as e:
                print(f"⚠ Error during cleanup: {e}")
    
    def start_rust_server(self, config_path="../config.toml"):
        """Start the Rust server process"""
        try:
            # Check if already running
            if self.rust_server_process and self.rust_server_pid:
                try:
                    # Verify process is still alive
                    process = psutil.Process(self.rust_server_pid)
                    if process.is_running():
                        return {
                            "status": "already_running",
                            "pid": self.rust_server_pid,
                            "timestamp": datetime.now().isoformat()
                        }
                except psutil.NoSuchProcess:
                    # Process died, clean up references
                    self.rust_server_process = None
                    self.rust_server_pid = None
            
            # Check if cargo is available
            try:
                subprocess.run(["cargo", "--version"], 
                             capture_output=True, check=True, timeout=5)
            except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
                return {
                    "status": "error",
                    "error": "Cargo not found. Please install Rust and Cargo.",
                    "timestamp": datetime.now().isoformat()
                }
            
            # Change to parent directory to run cargo
            parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            
            # Verify Cargo.toml exists
            if not os.path.exists(os.path.join(parent_dir, "Cargo.toml")):
                return {
                    "status": "error",
                    "error": f"Cargo.toml not found in {parent_dir}",
                    "timestamp": datetime.now().isoformat()
                }
            
            # Start the Rust server using release binary for better performance
            release_binary = os.path.join(parent_dir, "target", "release", "desklog-server")

            # Build release binary if not exists
            if not os.path.exists(release_binary):
                build_result = subprocess.run(
                    ["cargo", "build", "--release"],
                    cwd=parent_dir,
                    capture_output=True,
                    text=True,
                    timeout=60
                )
                if build_result.returncode != 0:
                    return {
                        "status": "error",
                        "error": f"Failed to build release binary: {build_result.stderr}",
                        "timestamp": datetime.now().isoformat()
                    }

            self.rust_server_process = subprocess.Popen(
                [release_binary],
                cwd=parent_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,  # Ensure text mode for easier handling
                bufsize=1,  # Line buffering
                env={**os.environ, "RUST_LOG": "info"}
            )
            self.rust_server_pid = self.rust_server_process.pid
            
            # Start capturing logs
            self.clear_logs()  # Clear any previous logs
            self._start_log_capture()
            
            return {
                "status": "started",
                "pid": self.rust_server_pid,
                "timestamp": datetime.now().isoformat()
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }
    
    def stop_rust_server(self, graceful=True):
        """Stop the Rust server process"""
        if not self.rust_server_process or not self.rust_server_pid:
            return {"status": "not_running"}
        
        try:
            # Stop log capture first
            self._stop_log_capture()
            
            if graceful:
                # Send SIGTERM for graceful shutdown
                os.kill(self.rust_server_pid, signal.SIGTERM)
                signal_type = "SIGTERM"
            else:
                # Send SIGKILL for force shutdown
                os.kill(self.rust_server_pid, signal.SIGKILL)
                signal_type = "SIGKILL"
            
            # Wait for process to terminate
            self.rust_server_process.wait(timeout=10)
            
            result = {
                "status": "stopped",
                "signal": signal_type,
                "timestamp": datetime.now().isoformat()
            }
            
            self.rust_server_process = None
            self.rust_server_pid = None
            
            return result
            
        except subprocess.TimeoutExpired:
            # Force kill if graceful shutdown times out
            self.rust_server_process.kill()
            result = {
                "status": "force_killed",
                "reason": "graceful_timeout",
                "timestamp": datetime.now().isoformat()
            }
            
            self.rust_server_process = None
            self.rust_server_pid = None
            
            return result
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }
    
    def get_server_status(self):
        """Get current status of the Rust server"""
        if not self.rust_server_pid:
            return {"status": "not_running"}
        
        try:
            process = psutil.Process(self.rust_server_pid)
            return {
                "status": "running",
                "pid": self.rust_server_pid,
                "cpu_percent": process.cpu_percent(),
                "memory_mb": process.memory_info().rss / 1024 / 1024,
                "create_time": datetime.fromtimestamp(process.create_time()).isoformat(),
                "num_threads": process.num_threads()
            }
        except psutil.NoSuchProcess:
            # Process no longer exists
            self.rust_server_process = None
            self.rust_server_pid = None
            return {"status": "not_running"}
        except Exception as e:
            return {
                "status": "error",
                "error": str(e)
            }

# Global process manager instance
process_manager = ProcessManager()

# Global shutdown flag
shutdown_requested = False

def check_port_in_use(host, port):
    """Check if a port is already in use"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return False
        except OSError:
            return True

def signal_handler(signum, frame):
    """Handle SIGTERM and SIGINT signals for graceful shutdown"""
    global shutdown_requested
    signal_name = 'SIGTERM' if signum == signal.SIGTERM else 'SIGINT' 
    print(f"\n🛑 Received {signal_name} signal. Initiating graceful shutdown...")
    shutdown_requested = True
    
    # Stop log ingestion
    global log_ingestion_manager
    if log_ingestion_manager:
        try:
            log_ingestion_manager.stop_ingestion()
            print("✓ Log ingestion stopped")
        except Exception as e:
            print(f"⚠ Error stopping log ingestion: {e}")
    
    # Cleanup process manager
    try:
        process_manager.cleanup_on_exit()
        print("✓ Process manager cleaned up")
    except Exception as e:
        print(f"⚠ Error during process cleanup: {e}")
    
    print("👋 Test framework shutdown complete")
    sys.exit(0)

@app.route('/')
def index():
    """Redirect to server control page"""
    return redirect(url_for('server_control'))

@app.route('/server-control')
def server_control():
    """Server control page"""
    return render_template('server_control.html')

@app.route('/server-status')
def server_status():
    """Server status page"""
    return render_template('server_status.html')

@app.route('/system-info')  
def system_info():
    """System information page"""
    return render_template('system_info.html')

@app.route('/run-tests')
def run_tests():
    """Test runner page"""
    return render_template('run_tests.html')

@app.route('/log-search')
def log_search():
    """Log search page"""
    return render_template('log_search.html')

@app.route('/api/server/start', methods=['POST'])
def start_server():
    """API endpoint to start the Rust server"""
    return jsonify(process_manager.start_rust_server())

@app.route('/api/server/stop', methods=['POST'])
def stop_server():
    """API endpoint to stop the Rust server"""
    graceful = request.json.get('graceful', True) if request.json else True
    return jsonify(process_manager.stop_rust_server(graceful=graceful))

@app.route('/api/server/status', methods=['GET'])
def api_server_status():
    """API endpoint to get server status"""
    return jsonify(process_manager.get_server_status())

@app.route('/api/server/logs', methods=['GET'])
def api_server_logs():
    """API endpoint to get recent server logs from database"""
    limit = request.args.get('limit', 100, type=int)
    
    global log_ingestion_manager
    if log_ingestion_manager:
        # Get logs from database
        logs = log_ingestion_manager.get_recent_logs(limit=limit)
        # Convert to the format expected by the UI
        formatted_logs = []
        for log in logs:
            formatted_logs.append({
                'timestamp': log.get('raw_timestamp', log['datetime']),
                'stream': log['stream'],
                'message': log['log_content'],
                'level': log['log_level']
            })
        
        return jsonify({
            "logs": formatted_logs,
            "total_count": len(formatted_logs),
            "timestamp": datetime.now().isoformat()
        })
    else:
        # Fallback to memory queue if ingestion not available
        logs = process_manager.get_recent_logs(limit=limit)
        return jsonify({
            "logs": logs,
            "total_count": len(logs),
            "timestamp": datetime.now().isoformat()
        })

@app.route('/api/server/logs/clear', methods=['POST'])
def api_clear_logs():
    """API endpoint to clear server logs"""
    process_manager.clear_logs()
    return jsonify({
        "status": "success",
        "message": "Logs cleared",
        "timestamp": datetime.now().isoformat()
    })

@app.route('/api/server/logs/debug', methods=['GET'])
def api_debug_logs():
    """DEBUG: Direct access to ProcessManager memory queue"""
    limit = request.args.get('limit', 10, type=int)
    
    # Force access to memory queue instead of database
    logs = process_manager.get_recent_logs(limit=limit)
    
    # Also check queue size and capture status
    debug_info = {
        "queue_size": process_manager.log_queue.qsize(),
        "is_capturing": process_manager.is_capturing_logs,
        "server_running": process_manager.rust_server_process is not None,
        "server_pid": process_manager.rust_server_pid,
        "log_threads_count": len(process_manager.log_threads) if process_manager.log_threads else 0
    }
    
    return jsonify({
        "logs": logs,
        "debug_info": debug_info,
        "total_count": len(logs),
        "timestamp": datetime.now().isoformat()
    })

@app.route('/api/logs/search', methods=['GET'])
def api_logs_search():
    """API endpoint for searching logs with filters"""
    global log_ingestion_manager
    if not log_ingestion_manager:
        return jsonify({"error": "Log ingestion not available"}), 500
    
    # Get filter parameters
    start_datetime = request.args.get('start_datetime')
    end_datetime = request.args.get('end_datetime')
    search_text = request.args.get('search_text')
    log_levels_str = request.args.get('log_levels')
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)
    
    # Parse log levels
    log_levels = None
    if log_levels_str:
        log_levels = [level.strip() for level in log_levels_str.split(',') if level.strip()]
    
    try:
        # Perform search using log ingestion manager
        results, total_count = log_ingestion_manager.search_logs(
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            search_text=search_text,
            log_levels=log_levels,
            limit=limit,
            offset=offset
        )
        
        return jsonify({
            "results": results,
            "total_count": total_count,
            "timestamp": datetime.now().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error in log search: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/logs/recent', methods=['GET'])
def api_logs_recent():
    """API endpoint for getting recent logs"""
    global log_ingestion_manager
    if not log_ingestion_manager:
        return jsonify({"error": "Log ingestion not available"}), 500
    
    limit = request.args.get('limit', 100, type=int)
    
    try:
        results = log_ingestion_manager.get_recent_logs(limit=limit)
        
        return jsonify({
            "results": results,
            "total_count": len(results),
            "timestamp": datetime.now().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error loading recent logs: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/api/system/info', methods=['GET'])
def api_system_info():
    """API endpoint to get system information"""
    return jsonify({
        "cpu_count": psutil.cpu_count(),
        "cpu_percent": psutil.cpu_percent(interval=1),
        "memory": {
            "total_gb": psutil.virtual_memory().total / 1024 / 1024 / 1024,
            "available_gb": psutil.virtual_memory().available / 1024 / 1024 / 1024,
            "percent": psutil.virtual_memory().percent
        },
        "timestamp": datetime.now().isoformat()
    })

# Configuration Management Routes
@app.route('/config-management')
def config_management():
    """Configuration management page"""
    return render_template('config_management.html')

@app.route('/api/config/scenarios', methods=['GET'])
def get_config_scenarios():
    """Get available configuration scenarios"""
    global test_config_manager
    if test_config_manager is None:
        return jsonify({"error": "Configuration manager not initialized"}), 500
    
    scenarios = test_config_manager.list_scenarios()
    current = test_config_manager.get_current_scenario()
    
    return jsonify({
        "scenarios": scenarios,
        "current_scenario": current,
        "predefined_scenarios": list(TEST_SCENARIOS.keys())
    })

@app.route('/api/config/current', methods=['GET'])
def get_current_config():
    """Get current configuration"""
    global test_config_manager
    if test_config_manager is None:
        return jsonify({"error": "Configuration manager not initialized"}), 500
    
    try:
        config = test_config_manager.config_manager.get_config()
        return jsonify({
            "config": config.model_dump(by_alias=True),
            "active_scenario": test_config_manager.get_current_scenario()
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/config/apply-scenario', methods=['POST'])
def apply_config_scenario():
    """Apply a configuration scenario"""
    global test_config_manager
    if test_config_manager is None:
        return jsonify({"error": "Configuration manager not initialized"}), 500
    
    data = request.get_json()
    scenario_name = data.get('scenario_name')
    
    if not scenario_name:
        return jsonify({"error": "scenario_name is required"}), 400
    
    try:
        success = test_config_manager.apply_test_scenario(scenario_name)
        if success:
            return jsonify({
                "status": "success",
                "message": f"Applied scenario '{scenario_name}'",
                "active_scenario": scenario_name,
                "timestamp": datetime.now().isoformat()
            })
        else:
            return jsonify({
                "status": "error",
                "message": f"Failed to apply scenario '{scenario_name}'"
            }), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/config/restore', methods=['POST'])
def restore_config():
    """Restore original configuration"""
    global test_config_manager
    if test_config_manager is None:
        return jsonify({"error": "Configuration manager not initialized"}), 500
    
    try:
        success = test_config_manager.restore_original_config()
        if success:
            return jsonify({
                "status": "success",
                "message": "Restored original configuration",
                "active_scenario": None,
                "timestamp": datetime.now().isoformat()
            })
        else:
            return jsonify({
                "status": "error",
                "message": "Failed to restore original configuration"
            }), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/config/create-scenario', methods=['POST'])
def create_config_scenario():
    """Create a custom configuration scenario"""
    global test_config_manager
    if test_config_manager is None:
        return jsonify({"error": "Configuration manager not initialized"}), 500
    
    data = request.get_json()
    scenario_name = data.get('scenario_name')
    overrides = data.get('overrides', {})
    
    if not scenario_name:
        return jsonify({"error": "scenario_name is required"}), 400
    
    try:
        config_path = test_config_manager.create_test_scenario(scenario_name, overrides)
        return jsonify({
            "status": "success",
            "message": f"Created scenario '{scenario_name}'",
            "config_path": config_path,
            "timestamp": datetime.now().isoformat()
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/config/logging/components', methods=['POST'])
def update_logging_components():
    """Update logging component configuration"""
    global test_config_manager
    if test_config_manager is None:
        return jsonify({"error": "Configuration manager not initialized"}), 500
    
    data = request.get_json()
    components = data.get('components', {})
    
    try:
        # Create a logging-specific override
        overrides = {
            "logging": {
                "components": components
            }
        }
        
        scenario_name = f"custom_logging_{int(datetime.now().timestamp())}"
        test_config_manager.create_test_scenario(scenario_name, overrides)
        success = test_config_manager.apply_test_scenario(scenario_name)
        
        if success:
            return jsonify({
                "status": "success",
                "message": "Updated logging components",
                "scenario_name": scenario_name,
                "timestamp": datetime.now().isoformat()
            })
        else:
            return jsonify({
                "status": "error",
                "message": "Failed to update logging components"
            }), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/system/shutdown', methods=['POST'])
def shutdown_system():
    """API endpoint to shutdown the test framework"""
    global shutdown_requested
    
    def shutdown_worker():
        """Worker function to perform shutdown in background"""
        time.sleep(1)  # Give time for response to be sent
        signal_handler(signal.SIGTERM, None)
    
    # Start shutdown in background thread
    shutdown_thread = threading.Thread(target=shutdown_worker, daemon=True)
    shutdown_thread.start()
    
    return jsonify({
        "status": "success",
        "message": "Test framework shutdown initiated",
        "timestamp": datetime.now().isoformat()
    })

@app.route('/api/logs/clear-database', methods=['POST'])
def clear_log_database():
    """API endpoint to clear the log database"""
    # Check if Rust server is running
    server_status = process_manager.get_server_status()
    if server_status.get("status") != "running":
        return jsonify({
            "status": "error",
            "message": "Cannot clear database while Rust server is not running"
        }), 400
    
    global log_ingestion_manager
    if not log_ingestion_manager:
        return jsonify({
            "status": "error", 
            "message": "Log ingestion manager not available"
        }), 500
    
    try:
        # Clear the database
        deleted_count = log_ingestion_manager.clear_logs()
        
        return jsonify({
            "status": "success",
            "message": f"Cleared {deleted_count} log entries from database",
            "deleted_count": deleted_count,
            "timestamp": datetime.now().isoformat()
        })
        
    except Exception as e:
        logger.error(f"Error clearing log database: {e}")
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500

if __name__ == '__main__':
    host = '127.0.0.1'
    port = 5001
    
    # Check if port is already in use (but skip if we're in Flask's reloader)
    if not os.environ.get('WERKZEUG_RUN_MAIN') and check_port_in_use(host, port):
        print("=" * 60)
        print("⚠️  EXISTING INSTANCE RUNNING")
        print("=" * 60)
        print(f"Port {port} is already in use by another instance of the test framework.")
        print("Please stop the existing instance or use a different port.")
        print("=" * 60)
        sys.exit(1)
    
    # Register signal handlers for graceful shutdown
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    # Initialize test configuration manager
    try:
        test_config_manager = create_test_manager("../config.toml")
        logger.info("Test configuration manager initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize test configuration manager: {e}")
        print("Warning: Configuration management features will be disabled")
        test_config_manager = None
    
    # Initialize log ingestion manager
    try:
        log_ingestion_manager = get_log_ingestion_manager()
        log_ingestion_manager.start_ingestion(process_manager)
        logger.info("Log ingestion manager initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize log ingestion manager: {e}")
        print("Warning: Log ingestion features will be disabled")
        log_ingestion_manager = None
    
    print("=" * 60)
    print("🧪 Desklog Test Framework Server Starting")
    print("=" * 60)
    print(f"Host: {host}")
    print(f"Port: {port}")
    print(f"URL:  http://{host}:{port}")
    print("=" * 60)
    if test_config_manager:
        print("✅ Configuration management: ENABLED")
        print(f"📋 Available test scenarios: {len(test_config_manager.list_scenarios())}")
    else:
        print("⚠️  Configuration management: DISABLED")
    
    if log_ingestion_manager:
        print("✅ Log ingestion: ENABLED")
        print("📊 Server logs will be stored in SQLite database")
    else:
        print("⚠️  Log ingestion: DISABLED")
    print("=" * 60)
    print("Press Ctrl+C to stop the server")
    print()
    
    app.run(debug=True, host=host, port=port)