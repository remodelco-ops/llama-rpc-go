"""Settings kept between runs, in <data dir>/config.json."""

import json
import os
import secrets
import threading
from pathlib import Path

DEFAULTS = {
    "node_id": "",
    "role": "",  # "", "helper" or "host"
    "pairing_code": "",
    "helpers": {},  # id -> {"name", "key" (hex), "addresses": [..], "port"}
    "model_folders": [],
    "last_model": {},
    "share": False,
    "server": {},  # see commands.DEFAULT_SETTINGS
    "pinned_tag": "",
    "backend": "auto",
    "api_key": "",
}


class Config:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "config.json"
        self._lock = threading.RLock()
        self.data = dict(DEFAULTS)
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text("utf-8")))
            except (OSError, ValueError):
                pass
        if not self.data["node_id"]:
            self.data["node_id"] = secrets.token_hex(8)
            self.save()

    def __getitem__(self, key):
        return self.data[key]

    def set(self, **changes):
        with self._lock:
            self.data.update(changes)
            self.save()

    def save(self):
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), "utf-8")
            os.replace(tmp, self.path)
