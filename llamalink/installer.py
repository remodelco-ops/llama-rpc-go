"""Download llama.cpp builds and keep them in one folder per build tag."""

import os
import shutil
import stat
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from . import releases

CHUNK = 1 << 20


class InstallError(Exception):
    pass


class NoInternet(InstallError):
    pass


def download(url: str, dest: Path, progress=None, expected_size: int = 0) -> Path:
    """Fetch url to dest. Only llama.cpp release files are allowed."""
    if not url.startswith(releases.DOWNLOAD_PREFIX):
        raise InstallError("refusing to download from an unknown address")
    dest = Path(dest)
    if dest.exists() and expected_size and dest.stat().st_size == expected_size:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "llamalink"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or expected_size or 0)
            done = 0
            while True:
                block = r.read(CHUNK)
                if not block:
                    break
                f.write(block)
                done += len(block)
                if progress:
                    progress(done, total)
    except OSError as e:  # URLError and timeouts are OSError
        part.unlink(missing_ok=True)
        raise NoInternet(f"could not download {dest.name}: {e}") from e
    os.replace(part, dest)
    return dest


def _inside(root: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def extract(archive: Path, root: Path) -> None:
    """Unpack a .zip or .tar.gz into root, refusing paths that escape it."""
    archive, root = Path(archive), Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():
                if not _inside(root, root / name):
                    raise InstallError(f"unsafe path in {archive.name}: {name}")
            z.extractall(root)
    elif archive.name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive) as t:
            for member in t.getmembers():
                if not _inside(root, root / member.name):
                    raise InstallError(f"unsafe path in {archive.name}: {member.name}")
            t.extractall(root, filter="data")
    else:
        raise InstallError(f"unknown archive type: {archive.name}")


class Builds:
    """builds/<tag>/ holds one unpacked build; downloads/<tag>/ holds the archives."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.builds = self.root / "builds"
        self.downloads = self.root / "downloads"

    def build_dir(self, tag: str) -> Path:
        if not releases.TAG_RE.match(tag):
            raise InstallError("bad build tag")
        return self.builds / tag

    def archive_path(self, tag: str, name: str) -> Path:
        if not releases.TAG_RE.match(tag) or not releases.NAME_RE.match(name):
            raise InstallError("bad build tag or file name")
        return self.downloads / tag / name

    def installed(self, tag: str) -> bool:
        return (self.build_dir(tag) / ".ok").exists()

    def installed_tags(self) -> list[str]:
        if not self.builds.exists():
            return []
        return sorted(
            (p.name for p in self.builds.iterdir() if (p / ".ok").exists()),
            key=lambda t: int(t[1:]),
            reverse=True,
        )

    def missing_archives(self, tag: str, assets: list[dict]) -> list[str]:
        out = []
        for a in assets:
            p = self.archive_path(tag, a["name"])
            if not p.exists() or (a.get("size") and p.stat().st_size != a["size"]):
                out.append(a["name"])
        return out

    def install(self, tag: str, assets: list[dict], progress=None, offline=False) -> None:
        """assets: [{"name", "size"}] already chosen for this PC."""
        if self.installed(tag):
            return
        archives = []
        for i, a in enumerate(assets):
            path = self.archive_path(tag, a["name"])
            have = path.exists() and (not a.get("size") or path.stat().st_size == a["size"])
            if not have:
                if offline:
                    raise NoInternet(f"{a['name']} has not been sent to this PC yet")

                def step(done, total, i=i, name=a["name"]):
                    if progress:
                        progress(f"Downloading {name}", done, total, i, len(assets))

                download(releases.asset_url(tag, a["name"]), path, step, a.get("size", 0))
            archives.append(path)
        target = self.build_dir(tag)
        tmp = target.with_name(target.name + ".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(target, ignore_errors=True)
        for path in archives:
            if progress:
                progress(f"Unpacking {path.name}", 0, 0, 0, 0)
            extract(path, tmp)
        os.replace(tmp, target)
        if not self.program(tag, "llama-server") or not self.worker_program(tag):
            raise InstallError(f"build {tag} is missing llama-server or the RPC worker")
        (target / ".ok").write_text("ok")

    def program(self, tag: str, name: str) -> str:
        """Full path of a program inside a build, or '' when absent."""
        exe = name + (".exe" if sys.platform.startswith("win") else "")
        base = self.build_dir(tag)
        if not base.exists():
            return ""
        for path in sorted(base.rglob(exe), key=lambda p: len(p.parts)):
            if path.is_file():
                if not sys.platform.startswith("win"):
                    path.chmod(path.stat().st_mode | stat.S_IXUSR)
                return str(path)
        return ""

    def worker_program(self, tag: str) -> str:
        return self.program(tag, "ggml-rpc-server") or self.program(tag, "rpc-server")

    def library_env(self, tag: str) -> dict:
        """Extra environment so Linux/macOS builds find their shared libraries."""
        if sys.platform.startswith("win"):
            return {}
        base = self.build_dir(tag)
        dirs = sorted({str(p.parent) for p in base.rglob("*.so*")} | {str(p.parent) for p in base.rglob("*.dylib")})
        if not dirs:
            return {}
        var = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
        old = os.environ.get(var, "")
        return {var: os.pathsep.join(dirs + ([old] if old else []))}
