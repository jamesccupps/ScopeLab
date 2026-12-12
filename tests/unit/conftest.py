"""Unit tests run against the source directly (no containers): tools/common and tools/console/app on the path, and
every path the console would use pointed into a temporary folder."""
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
_tmp = pathlib.Path(tempfile.mkdtemp(prefix="scopelab-unit-"))
os.environ.setdefault("SCOPELAB_DB", str(_tmp / "findings.db"))
os.environ.setdefault("SCOPELAB_WORKSPACE", str(_tmp / "workspace"))
os.environ.setdefault("SCOPELAB_SCOPE_DIR", str(_tmp / "scope"))
os.environ.setdefault("SCOPELAB_SCOPE_FILE", str(_tmp / "scope" / "scope.yaml"))
os.environ.setdefault("SCOPELAB_CONTEXT_FILE", str(ROOT / "context" / "SCOPELAB.md"))
os.environ.setdefault("SCOPELAB_HARDWARE_FILE", str(_tmp / "hardware.json"))
os.environ.setdefault("SCOPELAB_SANDBOX_KEY", str(_tmp / "no-sandbox-key"))
for d in (ROOT / "tools" / "common", ROOT / "tools" / "console" / "app", ROOT / "tools"):
    sys.path.insert(0, str(d))
