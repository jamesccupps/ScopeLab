# Getting started

After installing, open **http://localhost:3090** (the desktop shortcut **ScopeLab** on Windows). Four things and
you're working; the **Get started** card on the Overview page tracks them.

![The Overview of a new lab, with its Get started card](images/overview.png)

## 1. Choose a passphrase

The first visit asks you to choose one. It protects the console (and the keys you save in it). There's no account
and no recovery: if you forget it, see [Troubleshooting](troubleshooting.md#i-forgot-the-console-passphrase).

## 2. Get a model to work with

You need at least one model. Two ways, and you can use both:

- **A local model** (private, free): open **Local models**. It shows your graphics card and three picks that fit
  it. Click **Download** on one; the download carries on if you leave the page. The everyday pick is the best start.
  ![The Local models page](images/models.png)
- **A cloud model** (stronger, paid by use): open **Models & keys**, pick a provider (Anthropic for Claude, Google
  for Gemini, OpenAI, OpenRouter, xAI, DeepSeek, Mistral, Groq) and paste your API key. Keys are stored encrypted and
  the page only ever shows their last four characters.

Which to choose: a strong cloud model (Claude Opus, for example) plans multi-step work best. Local models are
private and free; on an 8 to 12 GB card they're good for focused tasks and as helpers. [More about models](models.md)

## 3. Add a target you may test

Open **Targets** and add a device or network you **own or have permission to test**: an address
(`192.168.1.50`), a network (`192.168.1.0/24`) or a host name. You confirm the permission once per target; the
tools can't touch anything that isn't listed here. [More about targets](targets-and-scope.md)

You don't need a target to analyze files (captures, firmware, programs you add on the **Files** page) or to use the
workbench.

## 4. Start a chat

Open **Chat**, pick your model at the top, and say what you want. Examples:

- "Find out what runs on 192.168.1.50 and whether anything looks weak."
- "Here's a capture from my camera (attach the .pcap). What does it talk to?"
- "Unpack this router firmware (attach it) and look for hard-coded passwords and old components."
- "Write a script that parses this log format and makes a chart of errors per hour."

The chips under the message box are the tools the model gets; leave them on to start. Each step appears as one
line: what it did, where, how long, and the gist of the result. Click a line for the full request and output.

![A chat: each tool step on one line](images/chat.png)

What the model finds is recorded in the project as it goes: **Findings**, **Assets**, **Files & evidence**, and
every step in the **Timeline**.

## Projects

Work belongs to a **project** (one device, network, app or firmware image), picked at the top left. Every chat in a
project sees what the others found, and any chat or model can pick up where another stopped: start a new chat
tomorrow and say "carry on". To start new work, make a new project there, or just tell a chat "new project: office
printer".

## The pages

| Page | What it's for |
| --- | --- |
| **Overview** | The project at a glance: findings by severity, scope, running jobs, recent activity |
| **Chat** | Talking to models that use the tools |
| **Targets** | What the tools may touch, and requests from models for more |
| **Files & evidence** | Files you add (captures, firmware, programs) and every tool output, with hashes |
| **Findings** | What was found, with severity, status and evidence |
| **Assets** | Devices and their services |
| **Jobs** | Long-running scans |
| **Timeline** | Every step, request and change, with the audit-log check |
| **Hand-offs** | Questions to take to a chat that isn't connected (a web chat, a colleague) |
| **Reports** | Exported reports |
| **Local models** | Models for your hardware, one-click downloads |
| **Models & keys** | API keys, coding agents' sign-ins, vendor accounts |
| **Help** | The short version of this guide |

## Next

Try [a first project, step by step](first-project.md).
