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

### llama.cpp's own server, for models Ollama and Jan can't run yet

Some models need a newer llama.cpp than Ollama and Jan ship, or come as a GGUF in several parts, which Ollama can't
download. Qwen4 is one: Jan's engine is older than llama.cpp's Qwen4 support (3 December 2026), and the unrestricted
build [`AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF`](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF)
comes in two parts. Run models like that with llama.cpp's own server:

1. Download llama.cpp for your computer from [its releases](https://github.com/ggml-org/llama.cpp/releases). Windows
   with an NVIDIA card: the `cuda` zip and the matching `cudart` zip, unpacked into one folder.
2. Download every part of the model into one folder (on Hugging Face: *Files and versions*).
3. List your models in a file next to `llama-server`, `models.ini`. Start from
   [`tools/llamacpp/models.example.ini`](../tools/llamacpp/models.example.ini): it has the three tested Qwen4 models
   below. The **Local models** page lists them too, with each one's files and its lines for your folder. The
   short form:

   ```ini
   [*]
   jinja = true
   ctx-size = 32768
   parallel = 1
   sleep-idle-seconds = 600

   [qwen4-35b-a3b-uncensored]
   model = D:/models/Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00001-of-00002.gguf
   ```

   `model` is the first part; llama.cpp finds the others. A section can add `lora = <file>` for an adapter.
4. Start the server with it: copy [`tools/llamacpp/start-llama-server.cmd`](../tools/llamacpp/start-llama-server.cmd)
   (Windows) or [`start-llama-server.sh`](../tools/llamacpp/start-llama-server.sh) (Linux) next to `llama-server`
   and run it, or type:

   ```
   llama-server --models-preset models.ini --models-max 1 --host 127.0.0.1 --port 8080
   ```

   It loads the model a chat asks for, one at a time, and splits it between the graphics card and normal memory by
   itself. After `sleep-idle-seconds` without a request it unloads the model (the card and memory are free again);
   the next question loads it back, which takes about 20 seconds. On Linux, use `--host 172.17.0.1` (Docker's
   address for this computer, shown by `ip -4 addr show docker0`) so the lab's containers can reach it.
5. In a chat, pick **Local (llama.cpp)** and the model. The console reads each model's context size and thinking
   levels from the server. On another port or computer: `SCOPELAB_LLAMACPP_URL` in `.env`.

The local engines share one graphics card, so before a chat's model runs the console asks the others to make room:
llama.cpp's server and Ollama unload their models. Jan can't be asked to (its API has no unload, and it has no idle
timeout), so eject Jan's model in Jan, or close Jan, when you're done with it.

Tested picks (all three need a 12 GB card and 32 GB of memory; the files are on the *Local models* page):

| Model | Kind | Download | Measured |
|---|---|---:|---|
| Qwen4 35B-A3B, `unsloth/Qwen4-35B-A3B-GGUF` UD-IQ4_XS | everyday | 32.0 GB | about 40 words a second |
| Qwen4 35B-A3B Uncensored, `AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF` AD-IQ3_S + repair LoRA | unrestricted | 31.1 GB | about 32 |
| Qwen4 35B-A3B Cyber, the everyday files + `sergiogmn/Qwen4-35B-A3B-Cyber-GGUF`'s LoRA | security-tuned | +74 MB | about 14 |

Measured on an RTX 3060 12 GB with 32 GB of memory, llama.cpp b13171, a 32K window. Only 3B of Qwen4's 35B work per
word, which is why it's quick with most of it in normal memory. A LoRA applied at run time costs speed when it
touches every expert (the Cyber one does). Qwen4's built-in draft (`spec-type = draft-mtp`) was slower on this card,
so it's off unless you add it.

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
