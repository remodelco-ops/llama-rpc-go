"""Run a llama.cpp program in the background and keep the end of its output."""

import collections
import os
import subprocess
import sys
import threading


_job = None


def _tie_to_this_process(proc) -> None:
    """Windows: make the child die when LlamaLink dies, however it dies.

    Without this, closing the LlamaLink window leaves llama-server or the RPC
    worker running and holding GPU memory. A job object with kill-on-close is
    closed by Windows when our process ends, which ends everything in it.
    """
    global _job
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

        if _job is None:

            class Basic(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class Extended(ctypes.Structure):
                _fields_ = [
                    ("Basic", Basic),
                    ("IoInfo", ctypes.c_ulonglong * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            job = k32.CreateJobObjectW(None, None)
            if not job:
                return
            info = Extended()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                return
            _job = job
        k32.AssignProcessToJobObject(_job, wintypes.HANDLE(int(proc._handle)))
    except Exception:
        pass  # the child still runs; it just is not tied to us


class ManagedProcess:
    def __init__(self, argv: list[str], env: dict | None = None, keep_lines: int = 400):
        self.argv = list(argv)
        self.env = env or {}
        self._lines = collections.deque(maxlen=keep_lines)
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            self._lines.clear()
            env = dict(os.environ)
            env.update(self.env)
            flags = 0x08000000 if sys.platform.startswith("win") else 0  # no console window
            self._proc = subprocess.Popen(
                self.argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=env,
                cwd=os.path.dirname(self.argv[0]) or None,
                creationflags=flags,
            )
            _tie_to_this_process(self._proc)
            threading.Thread(target=self._pump, args=(self._proc,), daemon=True).start()

    def _pump(self, proc) -> None:
        for raw in iter(proc.stdout.readline, b""):
            self._lines.append(raw.decode("utf-8", "replace").rstrip())
        proc.stdout.close()

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def exit_code(self):
        return None if self._proc is None else self._proc.poll()

    def tail(self, n: int = 40) -> list[str]:
        return list(self._lines)[-n:]

    def stop(self, timeout: float = 8.0) -> None:
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                return
            proc.terminate()
            try:
                proc.wait(timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
