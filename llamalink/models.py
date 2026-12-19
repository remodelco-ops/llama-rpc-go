"""Find model files already on this PC."""

import os
import re
from pathlib import Path

SPLIT_RE = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)


def default_folders() -> list[str]:
    home = Path.home()
    candidates = [
        home / ".lmstudio" / "models",
        home / ".cache" / "lm-studio" / "models",
        home / ".cache" / "huggingface" / "hub",
        home / ".cache" / "llama.cpp",
        home / "AppData" / "Local" / "llama.cpp",
        home / "Library" / "Caches" / "llama.cpp",
        home / "models",
    ]
    if os.environ.get("LLAMA_CACHE"):
        candidates.append(Path(os.environ["LLAMA_CACHE"]))
    return [str(p) for p in candidates if p.is_dir()]


def file_size(path: str) -> int:
    """Bytes on disk for a model, counting every part of a split model."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0
    m = SPLIT_RE.search(path)
    if m:
        for i in range(1, int(m.group(2)) + 1):
            part = SPLIT_RE.sub(f"-{i:05d}-of-{m.group(2)}.gguf", path)
            if part != path and os.path.exists(part):
                size += os.path.getsize(part)
    return size


def memory_verdict(size_mb: float, gpu_free_mb: float, ram_total_mb: float) -> tuple[str, str]:
    """('ok' | 'slow' | 'no', plain explanation) for loading a model of this size."""
    gb = lambda mb: f"{mb * (1 << 20) / 1e9:,.0f} GB"  # same units as the model list
    if ram_total_mb and size_mb > gpu_free_mb + ram_total_mb:
        return "no", (
            f"This model is {gb(size_mb)}. The graphics cards on all linked PCs have "
            f"{gb(gpu_free_mb)} free in total and this PC has {gb(ram_total_mb)} of memory. "
            "It only loads if llama.cpp can leave part of it on disk, as it does for models "
            "with a very large lookup table. Trying anyway; expect it to be slow or to fail."
        )
    if size_mb > gpu_free_mb * 0.95:
        return "slow", (
            f"The model is {gb(size_mb)} but the graphics cards have {gb(gpu_free_mb)} free in "
            "total. The rest will run from this PC's memory, which is much slower."
        )
    return "ok", f"The model is {gb(size_mb)}; the graphics cards have {gb(gpu_free_mb)} free."


def scan(folders: list[str], limit: int = 500) -> list[dict]:
    """[{name, path, size_gb, folder}] for every loadable .gguf, largest last."""
    found, seen = [], set()
    for folder in folders:
        for dirpath, _dirs, files in os.walk(folder, followlinks=True):
            for fname in files:
                low = fname.lower()
                if not low.endswith(".gguf") or "mmproj" in low:
                    continue
                m = SPLIT_RE.search(fname)
                if m and m.group(1) != "00001":
                    continue  # llama.cpp loads a split model from its first part
                path = os.path.join(dirpath, fname)
                real = os.path.realpath(path)
                if real in seen:
                    continue
                seen.add(real)
                try:
                    size = os.path.getsize(real)
                    if m:
                        total = int(m.group(2))
                        for i in range(2, total + 1):
                            part = SPLIT_RE.sub(f"-{i:05d}-of-{m.group(2)}.gguf", path)
                            if os.path.exists(part):
                                size += os.path.getsize(part)
                except OSError:
                    continue
                found.append(
                    {
                        "name": fname,
                        "path": path,
                        "size_gb": round(size / 1e9, 3),
                        "folder": folder,
                    }
                )
                if len(found) >= limit:
                    return sorted(found, key=lambda x: x["name"].lower())
    return sorted(found, key=lambda x: x["name"].lower())
