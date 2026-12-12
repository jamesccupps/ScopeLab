# A first project, step by step

This walks through a whole piece of work: a device on your own network, from "what is this?" to a report. It takes
about half an hour, most of it the model working. A second, shorter path at the end works on a firmware file,
with no network at all.

The example is a small device at `192.168.1.50`, say a network camera or a smart plug you own. Use your own
device's address: your router's app or admin page lists what's on your network.

## 1. A project for it

Top left, open the project menu and choose **New project**. Name it after the device ("Living room camera") and
add a line about it if you like. Everything from here on (chats, findings, files) belongs to this project.

## 2. Put it in scope

Open **Targets**, enter `192.168.1.50`, add a note ("my camera"), tick that you own it or may test it, and save.
The Overview's scope card now says 1 authorized target. The tools can reach this address and nothing else on your
network.

> **Tip:** if you'll test it for a while only, give it an end date. After that day it's out of scope by itself.

## 3. Ask a model to look at it

Open **Chat** and start a new chat. Pick your strongest model (a cloud model such as Claude, or the biggest local
model that fits your card). Keep the chips on. Then write:

> This is my camera at 192.168.1.50. Find out what it is and what it runs, and whether anything is exposed or weak.
> Don't change anything on it.

What you'll see, step by step:

1. It checks what the project knows already (nothing yet) and the scope.
2. **A port scan** (`nmap_scan`). Big scans become a **job**: the "doing now" bar shows its latest output, and the
   **Jobs** page has it too.
3. **Web probing** of any web interface (`web_probe`): titles, technologies, headers.
4. **Looking things up**: the model, firmware version and known issues, through the lab's own web search.
5. **Recording**: the device as an **asset**, its open ports as **services**, anything wrong as **findings** marked
   *suspected* until verified.

![A chat working through a device](images/chat.png)

Each line is one step. Click one to see exactly what was sent and what came back. Full outputs are saved under
**Files & evidence** with their hashes.

The model asks before anything that could change the device, lock an account or take it down. You decide.

## 4. Look at what it found

- **Findings**: each with severity, status, description, evidence and a suggested fix.
- **Assets**: the device, its services and versions.
- **Timeline**: every step, with who did it (which chat and model).

Mark a finding **confirmed** once you've seen it yourself, or **false positive** if it isn't one.

## 5. Go deeper (optional)

Ask follow-up questions in the same chat:

- "Is the firmware version current? Find the vendor's latest and compare."
- "Download the latest firmware from the vendor's site and unpack it." (`web_download`, then `firmware_extract`)
- "Check the web interface's login for default credentials." (the model asks before it tries, if it could lock you out)

With the **LAN worker** installed, also try: "Run discovery on my network and tell me what answers." (`discover`
sends the usual read-only discovery queries a phone app sends, and lists who answers.)

## 6. Leave a note, export a report

Long work spans several chats or days. Before you stop, the model leaves a note of where things stand (the
Overview shows it). Tomorrow, a new chat (or a different model) reads it and carries on: just say "carry on".

When you're done: "Export the report." It's written to **Reports** (and `workspace/reports/<project>/` in the
ScopeLab folder) as Markdown: assets, services and findings with their evidence.

## 7. Take it out of scope

Back on **Targets**, remove the device (or let its end date pass). The firewall closes to it within seconds.

---

## The offline path: a firmware file

No network, no target needed: everything happens on files.

1. New project: "Router firmware".
2. **Files & evidence**: drop the firmware file (e.g. `router_v1.2.bin`). It's hashed and saved under
   `samples/`, never run.
3. Chat:
   > Unpack the firmware I added and look for hard-coded credentials, private keys, old components with known
   > vulnerabilities, and anything listening on the network at boot.
4. The model runs `firmware_extract` (unblob, then a triage report), reads the file system, checks component
   versions against known issues, and records findings.
5. With **Ghidra** installed: "Decompile the web server binary and look at how it handles the login form."
6. With the **sandbox VM**: "Run the device's web server in the sandbox with its own root file system and see what
   it does." It runs for real in the isolated VM (ARM and MIPS programs too) and you get its processes, files and
   traffic back.

## What next

- [Chat, helpers and agents](chat.md): getting more out of the chat.
- [Tools](tools.md): everything the models can use.
- [Targets and scope](targets-and-scope.md): networks, exclusions, MAC addresses, temporary allowances.
