"""Pretends to be ggml-rpc-server: listens on -H/-p and accepts connections."""

import socket
import sys

args = sys.argv[1:]
host = args[args.index("-H") + 1]
port = int(args[args.index("-p") + 1])
s = socket.socket()
s.bind((host, port))
s.listen(8)
print(f"Starting RPC server\n  endpoint       : {host}:{port}", flush=True)
while True:
    conn, _ = s.accept()
    conn.close()
