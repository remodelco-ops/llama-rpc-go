import io
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from llamalink import discovery, installer, models
from llamalink.procs import ManagedProcess

from fakes import free_port
import socket

EXE = ".exe" if sys.platform.startswith("win") else ""


class Extract(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_zip_slip_refused(self):
        bad = self.tmp / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../evil.txt", "x")
        with self.assertRaises(installer.InstallError):
            installer.extract(bad, self.tmp / "out")
        self.assertFalse((self.tmp / "evil.txt").exists())

    def test_tar_slip_refused(self):
        bad = self.tmp / "bad.tar.gz"
        with tarfile.open(bad, "w:gz") as t:
            info = tarfile.TarInfo("../evil.txt")
            info.size = 1
            t.addfile(info, io.BytesIO(b"x"))
        with self.assertRaises(installer.InstallError):
            installer.extract(bad, self.tmp / "out")
        self.assertFalse((self.tmp / "evil.txt").exists())

    def test_download_only_from_llama_cpp(self):
        with self.assertRaises(installer.InstallError):
            installer.download("https://example.com/x.zip", self.tmp / "x.zip")

    def _archive(self, name, files):
        p = self.tmp / name
        with zipfile.ZipFile(p, "w") as z:
            for f in files:
                z.writestr(f, "bin")
        return p

    def test_install_from_archives_already_present(self):
        b = installer.Builds(self.tmp / "data")
        a1, a2 = "llama-b7-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"
        for name, files in [
            (a1, [f"sub/llama-server{EXE}", f"sub/ggml-rpc-server{EXE}"]),
            (a2, ["sub/cudart64_13.dll"]),
        ]:
            src = self._archive(name, files)
            dst = b.archive_path("b7", name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        assets = [{"name": a1, "size": 0}, {"name": a2, "size": 0}]
        self.assertEqual(b.missing_archives("b7", assets), [])
        b.install("b7", assets, offline=True)
        self.assertTrue(b.installed("b7"))
        self.assertEqual(b.installed_tags(), ["b7"])
        self.assertTrue(b.program("b7", "llama-server").endswith(f"llama-server{EXE}"))
        self.assertTrue(b.worker_program("b7").endswith(f"ggml-rpc-server{EXE}"))
        self.assertTrue((b.build_dir("b7") / "sub" / "cudart64_13.dll").exists())

    def test_old_worker_name_and_missing_worker(self):
        b = installer.Builds(self.tmp / "data")
        name = "llama-b8-bin-win-cpu-x64.zip"
        for tag, files in [("b8", [f"llama-server{EXE}", f"rpc-server{EXE}"]), ("b9", [f"llama-server{EXE}"])]:
            n = name.replace("b8", tag)
            dst = b.archive_path(tag, n)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(self._archive("t-" + n, files).read_bytes())
        b.install("b8", [{"name": name, "size": 0}], offline=True)
        self.assertTrue(b.worker_program("b8").endswith(f"rpc-server{EXE}"))
        with self.assertRaises(installer.InstallError):
            b.install("b9", [{"name": name.replace("b8", "b9"), "size": 0}], offline=True)
        self.assertFalse(b.installed("b9"))

    def test_offline_without_archive(self):
        b = installer.Builds(self.tmp / "data")
        with self.assertRaises(installer.NoInternet):
            b.install("b7", [{"name": "llama-b7-bin-win-cpu-x64.zip", "size": 5}], offline=True)

    def test_bad_names(self):
        b = installer.Builds(self.tmp / "data")
        with self.assertRaises(installer.InstallError):
            b.archive_path("b7", "..\\x.zip")
        with self.assertRaises(installer.InstallError):
            b.build_dir("../b7")


class Procs(unittest.TestCase):
    def test_output_and_stop(self):
        p = ManagedProcess(
            [sys.executable, "-u", "-c", "import time;print('hello from child');time.sleep(60)"]
        )
        p.start()
        deadline = time.time() + 10
        while not p.tail() and time.time() < deadline:
            time.sleep(0.05)
        self.assertIn("hello from child", p.tail())
        self.assertTrue(p.running)
        p.stop()
        self.assertFalse(p.running)

    @unittest.skipUnless(sys.platform.startswith("win"), "Windows job objects")
    def test_child_dies_when_the_app_is_killed(self):
        """Closing LlamaLink without Stop must not leave a worker holding the GPU."""
        import subprocess

        parent_code = (
            "import sys,time\n"
            "from llamalink.procs import ManagedProcess\n"
            "p=ManagedProcess([sys.executable,'-c','import time;time.sleep(120)'])\n"
            "p.start()\nprint(p._proc.pid,flush=True)\ntime.sleep(120)\n"
        )
        root = str(Path(__file__).resolve().parent.parent)
        parent = subprocess.Popen([sys.executable, "-c", parent_code], cwd=root,
                                  stdout=subprocess.PIPE, text=True)
        child_pid = int(parent.stdout.readline())

        def alive(pid):
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                 capture_output=True, text=True).stdout
            return str(pid) in out

        self.assertTrue(alive(child_pid))
        parent.kill()  # like closing the window or ending it in Task Manager
        parent.wait(10)
        deadline = time.time() + 10
        while alive(child_pid) and time.time() < deadline:
            time.sleep(0.2)
        self.assertFalse(alive(child_pid), "child was left running")

    def test_exit_code(self):
        p = ManagedProcess([sys.executable, "-c", "import sys;sys.exit(3)"])
        p.start()
        deadline = time.time() + 10
        while p.running and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(p.exit_code, 3)


class Discovery(unittest.TestCase):
    def test_announce_heard_on_loopback(self):
        port = free_port(socket.SOCK_DGRAM)
        heard = []
        listener = discovery.Listener(port, lambda payload, ip: heard.append((payload, ip)))
        listener.start()
        ann = discovery.Announcer(lambda: {"id": "abc", "name": "pc", "port": 1}, port, lan=False)
        try:
            deadline = time.time() + 5
            while not heard and time.time() < deadline:
                ann.send_once()
                time.sleep(0.1)
        finally:
            listener.stop()
        self.assertTrue(heard)
        self.assertEqual(heard[0][0]["id"], "abc")
        self.assertEqual(heard[0][1], "127.0.0.1")

    def test_junk_is_ignored(self):
        port = free_port(socket.SOCK_DGRAM)
        heard = []
        listener = discovery.Listener(port, lambda payload, ip: heard.append(payload))
        listener.start()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for junk in [b"not json", b'{"app":"other","id":"x"}', b"[1,2]"]:
            s.sendto(junk, ("127.0.0.1", port))
        time.sleep(0.8)
        listener.stop()
        self.assertEqual(heard, [])


class Models(unittest.TestCase):
    def test_scan(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "a" / "b").mkdir(parents=True)
        (tmp / "a" / "Big-Q4_K_M.gguf").write_bytes(b"x" * 10)
        (tmp / "a" / "mmproj-Big-f16.gguf").write_bytes(b"x")
        (tmp / "a" / "b" / "Split-00001-of-00002.gguf").write_bytes(b"x" * 4)
        (tmp / "a" / "b" / "Split-00002-of-00002.gguf").write_bytes(b"x" * 6)
        (tmp / "a" / "notes.txt").write_text("hi")
        found = models.scan([str(tmp)])
        self.assertEqual([m["name"] for m in found], ["Big-Q4_K_M.gguf", "Split-00001-of-00002.gguf"])
        self.assertEqual(found[1]["size_gb"], round(10 / 1e9, 3))
        self.assertEqual(models.scan([str(tmp / "missing")]), [])


if __name__ == "__main__":
    unittest.main()
