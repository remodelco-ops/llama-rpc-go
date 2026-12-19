"""Helpers announce themselves on every network; the host listens."""

import json
import socket
import threading

from . import netinfo

APP = "llamalink"


class Announcer:
    """Broadcasts a small JSON note about once a second."""

    def __init__(self, payload_fn, port: int, interval: float = 1.0, loopback: bool = True, lan: bool = True):
        self.payload_fn = payload_fn
        self.port = port
        self.interval = interval
        self.loopback = loopback
        self.lan = lan
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def send_once(self):
        data = json.dumps(dict(self.payload_fn(), app=APP)).encode()
        if self.loopback:  # lets a host on this same PC see the helper
            self._send(None, "127.0.0.1", data)
        for ip in netinfo.local_ipv4() if self.lan else []:
            for target in netinfo.broadcast_targets(ip):
                self._send(ip, target, data)

    def _send(self, bind_ip, target, data):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if bind_ip:
                s.bind((bind_ip, 0))  # forces the packet out of that network
            s.sendto(data, (target, self.port))
            s.close()
        except OSError:
            pass

    def _run(self):
        while not self._stop.is_set():
            self.send_once()
            self._stop.wait(self.interval)


class Listener:
    """Calls on_seen(payload, source_ip) for every announcement heard."""

    def __init__(self, port: int, on_seen):
        self.port = port
        self.on_seen = on_seen
        self._stop = threading.Event()
        self._sock = None

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", self.port))
        s.settimeout(0.5)
        self._sock = s
        self._stop.clear()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                data, (ip, _) = self._sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not netinfo.is_private(ip):
                continue
            try:
                payload = json.loads(data)
            except ValueError:
                continue
            if isinstance(payload, dict) and payload.get("app") == APP:
                self.on_seen(payload, ip)
        try:
            self._sock.close()
        except OSError:
            pass
