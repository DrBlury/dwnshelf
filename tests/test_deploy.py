"""Deployment control-flow regressions; never connect to a NAS or invoke Docker."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy-nas.sh"


def executable(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


@pytest.mark.parametrize("dirty,port", [(True, "8080"), (False, "0"), (False, "65536"), (False, "8080;touch injected")])
def test_deploy_rejects_unreviewed_checkout_and_unsafe_port_before_remote_work(tmp_path, dirty, port):
    key = tmp_path / "key"
    key.touch()
    log = tmp_path / "remote"
    executable(tmp_path / "git", f'#!/bin/sh\nif [ "$1" = status ]; then echo {"dirty" if dirty else ""}; fi\n')
    for command in ("ssh", "task"):
        executable(tmp_path / command, f'#!/bin/sh\ntouch "{log}"\nexit 1\n')
    result = subprocess.run(["bash", str(SCRIPT)], env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "NAS_HOST": "test.invalid", "NAS_SSH_KEY": str(key), "NAS_PORT": port}, capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert not log.exists()
    assert "uncommitted changes" in result.stderr if dirty else "NAS_PORT" in result.stderr


def test_remote_arguments_preserve_shell_metacharacters(tmp_path):
    argument = str(tmp_path / "media's $(touch injected) folder")
    helper = next(line for line in SCRIPT.read_text().splitlines() if line.startswith("remote_command()"))
    result = subprocess.run(["bash", "-c", helper + '\nremote_command bash -s -- "$1"', "test", argument], capture_output=True, text=True, check=True)
    assert shlex.split(result.stdout) == ["bash", "-s", "--", argument]
    assert not (tmp_path / "injected").exists()


@pytest.mark.parametrize("failure", ["none", "start", "before_create", "rename", "backup", "unhealthy", "remove"])
def test_remote_replacement_preserves_config_and_rolls_back_in_order(tmp_path, failure):
    log = tmp_path / "calls.jsonl"
    marker = tmp_path / "renamed"
    executable(tmp_path / "docker", f'''#!{sys.executable}
import json, os, pathlib, sys
args = sys.argv[1:]
with open(os.environ["DOCKER_LOG"], "a") as file:
    file.write(json.dumps(args) + "\\n")
failure = os.environ["FAILURE"]
marker = pathlib.Path(os.environ["RENAMED"])
if args[0] == "inspect":
    if "--format" not in args:
        sys.exit(0 if marker.exists() else 1)
    template = args[-1]
    if template == "{{{{.Image}}}}": print("old-image")
    elif "Config.User" in template: print("1234:5678")
    elif "NetworkMode" in template: print("private-network")
    elif "HostIp" in template: print("127.0.0.1")
    elif "Config.Env" in template: print("DWNSHELF_SITE_NAME=Test\\nDWNSHELF_PLUGIN_COOKIE_FILE=/data/custom.txt\\nTZ=UTC")
    else: print("healthy" if failure == "none" else "unhealthy")
elif args[0] == "rename":
    if "rollback" in args[-1]:
        if failure == "rename": sys.exit(1)
        marker.touch()
    else: marker.unlink()
elif args[0] == "run":
    if "--rm" in args and args[-2] == "/data/dwnshelf.sqlite3" and failure == "backup": sys.exit(1)
    if "-d" in args and failure in ("start", "before_create", "remove"): sys.exit(1)
elif args[0] == "rm" and failure in ("remove", "before_create"): sys.exit(1)
elif args[0] == "ps" and failure == "remove": print("app")
''')
    remote = SCRIPT.read_text().split("<<'REMOTE_DEPLOY'\n", 1)[1].split("\nREMOTE_DEPLOY", 1)[0]
    args = ["bash", "-s", "--", "app", "new-image", "test", "8081", "/data host", "/media host", "/imports", "/cookies"]
    result = subprocess.run(args, input=remote, env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "DOCKER_LOG": str(log), "FAILURE": failure, "RENAMED": str(marker)}, capture_output=True, text=True, check=False)
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert result.returncode == 0 if failure == "none" else result.returncode != 0
    stop = next(index for index, call in enumerate(calls) if call[0] == "stop")
    backup = next(index for index, call in enumerate(calls) if call[:2] == ["run", "--rm"])
    assert stop < backup
    replacements = [call for call in calls if call[:2] == ["run", "-d"]]
    if replacements:
        replacement = replacements[0]
        for flag, value in (("--user", "1234:5678"), ("--network", "private-network"), ("-p", "127.0.0.1:8081:8080")):
            assert replacement[replacement.index(flag) + 1] == value
        assert not Path(replacement[replacement.index("--env-file") + 1]).exists()
    restores = [index for index, call in enumerate(calls) if call[:2] == ["run", "--rm"] and call[-1] == "/data/dwnshelf.sqlite3"]
    starts = [index for index, call in enumerate(calls) if call[0] == "start"]
    if failure in ("none", "remove"):
        assert not restores and not starts
    elif failure == "backup":
        assert not restores and starts
    else:
        assert restores and starts and restores[0] < starts[0]
    if failure in ("start", "unhealthy"):
        removed = next(index for index, call in enumerate(calls) if call[0] == "rm")
        assert removed < restores[0]


@pytest.mark.parametrize("mismatch", [None, "database", "mount", "extra_mount", "ports", "networks", "stopped"])
def test_preflight_rejects_storage_or_network_drift(tmp_path, mismatch):
    destinations = ["/data", "/library", "/imports", "/cookies/cookie.txt"]
    mounts = []
    sources = []
    for index, destination in enumerate(destinations):
        source = tmp_path / f"mount-{index}"
        source.mkdir()
        sources.append(str(source))
        mounts.append({"Type": "bind", "Source": str(source), "Destination": destination})
    config = {
        "Config": {"Env": ["DWNSHELF_DATABASE=/data/dwnshelf.sqlite3"]},
        "Mounts": mounts,
        "NetworkSettings": {"Networks": {"private": {}}},
        "HostConfig": {"PortBindings": {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]}},
        "State": {"Running": True},
    }
    if mismatch == "database":
        config["Config"]["Env"] = ["DWNSHELF_DATABASE=/data/custom.sqlite3"]
    elif mismatch == "mount":
        mounts[0]["Source"] = str(tmp_path / "different")
    elif mismatch == "extra_mount":
        mounts.append({"Type": "bind", "Source": str(tmp_path), "Destination": "/secrets"})
    elif mismatch == "ports":
        config["HostConfig"]["PortBindings"]["8080/tcp"].append({"HostIp": "", "HostPort": "8081"})
    elif mismatch == "networks":
        config["NetworkSettings"]["Networks"]["other"] = {}
    elif mismatch == "stopped":
        config["State"]["Running"] = False
    preflight = SCRIPT.read_text().split("<<'PY_PREFLIGHT'\n", 1)[1].split("\nPY_PREFLIGHT", 1)[0]
    result = subprocess.run([sys.executable, "-c", preflight, "app", *sources], input=json.dumps([config]), capture_output=True, text=True, check=False)
    assert result.returncode == 0 if mismatch is None else result.returncode != 0
    if mismatch is not None:
        assert "Deployment stopped" in result.stderr


@pytest.mark.parametrize("failure", [None, "missing_before", "missing_after", "inspect", "exec"])
def test_preflight_uses_container_python_and_checks_host_mounts(tmp_path, failure):
    mounts = []
    sources = []
    for index, destination in enumerate(("/data", "/library", "/imports", "/cookies/cookie.txt")):
        source = tmp_path / f"mount {index} ' quoted"
        source.mkdir()
        sources.append(str(source))
        mounts.append({"Type": "bind", "Source": str(source), "Destination": destination})
    config = {
        "Config": {"Env": ["DWNSHELF_DATABASE=/data/dwnshelf.sqlite3"]},
        "Mounts": mounts,
        "NetworkSettings": {"Networks": {"private": {}}},
        "HostConfig": {"PortBindings": {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]}},
        "State": {"Running": True},
    }
    log = tmp_path / "calls.jsonl"
    executable(tmp_path / "docker", f'''#!{sys.executable}
import json, os, pathlib, subprocess, sys
args = sys.argv[1:]
with open({str(log)!r}, "a") as file:
    file.write(json.dumps(args[:4]) + "\\n")
failure = {failure!r}
if args[0] == "inspect":
    if failure == "inspect": sys.exit(1)
    print({json.dumps([config])!r})
elif args[:4] == ["exec", "-i", "app", "python"]:
    if failure == "exec": sys.exit(1)
    result = subprocess.run([sys.executable, *args[4:]], check=False)
    if failure == "missing_after": pathlib.Path({sources[0]!r}).rmdir()
    sys.exit(result.returncode)
else: sys.exit(2)
''')
    # Only cat and the Docker stub exist on PATH: host python/python3 cannot run.
    (tmp_path / "cat").symlink_to("/bin/cat")
    if failure == "missing_before":
        Path(sources[0]).rmdir()
    remote = SCRIPT.read_text().split("<<'REMOTE_PREFLIGHT'\n", 1)[1].split("\nREMOTE_PREFLIGHT", 1)[0]
    result = subprocess.run(["/bin/bash", "-s", "--", "app", *sources], input=remote, env={**os.environ, "PATH": str(tmp_path)}, capture_output=True, text=True, check=False)
    assert result.returncode == 0 if failure is None else result.returncode != 0
    if failure == "missing_before":
        assert not log.exists()
    else:
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        assert ["inspect", "app"] in calls
        assert ["exec", "-i", "app", "python"] in calls
    if failure in ("missing_before", "missing_after"):
        assert "host mount source is missing" in result.stderr
