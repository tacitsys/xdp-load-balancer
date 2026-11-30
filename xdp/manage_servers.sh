#!/bin/bash

NUM_SERVERS=${1:-3}
IMAGE_NAME="xdp-server"
NETWORK="server_net"
LABEL="lb_target=backend"
BACKEND_DIR="./backend"
LOG_DIR="$(pwd)/backend/logs"
TOTAL_CORES=$(nproc)
if [ "$TOTAL_CORES" -lt 2 ]; then
    echo "Error: at least 2 vCPUs are required (vCPU 0 is reserved for NIC interrupts)." >&2
    exit 1
fi

echo "--- Orchestrating XDP Backends ($TOTAL_CORES vCPUs) ---"

mkdir -p "$LOG_DIR"
chmod 777 "$LOG_DIR"
rm -f "$LOG_DIR"/*.log

DEVICE=$(ip route | grep default | awk '{print $5}' | head -n1)
if [ -n "$DEVICE" ]; then
    # Disable default offloads
    sudo ethtool -K "$DEVICE" lro off gro off tso off > /dev/null 2>&1
    
    echo "Optimising Interface Ring Buffers & Linux Networking Stack..."
    # 1. Maximise the interface ring buffer size
    sudo ethtool -G "$DEVICE" rx 4096 > /dev/null 2>&1
    
    # 2. Open up kernel backlogs and memory boundaries
    sudo sysctl -w net.core.netdev_max_backlog=100000 > /dev/null 2>&1
    sudo sysctl -w net.core.rmem_max=536870912 > /dev/null 2>&1
    sudo sysctl -w net.core.rmem_default=536870912 > /dev/null 2>&1

    echo "Pinning Network Interface IRQs to Core 0..."
    # 3. Kill the default Ubuntu IRQ balancer
    sudo systemctl stop irqbalance > /dev/null 2>&1
    
    # 4. Auto-detect interface IRQs and mask them to Core 0 (Bitmask 1)
    # This reads all IRQ tracks registered to the primary network device name
    for irq in $(grep "$DEVICE" /proc/interrupts | awk -F: '{print $1}' | tr -d ' '); do
        if [ -d "/proc/irq/$irq" ]; then
            sudo sh -c "echo 1 > /proc/irq/$irq/smp_affinity"
            echo "-> Fixed IRQ $irq to Core 0"
        fi
    done
fi

sudo docker build -t "$IMAGE_NAME" "$BACKEND_DIR"

sudo docker rm -f $(sudo docker ps -aq --filter "label=$LABEL") 2>/dev/null

if ! sudo docker network inspect "$NETWORK" >/dev/null 2>&1; then
    sudo docker network create "$NETWORK"
fi

for i in $(seq 1 "$NUM_SERVERS"); do
    NAME="server$i"
    # Pin backends to vCPUs 1 to N-1, wrapping around; vCPU 0 is kept for NIC interrupts
    CPU_IDX=$(( ( (i - 1) % (TOTAL_CORES - 1) ) + 1 ))
    
    sudo docker run -d \
        --name "$NAME" \
        --hostname "$NAME" \
        --network "$NETWORK" \
        --label "$LABEL" \
        --cpuset-cpus="$CPU_IDX" \
        -v "$LOG_DIR:/app/logs" \
        "$IMAGE_NAME"
    echo "Launched $NAME on vCPU $CPU_IDX"
done