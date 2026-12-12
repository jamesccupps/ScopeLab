# Local and cloud models

ScopeLab works with any mix of models: local ones running on your graphics card through Ollama (or Jan), and cloud
ones with your own API keys. Every model gets the same tools, scope and audit log.

## Local models

Open **Local models** in the console. It shows your graphics card and memory (from the installer's hardware check)
and three picks that fit it, each downloadable with one click:

![The Local models page](images/models.png)

- **Everyday**: a general model from its maker, with its usual safety training. The best default for planning,
  tool use, code and writing.
- **Unrestricted**: the same kind of model with its refusals removed by a community maker ("abliterated" or
  "uncensored"). It answers things the original declines. Use it for your own authorized work: the lab's scope
  check, firewall and audit log apply to every tool it calls, exactly as for any other model. You can also get
  unrestricted models through Jan ([below](#jan-instead-of-ollama)).
- **Security-tuned**: trained further on security material (exploits, CVEs, threat intelligence, tool output).
  Better with security vocabulary and steps; usually weaker at general tasks than the everyday pick.

Each model shows how it fits your computer:

| Label | Meaning |
| --- | --- |
| fits your graphics card | All of it on the card: fast. |
| partly in memory | Some of it in normal memory: slower. Fine for *mixture-of-experts* models (like "26B-A4B": only 4B of the 26B work per word). |
| slow here | Mostly on the processor: works, slowly. |
| too big for this PC | Needs more memory than you have. |

### The picks by graphics memory

The catalog (`tools/console/app/models.json`) is checked against the registries for each release. Sizes are the
download.

| Your card | Everyday | Unrestricted | Security-tuned |
| --- | --- | --- | --- |
| none, or under 8 GB | Qwen 3.5 4B (3.3 GB) | Gemma 4 E4B Uncensored (6.3 GB) | Foundation-Sec 8B Reasoning (4.9 GB) |
| 8 GB | Qwen 3.5 9B (6.6 GB) | Qwen 3.5 9B abliterated (6.3 GB) | Qwensploit V2 9B (6.9 GB) |
| 12 GB | Gemma 4 12B QAT (7.2 GB) | Gemma 4 26B-A4B Uncensored (15.1 GB, partly in memory, quick) | Qwensploit V2 9B (6.9 GB) |
| 16 GB | Gemma 4 26B-A4B QAT (15.6 GB) | Qwen 3.8 27B abliterated, 3-bit (12.0 GB) | Qwensploit V2 27B, 3-bit (13.3 GB) |
| 24 GB | Qwen 3.8 27B (17.7 GB) | Qwen 3.8 27B abliterated (17.5 GB) | Qwensploit V2 27B (18.4 GB) |
| 32 GB or more | Qwen 3.6 35B-A3B (22.6 GB) | Qwen 3.8 27B abliterated (17.5 GB) | Qwensploit V2 27B (18.4 GB) |

Without a graphics card, local models run on the processor: fine for small ones, slow for anything bigger. For real
work there, use a cloud model as the lead and local models as helpers.

The models come with their makers' licenses (Apache 2.0, Gemma terms, Llama 3.1 Community License...), shown next to
each. The unrestricted and security-tuned ones are community builds on Hugging Face: their model pages say who made
them and how.

### Any other model

At the bottom of the page, **Another model** downloads any Ollama model (`qwen3.8:27b`) or any GGUF on Hugging Face
(`hf.co/<user>/<repo>:<quant>`, for example `hf.co/bartowski/xtools-at_Qwensploit-V2-27B-CyberSecurity-Qwen3.8-GGUF:Q4_K_M`).

### Using them

In **Chat**, pick **Local (Ollama)** and the model. A few things help local models:

- **Its context window** (how much of the chat it can hold) is set by the installer for your graphics card: 16K
  tokens without one or with 8 GB, 32K for 12 to 16 GB, 64K from 24 GB (`OLLAMA_CONTEXT_LENGTH`; Ollama's own
  default, 4K, is too small for the lab's instructions and tools). Bigger windows need more graphics memory. To
  change it: Windows, set `OLLAMA_CONTEXT_LENGTH` for your account and restart Ollama (or Ollama's own *Context
  length* setting); Linux, `SCOPELAB_OLLAMA_CONTEXT` in `.env`, then `scopelab start`. Put the same number in
  `SCOPELAB_OLLAMA_CONTEXT` on Windows too, so the console knows.
- **Fewer chips.** Each tool source's descriptions take room in the model's memory (its *context window*): Kali and
  findings about 3,000 to 3,600 tokens each, web search 900, the workbench 500, on top of about 3,800 for the lab's
  instructions. The header shows how full it is. Turn off sources the task doesn't need. When a window is too small
  for all of a chat's sources (16K is), the chat keeps what fits, in this order: workbench, Kali, findings, web,
  then the rest, and says which it turned off; turn them back on with a bigger model.
- **Thinking level** (models that think before answering): *low* keeps each step short. On a mid-range card,
  *medium* or *high* thinking can take minutes per step.
- **Tools through helpers** (chip for local models): the local model only plans, and helpers (a coding agent or an
  API model) run the tools. Its memory then holds the conversation instead of tool descriptions. The chat's
  **Helper** menu picks which one ([more](chat.md#helpers-models-working-together)).
- **Long chats** are compacted by themselves: past 75% full, old tool outputs are trimmed (they stay as evidence)
  and older messages summarized. **Compact** in the chat header does it on demand.

### Jan instead of Ollama

[Jan](https://jan.ai) works too: turn on its **Local API Server** (Settings > Local API Server, port 1337) and pick
**Local (Jan)** in chats. Set `SCOPELAB_JAN_DATA` in `.env` to Jan's `llamacpp` settings folder so the console knows
each model's context size. Jan's server ends every request after its **Request timeout** (600 seconds by default):
for slow models, stop the server, raise it (e.g. 3600) and start it again. The console notices a reply that was cut
off, tells you, and lets the model carry on from where it got to.

To get a model in Jan, paste its Hugging Face name into the search bar on Jan's **Hub** page and download the size
you want, or click **Use this model > Jan** on the model's Hugging Face page. That includes unrestricted models: every
unrestricted and security-tuned pick above is on Hugging Face (the *Local models* page links each one's page), for
example `huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF` or `HauhauCS/Gemma4-12B-QAT-Uncensored-HauhauCS-Balanced`.
All of these are GGUF files, which is what Jan runs.

## Cloud models

**Models & keys** takes an API key for: Anthropic (Claude), Google (Gemini), OpenAI, OpenRouter (hundreds of models,
one key), xAI, DeepSeek, Mistral and Groq. Keys are encrypted with a secret in `.env` and never shown again (only
their last four characters). Each provider bills you directly; the chat shows token use per turn.

### Claude Code as the lead, signed in as you

With the coding agents installed, pick **Claude Code (your sign-in)** as the chat's model. The whole chat then runs
through Claude Code signed in with your own Claude account, so your plan applies (instead of API billing). Pick
its model in the box next to it (for example `claude-opus-5` or `claude-opus-5-5`; `opus` means Claude Code's
newest Opus). See [agents](agents.md).

## When a model declines

A model may decline a step, or its provider's safety system may flag a request. ScopeLab never routes that to another
model by itself: the chat shows the decline and why, records it in the Timeline, and offers to continue with a
different model, which happens only when you click. Rephrasing what you need, giving context (it's your device,
it's in scope) or choosing another model are all your call.
