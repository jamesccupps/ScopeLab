# Tests

Two kinds, both run by GitHub on every push (`.github/workflows/tests.yml`).

## Unit tests (`tests/unit`)

Plain pytest against the source, no Docker: the scope check, folder paths, the model catalog and fit rules,
LibreChat's config template, the *Building things* note and which optional parts count as installed.

```bash
python -m pip install -r tests/requirements.txt
python -m pytest -q tests/unit
```

## Integration checks (`tests/integration`)

Each check runs against a **throwaway lab**: a console built from your working copy (`scopelab-console:test`) on
127.0.0.1:3091 with its own empty database, a throwaway workbench with no network and its package proxy, and mock
services inside the console's container (`mocks/`): a local model (`mock_local`, as Jan on :1339), an API model
(`mock_api`, as Groq on :1340), Ollama (`mock_ollama`, :1341) and the agents service (`mock_agentd`, :8107). It
never touches a lab you use: its own containers, volumes, network and a temporary workspace
(`tests/integration/.work`, git-ignored).

```bash
tests/integration/run.sh                    # all checks, each on a fresh stack (builds the test images first)
tests/integration/run.sh models helpers     # some of them
SKIP_BUILD=1 tests/integration/run.sh       # reuse the images you built
tests/integration/stack.sh                  # just start the stack (to click around at http://127.0.0.1:3091)
tests/integration/stack.sh --down           # and remove it
```

On Windows, run them from Git Bash: `PYTHON=py tests/integration/run.sh`. The throwaway console's passphrase is
`scopelab-test-only-0011` (set by the checks; it only exists in that throwaway database).

| Check | What it covers |
| --- | --- |
| `cutoffs` | Replies that end early (a server's time limit): kept, flagged, carried on; Stop keeps the partial step |
| `tool_progress` | Tool cards while a call's input streams in; invalid calls end at once and nothing runs |
| `workbench` | Running code offline, package installs through the proxy only, file writes, deleting chats |
| `build_note` | The *Building things* note reaches every kind of model with the right test routes |
| `models` | The Local models API: picks for a 12 GB card, download progress, failures, delete; the open busy check |
| `helpers` | Tools through helpers, hand-offs to agents and API models, flags stopping further hand-offs, thinking levels |
| `parts:full`, `parts:minimal` | Optional parts: what the console offers with all of them, and with none |

A check prints `ok` / `FAIL` per item and `ALL OK` (or `FAILS: none`) at the end; `run.sh` exits non-zero if any
check failed.
