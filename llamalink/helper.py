"""Helper role: lend this PC's graphics cards to a host."""

import threading

from . import commands, installer, netinfo, releases, signing
from .procs import ManagedProcess


class Helper:
    def __init__(self, cfg, rt, peer_port: int, worker_port: int):
        self.cfg = cfg
        self.rt = rt
        self.peer_port = peer_port
        self.worker_port = worker_port
        self.worker: ManagedProcess | None = None
        self.worker_tag = ""
        self.worker_bind = ""
        self.job = {"state": "idle", "message": "", "tag": "", "need": []}
        self.last_host = ""
        self._lock = threading.Lock()
        self._verifier = None
        if not cfg["pairing_code"]:
            cfg.set(pairing_code=signing.new_code())

    # pairing ---------------------------------------------------------------

    @property
    def code(self) -> str:
        return self.cfg["pairing_code"]

    def new_code(self) -> str:
        self.cfg.set(pairing_code=signing.new_code())
        self._verifier = None
        return self.code

    @property
    def verifier(self) -> signing.Verifier:
        if self._verifier is None:
            self._verifier = signing.Verifier(signing.derive_key(self.code, self.cfg["node_id"]))
        return self._verifier

    # facts -----------------------------------------------------------------

    def hello(self) -> dict:
        import time

        info = self.rt.sysinfo(60)
        return {
            "app": "llamalink",
            "id": self.cfg["node_id"],
            "name": info["hostname"],
            "time": time.time(),
        }

    def info(self) -> dict:
        return {
            "id": self.cfg["node_id"],
            "sysinfo": self.rt.sysinfo(3),
            "installed": self.rt.installed_tags(),
            "worker": self.worker_state(),
            "job": dict(self.job),
        }

    def worker_state(self) -> dict:
        w = self.worker
        return {
            "running": bool(w and w.running),
            "tag": self.worker_tag,
            "bind": self.worker_bind,
            "port": self.worker_port,
            "log": w.tail(12) if w else [],
        }

    # install ---------------------------------------------------------------

    def start_install(self, tag: str, assets: list[dict], offline: bool = False) -> dict:
        if not releases.TAG_RE.match(tag or ""):
            return {"error": "bad build tag"}
        with self._lock:
            if self.job["state"] == "running":
                return dict(self.job)
            self.job = {"state": "running", "message": "Starting", "tag": tag, "need": []}
        threading.Thread(target=self._install, args=(tag, assets, offline), daemon=True).start()
        return dict(self.job)

    def _install(self, tag, assets, offline):
        def progress(label, done, total, i, n):
            pct = f" {done * 100 // total}%" if total else ""
            self.job["message"] = f"{label}{pct}"

        try:
            if self.rt.installed(tag):
                self.job.update(state="done", message=f"Build {tag} is installed")
                return
            if not assets:
                raise installer.InstallError(
                    f"build {tag} is not on this PC and the host sent no file list"
                )
            mine = self.rt.pick(tag, assets)
            try:
                self.rt.install(tag, mine, progress, offline)
            except installer.NoInternet as e:
                need = self.rt.missing_archives(tag, mine)
                self.job.update(state="need_upload", message=str(e), need=need)
                return
            self.job.update(state="done", message=f"Build {tag} is installed")
        except Exception as e:  # shown on the host's screen
            self.job.update(state="error", message=str(e))

    def upload_target(self, tag: str, name: str):
        return self.rt.archive_path(tag, name)

    # worker ----------------------------------------------------------------

    def start_worker(self, tag: str, bind: str) -> dict:
        if not self.rt.installed(tag):
            return {"error": f"build {tag} is not installed on this PC"}
        allowed = set(netinfo.local_ipv4()) | {"127.0.0.1"}
        if bind not in allowed or not netinfo.is_private(bind):
            return {"error": f"{bind} is not a private address of this PC"}
        self.stop_worker()
        argv = self.rt.worker_prefix(tag) + commands.worker_argv("x", bind, self.worker_port)[1:]
        self.worker = ManagedProcess(argv, self.rt.env(tag))
        try:
            self.worker.start()
        except OSError as e:
            return {"error": f"could not start the worker: {e}"}
        self.worker_tag, self.worker_bind = tag, bind
        return self.worker_state()

    def stop_worker(self) -> dict:
        if self.worker:
            self.worker.stop()
        return self.worker_state()

    def shutdown(self):
        self.stop_worker()
