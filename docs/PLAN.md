# LlamaLink Implementation Plan

**Goal:** One app per PC that turns llama.cpp RPC into Join / Host / Synchronize buttons and ends with an OpenAI-style address.

**Architecture:** Each PC runs `python -m llamalink`. It serves a local page (loopback only) and, as a helper, a signed command port the host drives. The host discovers helpers by UDP broadcast, installs one llama.cpp build everywhere, starts `ggml-rpc-server` on helpers and `llama-server` on itself.

**Tech stack:** Python 3.10+, standard library only. Tests with `unittest`. Single-file HTML/JS page.

**Spec:** `docs/DESIGN.md`

## Global constraints

- No third-party Python packages at runtime.
- Ports: page 8765 (127.0.0.1 only), helper commands 8766 TCP, announcements 8766 UDP, worker 50052, server 8080. All overridable from the command line.
- Helper command port answers private and loopback source addresses only, and every command except `/peer/hello` is signed.
- Downloads come only from `https://github.com/ggml-org/llama.cpp/releases/download/`.
- Build tags match `^b\d+$`; file names match `^[\w.\-]+$`.
- Always pass `--port` to `llama-server` (its default is no longer 8080).
- Data lives in `~/.llamalink` unless `--data-dir` is given.

## Review focus

1. Helper with no internet (cable only): host must fetch and send the files.
2. Clocks that disagree between PCs: signing uses the helper's clock offset from `/peer/hello`.
3. A helper seen on two networks: the fastest measured address wins.
4. Newest release still uploading: skip a release whose files for this PC are missing.
5. Archive with `../` paths: extraction refuses to write outside the build folder.

## Files

| File | Job |
|---|---|
| `llamalink/netinfo.py` | local IPv4 list, `is_private(ip)`, `broadcast_targets(ip)` |
| `llamalink/sysinfo.py` | `detect() -> dict` (os, arch, gpu_vendor, nvidia_driver, gpus, hostname) |
| `llamalink/releases.py` | `list_releases()`, `pick_assets(names, tag, info, backend='auto') -> list[str]`, `choose_release(releases, info, backend)` |
| `llamalink/installer.py` | `download(url, dest, progress)`, `extract(archive, root)`, `Builds(root)` with `.installed(tag)`, `.install(tag, assets, info, ...)`, `.program(tag, name) -> path` |
| `llamalink/signing.py` | `derive_key(code, node_id)`, `sign(key, method, path, body_hash, ts, nonce)`, `Verifier(key).check(...)` |
| `llamalink/procs.py` | `ManagedProcess(argv, env)` with `.start() .stop() .running .tail(n)` |
| `llamalink/discovery.py` | `Announcer(payload, port)`, `Listener(port, on_seen)` |
| `llamalink/models.py` | `scan(folders) -> list[dict]`, `default_folders()` |
| `llamalink/commands.py` | `worker_argv(...)`, `server_argv(...)` |
| `llamalink/clients.py` | `snippets(base_url, api_key) -> list[dict]` |
| `llamalink/config.py` | load/save `config.json` |
| `llamalink/helper.py` | helper role: pairing code, install job, worker process, peer handlers |
| `llamalink/host.py` | host role: helper table, `PeerClient`, link test, `Sync` job, server process |
| `llamalink/node.py` | `Node` tying roles together, `state()` for the page |
| `llamalink/httpd.py` | the two HTTP servers and routing |
| `llamalink/__main__.py` | command line, open browser |
| `llamalink/web/index.html` | the page |

## Tasks

Each task: write the tests, see them fail, implement, see them pass, commit.

1. **Pure pieces** — `netinfo`, `signing`, `releases.pick_assets` / `choose_release`, `commands`, `clients`.
   Tests: private/public addresses incl. 169.254 and 127; broadcast targets for a /24 and for link-local; signature accepts good, rejects tampered body, wrong key, replayed nonce, clock skew over 10 min; asset picks against the real b13468 file list for Windows+NVIDIA (driver 617 → cuda 13.5 + cudart, driver 560 → cuda 12.4), Windows no GPU → cpu, Windows AMD → vulkan, Linux NVIDIA, Linux none, macOS arm64, forced backend; release with missing files is skipped; server command always has `--port`, `--rpc a,b`, api key only when shared.
2. **Installer and processes** — safe extraction (zip and tar.gz), `Builds.program` finds `ggml-rpc-server` or falls back to `rpc-server`, `ManagedProcess` captures output and stops cleanly.
   Tests: zip with `../evil` is refused; program lookup in nested folder; process tail contains printed line; stop ends it.
3. **Discovery and models** — announcer/listener over loopback; model scan finds `.gguf`, skips `mmproj` and non-first split parts.
4. **Helper, host, HTTP** — peer API, page API, sync job.
   Integration test: helper node and host node in one process on free ports, fake `ggml-rpc-server` and `llama-server` (Python scripts injected as launchers), host links with the code, wrong code is refused, Synchronize reaches "ready" and the test prompt returns text; unsigned command is refused; page API refuses a missing token and a foreign Host header; offline helper path uploads the file.
5. **Page** — `index.html`: role choice, helper screen (code, status), host screen (helpers, model, Synchronize, steps, address, app settings).
6. **Real run** — CPU build of llama.cpp and a tiny model, helper and host on this PC, through the real page API. Then README, licence, exe build script, CI.
