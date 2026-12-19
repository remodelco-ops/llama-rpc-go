"""A helper and a host in one process, with fake llama.cpp programs."""

import json
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from llamalink.host import PeerClient, PeerError
from llamalink.node import Node

from fakes import ASSET, FakeRuntime, free_port


def call(node, path, payload=None, token=True, host_header=None):
    """Use the page API the way the browser does."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{node.ui_port}{path}",
        data=None if payload is None else json.dumps(payload).encode(),
        method="GET" if payload is None else "POST",
    )
    if token:
        req.add_header("X-LL-Token", node.token)
    if host_header:
        req.add_header("Host", host_header)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait(predicate, seconds=20, what="condition"):
    deadline = time.time() + seconds
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


class Cluster(unittest.TestCase):
    helper_internet = True

    def setUp(self):
        beacon = free_port(socket.SOCK_DGRAM)
        self.model = tempfile.NamedTemporaryFile(suffix=".gguf", delete=False)
        self.model.write(b"gguf")
        self.model.close()
        d1, d2 = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.helper_rt = FakeRuntime(d1, internet=self.helper_internet)
        self.host_rt = FakeRuntime(d2)
        self.helper = Node(d1, 0, 0, beacon, worker_port=free_port(), rt=self.helper_rt, lan=False)
        self.host = Node(d2, 0, 0, beacon, server_port=free_port(), rt=self.host_rt, lan=False)
        self.helper.start()
        self.host.start()
        self.host.set_role("host")
        self.helper.set_role("helper")
        self.hid = self.helper.cfg["node_id"]
        wait(lambda: self.hid in self.host.host.seen, what="host to hear the helper")

    def tearDown(self):
        self.host.shutdown()
        self.helper.shutdown()

    def link(self):
        status, body = call(self.host, "/api/link", {"id": self.hid, "code": self.helper.helper.code})
        self.assertEqual(status, 200, body)

    def sync(self, **extra):
        payload = {"model": {"path": self.model.name}, "share": False, "settings": {}}
        payload.update(extra)
        status, body = call(self.host, "/api/sync", payload)
        self.assertEqual(status, 200, body)
        wait(lambda: self.host.host.status in ("ready", "failed"), 40, "sync to finish")
        return call(self.host, "/api/state")[1]["host"]

    def test_wrong_code_is_refused(self):
        status, body = call(self.host, "/api/link", {"id": self.hid, "code": "WRONG123"})
        self.assertEqual(status, 400)
        self.assertIn("does not match", body["error"])
        self.assertEqual(self.host.cfg["helpers"], {})

    def test_full_sync(self):
        self.link()
        view = self.sync()
        self.assertEqual(view["status"], "ready", view["steps"])
        self.assertEqual([s["status"] for s in view["steps"]], ["done"] * 5)
        self.assertNotIn("-ngl", self.host.host.server.argv)
        self.assertEqual(view["tag"], "b100")
        self.assertIn("42.5 tokens per second", view["steps"][-1]["detail"])
        self.assertEqual(view["endpoint"]["urls"], [f"http://127.0.0.1:{self.host.host.server_port}/v1"])
        self.assertEqual(view["endpoint"]["api_key"], "")
        argv = self.host.host.server.argv
        worker = f"127.0.0.1:{self.helper.helper.worker_port}"
        self.assertEqual(argv[argv.index("--rpc") + 1], worker)
        self.assertEqual(argv[argv.index("-m") + 1], self.model.name)
        self.assertTrue(self.helper.helper.worker.running)
        self.assertTrue(self.helper_rt.installed("b100"))
        helper_view = view["helpers"][0]
        self.assertTrue(helper_view["linked"] and helper_view["online"])
        self.assertGreater(helper_view["rate_mbit"], 0)

        # Stop shuts the server and the helper's worker.
        self.assertEqual(call(self.host, "/api/stop", {})[0], 200)
        self.assertFalse(self.host.host.server.running)
        wait(lambda: not self.helper.helper.worker.running, what="worker to stop")
        self.assertEqual(self.host.host.status, "stopped")

    def test_shared_uses_api_key(self):
        self.link()
        view = self.sync(share=True)
        self.assertEqual(view["status"], "ready", view["steps"])
        key = view["endpoint"]["api_key"]
        self.assertTrue(key.startswith("ll-"))
        argv = self.host.host.server.argv
        self.assertEqual(argv[argv.index("--host") + 1], "0.0.0.0")
        self.assertEqual(argv[argv.index("--api-key") + 1], key)

    def test_settings_reach_the_server_and_are_remembered(self):
        view = self.sync(settings={"ctx": 32768, "parallel": 1, "kv": "q8_0"})
        self.assertEqual(view["status"], "ready", view["steps"])
        argv = self.host.host.server.argv
        self.assertEqual(argv[argv.index("-c") + 1], "32768")
        self.assertEqual(argv[argv.index("-np") + 1], "1")
        self.assertEqual(argv[argv.index("-ctk") + 1], "q8_0")
        self.assertEqual(view["settings"]["server"]["ctx"], 32768)
        self.assertEqual(view["command"], argv)
        self.assertEqual(view["endpoint"]["ctx"], 32768)  # what the server itself reports
        self.assertEqual(self.host.cfg["server"]["kv"], "q8_0")

    def test_no_helpers_still_runs(self):
        view = self.sync()
        self.assertEqual(view["status"], "ready", view["steps"])
        self.assertNotIn("--rpc", self.host.host.server.argv)
        self.assertEqual(view["steps"][2]["status"], "skipped")

    def test_server_crash_is_reported(self):
        view = self.sync(settings={"extra": "--explode"})
        self.assertEqual(view["status"], "failed")
        self.assertEqual(view["steps"][-1]["status"], "error")
        self.assertIn("failed to load model", view["steps"][-1]["detail"])
        self.assertEqual(view["endpoint"], {})

    def test_helper_that_vanished_is_left_out(self):
        self.link()
        self.helper.set_role("")
        self.host.host.seen[self.hid]["addresses"] = {}
        view = self.sync()
        self.assertEqual(view["status"], "ready", view["steps"])
        self.assertEqual(view["steps"][2]["status"], "skipped")
        self.assertNotIn("--rpc", self.host.host.server.argv)

    def test_helpers_only_for_another_app(self):
        """Workers matched to a chosen build, no server here (for Unsloth Studio and the like)."""
        self.link()
        status, body = call(self.host, "/api/sync", {"workers_only": True, "tag": "b50"})
        self.assertEqual(status, 200, body)
        wait(lambda: self.host.host.status in ("ready", "failed"), 40, "sync to finish")
        view = call(self.host, "/api/state")[1]["host"]
        self.assertEqual(view["status"], "ready", view["steps"])
        self.assertEqual(view["tag"], "b50")
        worker = f"127.0.0.1:{self.helper.helper.worker_port}"
        self.assertEqual(view["endpoint"], {"rpc": worker, "tag": "b50"})
        self.assertIsNone(self.host.host.server)
        self.assertFalse(self.host_rt.installed("b50"))
        self.assertTrue(self.helper_rt.installed("b50"))
        self.assertEqual(self.helper.helper.worker_tag, "b50")
        self.assertTrue(self.helper.helper.worker.running)
        # still "ready" on later polls even though no server runs here
        self.assertEqual(call(self.host, "/api/state")[1]["host"]["status"], "ready")
        call(self.host, "/api/stop", {})
        wait(lambda: not self.helper.helper.worker.running, what="worker to stop")

    def test_build_choice_errors(self):
        self.assertEqual(call(self.host, "/api/sync", {"workers_only": True, "tag": "b50"})[0], 400)
        self.link()
        status, body = call(self.host, "/api/sync", {"workers_only": True, "tag": "latest"})
        self.assertEqual(status, 400)
        self.assertIn("b13171", body["error"])
        call(self.host, "/api/sync", {"workers_only": True, "tag": "b77"})
        wait(lambda: self.host.host.status in ("ready", "failed"), 40, "sync to finish")
        view = call(self.host, "/api/state")[1]["host"]
        self.assertEqual(view["status"], "failed")
        self.assertIn("no llama.cpp build b77", view["steps"][-1]["detail"])

    def test_model_bigger_than_memory_warns_but_still_tries(self):
        """llama.cpp can leave huge lookup tables on disk, so size alone must not block."""
        self.host_rt.gpus = []
        self.host_rt.ram_total_mb = 0.000001  # smaller than the 4-byte test model
        view = self.sync()
        self.assertEqual(view["status"], "ready", view["steps"])
        warn = [s for s in view["steps"] if s["title"] == "Check the model fits"][0]
        self.assertEqual(warn["status"], "skipped")
        self.assertIn("Trying anyway", warn["detail"])

    def test_missing_model(self):
        status, body = call(self.host, "/api/sync", {"model": {"path": "Z:/nope.gguf"}})
        self.assertEqual(status, 400)
        status, body = call(self.host, "/api/sync", {"model": {}})
        self.assertEqual(status, 400)

    # the page API is for this PC's browser only --------------------------------

    def test_page_api_needs_token_and_right_host(self):
        self.assertEqual(call(self.host, "/api/state", token=False)[0], 403)
        self.assertEqual(call(self.host, "/api/role", {"role": ""}, token=False)[0], 403)
        self.assertEqual(call(self.host, "/api/state", host_header="evil.example:80")[0], 403)
        self.assertEqual(call(self.host, "/api/state")[0], 200)

    # the helper's command port -------------------------------------------------

    def test_unsigned_and_replayed_commands_are_refused(self):
        port = self.helper.peer_port
        anon = PeerClient("127.0.0.1", port, b"not the key")
        self.assertEqual(anon.hello()["id"], self.hid)
        for method, path in [("GET", "/peer/info"), ("POST", "/peer/worker/start"),
                             ("POST", "/peer/install"), ("POST", "/peer/worker/stop")]:
            with self.assertRaises(PeerError) as ctx:
                anon.request(method, path, {} if method == "POST" else None)
            self.assertIn("signature", str(ctx.exception))
        self.assertIsNone(self.helper.helper.worker)

        req = urllib.request.Request(f"http://127.0.0.1:{port}/peer/info")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 403)

    def test_worker_only_binds_this_pcs_private_addresses(self):
        self.link()
        self.sync()
        out = self.helper.helper.start_worker("b100", "8.8.8.8")
        self.assertIn("not a private address", out["error"])
        out = self.helper.helper.start_worker("b999", "127.0.0.1")
        self.assertIn("not installed", out["error"])

    def test_new_code_unlinks(self):
        self.link()
        call(self.helper, "/api/newcode", {})
        self.host.host.refresh_linked()
        self.assertIn("signature", self.host.host.live[self.hid]["error"])

    def test_add_by_address(self):
        self.host.host.seen.clear()
        status, body = call(self.host, "/api/add", {"address": f"127.0.0.1:{self.helper.peer_port}"})
        self.assertEqual((status, body["id"]), (200, self.hid))
        status, body = call(self.host, "/api/add", {"address": "8.8.8.8"})
        self.assertEqual(status, 400)


class OfflineHelper(Cluster):
    """Helper joined by cable only: it cannot download, so the host sends the files."""

    helper_internet = False

    def test_full_sync(self):
        self.link()
        view = self.sync()
        self.assertEqual(view["status"], "ready", view["steps"])
        self.assertEqual(self.host_rt.fetched, [ASSET])
        self.assertEqual(self.helper_rt.fetched, [])
        sent = self.helper_rt.archive_path("b100", ASSET)
        self.assertEqual(sent.read_bytes(), b"fake-build!")
        self.assertTrue(self.helper_rt.installed("b100"))


if __name__ == "__main__":
    unittest.main()
