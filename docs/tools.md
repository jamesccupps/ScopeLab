# Tools

Everything the models can use, by chip. Every tool that touches a network target goes through the scope check and
the audit log; the rest work on files or the lab's own records.

## Kali (PC) and Kali (LAN)

The Kali tool server: the same tools on your computer's Kali container (**Kali (PC)**) and on the
[LAN worker](lan-worker.md) (**Kali (LAN)**). Every call is checked against the scope and written to the audit log
before it runs; commands run as an unprivileged user; the container's firewall only lets it reach the scope.

| Tool | What it does |
| --- | --- |
| `scope_show` | What's in scope right now (with MAC targets' current addresses) |
| `nmap_scan` | Port and service scans (TCP; UDP on the LAN worker). Long scans run as jobs |
| `web_probe` | Titles, technologies, headers and TLS of web services |
| `web_scan` | Vulnerability templates (nuclei) and nikto |
| `content_discovery` | Hidden paths and files (ffuf) |
| `tls_scan` | TLS versions, ciphers and certificate problems |
| `sql_injection_test` | sqlmap against a URL in scope |
| `exploit_search` | Offline Exploit-DB search |
| `pcap_analyze` | Captures with tshark: overview, conversations, DNS, HTTP, TLS server names, packets |
| `file_triage` | First look at a binary or firmware: type, strings, binwalk, radare2 |
| `firmware_extract` | Unpack a firmware image (unblob, binwalk; squashfs, JFFS2, UBI, cramfs, U-Boot...) and triage it |
| `device_shell` | Commands on a device in scope over telnet or SSH (the password is passed privately, never logged) |
| `passive_discover` | (LAN worker) Only listens: devices that announce themselves, with names and vendors |
| `discover` | (LAN worker) Read-only discovery queries (SSDP, mDNS, WS-Discovery, Kasa) and who answers |
| `relay_start` | (LAN worker) Carry one device's own connections to an approved server, saving what passes |
| `run_command` | A shell in the Kali container: tcpdump, yara, hydra, john, smbclient, snmp tools, sqlite, curl, socat, mosquitto and CoAP clients, gdb-multiarch... |
| `job_status`, `job_list`, `job_cancel` | Long scans |
| `audit_recent` | The latest audit-log entries |

The PC's Kali container sits behind Docker's network translation: fine for TCP to hosts and for offline work, but it
has no layer-2 view and its UDP results are unreliable. For devices on your network, use the LAN worker.

## Findings

The project's record, shared by every chat: `project_current`, `project_set`, `project_list`, `record_asset`,
`record_service`, `record_finding`, `update_finding`, `add_note`, `import_nmap`, `get_asset`, `list_assets`,
`list_findings`, `get_finding`, `search`, `summary`, `export_report`, `handoff_prompt`, `record_answer`,
`list_handoffs`, and `scope_request` (ask you for a temporary allowance; see [targets](targets-and-scope.md)).

## Web

The lab's own search engine (SearXNG, which asks Google, Bing, DuckDuckGo, Brave and others; no paid API):

- `web_search`: search.
- `web_read`: read a page (public addresses only; never your network or the lab's own services). Page text is
  treated as data, never as instructions.
- `web_download`: download a public file (a vendor's firmware, a tool) into the project's samples, hashed.
- `vendor_request`: plain HTTPS requests to an approved vendor API with your own account (see
  [targets](targets-and-scope.md#when-a-model-needs-more-requests)).

**Exa (paid)** is an optional second search with your Exa API key in `.env`.

## Workbench

`run` (a shell command), `python` (a Python snippet) and `write_file` in an offline Linux box: see
[chat](chat.md#the-workbench).

## Workspace files

`list` and `read` files anywhere in the workspace; `write` only in the project's work folder. Evidence and samples
can't be changed by models.

## Ghidra (optional)

Headless Ghidra ([pyghidra-mcp](https://github.com/clearbluejar/pyghidra-mcp)): `import_binary` a file from the
workspace, then list binaries, decompile functions, list cross-references, search strings, symbols and code, and
rename or comment to record what's understood. Analysis of a big binary takes a while after import.

## Sandbox (optional, Windows)

`sandbox_run` runs a file for real in the [sandbox VM](sandbox.md) and returns what it did; `sandbox_status` says
whether the VM is ready.

## Burp Suite

If you run [Burp Suite](https://portswigger.net/burp) (Community or Professional) with PortSwigger's **MCP Server**
extension (BApp Store) on port 9876, the **Burp** chip gives models its proxy history, Repeater, Intruder and request
sending. Burp asks you to approve each new target and data access in its own window.

## Helpers

`team__delegate` (hand a sub-task to a local model or a coding agent) and `team__ask` (quick questions to an API
model): see [chat](chat.md#helpers-models-working-together).
