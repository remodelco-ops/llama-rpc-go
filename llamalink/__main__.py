"""Start LlamaLink: python -m llamalink"""

import argparse
import sys
import time
import webbrowser
from pathlib import Path

from . import BEACON_PORT, PEER_PORT, SERVER_PORT, UI_PORT, WORKER_PORT, __version__
from .node import Node


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="llamalink", description="Point-and-click llama.cpp RPC.")
    p.add_argument("--data-dir", default=str(Path.home() / ".llamalink"))
    p.add_argument("--role", choices=["helper", "host"], help="start straight into a role")
    p.add_argument("--no-browser", action="store_true", help="do not open the page")
    p.add_argument("--backend", choices=["auto", "cuda", "vulkan", "cpu"], default="")
    p.add_argument("--ui-port", type=int, default=UI_PORT)
    p.add_argument("--peer-port", type=int, default=PEER_PORT)
    p.add_argument("--beacon-port", type=int, default=BEACON_PORT)
    p.add_argument("--worker-port", type=int, default=WORKER_PORT)
    p.add_argument("--server-port", type=int, default=SERVER_PORT)
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)

    node = Node(
        a.data_dir, a.ui_port, a.peer_port, a.beacon_port, a.worker_port, a.server_port,
        backend=a.backend,
    )
    try:
        node.start()
    except OSError as e:
        print(f"Could not start on port {a.ui_port}: {e}\nIs LlamaLink already running?")
        return 1
    if a.role:
        node.set_role(a.role)
    print(f"LlamaLink {__version__} is running. Open {node.url()}")
    print("Keep this window open. Press Ctrl+C to stop.")
    if not a.no_browser:
        webbrowser.open(node.url())
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        print("Stopping...")
        node.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
