# ScopeLab workbench: a Linux box where chats write and run code for anything (math, scripts, data, building and
# testing programs), not only security work. Build context is tools/.
#
# It has NO network at all (docker-compose: network_mode none): no internet, no LAN, no other containers. The
# console reaches it only through a Unix socket on a shared volume (runner.py). Package installs (pip, npm) go out
# through pkgproxy.py, which runs from this same image in its own container (scopelab-workbench-proxy) and lets
# through only package registries; installs are kept in /opt/pkgs (a volume). Code runs as the unprivileged user
# "run" in /workspace/work/<project>/, one command at a time, with a time limit; the container has CPU, memory and
# process limits. The tools people usually need are preinstalled.

FROM docker.io/library/python:3.13-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential cmake pkg-config gdb git jq sqlite3 file xxd bc zip unzip p7zip-full less procps \
      nodejs npm libgmp-dev libmpfr-dev libmpc-dev \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
      numpy scipy pandas matplotlib pillow sympy networkx scikit-learn statsmodels \
      cryptography pycryptodome gmpy2 ecdsa z3-solver capstone unicorn pwntools \
      pyyaml tabulate rich beautifulsoup4 lxml requests tqdm ipython

# "run" executes chat code; the runner (root, few capabilities) only listens on the socket and starts commands as it.
# Group 999 is the console's user: only it may open the socket.
RUN groupadd -g 1500 run && useradd -u 1500 -g 1500 -m -d /home/run -s /bin/bash run \
 && groupadd -g 999 console \
 && mkdir -p /workspace/work /run/workbench /run/pkgproxy /opt/pkgs \
 && chown 1500:1500 /opt/pkgs && chown 65534:65534 /run/pkgproxy

COPY workbench/runner.py workbench/pkgproxy.py /opt/workbench/

ENV MPLBACKEND=Agg PYTHONUNBUFFERED=1
CMD ["python", "/opt/workbench/runner.py"]
