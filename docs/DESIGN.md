# LlamaLink design

Written 2026-12-18. Working name; rename freely.

## What it is for

llama.cpp can spread one model across several PCs (its RPC mode), so a model
too big for any single machine can still run. Setting it up by hand means
matching llama.cpp versions on every PC, starting a worker on each one with
the right address, and writing a long server command on the main PC.

LlamaLink does that with buttons. You run the same small app on every PC,
click "Join as helper" on the helpers and "Be the host" on the main PC, pick a
model, and click Synchronize. It ends with one OpenAI-style address that chat
apps and coding tools can use.

It is meant to be shared with the local-AI community, so it has to work for
someone who has never used a command line.

## Goals

- One app, the same on every PC. No Docker, no build step, nothing to install
  besides the app.
- Windows first. Linux and macOS should work from the same code.
- Helpers appear by themselves on the host's screen, including over a direct
  USB-C (Thunderbolt / USB4) cable between two PCs.
- Synchronize makes every PC run the same llama.cpp build, starts the workers,
  starts the server, and proves it works with a test prompt.
- Shows the address, with copy-and-paste settings for common apps.
- Reuses models already on disk (LM Studio's folder, the Hugging Face cache)
  and accepts a Hugging Face repo name such as an Unsloth GGUF repo.

## Not in this version

- Starting helpers automatically when Windows boots.
- Choosing by hand how much of the model goes on each GPU. llama.cpp splits in
  proportion to free memory; an "extra options" box covers the rest.
- Use over the internet. This is for a home or office network only.
- Joining LM Studio to the cluster. LM Studio has its own engine with no RPC
  option, so it cannot be a member.

## What would make it a failure

- It exposes a PC to strangers. The llama.cpp worker has no password and no
  encryption, and its own docs say never to run it on an open network.
- It needs a terminal to finish setup.
- It claims a speed-up. RPC buys capacity. A model that fits on one PC runs
  faster on that PC alone.

## Facts checked on 2026-12-18 (llama.cpp build b13468)

- The worker program is now called `ggml-rpc-server` (older builds:
  `rpc-server`). Options: `-H` address, `-p` port (default 50052), `-c` keep a
  local copy of the model pieces so later loads are quick, `-d` devices.
- The server takes `--rpc host:port,host:port`. Its default port is no longer
  8080, so LlamaLink always passes `--port`.
- Every official release zip (Windows CPU, CUDA, Vulkan, and so on) contains
  both `llama-server` and `ggml-rpc-server`. The CUDA runtime DLLs come in a
  separate `cudart-...` zip.
- All releases are tagged `bNNNNN` and marked pre-release, so "latest release"
  on GitHub does not point at them. LlamaLink reads the release list instead.
- RDMA over Thunderbolt exists only for Linux RoCE cards and Thunderbolt 5
  Macs. On Windows a USB-C link is ordinary networking over the cable.

## Approaches considered

1. **A wrapper script per PC** (PowerShell and bash). Smallest, but two code
   bases, no screen to click, and no way for the host to see the helpers.
   Fails the "no terminal" goal.
2. **Build on GPUStack or LocalAI.** Both already do multi-PC llama.cpp. Both
   are large platforms with their own install story (Docker or a Python
   service), which is the complexity this tool exists to remove.
3. **One small app with a web page for its screen (chosen).** Each PC runs the
   same program; it serves a local page in the browser. The host finds the
   helpers and drives them over the network. This is the only one that gives
   the click-through flow.

Language: Python, standard library only. It runs from source on any PC with
Python and can be frozen into a single `.exe` for people without it (a GitHub
Actions job builds those). Go would give a smaller exe, but Python is what is
installed here and it keeps the code readable for contributors. This is the
builder's call, not something Dmitriy decided.

## How it works

```
 Helper PC                         Host PC
 ---------                         -------
 LlamaLink (helper)   <---------   LlamaLink (host)   <-- browser on host
   ggml-rpc-server    <---------     llama-server     <-- chat apps (address)
```

**Screens.** The app opens `http://127.0.0.1:8765` in the browser. The page
talks only to its own PC. That local page API accepts connections from the
same machine only, checks the Host header, and needs a token baked into the
page, so another website cannot drive it.

**Finding helpers.** A helper announces itself about once a second with a
small broadcast on every network it is attached to. The host listens and lists
what it hears. A direct USB-C cable shows up as its own little network with
self-assigned 169.254.x.x addresses, and the broadcast goes out on it like any
other. If broadcasts are blocked, the host can add a helper by typing its
address.

**Pairing.** A helper shows an 8-character code. The host asks for it once per
helper. Every command the host sends is signed with that code (HMAC-SHA256
over the request, a timestamp, and a one-use number), so the code never
travels in the clear and a recorded command cannot be replayed. The helper's
command port answers only private addresses (10.x, 172.16-31.x, 192.168.x,
169.254.x, and the IPv6 equivalents).

**Best link.** When a helper is reachable at more than one address (Wi-Fi and
a USB-C cable, say), the host pushes a short burst of data down each and keeps
the fastest. The measured rate is shown next to the helper.

**Synchronize.** On the host:

1. Decide the llama.cpp build: the newest release, unless one is pinned.
2. Install it on the host if missing. Which file to fetch depends on the PC:
   Windows or Linux with an NVIDIA card gets a CUDA build chosen by driver
   version, other GPUs get Vulkan, no GPU gets the CPU build, Apple silicon
   gets the macOS build.
3. Tell every linked helper to install the same build. A helper with no
   internet (cable-only) says so, and the host downloads the right file for it
   and sends it across.
4. Tell every helper to start its worker, bound to the address on the chosen
   link, with the local cache on.
5. Start `llama-server` on the host with the model, the list of workers, and
   all layers offloaded. Wait until it reports healthy.
6. Send a short test prompt and show the reply and tokens per second.

Each step shows as a line with a tick, a spinner, or the error and the last
lines of the log.

**The address.** By default the server listens on this PC only. A switch
"share on my network" makes it listen on all addresses and adds an API key.
The page shows the address, the key, and ready-made settings for Open WebUI,
Continue, the OpenAI Python library, and curl.

**Models.** The host lists `.gguf` files found in LM Studio's models folder,
the Hugging Face cache, llama.cpp's cache, and any folder the user adds. It
also takes a Hugging Face repo name (for example `unsloth/...-GGUF:Q4_K_M`)
and lets llama-server download it.

## Left to the builder

File layout, exact wording on screen, port numbers (8765 page, 8766 helper
commands and announcements, 50052 worker, 8080 server), log sizes, and how the
single-file exe is packaged.
