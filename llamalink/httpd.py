"""Two small web servers.

The page server listens on 127.0.0.1 only and serves the screen plus /api/*.
The peer server runs on helpers and takes signed commands from the host.
"""

import hashlib
import json
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import commands, netinfo, releases, signing
from .host import PeerError

WEB = Path(__file__).parent / "web"
MAX_JSON = 4 << 20
MAX_UPLOAD = 4 << 30
MAX_SPEEDTEST = 256 << 20


class _Base(BaseHTTPRequestHandler):
    server_version = "LlamaLink"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def fail(self, status, message):
        self.close_connection = True
        self.send_json({"error": message}, status)

    def length(self) -> int:
        try:
            return max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            return 0

    def read_json(self) -> tuple[bytes, dict]:
        n = self.length()
        if n > MAX_JSON:
            raise ValueError("request too large")
        raw = self.rfile.read(n) if n else b""
        data = json.loads(raw) if raw else {}
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return raw, data


# --------------------------------------------------------------------- page


class UIHandler(_Base):
    node = None

    def _allowed(self) -> bool:
        if not self.client_address[0].startswith("127.") and self.client_address[0] != "::1":
            return False
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_address[1]
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _token_ok(self) -> bool:
        return self.headers.get("X-LL-Token") == self.node.token

    def do_GET(self):
        if not self._allowed():
            return self.fail(403, "This page is only available on the PC running LlamaLink.")
        path = urllib.parse.urlsplit(self.path).path
        if path == "/":
            html = (WEB / "index.html").read_text("utf-8").replace("__TOKEN__", self.node.token)
            body = html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/state":
            if not self._token_ok():
                return self.fail(403, "missing token")
            self.send_json(self.node.state())
        elif path == "/api/models":
            if not self._token_ok():
                return self.fail(403, "missing token")
            self.send_json(
                {"models": self.node.host.model_list(), "folders": self.node.host.folders()}
            )
        else:
            self.fail(404, "not found")

    def do_POST(self):
        if not self._allowed():
            return self.fail(403, "This page is only available on the PC running LlamaLink.")
        if not self._token_ok():
            return self.fail(403, "missing token")
        node = self.node
        path = urllib.parse.urlsplit(self.path).path
        try:
            _, data = self.read_json()
            if path == "/api/role":
                node.set_role(data.get("role", ""))
            elif path == "/api/newcode":
                node.helper.new_code()
            elif path == "/api/link":
                node.host.link(str(data.get("id", "")), str(data.get("code", "")))
            elif path == "/api/unlink":
                node.host.unlink(str(data.get("id", "")))
            elif path == "/api/add":
                return self.send_json(node.host.add_address(str(data.get("address", ""))))
            elif path == "/api/folder":
                node.host.add_folder(str(data.get("path", "")))
            elif path == "/api/sync":
                model = data.get("model") or {}
                workers_only = bool(data.get("workers_only"))
                if not workers_only:
                    if not (model.get("path") or model.get("hf")):
                        raise PeerError("Pick a model first.")
                    if model.get("path") and not os.path.isfile(model["path"]):
                        raise PeerError("That model file does not exist on this PC.")
                node.host.sync(
                    {k: str(v) for k, v in model.items() if k in ("path", "hf") and v},
                    bool(data.get("share")),
                    data.get("settings") if isinstance(data.get("settings"), dict) else {},
                    workers_only,
                    str(data.get("tag") or ""),
                )
            elif path == "/api/preview":
                raw = data.get("settings") if isinstance(data.get("settings"), dict) else {}
                return self.send_json({"options": commands.settings_argv(raw)})
            elif path == "/api/stop":
                node.host.stop()
            else:
                return self.fail(404, "not found")
            self.send_json({"ok": True})
        except (PeerError, ValueError, KeyError) as e:
            self.fail(400, str(e) or "bad request")


# --------------------------------------------------------------------- peer


class PeerHandler(_Base):
    node = None

    def _verify(self, bhash: str) -> bool:
        ok, why = self.node.helper.verifier.check(
            self.command,
            self.path,
            bhash,
            self.headers.get("X-LL-Time"),
            self.headers.get("X-LL-Nonce"),
            self.headers.get("X-LL-Sig"),
        )
        if not ok:
            self.fail(403, f"bad signature ({why}). Link this helper again with its code.")
            return False
        self.node.helper.last_host = self.client_address[0]
        return True

    def _private(self) -> bool:
        if netinfo.is_private(self.client_address[0]):
            return True
        self.fail(403, "private networks only")
        return False

    def do_GET(self):
        if not self._private():
            return
        helper = self.node.helper
        if self.path == "/peer/hello":
            return self.send_json(helper.hello())
        if not self._verify(signing.body_hash(b"")):
            return
        if self.path == "/peer/info":
            self.send_json(helper.info())
        elif self.path == "/peer/job":
            self.send_json(dict(helper.job))
        else:
            self.fail(404, "not found")

    def do_POST(self):
        if not self._private():
            return
        helper = self.node.helper
        split = urllib.parse.urlsplit(self.path)
        if split.path == "/peer/speedtest":
            return self._speedtest()
        if split.path == "/peer/upload":
            return self._upload(urllib.parse.parse_qs(split.query))
        try:
            raw, data = self.read_json()
        except ValueError as e:
            return self.fail(400, str(e))
        if not self._verify(signing.body_hash(raw)):
            return
        if split.path == "/peer/install":
            assets = [
                {"name": str(a["name"]), "size": int(a.get("size") or 0)}
                for a in data.get("assets") or []
                if isinstance(a, dict) and releases.NAME_RE.match(str(a.get("name", "")))
            ]
            self.send_json(
                helper.start_install(str(data.get("tag", "")), assets, bool(data.get("offline")))
            )
        elif split.path == "/peer/worker/start":
            self.send_json(helper.start_worker(str(data.get("tag", "")), str(data.get("bind", ""))))
        elif split.path == "/peer/worker/stop":
            self.send_json(helper.stop_worker())
        else:
            self.fail(404, "not found")

    def _speedtest(self):
        n = self.length()
        if n > MAX_SPEEDTEST:
            return self.fail(413, "too large")
        if not self._verify(signing.UNSIGNED_BODY):
            return
        left = n
        while left > 0:
            block = self.rfile.read(min(left, 1 << 20))
            if not block:
                break
            left -= len(block)
        self.send_json({"bytes": n - left})

    def _upload(self, query):
        tag = (query.get("tag") or [""])[0]
        name = (query.get("name") or [""])[0]
        n = self.length()
        if not releases.TAG_RE.match(tag) or not releases.NAME_RE.match(name):
            return self.fail(400, "bad build tag or file name")
        if n <= 0 or n > MAX_UPLOAD:
            return self.fail(413, "bad size")
        # Check the signature before reading the body would need the hash first,
        # so read to a side file, hash as it arrives, and keep it only if signed.
        target = self.node.helper.upload_target(tag, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        side = target.with_name(target.name + ".incoming")
        digest = hashlib.sha256()
        left = n
        try:
            with open(side, "wb") as f:
                while left > 0:
                    block = self.rfile.read(min(left, 1 << 20))
                    if not block:
                        break
                    f.write(block)
                    digest.update(block)
                    left -= len(block)
            if left or not self._verify_upload(digest.hexdigest()):
                side.unlink(missing_ok=True)
                if left:
                    self.fail(400, "upload cut short")
                return
            os.replace(side, target)
        except OSError as e:
            side.unlink(missing_ok=True)
            return self.fail(500, f"could not save the file: {e}")
        self.send_json({"ok": True, "bytes": n})

    def _verify_upload(self, bhash):
        return self._verify(bhash)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def make_ui_server(node, port: int):
    handler = type("UI", (UIHandler,), {"node": node})
    return _Server(("127.0.0.1", port), handler)


def make_peer_server(node, port: int):
    handler = type("Peer", (PeerHandler,), {"node": node})
    return _Server(("0.0.0.0", port), handler)
