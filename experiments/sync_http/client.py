import sys
import time
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import statistics

def send_request(url, request_id):
    """Send a single HTTP request and measure response time"""
    start_time = time.time()
    try:
        response = requests.get(url, timeout=5)
        elapsed = time.time() - start_time
        return {
            'id': request_id,
            'success': True,
            'status_code': response.status_code,
            'server_port': response.json().get('server_port'),
            'elapsed': elapsed
        }
    except Exception as e:
        elapsed = time.time() - start_time
        return {
            'id': request_id,
            'success': False,
            'error': str(e),
            'elapsed': elapsed
        }

def run_load_test(server_urls, num_requests, concurrent):
    """Run load test against servers"""
    print(f"\n{'='*60}")
    print(f"Load Test Configuration:")
    print(f"  Target servers: {server_urls}")
    print(f"  Total requests: {num_requests}")
    print(f"  Concurrent requests: {concurrent}")
    print(f"{'='*60}\n")
    
    results = []
    start_time = time.time()
    
    # Round-robin distribution to servers
    urls = server_urls.split(',')
    
    with ThreadPoolExecutor(max_workers=concurrent) as executor:
        # Submit all requests
        futures = []
        for i in range(num_requests):
            # Simple round-robin to distribute across servers
            url = urls[i % len(urls)]
            future = executor.submit(send_request, url, i)
            futures.append(future)
        
        # Collect results with progress indicator
        completed = 0
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            completed += 1
            if completed % 100 == 0:
                print(f"Progress: {completed}/{num_requests} requests completed")
    
    total_time = time.time() - start_time
    
    # Analyse results
    print_results(results, total_time)

def print_results(results, total_time):
    """Print detailed statistics"""
    successful = [r for r in results if r['success']]
    failed = [r for r in results if not r['success']]
    
    print(f"\n{'='*60}")
    print("RESULTS:")
    print(f"{'='*60}")
    print(f"Total time: {total_time:.2f} seconds")
    print(f"Total requests: {len(results)}")
    print(f"Successful: {len(successful)}")
    print(f"Failed: {len(failed)}")
    print(f"Success rate: {len(successful)/len(results)*100:.1f}%")
    print(f"Throughput: {len(results)/total_time:.2f} requests/sec")
    
    if successful:
        response_times = [r['elapsed'] for r in successful]
        print(f"\nResponse Time Statistics:")
        print(f"  Min: {min(response_times)*1000:.2f} ms")
        print(f"  Max: {max(response_times)*1000:.2f} ms")
        print(f"  Mean: {statistics.mean(response_times)*1000:.2f} ms")
        print(f"  Median: {statistics.median(response_times)*1000:.2f} ms")
        
        # Server distribution
        server_counts = Counter(r['server_port'] for r in successful)
        print(f"\nRequests per server:")
        for port, count in sorted(server_counts.items()):
            print(f"  Port {port}: {count} requests ({count/len(successful)*100:.1f}%)")
    
    if failed:
        print(f"\nFailure reasons:")
        error_counts = Counter(r['error'] for r in failed)
        for error, count in error_counts.most_common():
            print(f"  {error}: {count}")
    
    print(f"{'='*60}\n")

if __name__ == '__main__':
    if len(sys.argv) != 4:
        print("Usage: python client.py <server_urls> <num_requests> <concurrent_requests>")
        print('Example: python client.py "http://localhost:8001,http://localhost:8002" 1000 50')
        sys.exit(1)
    
    server_urls = sys.argv[1]
    num_requests = int(sys.argv[2])
    concurrent = int(sys.argv[3])
    
    run_load_test(server_urls, num_requests, concurrent)
