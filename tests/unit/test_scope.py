"""The scope check: what's in, what's out, targets found inside free-form commands."""
import pathlib

import pytest

import scope as s

FIXTURE = """targets:
  - 10.99.0.0/24
  - host: lab-device.internal.test
    note: test host
  - target: 10.88.0.0/24
    until: 2020-01-01
  - "*.wild.example"
exclude:
  - 10.99.0.1
"""


@pytest.fixture()
def sc(tmp_path: pathlib.Path):
    f = tmp_path / "scope.yaml"
    f.write_text(FIXTURE, encoding="utf-8")
    return s.load(str(f))


@pytest.fixture()
def empty(tmp_path: pathlib.Path):
    f = tmp_path / "empty.yaml"
    f.write_text("targets: []\nexclude: []\n", encoding="utf-8")
    return s.load(str(f))


def test_empty_scope_blocks_everything_but_loopback(empty):
    assert s.check("192.0.2.1", empty)[0] is False
    assert s.check("127.0.0.1", empty)[0] is True
    assert s.check("example.com", empty)[0] is False


def test_file_errors_and_expiry(sc):
    assert sc.errors == ["*.wild.example: wildcards are not supported; list each host name"]
    assert [e.split(" ")[0] for e in sc.expired] == ["10.88.0.0/24"]


@pytest.mark.parametrize("target, allowed", [
    ("10.99.0.5", True),                    # in scope
    ("10.99.0.1", False),                   # excluded
    ("10.99.0.0/25", False),                # overlaps the exclusion
    ("10.99.0.128/25", True),               # inside the scope, clear of the exclusion
    ("10.99.0.0/16", False),                # bigger than the scope
    ("10.99.1.5", False),                   # out of scope
    ("10.88.0.5", False),                   # expired
    ("http://10.99.0.5:8080/admin", True),  # URL with a port
    ("10.99.0.5:443", True),                # host:port
    ("lab-device.internal.test", True),     # listed host name
    ("other.internal.test", False),         # unlisted host name
])
def test_check(sc, target, allowed):
    assert s.check(target, sc)[0] is allowed


def test_targets_in_commands(sc):
    text = "nmap -sV 10.99.0.5 -oX out.xml; cat report.txt scan.nmap; curl -s https://example.com/a; ping 10.99.1.9"
    assert s.targets_in_text(text) == ["example.com", "10.99.0.5", "10.99.1.9"]
    ok, _, bad = s.check_text(text, sc)
    assert ok is False and len(bad) == 2


@pytest.mark.parametrize("command", [
    "strings -n 8 firmware.bin | grep -i passw > notes.txt",
    "tshark -r /workspace/samples/cap.pcapng -q -z conv,tcp",
])
def test_file_only_commands_have_no_targets(command):
    assert s.targets_in_text(command) == []


def test_code_and_variables_are_not_refused(sc):
    assert s.check_text("python3 -c \"import urllib.request as u; u.urlopen(x)\"", sc)[0] is True
    assert s.check_text("curl http://$h/", sc)[0] is True


@pytest.mark.parametrize("host_dir, want", [
    ("'D:\\ScopeLab'", "D:\\ScopeLab\\workspace\\work\\x\\a\\b.txt"),
    ("C:/Users/me/ScopeLab", "C:\\Users\\me\\ScopeLab\\workspace\\work\\x\\a\\b.txt"),
    ("/opt/ScopeLab/", "/opt/ScopeLab/workspace/work/x/a/b.txt"),
    ("", "<ScopeLab folder>/workspace/work/x/a/b.txt"),
])
def test_host_path(monkeypatch, host_dir, want):
    monkeypatch.setattr(s, "HOST_DIR", host_dir.strip().strip("'\"").rstrip("\\/"))
    assert s.host_path("workspace", "work/x", "a/b.txt") == want
