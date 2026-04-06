"""
Simple HTTP server to serve index.html to LAN players.
Run alongside server.py — or server.py auto-imports this.
"""

import http.server
import socketserver
import threading
import os
import config

HTML_FILE = os.path.join(os.path.dirname(__file__), "index.html")
HTTP_PORT = config.PORT  # serve on same port base; HTTP is PORT-1

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.dirname(__file__), **kwargs)

    def log_message(self, format, *args):
        pass  # suppress noisy HTTP logs

def start_http_server(port):
    with socketserver.TCPServer(("", port), Handler) as httpd:
        httpd.serve_forever()
