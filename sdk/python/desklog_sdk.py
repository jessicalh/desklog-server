import socket
import requests
import websocket
import threading
import json
from typing import Optional, Dict, Any


class DesklogSDK:
    """Python SDK for Desklog Server communication"""
    
    def __init__(self, host: str = "127.0.0.1", http_port: int = 3000, udp_port: int = 3001):
        self.host = host
        self.http_port = http_port
        self.udp_port = udp_port
        self.websocket_connection: Optional[websocket.WebSocket] = None
        self._ws_thread: Optional[threading.Thread] = None
        self._ws_running = False
    
    def send_udp_packet(self, data: bytes) -> bool:
        """Send a UDP packet to the server"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.sendto(data, (self.host, self.udp_port))
            sock.close()
            return True
        except Exception as e:
            print(f"UDP send error: {e}")
            return False
    
    def setup_websocket(self, on_message_callback=None, on_error_callback=None) -> bool:
        """Set up WebSocket connection to the server"""
        try:
            ws_url = f"ws://{self.host}:{self.http_port}/ws"
            
            def on_message(ws, message):
                if on_message_callback:
                    on_message_callback(message)
            
            def on_error(ws, error):
                if on_error_callback:
                    on_error_callback(error)
                print(f"WebSocket error: {error}")
            
            def on_close(ws, close_status_code, close_msg):
                self._ws_running = False
            
            self.websocket_connection = websocket.WebSocketApp(
                ws_url,
                on_message=on_message,
                on_error=on_error,
                on_close=on_close
            )
            
            def run_websocket():
                self._ws_running = True
                self.websocket_connection.run_forever()
            
            self._ws_thread = threading.Thread(target=run_websocket, daemon=True)
            self._ws_thread.start()
            
            # Give connection time to establish
            import time
            time.sleep(0.1)
            
            return True
        except Exception as e:
            print(f"WebSocket setup error: {e}")
            return False
    
    def teardown_websocket(self) -> bool:
        """Tear down WebSocket connection"""
        try:
            if self.websocket_connection:
                self._ws_running = False
                self.websocket_connection.close()
                
                if self._ws_thread and self._ws_thread.is_alive():
                    self._ws_thread.join(timeout=1.0)
                
                self.websocket_connection = None
                self._ws_thread = None
            
            return True
        except Exception as e:
            print(f"WebSocket teardown error: {e}")
            return False
    
    def send_websocket_message(self, message: str) -> bool:
        """Send message through WebSocket connection"""
        try:
            if self.websocket_connection and self._ws_running:
                self.websocket_connection.send(message)
                return True
            return False
        except Exception as e:
            print(f"WebSocket send error: {e}")
            return False
    
    def send_http_message(self, endpoint: str = "/status", method: str = "GET", 
                         data: Optional[Dict[Any, Any]] = None, 
                         timeout: int = 30) -> Optional[requests.Response]:
        """Send HTTP message and receive response"""
        try:
            url = f"http://{self.host}:{self.http_port}{endpoint}"
            
            if method.upper() == "GET":
                response = requests.get(url, timeout=timeout)
            elif method.upper() == "POST":
                response = requests.post(url, json=data, timeout=timeout)
            elif method.upper() == "PUT":
                response = requests.put(url, json=data, timeout=timeout)
            elif method.upper() == "DELETE":
                response = requests.delete(url, timeout=timeout)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")
            
            return response
        except Exception as e:
            print(f"HTTP request error: {e}")
            return None
    
    def receive_http_message(self, endpoint: str = "/status", timeout: int = 30) -> Optional[Dict[str, Any]]:
        """Receive HTTP message from server"""
        try:
            response = self.send_http_message(endpoint, "GET", timeout=timeout)
            if response and response.status_code == 200:
                return response.json()
            return None
        except Exception as e:
            print(f"HTTP receive error: {e}")
            return None