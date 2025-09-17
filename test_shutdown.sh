#!/bin/bash

echo "Starting server in background..."
RUST_LOG=info cargo run &
SERVER_PID=$!

echo "Server PID: $SERVER_PID"
sleep 3

echo "Testing HTTP endpoint..."
curl -s http://127.0.0.1:3000/status

echo -e "\nSending UDP message..."
echo "test udp message" | nc -u -w1 127.0.0.1 3001

echo -e "\nSending SIGTERM to server..."
kill -TERM $SERVER_PID

echo "Waiting for graceful shutdown..."
wait $SERVER_PID

echo "Shutdown test complete"