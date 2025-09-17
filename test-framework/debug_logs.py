#!/usr/bin/env python3
"""
Debug script to check log queue status
"""
import requests

def check_memory_logs():
    """Check logs from memory queue"""
    try:
        # First check if we can access a different endpoint
        response = requests.get('http://127.0.0.1:5000/api/server/status')
        print(f"Server status: {response.json()}")
        
        # Try to trigger some activity
        print("Getting server logs...")
        response = requests.get('http://127.0.0.1:5000/api/server/logs?limit=10')
        logs = response.json()
        print(f"Logs response: {logs}")
        
        # Check if the server is producing logs by looking at the log capture
        print("Checking if we can access the server via HTTP...")
        try:
            rust_response = requests.get('http://127.0.0.1:3000/status', timeout=2)
            print(f"Rust server /status response: {rust_response.status_code}")
        except Exception as e:
            print(f"Cannot access Rust server: {e}")
            
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_memory_logs()