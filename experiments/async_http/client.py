import sys
import asyncio
import aiohttp
import time
import statistics
from collections import Counter

async def send_request(session, url, request_id):
    """
    Measures response time and success.
    Uses strict 5.0s timeout to match previous baseline.
    """
    timeout = aiohttp.ClientTimeout(total=5.0)
    start_time = time.time()
    
    try:
        async with session.get(url, timeout=timeout) as response:
            data = await response.json()
            elapsed = time.time() - start_time
            return {
                'id': request_id,
                'success': True,
                'status_code': response.status,
                'server_port': data.get('server_port'),
                'elapsed': elapsed
            }
    except asyncio.TimeoutError:
        elapsed = time.time() - start_time
        return {'id': request_id, 'success': False, 'error': 'Timeout (5.0s)', 'elapsed': elapsed}
    except Exception as e:
        elapsed = time.time() - start_time
        return {'id': request_id, 'success': False, 'error': str(e), 'elapsed': elapsed}

async def run_load_test(urls_str, num_requests):
    urls = urls_str.split(',')
    print(f"\n{'='*60}")
    print(f"Load Test Configuration (Async Architecture):")
    print(f"  Target: {urls}")
    print(f"  Total requests: {num_requests}")
    print(f"  Timeout per request: 5.0s")
    print(f"{'='*60}\n")

    start_time = time.time()
    
    async with aiohttp.ClientSession() as session:
        tasks = []
        for i in range(num_requests):
            url = urls[i % len(urls)]
            tasks.append(send_request(session, url, i))
        
        # Fire all requests concurrently
        results = await asyncio.gather(*tasks)

    total_time = time.time() - start_time
    print_results(results, total_time)

def print_results(results, total_time):
    successful = [r for r in results if r['success']]
    failed = [r for r in results if not r['success']]
    total_successful = len(successful)
    
    print(f"\n{'='*60}")
    print("TELEMETRY RESULTS:")
    print(f"{'='*60}")
    print(f"Total time for test: {total_time:.2f} seconds")
    print(f"Throughput: {len(results)/total_time:.2f} requests/sec")
    print(f"Success rate: {len(successful)/len(results)*100:.1f}%")
    
    if successful:
        response_times = [r['elapsed'] for r in successful]
        print(f"\nResponse Time Statistics (ms):")
        print(f"  Min:    {min(response_times)*1000:.2f}")
        print(f"  Max:    {max(response_times)*1000:.2f}")
        print(f"  Mean:   {statistics.mean(response_times)*1000:.2f}")
        print(f"  Median: {statistics.median(response_times)*1000:.2f}")
        
        server_counts = Counter(r['server_port'] for r in successful)
        print(f"\nDistribution by Backend Port:")
        for port, count in sorted(server_counts.items()):
            # Calculate the percentage share for this specific backend
            percentage = (count / total_successful) * 100
            print(f"  Port {port}: {count} requests ({percentage:.1f}%)")
    
    if failed:
        print(f"\nFailure Analysis:")
        for err, count in Counter(r['error'] for r in failed).items():
            print(f"  {err}: {count}")
    print(f"{'='*60}\n")

if __name__ == '__main__':
    if len(sys.argv) != 3:
        print("Usage: python client.py <url> <num_requests>")
        print('Example: python client.py "http://localhost:8000" 50')
        sys.exit(1)
    
    asyncio.run(run_load_test(sys.argv[1], int(sys.argv[2])))
    