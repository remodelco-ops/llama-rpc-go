"""Host role: find helpers, bring every PC to the same build, start the server."""

import hashlib
import http.client
import json
import secrets
import socket
import threading
import time
import urllib.request

from . import clients, commands, models, netinfo, releases, signing
from .procs import ManagedProcess

ONLINE_WINDOW = 6.0  # seconds since the last announcement


class PeerError(Exception):
    pass


class PeerClient:
    """Signed requests to one helper at one address."""

    def __init__(self, address: str, port: int, key: bytes = b"", offset: float = 0.0):
        self.address, self.port, self.key, self.offset = address, port, key, offset

    def _conn(self, timeout):
        return http.client.HTTPConnection(self.address, self.port, timeout=timeout)

    def _finish(self, conn):
        try:
            resp = conn.getresponse()
            raw = resp.read()
        finally:
            conn.close()
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            data = {"error": raw[:200].decode("utf-8", "replace")}
        if resp.status != 200:
            raise PeerError(data.get("error") or f"helper answered {resp.status}")
        return data

    def hello(self, timeout=4) -> dict:
        try:
            conn = self._conn(timeout)
            sent = time.time()
            conn.request("GET", "/peer/hello")
            data = self._finish(conn)
        except OSError as e:
            raise PeerError(f"no answer from {self.address}:{self.port} ({e})") from e
        if data.get("app") != "llamalink":
            raise PeerError(f"{self.address}:{self.port} is not a LlamaLink helper")
        self.offset = float(data.get("time", sent)) - (sent + time.time()) / 2
        return data

    def request(self, method: str, path: str, payload=None, timeout=15) -> dict:
        body = b"" if payload is None else json.dumps(payload).encode()
        head = signing.headers(self.key, method, path, signing.body_hash(body), self.offset)
        head["Content-Type"] = "application/json"
        try:
            conn = self._conn(timeout)
            conn.request(method, path, body=body, headers=head)
            return self._finish(conn)
        except OSError as e:
            raise PeerError(f"lost contact with {self.address} ({e})") from e

    def upload(self, tag: str, name: str, path, timeout=600) -> dict:
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
        url = f"/peer/upload?tag={tag}&name={name}"
        head = signing.headers(self.key, "POST", url, digest.hexdigest(), self.offset)
        head["Content-Length"] = str(path.stat().st_size)
        try:
            conn = self._conn(timeout)
            with open(path, "rb") as f:
                conn.request("POST", url, body=f, headers=head)
                return self._finish(conn)
        except OSError as e:
            raise PeerError(f"sending {name} to {self.address} failed ({e})") from e

    def _burst(self, size: int, timeout: float) -> float:
        """Bytes per second for one upload of `size` bytes."""
        block = bytes(1 << 20)
        url = "/peer/speedtest"
        head = signing.headers(self.key, "POST", url, signing.UNSIGNED_BODY, self.offset)
        head["Content-Length"] = str(size)

        def chunks():
            left = size
            while left > 0:
                n = min(left, len(block))
                yield block[:n]
                left -= n

        conn = self._conn(timeout)
        start = time.perf_counter()
        conn.request("POST", url, body=chunks(), headers=head)
        self._finish(conn)
        return size / max(time.perf_counter() - start, 1e-6)

    def speedtest(self) -> float:
        """Measured upload rate to the helper in bits per second (0 on failure)."""
        try:
            rate = self._burst(2 << 20, 8)
            size = int(min(max(rate * 0.4, 2 << 20), 128 << 20))
            if size > 4 << 20:
                rate = max(rate, self._burst(size, 20))
            return rate * 8
        except (OSError, PeerError):
            return 0.0


def port_open(address: str, port: int, timeout: float = 2.0) -> bool:
    try:
        socket.create_connection((address, port), timeout).close()
        return True
    except OSError:
        return False


class Host:
    def __init__(self, cfg, rt, server_port: int, default_peer_port: int):
        self.cfg = cfg
        self.rt = rt
        self.server_port = server_port
        self.default_peer_port = default_peer_port
        self.seen: dict[str, dict] = {}  # id -> {name, port, addresses: {ip: last}}
        self.live: dict[str, dict] = {}  # id -> {address, rate, info, error}
        self.steps: list[dict] = []
        self.status = "stopped"  # stopped, working, ready, failed
        self.server: ManagedProcess | None = None
        self.tag = ""
        self.test = {}
        self.share_active = False
        self.workers_only = False
        self.workers: list[str] = []
        self._lock = threading.RLock()
        self._models = {"at": 0.0, "list": []}
        self._cancel = threading.Event()

    # helpers ---------------------------------------------------------------

    def on_seen(self, payload: dict, ip: str):
        hid = str(payload.get("id", ""))
        if not hid:
            return
        with self._lock:
            entry = self.seen.setdefault(hid, {"name": "", "port": 0, "addresses": {}})
            entry["name"] = str(payload.get("name", ""))[:64] or ip
            entry["port"] = int(payload.get("port") or self.default_peer_port)
            entry["addresses"][ip] = time.time()

    def _addresses(self, hid: str) -> list[str]:
        """Addresses to try for a helper: heard recently first, then remembered."""
        now = time.time()
        fresh = [
            ip
            for ip, at in self.seen.get(hid, {}).get("addresses", {}).items()
            if now - at < ONLINE_WINDOW
        ]
        saved = self.cfg["helpers"].get(hid, {}).get("addresses", [])
        return fresh + [a for a in saved if a not in fresh]

    def _port(self, hid: str) -> int:
        return (
            self.seen.get(hid, {}).get("port")
            or self.cfg["helpers"].get(hid, {}).get("port")
            or self.default_peer_port
        )

    def _client(self, hid: str, address: str) -> PeerClient:
        key = bytes.fromhex(self.cfg["helpers"][hid]["key"])
        client = PeerClient(address, self._port(hid), key)
        client.hello()
        return client

    def add_address(self, text: str) -> dict:
        """Manually add a helper as 'address' or 'address:port'."""
        text = text.strip().removeprefix("http://").strip("/")
        address, _, port = text.partition(":")
        port = int(port) if port.isdigit() else self.default_peer_port
        if not netinfo.is_private(_resolve(address)):
            raise PeerError("that is not a private network address")
        data = PeerClient(address, port).hello()
        self.on_seen({"id": data["id"], "name": data["name"], "port": port}, address)
        self.seen[data["id"]]["addresses"][address] = time.time() + 10 * 365 * 86400  # keep
        return {"id": data["id"], "name": data["name"]}

    def link(self, hid: str, code: str) -> dict:
        addresses = self._addresses(hid)
        if not addresses:
            raise PeerError("that helper is not visible right now")
        key = signing.derive_key(code, hid)
        client = PeerClient(addresses[0], self._port(hid), key)
        client.hello()
        try:
            info = client.request("GET", "/peer/info")
        except PeerError as e:
            if "signature" in str(e):
                raise PeerError("That code does not match the one on the helper's screen.") from e
            raise
        helpers = dict(self.cfg["helpers"])
        helpers[hid] = {
            "name": self.seen[hid]["name"],
            "key": key.hex(),
            "addresses": addresses,
            "port": self._port(hid),
        }
        self.cfg.set(helpers=helpers)
        self.live[hid] = {"address": addresses[0], "rate": 0.0, "info": info, "error": ""}
        return {"ok": True}

    def unlink(self, hid: str):
        helpers = dict(self.cfg["helpers"])
        helpers.pop(hid, None)
        self.cfg.set(helpers=helpers)
        self.live.pop(hid, None)

    def refresh_linked(self):
        """Ask each linked, visible helper how it is doing (called in the background)."""
        for hid in list(self.cfg["helpers"]):
            if self.status == "working":
                return
            addresses = self._addresses(hid)
            live = self.live.setdefault(hid, {"address": "", "rate": 0.0, "info": None, "error": ""})
            address = live["address"] if live["address"] in addresses else (addresses or [""])[0]
            if not address:
                continue
            try:
                live["info"] = self._client(hid, address).request("GET", "/peer/info", timeout=5)
                live["address"], live["error"] = address, ""
            except PeerError as e:
                live["error"] = str(e)
                live["info"] = None

    def helpers_view(self) -> list[dict]:
        now = time.time()
        out = []
        ids = list(dict.fromkeys(list(self.cfg["helpers"]) + list(self.seen)))
        for hid in ids:
            seen = self.seen.get(hid, {})
            saved = self.cfg["helpers"].get(hid)
            live = self.live.get(hid, {})
            fresh = [ip for ip, at in seen.get("addresses", {}).items() if now - at < ONLINE_WINDOW]
            info = live.get("info") or {}
            out.append(
                {
                    "id": hid,
                    "name": seen.get("name") or (saved or {}).get("name", hid),
                    "linked": saved is not None,
                    "online": bool(fresh) or bool(live.get("info")),
                    "addresses": fresh,
                    "address": live.get("address", ""),
                    "rate_mbit": round(live.get("rate", 0) / 1e6),
                    "gpus": (info.get("sysinfo") or {}).get("gpus", []),
                    "os": (info.get("sysinfo") or {}).get("os", ""),
                    "worker": (info.get("worker") or {}).get("running", False),
                    "error": live.get("error", ""),
                }
            )
        return out

    # models ----------------------------------------------------------------

    def folders(self) -> list[str]:
        return list(dict.fromkeys(models.default_folders() + list(self.cfg["model_folders"])))

    def model_list(self, max_age: float = 30.0) -> list[dict]:
        if time.time() - self._models["at"] > max_age:
            self._models = {"at": time.time(), "list": models.scan(self.folders())}
        return self._models["list"]

    def add_folder(self, path: str):
        import os

        path = os.path.expanduser(path.strip().strip('"'))
        if not os.path.isdir(path):
            raise PeerError("That folder does not exist on this PC.")
        self.cfg.set(model_folders=list(dict.fromkeys(self.cfg["model_folders"] + [path])))
        self._models["at"] = 0.0

    # synchronize -----------------------------------------------------------

    def _step(self, title: str) -> dict:
        step = {"title": title, "status": "running", "detail": ""}
        self.steps.append(step)
        return step

    def sync(self, model: dict, share: bool, settings: dict | None = None,
             workers_only: bool = False, tag: str = "") -> None:
        tag = (tag or "").strip().lower()
        if tag and not releases.TAG_RE.match(tag):
            raise PeerError("A build looks like b13171.")
        if workers_only and not self.cfg["helpers"]:
            raise PeerError("Link a helper first.")
        with self._lock:
            if self.status == "working":
                raise PeerError("Already working.")
            self.status = "working"
        self.workers_only, self.workers = bool(workers_only), []
        self.cfg.set(pinned_tag=tag, share=bool(share), server=commands.clean_settings(settings))
        if model:
            self.cfg.set(last_model=model)
        if share and not self.cfg["api_key"]:
            self.cfg.set(api_key="ll-" + secrets.token_hex(16))
        self.steps, self.test = [], {}
        self._cancel.clear()
        threading.Thread(target=self._sync, args=(model,), daemon=True).start()

    def _sync(self, model):
        step = None
        try:
            self._stop_server()
            # 1. which build
            step = self._step("Choose the llama.cpp build")
            tag, assets = self._choose_build()
            self.tag = tag
            step.update(status="done", detail=f"Build {tag}")

            # 2. this PC (not needed when another app will run the model)
            if not self.workers_only:
                step = self._step("Install it on this PC")
                if not self.rt.installed(tag):

                    def progress(label, done, total, i, n, step=step):
                        step["detail"] = label + (f" {done * 100 // total}%" if total else "")

                    self.rt.install(tag, self.rt.pick(tag, assets), progress)
                step.update(status="done", detail="Ready")

            # 3. helpers
            workers = []
            for hid, saved in list(self.cfg["helpers"].items()):
                step = self._step(f"Set up helper {saved['name']}")
                endpoint = self._setup_helper(hid, tag, assets, step)
                if endpoint:
                    workers.append(endpoint)
            if not self.cfg["helpers"]:
                self._step("No helpers linked").update(
                    status="skipped", detail="Running on this PC alone."
                )

            self.workers = workers
            if self.workers_only:
                if not workers:
                    raise PeerError("No helper could be set up, so there is nothing to connect to.")
                self.status = "ready"
                return

            # 4. will it fit?
            note = ""
            if model.get("path"):
                verdict, text = self._memory_check(model["path"], workers)
                if verdict == "no":
                    self._step("Check the model fits").update(status="error", detail=text)
                    self.status = "failed"
                    return
                if verdict == "slow":
                    self._step("Check the model fits").update(status="skipped", detail=text)

            # 5. server
            step = self._step("Start the server and load the model")
            self._start_server(tag, model, workers, step)
            step.update(status="done", detail="Model loaded")

            # 5. proof
            step = self._step("Send a test prompt")
            self.test = self._test_prompt()
            speed = self.test.get("tokens_per_second")
            step.update(
                status="done",
                detail=(f"{speed:.1f} tokens per second. " if speed else "")
                + f"Reply: {self.test.get('reply', '')[:120]}",
            )
            self.status = "ready"
        except Exception as e:
            if step and step["status"] == "running":
                step.update(status="error", detail=str(e))
            else:
                self._step("Stopped").update(status="error", detail=str(e))
            self._stop_server()
            self.status = "failed"

    def _memory_check(self, path: str, workers: list[str]) -> tuple[str, str]:
        info = self.rt.sysinfo(0)
        gpu_free = sum(g.get("free_mb", 0) for g in info.get("gpus", []))
        used = {w.rsplit(":", 1)[0] for w in workers}
        for live in self.live.values():
            if live.get("address") in used and live.get("info"):
                gpus = live["info"].get("sysinfo", {}).get("gpus", [])
                gpu_free += sum(g.get("free_mb", 0) for g in gpus)
        size_mb = models.file_size(path) / (1 << 20)
        return models.memory_verdict(size_mb, gpu_free, info.get("ram_total_mb", 0))

    def _choose_build(self) -> tuple[str, list[dict]]:
        pinned = self.cfg["pinned_tag"]
        try:
            recent = self.rt.releases()
            if pinned and not any(r["tag"] == pinned for r in recent):
                try:
                    recent = [self.rt.release(pinned)]
                except OSError as e:
                    if getattr(e, "code", 0) == 404:
                        raise PeerError(f"There is no llama.cpp build {pinned}.") from e
                    raise
            if self.workers_only:  # this PC's own files are not needed
                for rel in recent:
                    if not pinned or rel["tag"] == pinned:
                        if len(rel["assets"]) >= 10:
                            return rel["tag"], rel["assets"]
                raise PeerError("No llama.cpp build found.")
            rel = releases.choose_release(recent, self.rt.sysinfo(60), self.rt.backend, pinned)
            return rel["tag"], rel["assets"]
        except releases.NoBuild as e:
            raise PeerError(str(e)) from e
        except OSError as e:
            tags = [pinned] if pinned and self.rt.installed(pinned) else ([] if pinned else self.rt.installed_tags())
            if not tags:
                raise PeerError(f"Could not reach GitHub to find a llama.cpp build ({e}).") from e
            return tags[0], []

    def _best_address(self, hid: str) -> tuple[PeerClient, float]:
        best, best_rate, last_error = None, -1.0, "it is not visible on any network"
        for address in self._addresses(hid):
            try:
                client = self._client(hid, address)
                client.request("GET", "/peer/info", timeout=5)
            except PeerError as e:
                last_error = str(e)
                continue
            rate = client.speedtest()
            if rate > best_rate:
                best, best_rate = client, rate
        if best is None:
            raise PeerError(last_error)
        return best, best_rate

    def _setup_helper(self, hid, tag, assets, step) -> str:
        """Returns 'address:port' of the running worker, or '' if the helper was skipped."""
        live = self.live.setdefault(hid, {"address": "", "rate": 0.0, "info": None, "error": ""})
        try:
            step["detail"] = "Measuring the connection"
            client, rate = self._best_address(hid)
        except PeerError as e:
            step.update(status="skipped", detail=f"Left out: {e}")
            live["error"] = str(e)
            return ""
        live.update(address=client.address, rate=rate, error="")
        try:
            live["info"] = client.request("GET", "/peer/info", timeout=5)
        except PeerError:
            pass
        saved = dict(self.cfg["helpers"])
        if client.address not in saved[hid]["addresses"]:
            saved[hid] = dict(saved[hid], addresses=[client.address] + saved[hid]["addresses"][:4])
            self.cfg.set(helpers=saved)

        job = client.request("POST", "/peer/install", {"tag": tag, "assets": assets})
        sent = False
        while True:
            if self._cancel.is_set():
                raise PeerError("Stopped.")
            state = job.get("state")
            step["detail"] = job.get("message", "")
            if job.get("error"):
                raise PeerError(job["error"])
            if state == "done":
                break
            if state == "error":
                raise PeerError(job.get("message", "install failed on the helper"))
            if state == "need_upload":
                if sent:
                    raise PeerError(job.get("message", "the helper could not use the files sent"))
                by_name = {a["name"]: a for a in assets}
                for name in job.get("need", []):
                    step["detail"] = f"Helper has no internet. Fetching {name} for it"
                    path = self.rt.fetch_archive(tag, by_name[name])
                    step["detail"] = f"Sending {name} over the link"
                    client.upload(tag, name, path)
                sent = True
                job = client.request(
                    "POST", "/peer/install", {"tag": tag, "assets": assets, "offline": True}
                )
                continue
            time.sleep(0.7)
            job = client.request("GET", "/peer/job")

        step["detail"] = "Starting the worker"
        state = client.request("POST", "/peer/worker/start", {"tag": tag, "bind": client.address})
        if state.get("error"):
            raise PeerError(state["error"])
        port = state["port"]
        deadline = time.time() + 30
        while not port_open(client.address, port):
            if time.time() > deadline:
                log = client.request("GET", "/peer/info")["worker"]["log"]
                raise PeerError("The worker did not start. " + " | ".join(log[-4:]))
            time.sleep(0.5)
        mbit = rate / 1e6
        step.update(
            status="done",
            detail=f"Worker running at {client.address}:{port}"
            + (f", link about {mbit:,.0f} Mbit/s" if mbit >= 1 else ""),
        )
        return f"{client.address}:{port}"

    def _start_server(self, tag, model, workers, step):
        share = bool(self.cfg["share"])
        argv = self.rt.server_prefix(tag) + commands.server_argv(
            "x",
            model,
            workers,
            self.server_port,
            share=share,
            api_key=self.cfg["api_key"],
            settings=self.cfg["server"],
        )[1:]
        self.server = ManagedProcess(argv, self.rt.env(tag))
        self.share_active = share
        self.server.start()
        url = f"http://127.0.0.1:{self.server_port}/health"
        while True:
            if self._cancel.is_set():
                raise PeerError("Stopped.")
            if not self.server.running:
                tail = " | ".join(self.server.tail(6))
                raise PeerError(f"llama-server stopped (code {self.server.exit_code}). {tail}")
            try:
                with urllib.request.urlopen(url, timeout=3) as r:
                    if r.status == 200:
                        return
            except OSError:
                pass
            tail = self.server.tail(1)
            step["detail"] = "Loading. " + (tail[0][-140:] if tail else "")
            time.sleep(1.0)

    def _test_prompt(self) -> dict:
        body = json.dumps(
            {
                "messages": [{"role": "user", "content": "Say hello in five words."}],
                "max_tokens": 48,
            }
        ).encode()
        head = {"Content-Type": "application/json"}
        if self.share_active and self.cfg["api_key"]:
            head["Authorization"] = "Bearer " + self.cfg["api_key"]
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.server_port}/v1/chat/completions", body, head
        )
        with urllib.request.urlopen(req, timeout=300) as r:
            data = json.load(r)
        msg = data["choices"][0]["message"]
        reply = (msg.get("content") or msg.get("reasoning_content") or "").strip()
        return {
            "reply": reply,
            "tokens_per_second": (data.get("timings") or {}).get("predicted_per_second"),
            "ctx": self._context_in_use(head),
        }

    def _context_in_use(self, head: dict):
        """Tokens of context each chat really got, as the running server reports it."""
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{self.server_port}/props", headers=head)
            with urllib.request.urlopen(req, timeout=10) as r:
                props = json.load(r)
            return int(props["default_generation_settings"]["n_ctx"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    # stop ------------------------------------------------------------------

    def _stop_server(self):
        if self.server:
            self.server.stop()

    def stop(self):
        self._cancel.set()
        self._stop_server()
        for hid in list(self.cfg["helpers"]):
            address = self.live.get(hid, {}).get("address")
            if not address:
                continue
            try:
                self._client(hid, address).request("POST", "/peer/worker/stop", {}, timeout=5)
            except PeerError:
                pass
        if self.status != "working":
            self.status = "stopped"
            self.steps = []

    def shutdown(self):
        self._cancel.set()
        self._stop_server()

    # for the page ----------------------------------------------------------

    def endpoint(self) -> dict:
        if self.status != "ready":
            return {}
        if self.workers_only:
            return {"rpc": ",".join(self.workers), "tag": self.tag}
        urls = [f"http://127.0.0.1:{self.server_port}/v1"]
        if self.share_active:
            urls += [f"http://{ip}:{self.server_port}/v1" for ip in netinfo.local_ipv4()]
        key = self.cfg["api_key"] if self.share_active else ""
        return {
            "ctx": self.test.get("ctx"),
            "urls": urls,
            "api_key": key,
            "shared": self.share_active,
            "snippets": clients.snippets(urls[-1] if self.share_active else urls[0], key),
        }

    def view(self) -> dict:
        if self.status == "ready" and not self.workers_only and self.server and not self.server.running:
            self.status = "failed"
            self._step("Server").update(
                status="error", detail="llama-server stopped. " + " | ".join(self.server.tail(4))
            )
        return {
            "status": self.status,
            "tag": self.tag,
            "steps": self.steps,
            "helpers": self.helpers_view(),
            "endpoint": self.endpoint(),
            "test": self.test,
            "server_log": self.server.tail(30) if self.server else [],
            "settings": {
                "share": self.cfg["share"],
                "server": commands.clean_settings(self.cfg["server"]),
                "last_model": self.cfg["last_model"],
                "tag": self.cfg["pinned_tag"],
            },
        }


def _resolve(address: str) -> str:
    try:
        return socket.gethostbyname(address)
    except OSError:
        return ""
