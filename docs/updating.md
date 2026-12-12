# Updating, backups, moving and uninstalling

## Updating

- **Windows:** **Update ScopeLab** (in the ScopeLab folder or the Start menu).
- **Linux:** `scopelab update`.

It checks that nothing is working (a chat or a scan), gets the newest release (or `git pull` if you cloned the
repository), then runs the installer again with your earlier choices: it rebuilds the images, restarts the lab, and
copies the new Kali tools to the LAN worker if you have one. **Your settings, keys, scope, chats, findings, evidence
and models stay.** An open console page shows "The console was updated" with a Reload button.

The Kali tools' own data (nuclei templates, Exploit-DB) is refreshed by the rebuild. To refresh only that, in the
ScopeLab folder: `docker compose build --pull kali` and then `docker compose up -d kali`.

## Where your data is

| What | Where |
| --- | --- |
| Settings and secrets | `.env` (keep private) |
| Scope | `scope/` |
| Files, evidence, reports, hand-offs, work folders | `workspace/` |
| SSH keys for the VMs | `keys/` |
| Chats, findings, assets, the Timeline, saved API keys | Docker volume `scopelab_findings-data` |
| Kali's audit log | Docker volume `scopelab_kali-audit` |
| Installed workbench packages | Docker volume `scopelab_workbench-pkgs` |
| Ghidra projects | Docker volume `scopelab_ghidra-projects` |
| Agents' sign-ins and logs | Docker volumes `scopelab_agents-home`, `scopelab_agents-logs` |
| Models (Windows) | Ollama's own folder (`%USERPROFILE%\.ollama`) |
| Models (Linux) | Docker volume `scopelab_ollama-models` |
| VM disks | `vm-disks/` |

## Backing up

1. Stop the lab (**Stop ScopeLab** / `scopelab stop`), so nothing is half-written.
2. Copy the ScopeLab folder (it has your settings, scope and files). Skip `vm-disks/` unless you want the VMs.
3. Save the database volume to a file, in the ScopeLab folder:
   ```
   docker run --rm -v scopelab_findings-data:/data -v "${PWD}:/backup" alpine tar czf /backup/findings-data.tar.gz -C /data .
   ```
   (and the same for `scopelab_kali-audit` if you want the audit log). On Windows PowerShell use `${PWD}` as shown; in
   cmd use `%cd%`.
4. Start the lab again.

The backup holds your API keys in encrypted form, with the key to decrypt them in `.env`: keep the backup as private
as `.env` itself.

## Moving to another computer

Install ScopeLab on the new computer, stop it, then copy over `.env`, `scope/`, `workspace/` and `keys/`, and restore the
database volume:

```
docker run --rm -v scopelab_findings-data:/data -v "${PWD}:/backup" alpine sh -c "cd /data && tar xzf /backup/findings-data.tar.gz"
```

Start it, and set `SCOPELAB_HOST_DIR` in `.env` to the new folder's path if it changed. VMs are best set up fresh on the
new computer.

## Uninstalling

- **Windows:** **Uninstall ScopeLab**. It removes the containers, images, shortcuts and (after asking) the VMs, and
  asks whether to delete your data too. Docker Desktop, WSL and Ollama stay installed (other programs may use them);
  remove them in Settings > Apps if you like. Downloaded models stay in Ollama (`ollama list`, `ollama rm <name>`).
- **Linux:** `scopelab uninstall`, with the same questions. Docker stays installed.

Then delete the ScopeLab folder.
