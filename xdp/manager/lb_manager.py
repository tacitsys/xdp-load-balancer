#!/usr/bin/python3
from bcc import BPF
import time
import docker
import socket
import struct
import ctypes
import subprocess
import os

# --- BPF Structures ---

class BackendInfo(ctypes.Structure):
    _pack_ = 1 
    _fields_ = [
        ("ip", ctypes.c_uint32),
        ("ifindex", ctypes.c_int),
        ("mac", ctypes.c_ubyte * 6),
        ("bridge_mac", ctypes.c_ubyte * 6)
    ]

# --- Helper Functions ---

def get_default_interface():
    try:
        cmd = "ip route | grep default | awk '{print $5}' | head -n1"
        iface = subprocess.check_output(cmd, shell=True).decode().strip()
        return iface if iface else "ens160"
    except:
        return "ens160"

def get_docker_bridge_name(client, network_name="server_net"):
    try:
        network = client.networks.get(network_name)
        net_id = network.id[:12]
        return f"br-{net_id}"
    except:
        return None

def get_mac(ifname):
    try:
        with open(f'/sys/class/net/{ifname}/address', 'r') as f:
            return bytes.fromhex(f.read().strip().replace(':', ''))
    except: return b'\x00' * 6

def get_ifindex(ifname):
    try:
        with open(f'/sys/class/net/{ifname}/ifindex', 'r') as f:
            return int(f.read().strip())
    except: return 0

def setup_system(iface, bridge):
    subprocess.run(["ip", "link", "set", iface, "promisc", "on"])
    subprocess.run(["ip", "link", "set", bridge, "promisc", "on"])
    subprocess.run(["sysctl", "-w", "net.ipv4.ip_forward=1"])
    subprocess.run(["sysctl", "-w", "net.bridge.bridge-nf-call-iptables=0"])

def read_backend_stats(name):
    """Reads processing stats from the backend log files."""
    path = f"/app/backend/logs/{name}.log"
    stats = {"Processed": "0", "Drop": "0", "Loss_Pct": "0.00%"}
    
    if os.path.exists(path):
        try:
            with open(path, "r") as f:
                for line in f:
                    if "Processed:" in line:
                        stats["Processed"] = line.split(":")[1].strip()
                    elif "Internal_Drop:" in line:
                        stats["Drop"] = line.split(":")[1].strip()
                    elif "Loss_Percentage:" in line:
                        stats["Loss_Pct"] = line.split(":")[1].strip()
        except:
            pass
    return stats

def main():
    if os.getuid() != 0:
        print("[-] Error: Run as root")
        return

    client = docker.from_env()
    INTERFACE = get_default_interface()
    BRIDGE_NAME = get_docker_bridge_name(client, "server_net")
    
    if not BRIDGE_NAME:
        print("[-] Error: Docker bridge 'server_net' not found.")
        return

    bridge_ifindex = get_ifindex(BRIDGE_NAME)
    bridge_mac = get_mac(BRIDGE_NAME)
    setup_system(INTERFACE, BRIDGE_NAME)

    # Load BPF Program
    b = BPF(src_file="lb_kernel.c")
    fn = b.load_func("xdp_lb_redirect", BPF.XDP)
    b.attach_xdp(INTERFACE, fn, BPF.XDP_FLAGS_SKB_MODE)

    be_map = b.get_table("backends_map")
    cfg_map = b.get_table("config_map")
    stats_map = b.get_table("stats_map")
    stats_map.clear()

    try:
        while True:
            # 1. Discover Backends
            containers = client.containers.list()
            valid_backends = []
            for c in containers:
                if c.labels.get("lb_target") == "backend":
                    net = c.attrs['NetworkSettings']['Networks']
                    for n in net:
                        ip = net[n]['IPAddress']
                        mac = net[n]['MacAddress']
                        if ip and mac:
                            valid_backends.append({'ip': ip, 'mac': mac, 'name': c.name})

            # 2. Sync BPF Maps
            be_map.clear()
            for i, backend in enumerate(valid_backends):
                be = BackendInfo()
                be.ip = struct.unpack("I", socket.inet_aton(backend['ip']))[0]
                be.ifindex = bridge_ifindex
                m_bytes = bytes.fromhex(backend['mac'].replace(':', ''))
                for j in range(6):
                    be.mac[j] = m_bytes[j]
                    be.bridge_mac[j] = bridge_mac[j]
                
                be_map[ctypes.c_int(i)] = be
                
                # Initialise stats key if not present
                stats_key = ctypes.c_int(i + 1)
                if stats_key not in stats_map:
                    stats_map[stats_key] = ctypes.c_uint64(0)

            cfg_map[ctypes.c_int(1)] = ctypes.c_int(len(valid_backends))

            # 3. Collect Data for Display
            display_data = []
            total_xdp = 0
            for i, backend in enumerate(valid_backends):
                xdp_val = stats_map.get(ctypes.c_int(i + 1))
                xdp_count = xdp_val.value if xdp_val else 0
                total_xdp += xdp_count
                
                app_stats = read_backend_stats(backend['name'])
                
                display_data.append({
                    'name': backend['name'],
                    'xdp': xdp_count,
                    'recv': app_stats['Processed'],
                    'drop': app_stats['Drop'],
                    'loss_pct': app_stats['Loss_Pct']
                })

            # 4. Sort by XDP_SENT (Load) Descending
            display_data.sort(key=lambda x: x['xdp'], reverse=True)

            # 5. Render Output
            os.system('clear')
            print(f"--- XDP AUTO-DETECT MONITOR ---")
            print(f"Interface: {INTERFACE} | Bridge: {BRIDGE_NAME}")
            print(f"{'BACKEND':<12} | {'LOAD %':<8} | {'XDP_SENT':<10} | {'APP_RECV':<10} | {'LOSS %':<8}")
            print("-" * 70)
            
            for item in display_data:
                load_share = (item['xdp'] / total_xdp * 100) if total_xdp > 0 else 0.0
                print(f"{item['name']:<12} | {load_share:>6.1f}% | {item['xdp']:<10} | {item['recv']:<10} | {item['loss_pct']:<8}")
            
            print("-" * 70)
            print(f"Total XDP Redirects: {total_xdp} | Active Backends: {len(valid_backends)}")
            print(f"Press Ctrl+C to stop.")
            time.sleep(2)
            
    except KeyboardInterrupt:
        print("\n[*] Detaching XDP...")
        b.remove_xdp(INTERFACE, BPF.XDP_FLAGS_SKB_MODE)

if __name__ == "__main__":
    main()