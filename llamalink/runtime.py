"""Everything that touches the real world: downloads, programs, hardware.

Tests replace this with a fake so they need no downloads and no GPU.
"""

import threading
import time
from pathlib import Path

from . import installer, releases, sysinfo


class Runtime:
    def __init__(self, data_dir: Path, backend: str = "auto"):
        self.data_dir = Path(data_dir)
        self.builds = installer.Builds(self.data_dir)
        self.backend = backend
        self._info = None
        self._info_at = 0.0
        self._lock = threading.Lock()

    def sysinfo(self, max_age: float = 5.0) -> dict:
        with self._lock:
            if self._info is None or time.time() - self._info_at > max_age:
                self._info = sysinfo.detect()
                self._info_at = time.time()
            return dict(self._info)

    def releases(self) -> list[dict]:
        return releases.list_releases()

    def release(self, tag: str) -> dict:
        return releases.get_release(tag)

    def pick(self, tag: str, assets: list[dict]) -> list[dict]:
        """The subset of a release's files this PC needs."""
        names = releases.pick_assets([a["name"] for a in assets], tag, self.sysinfo(60), self.backend)
        by_name = {a["name"]: a for a in assets}
        return [by_name[n] for n in names]

    def installed(self, tag: str) -> bool:
        return self.builds.installed(tag)

    def installed_tags(self) -> list[str]:
        return self.builds.installed_tags()

    def missing_archives(self, tag: str, assets: list[dict]) -> list[str]:
        return self.builds.missing_archives(tag, assets)

    def archive_path(self, tag: str, name: str) -> Path:
        return self.builds.archive_path(tag, name)

    def fetch_archive(self, tag: str, asset: dict, progress=None) -> Path:
        """Download one release file into the local store (used to feed offline helpers)."""
        path = self.builds.archive_path(tag, asset["name"])
        return installer.download(
            releases.asset_url(tag, asset["name"]), path, progress, asset.get("size", 0)
        )

    def install(self, tag: str, assets: list[dict], progress=None, offline: bool = False) -> None:
        self.builds.install(tag, assets, progress, offline)

    def worker_prefix(self, tag: str) -> list[str]:
        return [self.builds.worker_program(tag)]

    def server_prefix(self, tag: str) -> list[str]:
        return [self.builds.program(tag, "llama-server")]

    def env(self, tag: str) -> dict:
        return self.builds.library_env(tag)
