# Troubleshooting and FAQ

## Installing

**"Virtualization is turned off in this PC's firmware."** Restart into the BIOS/UEFI setup (usually Del, F2 or F10
at power-on), turn on *Intel Virtualization Technology (VT-x)* or *AMD SVM*, save, and run the installer again.

**"winget is missing."** Install *App Installer* from the Microsoft Store (free), then run the installer again.

**It asked for a restart and didn't carry on afterwards.** It carries on when you sign in to Windows again (a
one-time entry under your account's RunOnce). If it didn't, run **Install ScopeLab** again: it skips what's done.

**Docker Desktop doesn't start, or the installer waits for it.** Open Docker Desktop from the Start menu and look at
what it says. On a first start it may want you to finish a welcome screen or a WSL update. When it says *Engine
running*, run the installer again.

**"Docker says you aren't allowed to use it yet."** Docker added you to the `docker-users` group; sign out of Windows
and back in (or restart), and the installer carries on.

**The build fails while downloading packages.** Usually a network hiccup or a busy package mirror: run the installer
again. Behind a company proxy, Docker Desktop needs the proxy set (Settings > Resources > Proxies).

**Not enough disk space.** Docker keeps its images in its own virtual disk (Windows: in your user folder by default).
Docker Desktop > Settings > Resources > Advanced moves it to another drive.

**Linux: "permission denied" talking to Docker.** The installer added you to the `docker` group; it takes effect at
your next sign-in. Until then `scopelab` uses sudo.

## Using it

**The console doesn't open (http://localhost:3090).** Start the lab: **Start ScopeLab** (Windows) or `scopelab start`
(Linux). If it still doesn't open, in the ScopeLab folder `docker compose ps` shows what's running and
`docker compose logs console` why something stopped.

**A chat says "Tools unavailable: Kali tools ..."** The Kali container isn't running or is still starting (it sets
its firewall first). `docker compose ps kali` and `docker compose logs kali`. For **Kali (LAN)**, check the worker VM
is running (Hyper-V Manager).

**"Not in scope" / the tool refused a target.** That address isn't on the Targets page. Add it if you own it or may
test it. If it's a host name that only appears in a command as text (a server address written into a device's
settings), the model can ask for a *name* allowance instead.

**A local model is very slow.** Check its fit on **Local models**: "partly in memory" and "slow here" mean it doesn't
fit your graphics card. Pick a smaller one, set thinking to *low*, turn off chips you don't need, or try *Tools
through helpers*. Also make sure nothing else is using the graphics card's memory (games, another model in Jan).

**A reply stopped in the middle ("cut off").** The model's server ended the request: Jan's Local API Server does
this after its *Request timeout* (600 s by default; raise it in Jan > Settings > Local API Server). The console
notices, keeps what the model had done, and lets it carry on.

**Ollama isn't answering.** Windows: start *Ollama* from the Start menu (it sits in the tray). Linux: `scopelab start`
(Ollama runs in the `scopelab-ollama` container: `docker compose logs ollama`).

**A model download fails.** The Local models page shows Ollama's reason. Common ones: not enough disk space, a
Hugging Face model that needs you to accept its license on huggingface.co first, or a typo in a name.

**A model declined, or "flagged".** Its maker's safety system stopped it. The chat says why; you can rephrase with
more context (it's your device, it's in scope), or pick another model when it offers. ScopeLab never switches models
by itself.

**The agents say they aren't signed in.** See [agents](agents.md#signing-in). Sign-ins are per agent and use your
own accounts.

**Burp tools don't work.** Burp must be running with the MCP Server extension enabled on port 9876. Burp asks you to
approve each new target in its own window: look for it.

## I forgot the console passphrase

There's no recovery, but you can set a new one; your data and saved API keys stay (keys are encrypted with the
secret in `.env`, not with the passphrase). In the ScopeLab folder:

```
docker exec scopelab-console python -c "import sqlite3; c = sqlite3.connect('/data/findings.db'); c.execute('DELETE FROM auth'); c.execute('DELETE FROM sessions'); c.commit()"
```

Open the console and choose a new passphrase. (Anyone who can run Docker commands on your computer can do this,
which is why the console trusts the computer it runs on.)

## FAQ

**Is it legal to use?** Testing systems you own, or have written permission to test, is the purpose. Testing anyone
else's systems is illegal in most places, whatever tool you use. The scope exists so the lab only touches what you
list.

**Does anything leave my computer?** Only what you choose: requests to cloud models you've added keys for (your
chats and the tool output in them go to that provider), web searches (through the search engines SearXNG asks), and
downloads (images, packages, models). Local models keep everything on your computer.

**Do I need a graphics card?** No. Without one, use cloud models (your own API keys) and small local models on the
processor.

**Can I use it on a server without a screen?** Yes (Linux). Install it there and reach the console with an SSH
tunnel (`ssh -L 3090:127.0.0.1:3090 you@server`) or [Tailscale](remote-access.md).

**Mac?** Not yet with the installer. The containers work with Docker Desktop for Mac, but the Kali image is x86-64
(slow under emulation on Apple Silicon), and the VMs are Hyper-V only.

**How do I add my own tools?** `run_command` already gives models a shell with many tools in the Kali container.
To add packages to the image, see [how it fits together](architecture.md) and the Kali Dockerfile.
