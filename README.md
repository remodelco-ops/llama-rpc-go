# LlamaLink

**Point-and-click llama.cpp RPC.** Link two or more PCs so their graphics
cards work as one, load a model too big for any single machine, and get one
OpenAI-compatible address for your apps.

![The LlamaLink host page](docs/screenshot.png)

llama.cpp can already split a model across machines (its RPC mode). Doing it
by hand means installing the exact same llama.cpp build on every PC, starting
a worker on each with the right address and port, and writing a long
`llama-server` command with the right `--rpc` list and memory options.
LlamaLink does all of that from a web page:

1. Start LlamaLink on each PC.
2. Type an 8-character code to link them.
3. Pick a model and click **Synchronize**.

It downloads matching official llama.cpp builds, starts the workers, loads the
model across every card, sends a test prompt, and shows the address to paste
into your chat app.

**New to this?** The [step-by-step walkthrough](docs/WALKTHROUGH.md) starts
from installing Python and assumes no command-line knowledge.

## Why bother

Big models rarely fit on one card. When they don't, most local apps push the
overflow into system memory or onto disk and replies slow to a crawl. A second
PC's graphics card, joined by a network or a USB4/Thunderbolt cable, takes
that overflow instead.

One data point from the author's setup (two Windows PCs with NVIDIA cards,
joined by a USB4 cable, running a 335 GB quant of DeepSeek V4.1 Flash): about
**32 tokens per second** through LlamaLink, against about 13 in Unsloth Studio.
That is one person's measurement, not a controlled benchmark, and your numbers
will depend on your cards, link and model.

## Status

Early, and shared so others can try it.

- **Run by the author:** two Windows 11 PCs with NVIDIA cards over a USB4
  cable, one helper, official CUDA builds of llama.cpp.
- **Not yet run:** Linux, macOS, AMD or Intel cards, more than one helper.
  The code paths exist and the automated tests cover the logic with stand-in
  programs, but nobody has confirmed them on real hardware.

If you try it, please open an issue with what you ran it on and what
happened, whether it worked or not.

## What you need

- **Python 3.10 or newer** on every PC. No extra packages.
- The PCs on the same home or office network, or joined by a cable.
- A `.gguf` model file on the host PC, or a Hugging Face repo name.
- For NVIDIA cards, a reasonably current driver.

## Get it

Download `LlamaLink.zip` from the
[latest release](https://github.com/remodelco-ops/llama-rpc-go/releases/latest)
and unzip it on every PC. Or clone the repo:

```
git clone https://github.com/remodelco-ops/llama-rpc-go.git
```

## Use it

On **every** PC, double-click `start.bat` (Windows) or run:

```
python run.py
```

A page opens in your browser.

1. On each helper PC click **Join as helper**. It shows an 8-character code.
2. On the main PC click **Be the host**. The helpers appear by themselves.
   Type each helper's code next to it and click **Link**.
3. Pick a model, adjust settings if you want, and click **Synchronize**.

Synchronize then:

- chooses a llama.cpp build and installs the same one on every PC (CUDA,
  Vulkan, CPU or macOS to suit each machine);
- measures every route to each helper and uses the fastest;
- starts a worker on each helper;
- starts `llama-server` on the host with the helpers attached;
- sends a test prompt and shows the speed.

When it finishes you get an address such as `http://127.0.0.1:8080/v1`, with
ready-made settings for Open WebUI, Continue, the OpenAI Python package and
curl. Paste it into any app that accepts an OpenAI-compatible address.

Windows will ask once whether Python may use the network. Allow it on private
networks.

## Settings

Every setting on the host page shows the `llama-server` option it controls,
with a one-line note on what it does. A **Command** box shows the full command
line your settings produce, and updates as you change them. Changes apply the
next time you click Synchronize, because llama.cpp fixes most of them when the
model loads.

| Setting | Option |
|---|---|
| Context size | `-c` |
| Chats at the same time | `-np` |
| Context memory precision (KV cache type) | `-ctk`, `-ctv` |
| Let other devices use the address | `--host 0.0.0.0`, `--api-key` |
| Layers on graphics cards | `-ngl` |
| Memory to leave free per card | `-fitt` |
| Share of the model per device | `-ts` |
| MoE experts kept in system memory | `-cmoe`, `-ncmoe` |
| Card cache for those experts | `--moe-cache-mib` |
| How the file is loaded | `-lm` |
| Processor threads | `-t` |
| Batch size, physical batch | `-b`, `-ub` |
| Flash attention | `-fa` |
| Speculative decoding (MTP, DSpark, DFlash, n-gram) | `--spec-type`, `--spec-draft-n-max`, `-md` |
| Thinking | `-rea` |
| Temperature, top-p, top-k, repeat penalty, longest reply | `--temp`, `--top-p`, `--top-k`, `--repeat-penalty`, `-n` |
| Anything else | typed as is |

Two things worth knowing:

- **Context size.** Left on Automatic, llama.cpp gives the model whatever
  memory is left after loading, which can be as little as 4,096 tokens. Chat
  apps often send long instructions of their own, so pick a size if replies
  fail or cut off. After loading, the page shows the context actually in use.
- **Some options depend on the model or the build.** Compact context memory
  needs a model whose attention head size divides by 32, MTP needs a model
  with MTP heads, and the MoE cache needs a graphics-card build. When one does
  not apply, the server stops and the step shows llama.cpp's own error.

## What to expect

- **It is for models that do not fit on one PC.** A model that fits entirely
  on one PC's cards runs fastest on that PC alone, because the network adds a
  hop to every token. The gain comes when the alternative is system memory or
  disk.
- **The first load is slow.** The host sends each helper its share of the
  model over the link. Helpers keep a copy, so later loads are quicker.
- **Faster links help.** If a helper is reachable two ways (Wi-Fi and a cable,
  say), LlamaLink measures both and uses the faster one.
- **Models bigger than all your memory may still load.** llama.cpp can leave
  very large lookup tables on disk. LlamaLink warns and lets llama.cpp decide.

### USB-C / Thunderbolt cable between two PCs

A USB4 or Thunderbolt cable between two PCs works as a private network link.
Both ports must be Thunderbolt or USB4 (a plain USB-C port will not do it),
and the cable must be a Thunderbolt/USB4 one. Each PC gives itself a
`169.254.x.x` address on that link and LlamaLink announces itself over it like
any other network. A cable joins two PCs; for more, use more ports or a
network switch. A helper that only has the cable and no internet is fine: the
host downloads llama.cpp for it and sends it across.

### LM Studio, Ollama, Unsloth Studio

- **They cannot join the cluster themselves.** LM Studio and Ollama run their
  own copies of llama.cpp without the RPC option. Unsloth Studio runs a
  modified copy: tested on 2026-12-18 with its build 13171, it either rejects
  a helper on a different build (`RPC server version mismatch`) or, against a
  matching official build, connects, loads and then produces nonsense.
- **You can reuse their model files.** LlamaLink lists LM Studio's models
  folder and the Hugging Face cache (where Unsloth Studio keeps downloads)
  automatically. Load the model with Synchronize and point your chat app at
  LlamaLink's address.
- **Hugging Face repos work directly.** Under "Download from Hugging Face",
  type a repo such as `unsloth/<model>-GGUF:Q4_K_M`.
- **Your own llama-server** from an official release can use the helpers: see
  "Use the helpers from my own llama-server" at the bottom of Settings. The
  build number must match on every PC.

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

## How it works

Each PC runs the same small Python program (standard library only). It serves
the page on `127.0.0.1:8765`. Helpers announce themselves on the local network
and accept signed commands from the host on port 8766: install this build,
start a worker on this address, stop. The host picks one llama.cpp release,
has every PC install it from the official release files, starts
`ggml-rpc-server` on each helper (port 50052) and `llama-server` locally with
`--rpc` pointing at them. From there it is plain llama.cpp.
[docs/DESIGN.md](docs/DESIGN.md) has the details.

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
- **The server stopped while loading.** Open "Server log" under the steps; it
  starts with the exact command that was run. The usual cause is not enough
  memory across all PCs for the model plus context. Try a smaller context
  size, compact context memory, or a smaller version of the model.
- **Replies fail or stop at once in a chat app.** Check "Context in use" on
  the Connect card. If it says 4,096, set a context size and synchronize
  again.
- **A setting seems to do nothing.** Settings apply on the next Synchronize.
  The page shows a note when the loaded model is behind what is on screen.
- **Stopping.** Click Stop, or just close LlamaLink: on Windows the llama.cpp
  programs it started close with it. On Linux and macOS, if LlamaLink is
  killed instead of closed, end `llama-server` or `ggml-rpc-server` yourself.
- **Cannot delete the folder.** Something is still running from it, usually
  Python. End it in Task Manager first.

## Develop

```
python -m unittest discover -s tests
```

The tests use stand-in programs, so they need no downloads and no graphics
card.

## Licence

MIT. llama.cpp is a separate project under its own MIT licence; LlamaLink
downloads its official builds and does not include them.
