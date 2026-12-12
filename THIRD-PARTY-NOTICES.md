# Third-party notices

This repository holds ScopeLab's own code, under the [MIT License](LICENSE). It doesn't include other projects'
programs: the installer downloads them from their official sources (container images, Linux packages, Python and
npm packages, Ollama and Hugging Face) when you install, and each keeps its own license. They run as separate,
unmodified programs.

## Programs and images the lab runs

| Project | Used for | License |
| --- | --- | --- |
| [Kali Linux](https://www.kali.org) (`kalilinux/kali-rolling`) | The Kali tool containers | Each package under its own license |
| [Nmap](https://nmap.org) | Port and service scans | Nmap Public Source License |
| [nuclei](https://github.com/projectdiscovery/nuclei) | Vulnerability templates | MIT |
| [Nikto](https://github.com/sullo/nikto) | Web server checks | GPL-2.0 |
| [ffuf](https://github.com/ffuf/ffuf), [gobuster](https://github.com/OJ/gobuster) | Content discovery | MIT, Apache-2.0 |
| [sslscan](https://github.com/rbsec/sslscan), [testssl.sh](https://github.com/testssl/testssl.sh) | TLS checks | GPL-3.0, GPL-2.0 |
| [sqlmap](https://github.com/sqlmapproject/sqlmap) | SQL injection tests | GPL-2.0 |
| [Exploit-DB / searchsploit](https://gitlab.com/exploit-database/exploitdb) | Offline exploit search | GPL-2.0 |
| [Wireshark / tshark](https://www.wireshark.org), [tcpdump](https://www.tcpdump.org) | Capture analysis | GPL-2.0, BSD-3-Clause |
| [unblob](https://github.com/onekey-sec/unblob), [binwalk](https://github.com/ReFirmLabs/binwalk) | Firmware unpacking | MIT |
| [radare2](https://github.com/radareorg/radare2) | Binary triage | LGPL-3.0 |
| [YARA](https://github.com/VirusTotal/yara) | Pattern matching | BSD-3-Clause |
| [THC Hydra](https://github.com/vanhauser-thc/thc-hydra) | Login testing | AGPL-3.0 |
| [John the Ripper](https://github.com/openwall/john) | Password hashes | GPL-2.0 (with parts under other terms) |
| [Ghidra](https://github.com/NationalSecurityAgency/ghidra) | Decompiler (optional) | Apache-2.0 |
| [pyghidra-mcp](https://github.com/clearbluejar/pyghidra-mcp) | Ghidra's tool server (optional) | Apache-2.0 |
| [SearXNG](https://github.com/searxng/searxng) | The lab's search engine | AGPL-3.0 |
| [Ollama](https://github.com/ollama/ollama) | Local models | MIT |
| [LibreChat](https://github.com/danny-avila/LibreChat) | Second chat app (optional) | MIT |
| [MongoDB](https://www.mongodb.com), [Meilisearch](https://github.com/meilisearch/meilisearch) | LibreChat's databases (optional) | SSPL-1.0, MIT |
| [Claude Code](https://www.anthropic.com/claude-code) | Coding agent (optional) | Anthropic's terms |
| [Gemini CLI](https://github.com/google-gemini/gemini-cli) | Coding agent (optional) | Apache-2.0 |
| [Antigravity CLI](https://antigravity.google) | Coding agent (optional) | Google's terms |
| [Ubuntu](https://ubuntu.com) cloud image | The sandbox and LAN worker VMs (optional) | Each package under its own license |
| [INetSim](https://www.inetsim.org) | The sandbox's fake internet | GPL-3.0 |
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | Runs the containers (Windows) | Docker Subscription Service Agreement |

## Libraries in ScopeLab's own code

| Library | License |
| --- | --- |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | MIT |
| [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python) | Apache-2.0 |
| [Starlette](https://github.com/encode/starlette), [Uvicorn](https://github.com/encode/uvicorn), [HTTPX](https://github.com/encode/httpx) | BSD-3-Clause |
| [PyYAML](https://github.com/yaml/pyyaml) | MIT |
| [cryptography](https://github.com/pyca/cryptography) | Apache-2.0 or BSD-3-Clause |
| [React](https://github.com/facebook/react), [Vite](https://github.com/vitejs/vite) | MIT |
| [Lucide](https://github.com/lucide-icons/lucide) | ISC |
| [marked](https://github.com/markedjs/marked) | MIT |
| [DOMPurify](https://github.com/cure53/DOMPurify) | Apache-2.0 or MPL-2.0 |

## Models

Models you download keep their makers' licenses (Apache 2.0, the Gemma terms, the Llama 3.1 Community License and
others); the Local models page shows each one's license and links its model page. Community builds (unrestricted and
security-tuned models) are made and published by their authors on Hugging Face, not by ScopeLab.
