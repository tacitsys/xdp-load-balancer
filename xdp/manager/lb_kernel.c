#include <uapi/linux/bpf.h>
#include <uapi/linux/if_ether.h>
#include <uapi/linux/ip.h>
#include <uapi/linux/udp.h>
#include <uapi/linux/in.h>

// Forwarding data for one backend, written by lb_manager.py.
// The layout must match BackendInfo in lb_manager.py.
struct backend_info {
    __u32 ip;
    int ifindex;
    unsigned char mac[6];
    unsigned char bridge_mac[6];
};

// backends_map: backend index -> forwarding data
// stats_map:    backend index + 1 -> packets redirected to that backend
// config_map:   key 1 -> number of active backends
BPF_HASH(backends_map, int, struct backend_info);
BPF_HASH(stats_map, int, u64);
BPF_HASH(config_map, int, int);

// Recalculate the IPv4 header checksum after the destination IP changes.
// Assumes a 20-byte header (no IP options). The loop is fully unrolled so
// the verifier can prove it ends.
static __always_inline void update_iph_checksum(struct iphdr *iph) {
    __u32 sum = 0;
    __u16 *next_iph_u16 = (__u16 *)iph;
    iph->check = 0;
    #pragma clang loop unroll(full)
    for (int i = 0; i < 10; i++) {
        sum += *next_iph_u16++;
    }
    while (sum >> 16)
        sum = (sum & 0xFFFF) + (sum >> 16);
    iph->check = ~sum;
}

int xdp_lb_redirect(struct xdp_md *ctx) {
    void *data_end = (void *)(long)ctx->data_end;
    void *data = (void *)(long)ctx->data;

    // The verifier rejects any packet read it can't prove is in bounds, so
    // each header is checked against data_end before it is used. Anything that
    // isn't IPv4 UDP to port 80 is passed to the normal network stack.
    struct ethhdr *eth = data;
    if ((void *)(eth + 1) > data_end) return XDP_PASS;
    if (eth->h_proto != htons(ETH_P_IP)) return XDP_PASS;

    struct iphdr *iph = (void *)(eth + 1);
    if ((void *)(iph + 1) > data_end) return XDP_PASS;
    if (iph->protocol != IPPROTO_UDP) return XDP_PASS;

    struct udphdr *udp = (void *)(iph + 1);
    if ((void *)(udp + 1) > data_end) return XDP_PASS;
    if (udp->dest != htons(80)) return XDP_PASS;

    int config_key = 1;
    int *num_backends = config_map.lookup(&config_key);
    if (!num_backends || *num_backends == 0) return XDP_PASS;

    // The same source IP and port always go to the same backend while the
    // backend count stays the same.
    __u32 hash_val = iph->saddr ^ udp->source;
    int backend_idx = hash_val % (*num_backends);
    
    struct backend_info *be = backends_map.lookup(&backend_idx);
    if (be) {
        int srv_stats_key = backend_idx + 1;
        u64 *srv_pkts = stats_map.lookup(&srv_stats_key);
        if (srv_pkts) lock_xadd(srv_pkts, 1);

        // Point the packet at the backend: new destination IP and MACs, then
        // fix the IP checksum. A UDP checksum of 0 means "not set", which
        // IPv4 allows, so it doesn't need recalculating.
        iph->daddr = be->ip;
        update_iph_checksum(iph);
        udp->check = 0;

        __builtin_memcpy(eth->h_dest, be->mac, 6);
        __builtin_memcpy(eth->h_source, be->bridge_mac, 6);
        
        // Debug: uncomment to log each redirect, then read the output with
        // sudo cat /sys/kernel/debug/tracing/trace_pipe
        // bpf_trace_printk("Redirecting to ifindex: %d\n", be->ifindex);
        
        return bpf_redirect(be->ifindex, 0);
    }

    return XDP_PASS;
}