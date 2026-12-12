"""Throwaway test of the workbench, deleting chats and the default chips (tests/integration/run.sh starts it)."""
import json
import subprocess
import threading
import time

import lib as L

L.login()

# 1. a new chat with no chips given gets the workbench by default
cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local"})["id"]
chat = L.call(f"/chats/{cid}")["chat"]
L.check("new chats get the workbench by default", "workbench" in chat["tools"])
t = L.last_text(L.turn(cid, "TOOLS"))
L.check("the model is offered the three workbench tools",
        all(n in t for n in ("workbench__run", "workbench__python", "workbench__write_file")))
L.check("chat's system prompt has the workbench line", "workbench__ tools write and run code" in chat["system"])


def call_tool(name, args):
    return L.last_text(L.turn(cid, f"CALL {name} {json.dumps(args)}"))


# 2. Python with the libraries, a plot saved as a file
r = call_tool("workbench__python", {"code": "import numpy, scipy, sympy, sklearn, Crypto, z3, pwn\nimport matplotlib.pyplot as plt\n"
                                            "print('big', 2**100)\nprint('primes', list(sympy.primerange(1, 30)))\n"
                                            "plt.plot([1, 2, 3]); plt.savefig('plot.png'); print('saved')"})
L.check("python runs with numpy/scipy/sympy/sklearn/pycryptodome/z3/pwntools", "big 1267650600228229401496703205376" in r and "exit code 0" in r)
L.check("python reports the plot it saved", "plot.png  (" in r)

# 3. write a C program, build and run it
r = call_tool("workbench__write_file", {"path": "hello/hello.c", "content": "#include <stdio.h>\nint main(void){puts(\"hello from C\");return 0;}\n"})
L.check("write_file writes in the work folder", "Wrote" in r and "hello/hello.c" in r)
r = call_tool("workbench__run", {"command": "cd hello && gcc -O2 -o hello hello.c && ./hello && node -e 'console.log(6*7)'"})
L.check("gcc builds and runs it; node works", "hello from C" in r and "42" in r and "exit code 0" in r)

# 4. isolation
r = call_tool("workbench__run", {"command": "id; touch /etc/x 2>&1; ls /run/workbench 2>&1; cat /proc/1/environ 2>&1 | head -c 50; echo"})
L.check("code runs as the unprivileged user run (uid 1500)", "uid=1500(run)" in r)
L.check("the system is read-only", "Read-only file system" in r)
L.check("code can't see the runner's socket", "Permission denied" in r)
r = call_tool("workbench__python", {"code": "import socket\nfor host in [('1.1.1.1', 80), ('192.0.2.1', 80)]:\n"
                                            "    try:\n        socket.create_connection(host, timeout=3); print('CONNECTED', host)\n"
                                            "    except OSError as e: print('blocked', host, e)\n"
                                            "try:\n    socket.getaddrinfo('example.com', 80); print('DNS WORKED')\nexcept OSError as e: print('no dns', e)"})
L.check("no internet, no LAN, no DNS", "CONNECTED" not in r and "DNS WORKED" not in r and r.count("blocked") == 2)
r = call_tool("workbench__write_file", {"path": "../other-project/x.txt", "content": "x"})
L.check("write_file refuses paths outside the project's folder", "Not written" in r)

# 5. time limit, leftovers, long output
r = call_tool("workbench__run", {"command": "sleep 30", "timeout_seconds": 3})
L.check("the time limit stops a command", "stopped after the 3s time limit" in r)
r = call_tool("workbench__run", {"command": "(sleep 300 &) ; nohup sleep 301 >/dev/null 2>&1 & echo started"})
L.check("background processes are stopped when the command ends", "started" in r and "background process" in r)
r = call_tool("workbench__run", {"command": "ps -u run -o comm= | grep -c sleep || true"})
L.check("nothing left running between calls", "\n0" in r or "stdout ---\n0" in r)
r = call_tool("workbench__run", {"command": "seq 1 200000"})
L.check("long output is cut and saved to a log file", "characters cut here" in r and ".workbench/logs/" in r)
files = L.sh("ls /workspace/work/default/.workbench/logs/ | head -3")
L.check("the log file exists in the work folder", ".out" in files)

# 6. Timeline records workbench use
ev = json.dumps(L.call("/timeline").get("items", []))
L.check("workbench runs show in the Timeline", "Ran in the workbench" in ev and "Ran Python in the workbench" in ev)

# 7. deleting chats
busy = L.call("/chats/new", {"provider": "jan", "model": "mock-local"})["id"]
L.call(f"/chats/{busy}/send", {"text": 'CALL workbench__run {"command": "sleep 6", "timeout_seconds": 20}'})
time.sleep(1.5)
try:
    L.call(f"/chats/{busy}/delete", {})
    L.check("a running chat can't be deleted", False)
except Exception as e:
    L.check("a running chat can't be deleted", "409" in str(e) or "still working" in str(e))
L.follow(busy)
n_before = len(L.call("/chats")["chats"])
L.call(f"/chats/{busy}/delete", {})
after = L.call("/chats")["chats"]
L.check("delete removes the chat", busy not in [c["id"] for c in after] and len(after) == n_before - 1)
ev = json.dumps(L.call("/timeline").get("items", []))
L.check("the Timeline records the deletion", "Deleted a chat" in ev)
# a lead with a helper sub-chat: both go
lead = L.call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["findings", "via-helpers"]})["id"]
L.turn(lead, "LEAN")
subs = [c["id"] for c in L.call("/chats")["chats"] if c.get("parent") == lead]
L.check("the lead has a helper sub-chat", len(subs) >= 1)
r = L.call(f"/chats/{lead}/delete", {})
left = [c["id"] for c in L.call("/chats")["chats"]]
L.check("deleting a lead deletes its helper sub-chats", lead not in left and not any(s in left for s in subs) and set(subs) <= set(r["deleted"]))
ids = [lead] + subs
code = ("import sqlite3, sys; ids = sys.argv[1:]; c = sqlite3.connect('/data/findings.db'); "
        "print(c.execute('select count(*) from chat_messages where chat_id in (%s)' % ','.join('?' * len(ids)), ids).fetchone()[0])")
n_msgs = subprocess.run(["docker", "exec", L.N, "python", "-c", code, *ids], capture_output=True, text=True).stdout.strip()
print("     messages left:", repr(n_msgs))
L.check("their messages are gone from the database", n_msgs == "0")

# 8. packages: pip and npm through the proxy, kept across a restart; nothing else online
cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local"})["id"]
r = call_tool("workbench__run", {"command": "pip install cowsay 2>&1 | tail -2 && python3 -c 'import cowsay; print(\"COWSAY\", cowsay.__name__)' && which python3", "timeout_seconds": 300})
L.check("pip install works and the package imports", "COWSAY cowsay" in r and "/opt/pkgs/venv/bin/python3" in r)
r = call_tool("workbench__run", {"command": "mkdir -p npmtest && cd npmtest && npm install is-number 2>&1 | tail -2 && node -e 'console.log(\"ISNUM\", require(\"is-number\")(5))'", "timeout_seconds": 300})
L.check("npm install works", "ISNUM true" in r)
r = call_tool("workbench__python", {"code": "import urllib.request\nfor u in ['https://pypi.org/simple/cowsay/', 'https://example.com/', 'https://github.com/', 'http://example.com/']:\n"
                                            "    try:\n        print('OPEN', u, urllib.request.urlopen(u, timeout=20).status)\n"
                                            "    except Exception as e:\n        print('BLOCKED', u, str(e)[:90])"})
L.check("the registry is reachable", "OPEN https://pypi.org/simple/cowsay/ 200" in r)
L.check("other sites are refused (403)", "BLOCKED https://example.com/" in r and "BLOCKED https://github.com/" in r and "403" in r)
L.check("plain HTTP is refused", "BLOCKED http://example.com/" in r)
subprocess.run(["docker", "restart", "scopelab-workbench-test"], capture_output=True)
time.sleep(5)
r = call_tool("workbench__run", {"command": "python3 -c 'import cowsay; print(\"STILL\", cowsay.__name__)'"})
L.check("installed packages are kept across a restart", "STILL cowsay" in r)
plog = subprocess.run(["docker", "logs", "scopelab-workbench-proxy-test"], capture_output=True, text=True).stdout
print("     proxy log:", " | ".join(l[26:110] for l in plog.splitlines()[-8:]))
L.check("the proxy logs what it allowed and refused", "ALLOWED pypi.org" in plog and "REFUSED example.com" in plog and "REFUSED github.com" in plog)

print("\nFAILED:" if L.fails else "\nALL OK", L.fails)
