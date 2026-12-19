"""The exact llama.cpp command lines LlamaLink runs."""

import shlex


def worker_argv(program: str, bind: str, port: int, cache: bool = True) -> list[str]:
    argv = [program, "-H", bind, "-p", str(port)]
    if cache:
        argv.append("-c")
    return argv


def server_argv(
    program: str,
    model: dict,
    workers: list[str],
    port: int,
    share: bool = False,
    api_key: str = "",
    ctx: int = 0,
    extra: str = "",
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
    # No -ngl: llama.cpp then fits the model to the memory actually free on each
    # device (local and remote) and keeps the remainder in system memory. Forcing
    # every layer onto GPUs makes it abort when the model is larger than they are.
    argv += ["--host", "0.0.0.0" if share else "127.0.0.1", "--port", str(port)]
    if ctx:
        argv += ["-c", str(int(ctx))]
    if share and api_key:
        argv += ["--api-key", api_key]
    if extra.strip():
        argv += shlex.split(extra, posix=False)
    return argv
