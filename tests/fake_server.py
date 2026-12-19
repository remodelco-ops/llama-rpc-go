"""Pretends to be llama-server: /health and /v1/chat/completions."""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

args = sys.argv[1:]
port = int(args[args.index("--port") + 1])
host = args[args.index("--host") + 1]
key = args[args.index("--api-key") + 1] if "--api-key" in args else ""
if "--explode" in args:
    print("error: failed to load model", flush=True)
    sys.exit(3)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/props":
            ctx = int(args[args.index("-c") + 1]) if "-c" in args else 4096
            return self._send(200, {"default_generation_settings": {"n_ctx": ctx}})
        self._send(200, {"status": "ok"})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if key and self.headers.get("Authorization") != "Bearer " + key:
            return self._send(401, {"error": "bad key"})
        self._send(
            200,
            {
                "choices": [{"message": {"role": "assistant", "content": "Hello there, good to meet!"}}],
                "timings": {"predicted_per_second": 42.5},
            },
        )


print("server listening", " ".join(args), flush=True)
HTTPServer((host, port), H).serve_forever()
