import sys
import asyncio
import time
from aiohttp import web

class AsyncServer:
    def __init__(self, port):
        self.port = port

    async def handle(self, request):
        # The 0.1s simulated processing delay
        await asyncio.sleep(0.1)
        
        response_data = {
            'status': 'success',
            'server_port': self.port,
            'timestamp': time.time()
        }
        # Log to console like the previous synchronous version
        print(f"[Server:{self.port}] GET {request.path} - 200 OK")
        return web.json_response(response_data)

async def run_server(port):
    server = AsyncServer(port)
    app = web.Application()
    app.add_routes([web.get('/', server.handle)])
    
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, 'localhost', port)
    print(f"Async Backend Server running on port {port}")
    await site.start()
    
    # Keep the server running indefinitely
    await asyncio.Event().wait()

if __name__ == '__main__':
    if len(sys.argv) != 2:
        print("Usage: python server.py <port>")
        sys.exit(1)
    
    port = int(sys.argv[1])
    try:
        asyncio.run(run_server(port))
    except KeyboardInterrupt:
        print("\nShutting down server...")
        