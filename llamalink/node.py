"""One running copy of the app: its role, its servers, and what the page shows."""

import secrets
import threading
from pathlib import Path

from . import BEACON_PORT, PEER_PORT, SERVER_PORT, UI_PORT, WORKER_PORT, __version__, netinfo
from .config import Config
from .discovery import Announcer, Listener
from .helper import Helper
from .host import Host
from .httpd import make_peer_server, make_ui_server
from .runtime import Runtime


class Node:
    def __init__(
        self,
        data_dir,
        ui_port: int = UI_PORT,
        peer_port: int = PEER_PORT,
        beacon_port: int = BEACON_PORT,
        worker_port: int = WORKER_PORT,
        server_port: int = SERVER_PORT,
        rt=None,
        backend: str = "",
        lan: bool = True,
    ):
        self.data_dir = Path(data_dir)
        self.cfg = Config(self.data_dir)
        if backend:
            self.cfg.set(backend=backend)
        self.rt = rt or Runtime(self.data_dir, self.cfg["backend"])
        self.ui_port, self.peer_port, self.beacon_port = ui_port, peer_port, beacon_port
        self.lan = lan
        self.token = secrets.token_urlsafe(24)
        self.helper = Helper(self.cfg, self.rt, peer_port, worker_port)
        self.host = Host(self.cfg, self.rt, server_port, PEER_PORT)
        self.role = ""
        self.role_error = ""
        self._ui = None
        self._peer = None
        self._announcer = None
        self._listener = None
        self._stop = threading.Event()
        self._lock = threading.RLock()

    # lifecycle -------------------------------------------------------------

    def start(self):
        self._ui = make_ui_server(self, self.ui_port)
        self.ui_port = self._ui.server_address[1]
        threading.Thread(target=self._ui.serve_forever, daemon=True).start()
        threading.Thread(target=self._background, daemon=True).start()
        if self.cfg["role"]:
            self.set_role(self.cfg["role"])

    def url(self) -> str:
        return f"http://127.0.0.1:{self.ui_port}/"

    def shutdown(self):
        self._stop.set()
        self._leave_role()
        if self._ui:
            self._ui.shutdown()
            self._ui.server_close()

    def _background(self):
        while not self._stop.wait(3.0):
            if self.role == "host":
                try:
                    self.host.refresh_linked()
                except Exception:
                    pass

    # roles -----------------------------------------------------------------

    def _leave_role(self):
        if self._announcer:
            self._announcer.stop()
            self._announcer = None
        if self._listener:
            self._listener.stop()
            self._listener = None
        if self._peer:
            self._peer.shutdown()
            self._peer.server_close()
            self._peer = None
        self.helper.shutdown()
        self.host.shutdown()
        self.role = ""

    def set_role(self, role: str):
        if role not in ("", "helper", "host"):
            raise ValueError("unknown role")
        with self._lock:
            self._leave_role()
            self.role_error = ""
            try:
                if role == "helper":
                    self._peer = make_peer_server(self, self.peer_port)
                    self.peer_port = self._peer.server_address[1]
                    threading.Thread(target=self._peer.serve_forever, daemon=True).start()
                    self._announcer = Announcer(self._beacon, self.beacon_port, lan=self.lan)
                    self._announcer.start()
                elif role == "host":
                    self._listener = Listener(self.beacon_port, self.host.on_seen)
                    self._listener.start()
            except OSError as e:
                self._leave_role()
                self.role_error = f"Could not open the network port ({e}). Is LlamaLink already running?"
                role = ""
            self.role = role
            self.cfg.set(role=role)

    def _beacon(self) -> dict:
        return {
            "v": 1,
            "id": self.cfg["node_id"],
            "name": self.rt.sysinfo(60)["hostname"],
            "port": self.peer_port,
        }

    # page ------------------------------------------------------------------

    def state(self) -> dict:
        out = {
            "version": __version__,
            "role": self.role,
            "role_error": self.role_error,
            "sysinfo": self.rt.sysinfo(5),
            "addresses": netinfo.local_ipv4(),
        }
        if self.role == "helper":
            out["helper"] = {
                "code": self.helper.code,
                "port": self.peer_port,
                "worker": self.helper.worker_state(),
                "job": dict(self.helper.job),
                "installed": self.rt.installed_tags(),
                "last_host": self.helper.last_host,
            }
        elif self.role == "host":
            out["host"] = self.host.view()
        return out
