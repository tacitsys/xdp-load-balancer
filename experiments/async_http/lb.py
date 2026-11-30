from aiohttp import web, ClientSession, ClientTimeout

# The backend servers targeted
BACKENDS = ["http://localhost:8001"]
current_index = 0

# Initialise global session variable
session = None

async def start_session(app):
    """Initialises the persistent session once when the app starts."""
    global session
    # Use a 5s timeout for the internal jump to be consistent
    timeout = ClientTimeout(total=5)
    session = ClientSession(timeout=timeout)

async def cleanup_session(app):
    """Closes the session cleanly when the app shuts down."""
    await session.close()

async def lb_handler(request):
    global current_index
    
    # Round-Robin Selection
    target_url = BACKENDS[current_index]
    current_index = (current_index + 1) % len(BACKENDS)

    # Use the existing global 'session' to enable connection pooling
    # This prevents the overhead of creating a new TCP handshake for every request
    try:
        async with session.get(target_url) as resp:
            data = await resp.json()
            return web.json_response(data)
    except Exception as e:
        print(f"[LB Error] Failed to reach backend: {e}")
        return web.json_response({"error": str(e)}, status=502)

if __name__ == '__main__':
    app = web.Application()
    app.add_routes([web.get('/', lb_handler)])
    
    # Attach startup and cleanup hooks to manage the session lifecycle
    app.on_startup.append(start_session)
    app.on_cleanup.append(cleanup_session)
    
    print("Async 'Pseudo' Load Balancer running on http://localhost:8000")
    print(f"Forwarding traffic to: {BACKENDS}")
    
    web.run_app(app, port=8000)
