# Chat, helpers and agents

The **Chat** page is where models do the work. Chats belong to the current project; any number of them, with any
models, all see the same findings and evidence.

![A chat](images/chat.png)

## Starting a chat

**New chat** (top of the chat list), then pick the provider and model at the top. Write what you want in plain
words; attach files with the paperclip or by dropping them (they're hashed and saved under the project's samples;
images go to models that can see them, text goes inline, binaries as a path for the tools).

**Side by side** (next to *New chat*) sends one message to two to four models at once, each in its own chat, shown next to
each other. Follow-ups go to all of them.

## The chips: which tools a model gets

Under the message box:

| Chip | Tools |
| --- | --- |
| Kali (PC) | The Kali tools in the container on your computer: scans, web probing, capture and file analysis, firmware |
| Kali (LAN) | The same tools on the [LAN worker](lan-worker.md), on your network itself (if installed) |
| Helpers | Hand sub-tasks to local models or coding agents; ask quick questions to an API model |
| Findings | The project's record: assets, services, findings, notes, reports, scope requests |
| Web | Web search through the lab's own search engine, page reading, downloads into the project |
| Ghidra | Import and decompile programs (if installed) |
| Sandbox | Run a sample in the [sandbox VM](sandbox.md) (if installed) |
| Workbench | Write and run code in the offline workbench |
| Burp | Burp Suite on your computer, if it's running with its MCP extension |
| Exa (paid) | Exa's web search, with your Exa key (about $0.007 a search) |
| Workspace files | Read files in the workspace; write in the project's work folder |

Every chip costs room in the model's memory (the tools' descriptions). For local models, turn off what the task
doesn't need. [All tools](tools.md)

## What you see while it works

- **Each tool step is one line**: what it did, where it ran, how long it took, and the gist of the result. Click it
  for the full request and output.
- **The "doing now" bar** above the message box: the current step, elapsed time, and a running scan's latest output.
- **Thinking** streams live (for models that show it) and folds away when the step is done.
- **The context meter** in the header: how full the model's memory is. Past 75%, old tool outputs are trimmed (they
  stay as evidence) and older messages are summarized; **Compact** does it now.
- **Stop** ends the run. What the model had thought and written so far is kept, so a follow-up ("why did you stop
  there?") sees it.

## Building things

Every chat's instructions ask models to build the complete thing you asked for (a script, a tool, a program), not a
simplified demo: real inputs (targets, files, ports, keys as arguments or settings), no placeholders or stand-in
services unless you ask, tested for real where the chat may (in-scope targets, real files, the workbench, the
sandbox), and a plain list of what was and wasn't tested. If a model won't build part of it, it says which part and
why instead of quietly making it smaller.

## The workbench

A Linux box with no network, where models write and run code for anything, security or not: decoders, parsers,
brute-forcers for data you own, calculations, charts. Python 3.13 with numpy, scipy, pandas, matplotlib, sympy,
scikit-learn, cryptography, pycryptodome, gmpy2, z3, capstone, unicorn and pwntools; gcc, make, cmake, gdb, Node.js,
git, jq, sqlite3. `pip install` and `npm install` work (through a proxy that allows only PyPI, PyTorch's index and
npm); installed packages are kept. Files go in the project's work folder (`workspace/work/<project>/`). It can't
reach targets (that's the Kali tools' job) and never runs malware samples (that's the sandbox).

## Helpers: models working together

With the **Helpers** chip on, a cloud lead can hand a self-contained sub-task to:

- **a local model** (private and free; good for legwork: reading long outputs, going through many decompiled
  functions or firmware files), or
- **a coding agent** (Claude Code, Antigravity CLI or Gemini CLI, if installed and signed in): strong at writing
  and running scripts and long multi-step work. See [agents](agents.md).

The helper works in its own sub-chat (listed under the lead's chat) with the same tools, scope, firewall and audit
log, and reports back. Every hand-off carries your own request ("what this is for"), so a helper never gets a task
stripped of its purpose.

**Quick questions**: the lead can also send up to 12 small, self-contained questions to an API model at once
(default: Claude Opus at low effort), with workspace files attached by path. Only the short answers come back, which
keeps a local lead's memory free. They have no tools.

**Tools through helpers** (a chip shown for local models): the local model gets only the hand-off tools and plans;
helpers (agents with a sign-in, or API models with a key) run every tool step. Useful when a local model's memory is
small or it's slow at tool use.

**Picking the helper**: with either chip on, the chat header has a **Helper** menu. *Model picks* (the default) lets
the lead model choose for each hand-off. Pick one and every hand-off in that chat goes to it; the console enforces
it, so the lead can't send work elsewhere. For example:

- **Claude Code (Opus 5)**: Claude Code signed in with your Claude account, on that model (your plan, not API
  credits). **Claude Code (its default model)** leaves the model to Claude Code.
- **Opus 5.5 (Anthropic API)**: through your API key, with the lab's tools (costs API credits).

A local lead can pick agents and API models; a cloud lead, agents and local models. The chat notes each change. If
the picked helper isn't ready (not signed in, no key, Jan not running), the chat says so and hands nothing off rather
than using another one. For chats with no pick, `SCOPELAB_HELPER_MODEL` in `.env` sets the default (examples in
`.env.example`; restart the lab afterwards).

## When a model declines, or a provider flags a request

The chat shows it and says why in plain words, and the Timeline records it. Nothing is handed to another model by
itself: the chat offers to continue with a different model, which happens only when you click. A helper that
declines or is flagged stops further hand-offs for that turn.

When safeguards stop a reply partway, the flag keeps what the model was doing: its thinking, what it had written and
the step it was starting (**What it was doing when it was stopped**). It's incomplete, so it's there for you only: no
model is sent it. The flag also offers **Edit your message and try again** (add context: which device, that it's
yours and in scope, what you want to learn) and **Try again as it was**.

To continue with another model, the flag offers **Claude Code, signed in as you, on** a model you pick (after
Claude Code on Opus 5.5 is flagged, it suggests Opus 5), or any model with a key. Claude Code runs on your Claude
sign-in, where your Cyber Verification Program status applies; API models run on your API key's organization, which
may not have it, so they can decline what Claude Code allows.

## Editing a message

Hover over any of your messages and click the pencil to change it and send it again. The chat carries on from that
message; everything after it is folded into a **Before your edit** record that stays in the chat but no model sees
again. The Timeline records the edit. With Claude Code as the lead, it starts a new session with the chat so far as
background.

## Claude Code as the lead

With the coding agents installed and Claude Code signed in, pick **Claude Code (your sign-in)**: the whole chat runs
through Claude Code with your own Claude account. Its session carries on between turns; turns other models had in
the chat are passed to it as a transcript.

The model box next to it picks Claude Code's model: `claude-opus-5-5`, `claude-opus-5`, `claude-opus-4-8`,
`claude-sonnet-5-5` or `claude-haiku-5-5` for that exact version, or `opus`, `sonnet` and `haiku` for Claude Code's newest of each. You can
also type any other model name your plan has. Changing it mid-chat carries on in the same session.

## Hand-offs to chats that aren't connected

For a second opinion from somewhere else (a web chat, a colleague): ask for a **hand-off** ("make a hand-off asking
whether this firmware's update check can be spoofed"). It writes a self-contained prompt (**Hand-offs** page); paste
it there, then paste the answer back on that page (*Save answer to the project*). It's saved with the project.

## Deleting chats

The trash button on a chat in the list (on hover; always shown on a phone) deletes the chat, its messages and its
helper sub-chats for good. Findings, files and the Timeline stay. A running chat must be stopped first.
