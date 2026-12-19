"""Run a llama.cpp program in the background and keep the end of its output."""

import collections
import os
import subprocess
import sys
import threading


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
