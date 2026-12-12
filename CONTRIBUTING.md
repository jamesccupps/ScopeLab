# Contributing

Thanks for wanting to help. Bug reports, ideas and fixes are all welcome.

## Reporting a bug or asking for something

[Open an issue](https://github.com/jamesccupps/ScopeLab/issues/new/choose). For bugs, say what you did, what you
expected and what happened, your system (Windows/Linux version, graphics card) and the ScopeLab version (`VERSION`).
Logs help: `state/install.log` for installs, `docker compose logs console` (or `kali`, `agents`...) for the rest.
**Leave out your targets, evidence, keys and `.env`.**

Security problems go through [SECURITY.md](SECURITY.md), not public issues.

## Working on the code

[How it fits together](docs/architecture.md) explains the pieces. The short version:

- **Never test against a lab you use.** The integration checks run a throwaway console on port 3091 with its own
  database, a throwaway workbench and mock models (`tests/integration/run.sh`). Your real lab's containers, volumes
  and Ollama aren't touched.
- **Machine-specific settings belong in `.env`** and git-ignored files. Nothing personal (addresses, host names,
  paths, keys) goes in tracked files; examples use `192.0.2.x`, `example.com` and `02:00:00:aa:bb:cc`.
- **The boundaries stay.** Changes that widen what the Kali containers, the workbench, its package proxy or the agents
  can reach, or that let anything but the user change the scope, need a clear reason in the pull request.
- **Plain words in the UI and docs.** Say what happens, for whom, in everyday language.

### Running the tests

```bash
# unit tests (no Docker needed)
python -m pip install -r tests/requirements.txt
python -m pytest -q tests/unit

# integration checks (Docker; builds test images, runs each check on a fresh throwaway stack)
tests/integration/run.sh                  # all of them
tests/integration/run.sh models parts:minimal
```

On Windows, run them from Git Bash with `PYTHON=py tests/integration/run.sh`.

The UI: `npm ci` then `npx tsc --noEmit -p .` and `npm run build` in `tools/console/ui`. Scripts: `shellcheck` for
`*.sh`; the PowerShell scripts must parse in Windows PowerShell 5.1 (the CI checks both).

### Pull requests

Small and focused is easiest to review. Say what it changes and why, and how you tested it. The CI (unit tests,
integration checks, UI build, script checks) must pass.

By contributing you agree your contribution is licensed under the [MIT License](LICENSE).
