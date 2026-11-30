import sys
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
import json

class SimpleHandler(BaseHTTPRequestHandler):
    # The specific method triggered when a client asks for data
    def do_GET(self):
        # Simulate some processing time to make saturation easier
        time.sleep(0.1)
        
        response = {
            'status': 'success',
            'server_port': self.server.server_port,
            'timestamp': time.time()
        }
        
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(response).encode())
    
    def log_message(self, format, *args):
        # Custom log format showing which server instance handled the request
        print(f"[Server:{self.server.server_port}] {format % args}")

def run_server(port):
    server_address = ('', port)
    httpd = HTTPServer(server_address, SimpleHandler)
    print(f"Server running on port {port}")
    httpd.serve_forever()

if __name__ == '__main__':
    if len(sys.argv) != 2:
        print("Usage: python server.py <port>")
        sys.exit(1)
    
    port = int(sys.argv[1])
    run_server(port)
