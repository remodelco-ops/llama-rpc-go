# LlamaLink walkthrough for beginners

This takes you from nothing to a chat app talking to a model that is spread
across two PCs. No command-line knowledge needed. Allow 20 to 30 minutes the
first time, most of it waiting for downloads.

## What this does, in plain words

An AI model is a very large file. To run fast it has to sit in the memory of a
graphics card. Big models are larger than one card, so part of the model ends
up in ordinary memory, where it runs many times slower.

If you have a second PC with a graphics card, LlamaLink lets the two PCs share
the model. One PC is the **host**: it holds the model file and is the one your
chat app talks to. The other is a **helper**: it lends its graphics card. You
can have more than one helper.

Under the hood this uses a free program called llama.cpp. LlamaLink downloads
it for you and runs it with the right settings.

## What you need

- Two or more PCs, each with a graphics card. Windows is what has been tested.
- The PCs connected to each other: the same Wi-Fi or router is enough to
  start. A network cable or a USB4/Thunderbolt cable between them is faster.
- A model file ending in `.gguf` on the host PC. If you already use LM Studio
  or Unsloth Studio, the models you downloaded there will show up
  automatically. If you have none, LlamaLink can download one for you (step 6).
- Internet on the host PC. The helper does not need it.

## Step 1: Install Python on every PC

LlamaLink is written in Python, so each PC needs it once.

1. Go to <https://www.python.org/downloads/> and click the yellow
   **Download Python** button.
2. Run the file you downloaded.
3. **Tick the box "Add python.exe to PATH"** at the bottom of the first
   window. This is the step people miss.
4. Click **Install Now** and wait for it to finish.

To check: press the Windows key, type `cmd`, press Enter, then type
`python --version` and press Enter. You should see `Python 3.` followed by a
number that is 10 or higher.

## Step 2: Download LlamaLink on every PC

1. Open the [latest release](https://github.com/remodelco-ops/llama-rpc-go/releases/latest).
2. Under **Assets**, click `LlamaLink.zip`.
3. Right-click the downloaded zip and choose **Extract All**. Put it somewhere
   easy to find, such as your Desktop.

If one PC has no internet, copy the zip to it on a USB stick.

Use the same version on every PC. The version number is shown at the top
right of the LlamaLink page.

## Step 3: Start it on every PC

Open the extracted folder and double-click **start.bat**.

- A black window opens. Leave it open; closing it closes LlamaLink.
- Your browser opens a LlamaLink page.
- The first time, Windows asks whether Python may use the network. Tick
  **Private networks** and click **Allow**. Without this the PCs cannot see
  each other.

## Step 4: Set up the helper

On the PC that will lend its graphics card, click **Join as helper**.

The page shows a code of 8 letters and numbers, like `K7QM 3XPA`. Leave this
page open. That is all you do on the helper.

## Step 5: Set up the host and link the helper

On the PC that has the model file, click **Be the host**.

Under **1. Helpers** your other PC appears by name within a few seconds. Type
the code from the helper's screen into the box next to it and click **Link**.
The label turns to **Linked**, and you can see the helper's graphics card and
how much memory it has free.

If the helper does not appear, see "Something went wrong" below.

## Step 6: Pick a model

Under **2. Model**:

- **A file on this PC**: choose your model from the list. If it is not
  listed, open "My model is in another folder", paste the folder's path (for
  example `D:\models`) and click **Add folder**.
- **Download from Hugging Face**: type the name of a model repository with the
  size after a colon, for example `unsloth/Qwen3-30B-A3B-GGUF:Q4_K_M`. The
  model's page on huggingface.co shows the name and the sizes on offer.

How big a model can you run? Add up the free graphics memory on all your PCs
(shown in the Helpers list and on the first screen). A model file a little
smaller than that total runs entirely on the cards and is fastest. Bigger ones
still work but use ordinary memory for the rest.

## Step 7: Choose a context size

Under **3. Settings**, set **Context size**. This is how much conversation the
model can keep in mind at once.

- 16,384 or 32,768 is a good start for chat.
- Coding assistants and apps with tools want more: 65,536 or above.
- Do not leave it on Automatic if memory is tight. You may get only 4,096,
  and some chat apps use that up before you type anything.

A bigger context uses more memory. You can leave every other setting alone.
Each one shows the llama.cpp option it controls and a line about what it
does, for when you want to tune things later.

## Step 8: Click Synchronize

Click the big **Synchronize** button and watch the steps:

1. **Choose the llama.cpp build**: picks a version to use everywhere.
2. **Install it on this PC**: downloads it. A few hundred megabytes the first
   time.
3. **Set up helper**: installs the same version on the helper and starts it.
4. **Start the server and load the model**: the long one. The host sends the
   helper its share of the model. Over Wi-Fi a large model can take many
   minutes. Later loads are quicker because the helper keeps a copy.
5. **Send a test prompt**: asks the model a question and shows the speed in
   tokens per second.

A green tick on every step means it worked. The top of the page says
**Host · model ready**.

## Step 9: Connect your chat app

A **Connect** card appears with an address like:

```
http://127.0.0.1:8080/v1
```

Click **Copy** and paste it into any app that accepts an "OpenAI-compatible"
address or "base URL". Open **Settings for common apps** on the same card for
ready-made settings for Open WebUI, Continue and others. If an app insists on
an API key, type anything.

To use the model from a phone or another PC, tick **Let other devices on my
network use the address** under Settings and click Synchronize again. The
card then shows a second address and a key to paste in.

## Changing settings later

Change what you like under Settings, then click **Synchronize again**. Nearly
every setting only takes effect when the model loads, so nothing changes until
you do. The page reminds you when the loaded model is behind your settings.

## Stopping

Click **Stop** on the host, then close the black windows on each PC. Closing
the black window alone also works on Windows.

## Making it faster

- **Use a cable.** Wi-Fi is the slowest link. A network cable through your
  router is better. A USB4 or Thunderbolt cable straight between the two PCs
  is better still: plug it in and LlamaLink finds and uses it by itself. Both
  ports must be USB4 or Thunderbolt (often marked with a lightning bolt), and
  so must the cable.
- **Context memory precision → Compact.** Roughly halves the memory the
  context needs, leaving more of the model on the cards.
- **Pick a model that fits.** One that fits entirely on the cards is far
  faster than one that spills into ordinary memory.

## Something went wrong

**Double-clicking start.bat flashes and closes, or says Python is not found.**
Python is not installed or the "Add python.exe to PATH" box was not ticked.
Run the Python installer again, choose Modify, and tick it.

**The helper does not appear on the host.**
- Check both PCs are on the same network and that you clicked Allow on the
  Windows firewall question on both.
- On the host, open "A helper is not showing up" and type the address shown at
  the bottom of the helper's page, for example `192.168.1.50:8766`.

**"That code does not match."**
Type it again. Codes never contain 0, O, 1 or I.

**The load step fails with "out of memory".**
The model plus context is too big. Choose a smaller context size, set Context
memory precision to Compact, or pick a smaller version of the model.

**The chat app gives errors or stops straight away.**
Look at "Context in use" on the Connect card. If it is 4,096, set a bigger
context size and synchronize again.

**It works but is slow.**
Open **Server log** under the steps and look for how many layers went to each
device. If most are on "CPU", the model does not fit on your cards: use a
smaller one or a lower context.

**I cannot delete the LlamaLink folder.**
It is still running. Close the black window, or end "Python" in Task Manager.

## Is it safe?

Use it only on a network where you trust every device, such as your home. The
part of llama.cpp that shares a model between PCs has no password, so anyone
on the same network could use a helper while it is running. LlamaLink limits
this as far as it can (see Safety in the README) but cannot remove it. Do not
use it on public or shared Wi-Fi.
