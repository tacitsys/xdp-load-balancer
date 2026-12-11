# XDP/eBPF Layer 4 Load Balancer

A stateless IPv4/UDP load balancer whose forwarding path runs **inside the Linux kernel** using eBPF at the XDP hook, with a Python/BCC management plane that discovers Docker backends, populates BPF maps, and reports live telemetry.

Originally built as an undergraduate final-year project investigating how networking architecture affects load-balancer performance: starting from synchronous and asynchronous Python HTTP implementations and ending with in-kernel packet forwarding.

**Tech:** C (eBPF/XDP), Python (BCC, Docker SDK, aiohttp), Bash, Docker, Linux networking.

**Peak result:** 237,761 packets/s offered load from the clients, with 191,659 packets/s processed in aggregate by three backend applications. This was the ceiling of the virtualised testbed (a saturated ingress vCPU and a Python traffic generator), not of the XDP program itself; see [Results](#results).

```mermaid
flowchart LR
  subgraph US["User space: management plane"]
    APP["Python / BCC application<br/>orchestrates config<br/>+ reads telemetry"]
  end
  subgraph KS["Kernel space: data plane"]
    direction LR
    MAPS[("BPF maps<br/>key-value stores<br/>in the kernel")]
    PROG["C / eBPF program<br/>at the XDP hook<br/>stateless hashing<br/>+ header rewrite"]
  end
  APP <-->|"bpf() syscall"| MAPS
  MAPS <-->|"helper functions"| PROG
  style US fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
  style KS fill:#fef3c7,stroke:#d97706,color:#78350f
  style APP fill:#ffffff,stroke:#2563eb,color:#1e3a8a
  style MAPS fill:#dcfce7,stroke:#16a34a,color:#14532d
  style PROG fill:#ffffff,stroke:#d97706,color:#78350f
```

## Repository layout

```
xdp/                        The final load balancer
├── manager/
│   ├── lb_kernel.c         eBPF/XDP data plane (restricted C), compiled and loaded by the manager at runtime
│   ├── lb_manager.py       Management plane: BCC loader, Docker discovery, BPF-map sync, and monitor
│   └── Dockerfile          Manager image (BCC and the Docker SDK)
├── backend/
│   ├── server.py           UDP backend receiver with interface/application counters
│   └── Dockerfile          Backend image (Ubuntu + Python)
├── client/
│   └── client.py           Multithreaded UDP traffic generator
├── manage_servers.sh       Creates the bridge, launches backends, and applies host network tuning
└── run_manager.sh          Builds and runs the manager container
experiments/                Earlier user-space prototypes (see "Design evolution")
├── sync_http/              Blocking HTTP server + thread-pool client
└── async_http/             aiohttp backend, round-robin reverse proxy + async client
```

The two Dockerfiles build two different images: `backend/` is the UDP server that each backend container runs, and `manager/` packages the control plane (BCC and the Docker SDK) so neither needs installing on the VM. The kernel headers do, because they must match the running kernel; the manager container mounts them from the VM. `manage_servers.sh` creates the `server_net` bridge and starts the backends on it; `run_manager.sh` then starts the manager, which finds the bridge and backends through the Docker socket, fills the BPF maps, and attaches the XDP program.

## How to run

### Requirements

- **Linux VM:** ideally Ubuntu 24.04, with at least 2 vCPUs (see [Sizing](#sizing-vcpus-backends-and-threads)). Tested with 4 vCPUs, 4 GB RAM, and a 30 GB disk. XDP and BCC need a recent kernel with matching kernel headers; older Ubuntu releases may not have headers or BCC packages that match the running kernel.
- **Network:** the client must be able to reach the VM's IP. Use NAT or host-only if the client runs on the host PC, or bridged if it runs on another machine. Any adapter type works because the program uses generic XDP. Tested in VMware with a NAT adapter (vmxnet3) and the client on a Windows host.
- **Docker:** installed by the command below.
- **Root access:** the scripts change NIC offloads, IRQ affinity, and sysctls. The manager also runs as a privileged container. **Run this on a disposable test VM, not on your daily machine.** `manage_servers.sh` stops `irqbalance` and changes NIC and kernel network settings without restoring them, so the changes persist until reboot.
- **Python 3:** on the machine running the traffic generator (any OS). On Windows, the command is usually `python` or `py` rather than `python3`.

Install the dependencies on the load-balancer VM:

```bash
sudo apt update
sudo apt install -y git docker.io ethtool linux-headers-$(uname -r)
```

Then get the code, both on the VM and on the client machine:

```bash
git clone https://github.com/tacitsys/xdp-load-balancer.git
cd xdp-load-balancer
```

### XDP load balancer

From the `xdp/` directory on the load-balancer VM:

```bash
# Terminal 1: build and start N backend containers (default 3)
sudo ./manage_servers.sh 3

# Terminal 2: build and start the manager; it attaches the XDP program
# to the default-route interface and shows a live per-backend monitor
sudo ./run_manager.sh
```

Start the backends first: the manager exits if the `server_net` Docker network doesn't exist yet. `run_manager.sh` also restarts the backend containers so their counters start from zero.

From a separate client machine (any OS with Python 3):

```bash
# python3 client.py <LB_IP> <PORT> <DURATION_SECONDS> [THREADS]
python3 xdp/client/client.py <LB_IP> 80 30 3
```

Replace `<LB_IP>` with the IP address of the load-balancer VM's ingress interface. To find it, run `ip -4 addr show` on the VM and look for the `inet` line (the IPv4 address) under its main network interface, e.g. `ens160` or `eth0`. Use the address before the `/`, and ignore `lo` and Docker's `docker0`/`br-…` bridges:

```
2: ens160: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 ...
    inet 192.168.1.50/24 brd 192.168.1.255 scope global dynamic ens160     <- use 192.168.1.50
3: docker0: <NO-CARRIER,BROADCAST,MULTICAST,UP> mtu 1500 ...
    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0             <- not this one
```

With that address, this sends UDP traffic to port 80 for 30 seconds using 3 threads:

```bash
python3 xdp/client/client.py 192.168.1.50 80 30 3
```

**The port must be 80** (unless you changed it; see [Configuration](#configuration)). The XDP program only redirects IPv4 UDP traffic to that port; anything else is passed to the VM's normal network stack, where nothing is listening, so it never reaches the backends and the client shows no error. Press Ctrl+C in the manager terminal to detach the XDP program.

### Sizing: vCPUs, backends, and threads

- `manage_servers.sh` reserves **vCPU 0 for NIC interrupts** (where the XDP program runs) and pins backends to vCPU 1, 2, 3, and so on, wrapping around if there are more backends than spare vCPUs.
- The VM needs **at least 2 vCPUs**; with only 1, `manage_servers.sh` exits with an error before making any changes.
- **Run at most (number of vCPUs − 1) backends** so each gets a dedicated core. The tested setup used 4 vCPUs (0–3) with 3 backends.
- The client's `THREADS` argument sets the number of parallel client threads; the "clients" in the [Results](#results) table are these threads. Each thread switches to a new source port every 100 packets, which spreads flows across backends. Python's GIL limits how much each extra thread adds, so to push harder, run the client on more than one machine.

### Configuration

| What | Where | Default | Notes |
|---|---|---|---|
| Number of backends | `manage_servers.sh` argument ([line 3](xdp/manage_servers.sh#L3)) | 3 | See [Sizing](#sizing-vcpus-backends-and-threads) |
| Client threads | `client.py` 4th argument, `THREADS` ([line 80](xdp/client/client.py#L80)) | 3 | See [Sizing](#sizing-vcpus-backends-and-threads) |
| Packets per source port | [`client.py` line 6](xdp/client/client.py#L6) (`BATCH_SIZE`) | 100 | Smaller spreads flows more evenly but costs more socket churn |
| Packet payload | [`client.py` line 13](xdp/client/client.py#L13) | 19 bytes | The payload is the bytes of the string `"XDP UDP Test Packet"` (19 characters). For larger packets, use e.g. `b"x" * 512`; stay at or below 1472 bytes to avoid IP fragmentation, which the XDP program doesn't handle. |
| UDP destination port | [`lb_kernel.c` line 56](xdp/manager/lb_kernel.c#L56) and [`backend/server.py` line 20](xdp/backend/server.py#L20) | 80 | Change both, then pass the new port to the client. XDP rewrites the destination IP and both MAC addresses but not the port, so the client, XDP filter, and backend must all use the same port. |
| XDP mode | [`lb_manager.py` lines 97 and 177](xdp/manager/lb_manager.py#L97) | Generic (`XDP_FLAGS_SKB_MODE`) | Native mode (`XDP_FLAGS_DRV_MODE`) needs more than changing these two lines, because the program redirects to a Linux bridge; see [Limitations](#limitations) |
| Manager update interval | [`lb_manager.py` line 173](xdp/manager/lb_manager.py#L173) | 2 s | How often the manager rediscovers backends, updates the BPF maps, and refreshes its live stats table |
| Backend stats interval | [`backend/server.py` line 33](xdp/backend/server.py#L33) | 1 s | How often each backend writes its packet counters to its log file, which the manager reads for the stats table |
| NIC ring size, kernel backlog, and socket receive buffer | [`manage_servers.sh` lines 28–33](xdp/manage_servers.sh#L28-L33) | 4096 descriptors / 100,000 packets / 512 MiB | Queues that hold packets at the NIC, in the kernel, and at each socket; larger values absorb bigger bursts before packets are dropped. The script hides errors here, so check that your NIC accepted the ring size with `ethtool -g <iface>`. |
| Simulated work per request | [sync](experiments/sync_http/server.py#L10) and [async](experiments/async_http/server.py#L12) `server.py` | 100 ms | A delay standing in for real application work. Used only by the [HTTP experiments](#experiments-sync--async-http), not the XDP load balancer. |

### Experiments (sync / async HTTP)

Each server keeps running until you press Ctrl+C, so use a separate terminal for each step. Start every terminal in the directory shown.

Install the dependencies (`start_servers.sh` uses netcat to check that the servers are up; on other systems, install netcat and run `pip install requests aiohttp`):

```bash
sudo apt install -y python3-requests python3-aiohttp netcat-openbsd
```

**Synchronous baseline**, from `experiments/sync_http/`:

```bash
# Terminal 1: start the server on port 8001
python3 server.py 8001

# Terminal 2: python3 client.py <URLS> <REQUESTS> <CONCURRENCY>
python3 client.py "http://localhost:8001" 100 10
```

Before starting the async version, stop the sync server or run it on a different port (e.g., `python3 server.py 9001`, with the same port in the client's URL). Both examples use port 8001.

**Asynchronous version**, from `experiments/async_http/`:

```bash
# Terminal 1: start the backend on port 8001
./start_servers.sh

# Terminal 2: start the round-robin proxy on port 8000
python3 lb.py

# Terminal 3: python3 client.py <URL> <REQUESTS>
python3 client.py "http://localhost:8000" 100
```

The async proxy is configured with a single backend. To round-robin across more, add ports to `PORTS` in `start_servers.sh` and matching URLs to `BACKENDS` in `lb.py` (e.g., `8001`, `8002`, and `8003`).

## Design

The system is split into two planes that communicate only through BPF maps.

### Data plane: `lb_kernel.c`

An eBPF program attached at the XDP hook runs once per received packet:

1. Bounds-checks the Ethernet, IPv4, and UDP headers against `data_end` (required by the eBPF verifier); anything that isn't IPv4/UDP to port 80 returns `XDP_PASS`.
2. Reads the active backend count from `config_map`.
3. Selects a backend deterministically: `index = (source_ip XOR source_port) mod backend_count`. The same flow always maps to the same backend while the backend set is unchanged.
4. Looks up that backend's IP, MAC, bridge MAC, and interface index in `backends_map`.
5. Increments a per-backend counter in `stats_map` (`lock_xadd`).
6. Rewrites the destination IP and Ethernet addresses, recalculates the IPv4 header checksum (a fully unrolled loop the verifier can prove bounded), and zeroes the optional UDP checksum.
7. Redirects the frame to the Docker bridge with `bpf_redirect`.

| Map | Key | Value | Role |
|---|---|---|---|
| `backends_map` | backend index | IP, ifindex, backend MAC, bridge MAC | Forwarding metadata |
| `config_map` | `1` | active backend count | Modulo divisor |
| `stats_map` | index + 1 | 64-bit counter | Redirect attempts per backend |

### Management plane: `lb_manager.py`

- Compiles and loads the eBPF program with BCC and attaches it in generic (SKB) XDP mode.
- Every 2 seconds, discovers running containers labelled `lb_target=backend` through the Docker API and re-syncs their IP/MAC addresses into the BPF maps, so backends can be added or removed while it runs (this can skew the per-backend counts; see [Limitations](#limitations)).
- Combines kernel counters (`stats_map`) with each backend's application counters and prints load share, packets received, and loss per backend.

### Testbed

```mermaid
flowchart LR
  CLIENT["Client machine<br/>UDP generator"] --> NIC
  subgraph HOST["Ubuntu 24.04 VM"]
    NIC["ens160 (VM NIC)<br/>IRQs on vCPU 0"]
    BR["Docker bridge<br/>server_net"]
    subgraph BACK["Backend containers"]
      direction TB
      S1["server1 · vCPU 1"]
      S2["server2 · vCPU 2"]
      S3["server3 · vCPU 3"]
    end
    NIC -->|"XDP: bpf_redirect"| BR
    BR --> BACK
  end
  style CLIENT fill:#f3f4f6,stroke:#6b7280,color:#111827
  style HOST fill:#fef3c7,stroke:#d97706,color:#78350f
  style NIC fill:#ffffff,stroke:#d97706,color:#78350f
  style BR fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
  style BACK fill:#dcfce7,stroke:#16a34a,color:#14532d
  style S1 fill:#ffffff,stroke:#16a34a,color:#14532d
  style S2 fill:#ffffff,stroke:#16a34a,color:#14532d
  style S3 fill:#ffffff,stroke:#16a34a,color:#14532d
```

`manage_servers.sh` makes the measurements repeatable: NIC IRQs are pinned to vCPU 0, each backend container is pinned to its own vCPU with `--cpuset-cpus`, LRO/GRO/TSO offloads are disabled so counters reflect individual packets, and receive buffers/backlogs are enlarged.

**How packets reach the backends.** `manage_servers.sh` creates a Docker bridge network (`server_net`), which acts as a virtual switch inside the VM. Each backend container gets a veth pair: a virtual cable with one end inside the container's network namespace (its `eth0`) and the other plugged into the bridge. The XDP program rewrites each packet's destination IP and MAC to the chosen backend, sets the source MAC to the bridge's, and redirects the frame to the bridge interface, which then switches it down the correct veth to that container. This is why `backends_map` stores the bridge's MAC and interface index alongside each backend's address.

### Design evolution

| Stage | What it showed | Why it moved on |
|---|---|---|
| Synchronous Python HTTP | A blocking server with 100 ms of work serialises requests; queueing, latency growth, and timeouts under load | Worker saturation and user-space proxy cost |
| Asynchronous aiohttp | An event loop overlaps waiting requests; far better concurrency | Packets still traverse sockets, user space, and a second backend connection |
| TCP ingress with XDP | One-way rewriting can forward a SYN but cannot restore replies | A valid handshake needs reverse-path translation and connection state |
| Stateless UDP + XDP | Isolates the forwarding cost without TCP state | Became the final design |
| Native XDP | Earliest driver-level hook | Redirected frames were silently lost because the program redirected to the Docker bridge, which can't receive native XDP redirects |
| **Generic XDP** | Still in-kernel and early, with `sk_buff` metadata the bridge needs | Stable forwarding in this environment |

## Troubleshooting

| Symptom | Likely cause / check |
|---|---|
| Manager prints `Docker bridge 'server_net' not found` | Run `manage_servers.sh` before `run_manager.sh` |
| BCC fails to compile `lb_kernel.c` / missing headers | `sudo apt install linux-headers-$(uname -r)`; use Ubuntu 24.04 |
| `XDP_SENT` stays at 0 | Check that the client targets the VM's IP and UDP port 80, and that packets arrive: `sudo tcpdump -ni <iface> udp port 80`. The manager attaches to the **default-route** interface, so traffic must arrive on that NIC. |
| `XDP_SENT` rises but `APP_RECV` doesn't | Check that the backends are running: `sudo docker ps`, then the logs in `xdp/backend/logs/` |
| Network acts strangely after the manager crashed | The XDP program may still be attached: `sudo ip link set dev <iface> xdpgeneric off` |
| Settings changed after testing | The tuning persists until reboot; reboot the VM or `sudo systemctl start irqbalance` |

## Results

| Configuration | Client offered load (pps) | Backends processed (pps) | End-to-end ratio |
|---|---|---|---|
| Standard stack baseline (no load balancer) | 138,229 | 1.17 | ~0% |
| XDP, 1 client, 1 backend | 144,883 | 135,369 | 93.4% |
| XDP, 1 client, 3 backends | 135,638 | 128,791 | 95.0% |
| XDP, 3 clients, 3 backends | 237,761 | 191,659 | 80.6% |

- **The peak is the testbed's limit, not the XDP program's.** At 237,761 pps the ingress vCPU (which handled all NIC interrupts) was at 100%, and the single-machine Python traffic generator was near its own ceiling. The eBPF program's own maximum was never reached, so measuring it needs a calibrated generator (e.g., pktgen or TRex) on physical hardware.
- **Offered load is not wire throughput.** The client figure counts successful `sendto()` calls; the backend figure counts packets the applications actually received.
- **Distribution was even.** In a separate three-backend run the backends processed 2,067,849 / 2,064,476 / 2,066,408 packets, giving 33.36% / 33.30% / 33.34% of the total.
- **Why the baseline collapsed.** The baseline had no load balancer: host port 80 was mapped straight to a single backend container through Docker's default bridge and NAT. At light load this direct path avoids XDP's extra selection-and-rewrite step, so it may well be faster for low traffic (not measured here). But every packet costs far more CPU in NAT, connection tracking, namespace transitions, and socket delivery. Under the 138,229 pps burst, fewer than 50 of over 4.1 million sent packets reached the application. `htop` showed the ingress vCPU at 71.4%, with Docker's `runc init` as its largest consumer. That points to container and NAT overhead as the bottleneck, although I didn't measure exactly where the packets were dropped. XDP does much less work per packet, earlier in the receive path, so it stayed productive at the same rates.

### Earlier experiments (HTTP, 100 requests, 100 ms simulated work per request)

These HTTP experiments and the XDP tests use different protocols and per-request work, so they show architectural progression rather than one directly comparable benchmark. Client concurrency also differed, but more client threads wouldn't have raised the synchronous result: a server that handles one 100 ms request at a time can't complete more than 10 per second. Throughput figures count all requests, including failed ones.

| Version | Client concurrency | Throughput | Behaviour |
|---|---|---|---|
| Synchronous, Linux | 10 threads | 9.98 req/s, 6% failed | Server handled one request at a time (Wireshark showed exchanges exactly 101 ms apart); the full listen queue caused dropped SYNs, retransmissions, and timeouts |
| Synchronous, Windows | 10 threads | 4.39 req/s, 2,229 ms mean response | Connections were held in a deep listen queue, trading latency for reliability |
| Asynchronous (aiohttp), Windows | All 100 at once, one thread | 426.70 req/s; all 100 requests in 0.23 s | The event loop overlapped the waits, but the extra proxy hop doubled the mean response time to about 200 ms |

## Limitations

- IPv4 and UDP only; assumes a 20-byte IPv4 header (no IP options).
- One-way forwarding: no reverse path or bidirectional NAT, so TCP isn't supported.
- XOR/modulo selection is not consistent hashing; changing the backend count remaps most flows.
- Discovery tracks running containers, not application health; there are no active health probes.
- Generic XDP rather than native driver mode, on a virtualised testbed rather than physical NICs. Native mode would need a different redirect target, such as each container's veth, because a Linux bridge can't receive native XDP redirects.
- The Python traffic generator and receivers limit how far the eBPF program's own ceiling can be measured.
- The manager needs broad privileges (`--privileged`, host networking, Docker socket), which is acceptable in an isolated test environment but not suitable for production.
- Backend maps are cleared and repopulated on each refresh rather than updated atomically.
- Packet counters are stored by backend index, not by container, so adding or removing a backend while the manager runs can credit packets to the wrong backend. Restarting the manager resets them.

**Next steps:** a calibrated traffic generator (pktgen/TRex), native XDP on supported hardware (redirecting to veths instead of the bridge), a reverse path for TCP, Maglev-style consistent hashing, active health checks, and libbpf/CO-RE loading with reduced privileges.

## Lessons learned

- **How the Linux receive path works.** I traced it from NIC and NAPI polling through `sk_buff` allocation, bridges, veth pairs, and network namespaces up to the socket, and learned where XDP sits in it.
- **Writing code for the eBPF verifier.** Every packet pointer must be proven in bounds, every map lookup null-checked, and every loop bounded. Those constraints shape the algorithm (for example, the unrolled checksum).
- **Measure at every boundary.** A single end-to-end percentage can't tell you where packets disappear; counters at the client, XDP hook, backend interface, and application can.
- **Check the whole path before blaming the infrastructure.** The hardest problem was native XDP redirects silently dropping frames. Tracing, `tcpdump`, `ethtool -S`, and `perf` showed the program running and rewriting headers correctly, with frames vanishing after `bpf_redirect`. At the time I blamed the virtual NIC driver. I later found that the redirect target was the problem: a Linux bridge can't receive native XDP redirects, so the kernel would have dropped those frames on any NIC. Generic mode worked because it sends packets through the bridge's normal transmit path. In hindsight I should have checked that the target supported native XDP before suspecting the driver.
- **Scoping down is an engineering decision.** Narrowing from a stateful TCP design to a stateless UDP fast path made the core question measurable within the time and environment available.

## License

[MIT](LICENSE)
