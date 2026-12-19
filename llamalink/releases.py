"""Which llama.cpp build to use and which files of it a given PC needs."""

import json
import re
import time
import urllib.request

REPO = "ggml-org/llama.cpp"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
API = f"https://api.github.com/repos/{REPO}/releases?per_page=8"
TAG_RE = re.compile(r"^b\d+$")
NAME_RE = re.compile(r"^[\w.\-]+$")

# Lowest NVIDIA driver that can run a build made with each CUDA line.
# (major, minor) -> driver. The closest entry at or below the build's version is used.
CUDA_MIN_DRIVER = {(12, 0): 527.0, (12, 4): 551.0, (12, 8): 570.0, (13, 0): 580.0}

_cache = {"at": 0.0, "data": None}


class NoBuild(Exception):
    pass


def asset_url(tag: str, name: str) -> str:
    if not TAG_RE.match(tag) or not NAME_RE.match(name):
        raise ValueError("bad build tag or file name")
    return f"{DOWNLOAD_PREFIX}{tag}/{name}"


def list_releases(max_age: float = 600.0) -> list[dict]:
    """Recent releases as [{tag, published, assets: [{name, size}]}], newest first."""
    if _cache["data"] is not None and time.time() - _cache["at"] < max_age:
        return _cache["data"]
    req = urllib.request.Request(
        API, headers={"User-Agent": "llamalink", "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = json.load(r)
    data = [
        {
            "tag": rel["tag_name"],
            "published": rel.get("published_at", ""),
            "assets": [{"name": a["name"], "size": a["size"]} for a in rel.get("assets", [])],
        }
        for rel in raw
        if TAG_RE.match(rel.get("tag_name", ""))
    ]
    _cache.update(at=time.time(), data=data)
    return data


def get_release(tag: str) -> dict:
    """One release by tag, for builds too old to be in the recent list."""
    if not TAG_RE.match(tag):
        raise ValueError("bad build tag")
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/releases/tags/{tag}",
        headers={"User-Agent": "llamalink", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        rel = json.load(r)
    return {
        "tag": rel["tag_name"],
        "published": rel.get("published_at", ""),
        "assets": [{"name": a["name"], "size": a["size"]} for a in rel.get("assets", [])],
    }


def _min_driver(version: tuple[int, int]) -> float:
    best = None
    for known, driver in sorted(CUDA_MIN_DRIVER.items()):
        if known <= version:
            best = driver
    return best if best is not None else 0.0


def _driver_number(text) -> float:
    m = re.match(r"(\d+)(?:\.(\d+))?", str(text or ""))
    return float(f"{m.group(1)}.{m.group(2) or 0}") if m else 0.0


def _cuda_choices(names, tag, osname, arch):
    """[(version tuple, main file, runtime file or None)] for this OS, newest first."""
    if osname == "windows":
        main = re.compile(rf"^llama-{tag}-bin-win-cuda-(\d+)\.(\d+)-{arch}\.zip$")
        runtime = "cudart-llama-bin-win-cuda-{v}-{arch}.zip"
    else:
        main = re.compile(rf"^llama-{tag}-bin-ubuntu-cuda-(\d+)\.(\d+)-{arch}\.tar\.gz$")
        runtime = "cudart-llama-{tag}-bin-ubuntu-cuda-{v}-{arch}.tar.gz"
    out = []
    for n in names:
        m = main.match(n)
        if m:
            ver = (int(m.group(1)), int(m.group(2)))
            rt = runtime.format(v=f"{ver[0]}.{ver[1]}", arch=arch, tag=tag)
            out.append((ver, n, rt if rt in names else None))
    return sorted(out, reverse=True)


def pick_assets(names, tag: str, info: dict, backend: str = "auto") -> list[str]:
    """The release files this PC needs, or raise NoBuild.

    info: {"os": windows|linux|macos, "arch": x64|arm64,
           "gpu_vendor": nvidia|amd|intel|apple|none, "nvidia_driver": "617.71"}
    backend: auto, cuda, vulkan or cpu.
    """
    names = list(names)
    osname, arch, vendor = info.get("os"), info.get("arch"), info.get("gpu_vendor", "none")

    def need(name):
        if name not in names:
            raise NoBuild(f"build {tag} has no file {name}")
        return [name]

    if osname == "macos":
        return need(f"llama-{tag}-bin-macos-{arch}.tar.gz")
    if osname not in ("windows", "linux"):
        raise NoBuild(f"no llama.cpp build for {osname}")

    if backend == "auto":
        backend = "cuda" if vendor == "nvidia" else "vulkan" if vendor in ("amd", "intel") else "cpu"

    if backend == "cuda":
        driver = _driver_number(info.get("nvidia_driver"))
        for ver, main, runtime in _cuda_choices(names, tag, osname, arch):
            if driver >= _min_driver(ver):
                return [main] + ([runtime] if runtime else [])
        backend = "vulkan"  # driver too old for every CUDA build on offer

    if osname == "windows":
        return need(f"llama-{tag}-bin-win-{backend}-{arch}.zip")
    if backend == "vulkan":
        return need(f"llama-{tag}-bin-ubuntu-vulkan-{arch}.tar.gz")
    return need(f"llama-{tag}-bin-ubuntu-{arch}.tar.gz")


def choose_release(releases, info: dict, backend: str = "auto", pinned: str = "") -> dict:
    """Newest release that has this PC's files. A release still uploading is skipped."""
    for rel in releases:
        if pinned and rel["tag"] != pinned:
            continue
        try:
            pick_assets([a["name"] for a in rel["assets"]], rel["tag"], info, backend)
        except NoBuild:
            continue
        return rel
    raise NoBuild(
        f"no llama.cpp build found for this PC" + (f" with tag {pinned}" if pinned else "")
    )
