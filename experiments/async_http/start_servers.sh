#!/bin/bash

# Configuration
PORTS=(8001)
PIDS=()

# Cleanup function for Ctrl+C
cleanup() {
    echo -e "\n\nStopping ${#PIDS[@]} backend servers..."
    for pid in "${PIDS[@]}"; do
        kill "$pid" 2>/dev/null
    done
    echo "Cleanup complete."
    exit
}

trap cleanup SIGINT

echo "Starting ${#PORTS[@]} backend servers..."

# 1. Start the processes
for port in "${PORTS[@]}"; do
    python3 server.py "$port" > "server_$port.log" 2>&1 &
    PIDS+=($!)
    echo "Launched server on port $port (PID: $!)"
done

echo "-------------------------------------------------------"
echo "Waiting for all servers to become healthy..."

# 2. Health Check Loop
for port in "${PORTS[@]}"; do
    # Try to connect to the port using netcat 
    until nc -z localhost "$port" 2>/dev/null; do
        printf "."
        sleep 0.5
    done
    echo -e "\n Server on port $port is UP."
done

echo "-------------------------------------------------------"
echo "All systems GO. Press Ctrl+C to shut down all servers."
echo "-------------------------------------------------------"

# This loop keeps the script alive so the 'trap' can catch Ctrl+C
while true; do
    sleep 1
done