"""Stand-ins for downloads and llama.cpp programs so tests run anywhere."""

import socket
import sys
from pathlib import Path

from llamalink import installer, releases

HERE = Path(__file__).parent
ASSET = "llama-b100-bin-win-cpu-x64.zip"


def free_port(kind=socket.SOCK_STREAM) -> int:
    s = socket.socket(socket.AF_INET, kind)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeRuntime:
    backend = "auto"

    def __init__(self, data_dir, internet=True):
        self.builds = installer.Builds(Path(data_dir))
        self.internet = internet
        self.fetched = []
        self.ram_total_mb = 64000
        self.gpus = [{"name": "Test GPU", "total_mb": 24000, "free_mb": 23000}]

    def sysinfo(self, max_age=0):
        return {
            "hostname": "test-pc",
            "os": "windows",
            "arch": "x64",
            "gpu_vendor": "none",
            "nvidia_driver": "",
            "gpus": self.gpus,
            "ram_total_mb": self.ram_total_mb,
            "ram_free_mb": self.ram_total_mb,
        }

    def releases(self):
        return [{"tag": "b100", "published": "", "assets": [{"name": ASSET, "size": 11}]}]

    def release(self, tag):
        if tag != "b50":
            import urllib.error

            raise urllib.error.HTTPError("u", 404, "Not Found", None, None)
        names = ["llama-b50-bin-win-cpu-x64.zip"] + [f"llama-b50-other-{i}.zip" for i in range(12)]
        return {"tag": "b50", "published": "", "assets": [{"name": n, "size": 11} for n in names]}

    def pick(self, tag, assets):
        names = releases.pick_assets([a["name"] for a in assets], tag, self.sysinfo())
        return [a for a in assets if a["name"] in names]

    def installed(self, tag):
        return self.builds.installed(tag)

    def installed_tags(self):
        return self.builds.installed_tags()

    def missing_archives(self, tag, assets):
        return self.builds.missing_archives(tag, assets)

    def archive_path(self, tag, name):
        return self.builds.archive_path(tag, name)

    def fetch_archive(self, tag, asset, progress=None):
        if not self.internet:
            raise installer.NoInternet("no internet")
        path = self.builds.archive_path(tag, asset["name"])
        if path.exists():  # the real downloader also reuses a complete file
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake-build!")
        self.fetched.append(asset["name"])
        return path

    def install(self, tag, assets, progress=None, offline=False):
        for a in assets:
            if self.builds.missing_archives(tag, [a]):
                if offline or not self.internet:
                    raise installer.NoInternet(f"could not download {a['name']}")
                self.fetch_archive(tag, a)
        d = self.builds.build_dir(tag)
        d.mkdir(parents=True, exist_ok=True)
        (d / ".ok").write_text("ok")

    def worker_prefix(self, tag):
        return [sys.executable, str(HERE / "fake_worker.py")]

    def server_prefix(self, tag):
        return [sys.executable, str(HERE / "fake_server.py")]

    def env(self, tag):
        return {}
