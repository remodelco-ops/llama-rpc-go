"""What this PC is: operating system, processor type and graphics cards."""

import platform
import socket
import subprocess
import sys


def _run(argv, timeout=8) -> str:
    try:
        flags = 0x08000000 if sys.platform.startswith("win") else 0  # no console window
        return subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, creationflags=flags
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _nvidia() -> tuple[list[dict], str]:
    out = _run(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,memory.free,driver_version",
            "--format=csv,noheader,nounits",
        ]
    )
    gpus, driver = [], ""
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        try:
            gpus.append({"name": parts[0], "total_mb": int(parts[1]), "free_mb": int(parts[2])})
        except ValueError:
            continue
        driver = parts[3]
    return gpus, driver


def _other_gpu_names() -> list[str]:
    if sys.platform.startswith("win"):
        out = _run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_VideoController).Name",
            ],
            timeout=15,
        )
        return [l.strip() for l in out.splitlines() if l.strip()]
    if sys.platform == "darwin":
        return []
    out = _run(["lspci"])
    return [l.split(":", 2)[-1].strip() for l in out.splitlines() if "VGA" in l or "3D" in l]


def vendor_from_names(names: list[str]) -> str:
    text = " ".join(names).lower()
    if "nvidia" in text or "geforce" in text or "rtx" in text:
        return "nvidia"
    if "radeon" in text or "amd" in text:
        return "amd"
    if "arc" in text and "intel" in text:
        return "intel"
    return "none"


def ram_mb() -> tuple[int, int]:
    """(total, free) system memory in MiB, or (0, 0) if it cannot be read."""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong)
                    for name in ("total", "avail", "page_total", "page_avail",
                                 "virt_total", "virt_avail", "ext")
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(MemoryStatus)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return 0, 0
            return status.total >> 20, status.avail >> 20
        if sys.platform == "darwin":
            total = int(_run(["sysctl", "-n", "hw.memsize"]).strip() or 0) >> 20
            return total, total
        fields = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, rest = line.partition(":")
                fields[key] = int(rest.split()[0]) >> 10
        return fields.get("MemTotal", 0), fields.get("MemAvailable", 0)
    except (OSError, ValueError, AttributeError):
        return 0, 0


def detect() -> dict:
    osname = (
        "windows"
        if sys.platform.startswith("win")
        else "macos"
        if sys.platform == "darwin"
        else "linux"
    )
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    gpus, driver = _nvidia()
    if gpus:
        vendor = "nvidia"
    elif osname == "macos":
        vendor = "apple" if arch == "arm64" else "none"
    else:
        names = _other_gpu_names()
        vendor = vendor_from_names(names)
        if vendor == "nvidia":  # card present but nvidia-smi is not working
            vendor = "none"
        gpus = [{"name": n, "total_mb": 0, "free_mb": 0} for n in names] if vendor != "none" else []
    ram_total, ram_free = ram_mb()
    return {
        "ram_total_mb": ram_total,
        "ram_free_mb": ram_free,
        "hostname": socket.gethostname(),
        "os": osname,
        "arch": arch,
        "gpu_vendor": vendor,
        "nvidia_driver": driver,
        "gpus": gpus,
    }
