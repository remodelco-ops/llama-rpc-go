"""The exact llama.cpp command lines LlamaLink runs."""

import shlex


def worker_argv(program: str, bind: str, port: int, cache: bool = True) -> list[str]:
    argv = [program, "-H", bind, "-p", str(port)]
    if cache:
        argv.append("-c")
    return argv


KV_TYPES = ("", "q8_0", "q4_0")
ON_OFF = ("", "on", "off")
SPEC_TYPES = ("", "draft-mtp", "draft-dspark", "draft-dflash", "ngram-mod")
LOAD_MODES = ("", "mmap", "mlock", "mmap+mlock", "none", "dio")

DEFAULT_SETTINGS = {
    "ctx": 0,            # tokens; 0 = let llama.cpp choose
    "parallel": 0,       # chats at once; 0 = auto
    "kv": "",            # KV cache precision: "" (full), q8_0, q4_0
    "gpu_layers": "",    # "" (fit automatically), "all", or a number
    "reserve_mb": 0,     # memory to leave free on each GPU; 0 = llama.cpp default
    "reasoning": "",     # "" (auto), on, off
    "flash": "",         # flash attention: "" (auto), on, off
    "spec": "",          # speculative decoding: "" (off), draft-mtp, ngram-mod
    "spec_n": 0,         # tokens drafted per step; 0 = llama.cpp default
    "spec_model": "",    # drafter file for the draft-* types, when the model does not find its own
    "threads": 0,        # CPU threads; 0 = auto
    "batch": 0,          # logical batch size; 0 = default (2048)
    "ubatch": 0,         # physical batch size; 0 = default (512)
    "cpu_moe": "",       # MoE expert weights kept in system memory: "", "all", or first N layers
    "moe_cache_mb": 0,   # GPU cache for those experts; 0 = default
    "load_mode": "",     # "" (auto), mmap, mlock, mmap+mlock, none, dio
    "tensor_split": "",  # share of the model per device, e.g. "3,1,1"
    "max_tokens": 0,     # default reply limit; 0 = none
    "temp": "",          # default sampling, blank = llama.cpp default
    "top_p": "",
    "top_k": "",
    "repeat_penalty": "",
    "extra": "",         # anything else, passed through as typed
}


def clean_settings(raw: dict | None) -> dict:
    """Settings from the page, with anything unusable replaced by the default."""
    raw = raw or {}
    out = dict(DEFAULT_SETTINGS)

    def whole(key, top):
        try:
            out[key] = min(max(int(float(raw.get(key) or 0)), 0), top)
        except (TypeError, ValueError):
            pass

    def number(key, low, high):
        text = str(raw.get(key, "") or "").strip()
        if not text:
            return
        try:
            value = float(text)
        except ValueError:
            return
        if low <= value <= high:
            out[key] = f"{value:g}"

    whole("ctx", 4_000_000)
    whole("parallel", 64)
    whole("reserve_mb", 200_000)
    whole("max_tokens", 1_000_000)
    whole("spec_n", 64)
    whole("threads", 1024)
    whole("batch", 65536)
    whole("ubatch", 65536)
    whole("moe_cache_mb", 1_000_000)
    if raw.get("load_mode") in LOAD_MODES:
        out["load_mode"] = raw["load_mode"]
    moe = str(raw.get("cpu_moe", "") or "").strip().lower()
    if moe == "all" or moe.isdigit():
        out["cpu_moe"] = moe
    split = str(raw.get("tensor_split", "") or "").replace(" ", "")
    if split and all(part.replace(".", "", 1).isdigit() for part in split.split(",")):
        out["tensor_split"] = split
    if raw.get("flash") in ON_OFF:
        out["flash"] = raw["flash"]
    if raw.get("spec") in SPEC_TYPES:
        out["spec"] = raw["spec"]
    number("temp", 0, 5)
    number("top_p", 0, 1)
    number("top_k", 0, 1000)
    number("repeat_penalty", 0, 5)
    if raw.get("kv") in KV_TYPES:
        out["kv"] = raw["kv"]
    if raw.get("reasoning") in ON_OFF:
        out["reasoning"] = raw["reasoning"]
    layers = str(raw.get("gpu_layers", "") or "").strip().lower()
    if layers == "all" or layers.isdigit():
        out["gpu_layers"] = layers
    out["spec_model"] = str(raw.get("spec_model", "") or "").strip().strip('"')[:1000]
    out["extra"] = str(raw.get("extra", "") or "")[:2000]
    return out


def settings_argv(settings: dict | None) -> list[str]:
    s = clean_settings(settings)
    argv = []
    if s["ctx"]:
        argv += ["-c", str(s["ctx"])]
    if s["parallel"]:
        argv += ["-np", str(s["parallel"])]
    if s["kv"]:
        argv += ["-ctk", s["kv"], "-ctv", s["kv"]]
    # Without -ngl llama.cpp fits the model to the memory actually free on each
    # device (local and remote) and keeps the remainder in system memory. Forcing
    # every layer onto GPUs makes it abort when the model is larger than they are.
    if s["gpu_layers"]:
        argv += ["-ngl", s["gpu_layers"]]
    if s["reserve_mb"]:
        argv += ["-fitt", str(s["reserve_mb"])]
    if s["flash"]:
        argv += ["-fa", s["flash"]]
    if s["spec"]:
        argv += ["--spec-type", s["spec"]]
        if s["spec"].startswith("draft"):
            if s["spec_model"]:
                argv += ["-md", s["spec_model"]]
            if s["spec_n"]:
                argv += ["--spec-draft-n-max", str(s["spec_n"])]
    if s["threads"]:
        argv += ["-t", str(s["threads"])]
    if s["batch"]:
        argv += ["-b", str(s["batch"])]
    if s["ubatch"]:
        argv += ["-ub", str(s["ubatch"])]
    if s["cpu_moe"] == "all":
        argv += ["-cmoe"]
    elif s["cpu_moe"]:
        argv += ["-ncmoe", s["cpu_moe"]]
    if s["moe_cache_mb"]:
        argv += ["--moe-cache-mib", str(s["moe_cache_mb"])]
    if s["load_mode"]:
        argv += ["-lm", s["load_mode"]]
    if s["tensor_split"]:
        argv += ["-ts", s["tensor_split"]]
    if s["reasoning"]:
        argv += ["-rea", s["reasoning"]]
    if s["max_tokens"]:
        argv += ["-n", str(s["max_tokens"])]
    for key, flag in (("temp", "--temp"), ("top_p", "--top-p"), ("top_k", "--top-k"),
                      ("repeat_penalty", "--repeat-penalty")):
        if s[key] != "":
            argv += [flag, s[key]]
    if s["extra"].strip():
        argv += shlex.split(s["extra"], posix=False)
    return argv


def server_argv(
    program: str,
    model: dict,
    workers: list[str],
    port: int,
    share: bool = False,
    api_key: str = "",
    settings: dict | None = None,
) -> list[str]:
    """model is {"path": "..."} for a file or {"hf": "user/repo[:quant]"}."""
    argv = [program]
    if model.get("path"):
        argv += ["-m", model["path"]]
    elif model.get("hf"):
        argv += ["-hf", model["hf"]]
    else:
        raise ValueError("no model chosen")
    if workers:
        argv += ["--rpc", ",".join(workers)]
    argv += ["--host", "0.0.0.0" if share else "127.0.0.1", "--port", str(port)]
    if share and api_key:
        argv += ["--api-key", api_key]
    return argv + settings_argv(settings)
