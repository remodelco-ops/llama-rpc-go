# LlamaLink

Link several PCs into one llama.cpp cluster with a few clicks, so a model too
big for any one of them can still run.

llama.cpp can already do this (its RPC mode). Setting it up by hand means
matching llama.cpp versions on every PC, starting a worker on each with the
right address, and writing a long server command. LlamaLink does those steps
for you and ends with one OpenAI-style address your apps can use.

> Status: early. It has been run end to end on one Windows PC acting as both
> host and helper. It has not yet been run across two separate machines or on
> Linux and macOS. Reports welcome.

## What you need

- Python 3.10 or newer on every PC (no extra packages).
- The PCs on the same home or office network, or joined by a cable.
- A `.gguf` model file on the host PC, or a Hugging Face repo name.

## Use it

On **every** PC:

```
git clone <this repo>
cd llama-link
python run.py
```

On Windows you can double-click `start.bat` instead. A page opens in your
browser.

1. On each helper PC click **Join as helper**. It shows an 8-character code.
2. On the main PC click **Be the host**. The helpers appear by themselves.
   Type each helper's code next to it and click **Link**.
3. Pick a model and click **Synchronize**.

Synchronize downloads the same llama.cpp build on every PC (choosing CUDA,
Vulkan, CPU or macOS to suit each one), starts the workers, loads the model
across them, and sends a test prompt. Then it shows the address, for example
`http://127.0.0.1:8080/v1`, with ready-made settings for Open WebUI, Continue,
the OpenAI Python package and curl.

Windows will ask once whether Python may use the network. Allow it on private
networks.

## Settings

The host page has a Settings card. Changes apply the next time you click
Synchronize.

- **Context size.** Left on Automatic, llama.cpp gives the model whatever
  memory is left after loading, which can be as little as 4,096 tokens. Chat
  apps often send long instructions of their own, so pick a size if replies
  fail or cut off. After loading, the page shows the context actually in use.
- **Chats at the same time**, and whether other devices may use the address.
- **More settings:** context memory precision (KV cache type), thinking on or
  off, speculative decoding (MTP or n-gram), flash attention, layers on
  graphics cards, memory to leave free per card, CPU threads, batch sizes,
  MoE experts kept in system memory and their GPU cache, how the file is
  loaded, share of the model per device, default sampling values, and a box
  for any other `llama-server` option.

Every setting shows the `llama-server` option it controls (for example `-b`
for batch size), and the Command box shows the full command line those
settings produce.

Some options depend on the model or the build. Compact context memory needs a
model whose attention head size divides by 32, MTP needs a model with MTP
heads, and the MoE cache needs a GPU build. When one does not apply, the
server stops and the step shows llama.cpp's own error.

## What to expect

- **It adds capacity, not speed.** A model that fits on one PC runs faster on
  that PC alone. Use this for models that do not fit.
- **The first load is slow.** The host sends each helper its share of the
  model over the network. Helpers keep a copy, so later loads are quick.
- **Faster links help.** If a helper is reachable two ways (Wi-Fi and a cable,
  say), LlamaLink measures both and uses the faster one.

### USB-C / Thunderbolt cable between two PCs

A USB4 or Thunderbolt cable between two PCs works as a private network link.
Both ports must be Thunderbolt or USB4 (a plain USB-C port will not do it),
and the cable must be a Thunderbolt/USB4 one. Each PC gives itself a
`169.254.x.x` address on that link and LlamaLink announces itself over it like
any other network. A cable joins two PCs; for more, use more ports or a
network switch. A helper that only has the cable and no internet is fine: the
host downloads llama.cpp for it and sends it across.

### LM Studio, Ollama, Unsloth

- **LM Studio and Ollama cannot join the cluster.** They run their own copy of
  llama.cpp without the RPC option. What you can do is reuse their model
  files: LlamaLink lists LM Studio's models folder automatically.
- **Unsloth Studio cannot use the helpers either.** It runs a modified copy of
  llama.cpp. Adding `--rpc` to it fails in one of two ways (tested 2026-12-18
  with its build 13171): against a helper on a different build it logs
  `RPC server version mismatch` and ignores the helper; against a helper on
  the matching official build it connects and loads, then produces nonsense,
  because its internal operation numbering differs from official llama.cpp.
  Load the model with LlamaLink's Synchronize instead. Models Unsloth Studio
  downloaded are in the Hugging Face cache, which LlamaLink lists.
- **Unsloth** also publishes GGUF model files. Type the repo name under
  "Download from Hugging Face", for example `unsloth/<model>-GGUF:Q4_K_M`.
- **Your own llama-server** from an official release can use the helpers: see
  "Use the helpers from my own llama-server" under the model picker. The
  build number must match on every PC.
- The address is for apps that *use* a model: chat front ends, coding
  assistants, your own scripts.

## Safety

Read this before using it anywhere but your own network.

- llama.cpp's RPC worker has **no password and no encryption**. Its own
  documentation says never to run it on an open network. Anyone who can reach
  a worker's port can use it. LlamaLink binds the worker to one private
  address and nothing else, but it cannot make the protocol safe. Use it only
  on a network where you trust every device.
- LlamaLink's own command port on a helper answers private addresses only, and
  every command must be signed with the pairing code (HMAC-SHA256, with a
  timestamp and a one-use number). The code is never sent over the network.
  This stops other devices from driving your helper. It is not encryption:
  someone watching the network can still see the traffic.
- A helper will only download from
  `github.com/ggml-org/llama.cpp/releases`, and only run the two llama.cpp
  programs from that download.
- The page is served on `127.0.0.1` only and needs a token, so other machines
  and other websites cannot use it.
- "Let other devices on my network use the address" makes the model server
  listen on all addresses and adds an API key.

## Options

```
python run.py --help
```

`--role helper|host` skips the first screen. `--backend cuda|vulkan|cpu`
forces a build type. `--data-dir` moves the folder where builds and settings
are kept (default `~/.llamalink`). Ports: page 8765, helper commands and
announcements 8766, worker 50052, model server 8080.

## Trouble

- **A helper does not appear.** Some routers and guest Wi-Fi networks block
  the announcements. Open "A helper is not showing up" on the host and type
  the address shown at the bottom of the helper's page.
- **"That code does not match."** Codes have no 0, O, 1 or I. If the helper
  made a new code, link again.
- **The server stopped while loading.** Open "Server log" under the steps. The
  usual cause is not enough memory across all PCs for the model plus context.
  Try a smaller model or set a smaller context size under "More options".
- **Stopping.** Click Stop before closing the window. If the app is killed
  instead, `llama-server` or `ggml-rpc-server` may be left running; end them
  in Task Manager.

## Develop

```
python -m unittest discover -s tests
```

The tests use stand-in programs, so they need no downloads and no GPU.
`docs/DESIGN.md` explains how it fits together.

## Licence

MIT. llama.cpp is a separate project under its own MIT licence; LlamaLink
downloads its official builds and does not include them.
