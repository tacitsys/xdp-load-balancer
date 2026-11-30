import socket
import os
import time

def get_total_received():
    try:
        with open("/proc/net/dev", "r") as f:
            for line in f:
                if "eth0" in line:
                    return int(line.split(":")[1].split()[1])
    except:
        return 0
    return 0

def run_server():
    server_id = os.environ.get('HOSTNAME', 'unknown_server')
    log_path = f"/app/logs/{server_id}.log"
    
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('0.0.0.0', 80))
    sock.settimeout(0.1)
    
    processed_count = 0
    last_update = time.time()

    while True:
        try:
            data, addr = sock.recvfrom(1024)
            processed_count += 1
        except socket.timeout:
            pass

        if time.time() - last_update > 1.0:
            total_arrived = get_total_received()
            dropped = max(0, total_arrived - processed_count)
            
            # Loss as a percentage, avoiding a divide by zero before any packets arrive
            loss_val = (dropped / total_arrived * 100) if total_arrived > 0 else 0.0
            
            # Overwrite the log with the latest totals. lb_manager.py parses
            # these exact labels (read_backend_stats), so don't rename them.
            try:
                with open(log_path, "w") as f:
                    f.write(f"Processed: {processed_count}\n")
                    f.write(f"Arrived_at_NIC: {total_arrived}\n")
                    f.write(f"Internal_Drop: {dropped}\n")
                    f.write(f"Loss_Percentage: {loss_val:.2f}%\n")
            except Exception:
                pass
            
            last_update = time.time()

if __name__ == "__main__":
    run_server()