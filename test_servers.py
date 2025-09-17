#!/usr/bin/env python3

import asyncio
import websockets
import requests
import socket
import json
import time
import toml

def load_config():
    """Load configuration from config.toml"""
    try:
        with open("config.toml", "r") as f:
            return toml.load(f)
    except Exception as e:
        print(f"Failed to load config.toml: {e}")
        return None

async def test_websocket(config):
    """Test WebSocket server"""
    try:
        http_config = config["http"]
        ws_url = f"ws://{http_config['bind_ip']}:{http_config['port']}/ws"
        async with websockets.connect(ws_url) as websocket:
            await websocket.send("Hello WebSocket!")
            print("✓ WebSocket message sent")
    except Exception as e:
        print(f"✗ WebSocket error: {e}")

def test_http(config):
    """Test HTTP server"""
    try:
        http_config = config["http"]
        url = f"http://{http_config['bind_ip']}:{http_config['port']}/status"
        response = requests.get(url)
        data = response.json()
        print(f"✓ HTTP status endpoint: {data}")
        
        # Verify the version matches config
        if data["version"] == config["server"]["version"]:
            print("✓ Version matches configuration")
        else:
            print("✗ Version mismatch")
    except Exception as e:
        print(f"✗ HTTP error: {e}")

def test_udp(config):
    """Test UDP server"""
    try:
        udp_config = config["udp"]
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(b"Hello UDP!", (udp_config["bind_ip"], udp_config["port"]))
        sock.close()
        print("✓ UDP message sent")
    except Exception as e:
        print(f"✗ UDP error: {e}")

async def main():
    print("Testing configuration-driven servers...")
    print()
    
    # Load configuration
    config = load_config()
    if not config:
        print("Cannot proceed without configuration")
        return
    
    print(f"Configuration loaded: {config['server']['version']}")
    print(f"HTTP: {config['http']['bind_ip']}:{config['http']['port']}")
    print(f"UDP: {config['udp']['bind_ip']}:{config['udp']['port']}")
    print()
    
    # Give server time to start
    time.sleep(1)
    
    # Test HTTP
    test_http(config)
    
    # Test UDP
    test_udp(config)
    
    # Test WebSocket
    await test_websocket(config)
    
    print()
    print("Tests completed!")

if __name__ == "__main__":
    asyncio.run(main())