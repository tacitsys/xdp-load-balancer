import socket
import time
import sys
import threading

BATCH_SIZE = 100  # packets sent per source port

def send_udp_hybrid(target_ip, target_port, duration, thread_id):
    """
    Hybrid approach: Open a socket, burst BATCH_SIZE packets (same port), 
    then rotate the socket to get a new source port.
    """
    packet_data = b"XDP UDP Test Packet"
    start_time = time.time()
    sent_in_thread = 0
    
    while time.time() - start_time < duration:
        try:
            # Open socket - gets a new ephemeral source port from the OS
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            
            # Burst a batch of packets using the same port
            for _ in range(BATCH_SIZE):
                sock.sendto(packet_data, (target_ip, target_port))
                sent_in_thread += 1
                
                # Safety exit if duration expires mid-batch
                if sent_in_thread % 500 == 0: # Check time every 500 packets
                    if time.time() - start_time >= duration:
                        break
            
            sock.close()
        except Exception:
            continue
            
    return sent_in_thread

def run_stress_test(target_ip, target_port, duration, num_threads):
    print(f"Launching {num_threads} threads | Target: {target_ip}:{target_port}")
    print(f"Batch Size: {BATCH_SIZE} packets per source port | Duration: {duration}s")
    
    threads = []
    results = [0] * num_threads

    def thread_wrapper(i):
        results[i] = send_udp_hybrid(target_ip, target_port, duration, i)

    overall_start = time.time()

    for i in range(num_threads):
        t = threading.Thread(target=thread_wrapper, args=(i,))
        t.start()
        threads.append(t)

    for t in threads:
        t.join()

    total_time = time.time() - overall_start
    total_packets = sum(results)

    print(f"\n" + "="*40)
    print(f"        PERFORMANCE RESULTS (UDP)")
    print("="*40)
    print(f" Threads Active:  {num_threads}")
    print(f" Time Elapsed:    {total_time:.2f}s")
    print(f" Total Sent:      {total_packets}")
    print(f" Avg Throughput:  {total_packets/total_time:.2f} pkts/s")
    print("="*40)

if __name__ == '__main__':
    if len(sys.argv) < 4:
        print("Usage: python3 client.py <IP> <PORT> <DURATION> [THREADS]")
        sys.exit(1)
        
    IP = sys.argv[1]
    PORT = int(sys.argv[2])
    DUR = int(sys.argv[3])
    
    try:
        THREADS = int(sys.argv[4]) if len(sys.argv) > 4 else 3
    except ValueError:
        THREADS = 3
    
    try:
        run_stress_test(IP, PORT, DUR, THREADS)
    except KeyboardInterrupt:
        print("\nTest aborted.")