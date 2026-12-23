"""Build, execute and package the Windows EXE. A failed smoke test prevents release."""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts" / "windows"
BUILD = ROOT / "build" / "windows"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def run(*args: str) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def port(kind=socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(base: str, path: str, body=None, method=None):
    headers = {"X-Workbench-Request": "1"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with HTTP.open(req, timeout=20) as response:
            raw = response.read()
            return json.loads(raw) if "application/json" in response.headers.get("Content-Type", "") else raw
    except urllib.error.HTTPError as exc:
        raise AssertionError(f"{method or 'GET'} {path}: {exc.code}: {exc.read().decode('utf-8', 'replace')}") from exc


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        value = attrs.get("src") if tag == "script" else attrs.get("href") if tag == "link" else None
        if value and value.startswith("/") and not value.startswith("//"):
            self.paths.append(value)


def kill(process):
    if process.poll() is None:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def smoke(executable: Path, role: str) -> dict:
    for flag in ("--help", "--version"):
        result = subprocess.run([str(executable), flag], capture_output=True, text=True, encoding="utf-8", timeout=90)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "BACnet" in result.stdout
    results = {"role": role, "platform": platform.platform(), "checks": ["help", "version"]}
    with ExitStack() as stack:
        processes = []
        endpoints = []
        udp_ports = []
        states = []
        for index in range(2):
            state = BUILD / "smoke data 日本語" / f"{role}-{index}"
            states.append(state)
            http_port = port()
            udp_port = 47808 if role == "client" and index == 1 else port(socket.SOCK_DGRAM)
            while udp_port in udp_ports or (index == 0 and udp_port == 47808):
                udp_port = port(socket.SOCK_DGRAM)
            udp_ports.append(udp_port)
            base = f"http://127.0.0.1:{http_port}"
            endpoints.append(base)
            env = os.environ.copy()
            env.update(BACNET_ADDRESS=f"127.0.0.1:{udp_port}", BACNET_DEVICE_INSTANCE=str(810001 + index),
                       BACNET_AUTOSTART="false", PYTHONPATH="", PYTHONHOME="", PATH=os.environ.get("SystemRoot", r"C:\Windows") + r"\System32")
            log = stack.enter_context((OUT / f"smoke-{index}.log").open("w", encoding="utf-8"))
            command = [str(executable), "--no-browser", "--host", "127.0.0.1", "--port", str(http_port), "--state-dir", str(state)]
            process = subprocess.Popen(command, cwd=BUILD, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            stack.callback(kill, process)
            processes.append((process, command, env, log))
            deadline = time.monotonic() + 90
            while True:
                assert process.poll() is None, f"EXE exited: see smoke-{index}.log"
                try:
                    health = request(base, "/health")
                    assert health["role"] == role and health["status"] == "ok"
                    break
                except (OSError, AssertionError):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.25)
            page = request(base, "/")
            parser = Assets()
            parser.feed(page.decode("utf-8"))
            assert parser.paths, "UI does not contain bundled assets"
            for path in parser.paths:
                assert request(base, path), path
            network = request(base, "/api/network")
            assert network["interfaces"], "Windows NIC enumeration returned no interfaces"
            assert request(base, "/api/catalog")["services"]
            request(base, "/api/runtime/start", {}, "POST")
            assert request(base, "/ready")["transport_ready"]
        results["checks"] += ["clean-PATH startup", "Japanese/space data path", "health role", "HTML and referenced assets", "Windows NIC enumeration", "catalog", "BACnet UDP startup"]
        found = request(endpoints[0], "/api/discover", {"address": f"127.0.0.1:{udp_ports[1]}", "low": 810002, "high": 810002, "timeout": 1}, "POST")
        assert "810002" in json.dumps(found), found
        read = request(endpoints[0], "/api/read", {"address": f"127.0.0.1:{udp_ports[1]}", "object_id": "device,810002", "property_id": "object-name"}, "POST")
        assert f"Workbench {role.title()}" in json.dumps(read), read
        results["checks"] += ["real inter-process Who-Is/I-Am", "real inter-process ReadProperty"]
        if role == "client":
            auto = request(endpoints[0], "/api/discover", {"address": "*", "timeout": 1}, "POST")
            assert any(row["instance"] == 810002 for row in auto["items"]), auto
            results["checks"].append("automatic discovery from a separate source port to local UDP 47808")
        process, command, env, log = processes[0]
        duplicate = list(command)
        duplicate[duplicate.index("--port") + 1] = str(port())
        rejected = subprocess.run(duplicate, cwd=BUILD, env=env, capture_output=True,
                                  text=True, encoding="utf-8", timeout=90)
        assert rejected.returncode != 0, "Two EXEs opened the same state directory"
        assert "Only one Workbench" in rejected.stdout + rejected.stderr
        assert request(endpoints[0], "/health")["status"] == "ok"
        results["checks"].append("second-process state lock protection")
        for base in endpoints:
            request(base, "/api/runtime/stop", {"confirm": "STOP"}, "POST")
        current = request(endpoints[0], "/api/profile")
        current["profile"]["device"]["name"] = "Windows persistence smoke"
        request(endpoints[0], "/api/profile", {"expected_revision": current["revision"], "profile": current["profile"], "confirm": "SAVE"}, "PUT")
        kill(process)
        second = subprocess.Popen(command, cwd=BUILD, env=env, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        stack.callback(kill, second)
        deadline = time.monotonic() + 90
        while True:
            assert second.poll() is None, "EXE failed to restart"
            try:
                saved = request(endpoints[0], "/api/profile")
                assert saved["profile"]["device"]["name"] == "Windows persistence smoke", saved
                break
            except (OSError, AssertionError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)
        assert (states[0] / "workbench.sqlite3").is_file()
        results["checks"].append("configuration persists after process restart")
    results["passed"] = True
    return results


def notices() -> str:
    chunks = ["Third-party notices for the build environment. Some build-only tools are not distributed in the executable.\n"]
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.exists():
        chunks.append("Python\n" + python_license.read_text(encoding="utf-8", errors="replace"))
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata.get("Name", "")):
        chunks.append(f"\n{'=' * 72}\n{dist.metadata.get('Name')} {dist.version}\nLicense: {dist.metadata.get('License-Expression') or dist.metadata.get('License', 'See package source')}\n")
        for item in dist.files or []:
            if any(word in Path(str(item)).name.lower() for word in ("license", "copying", "notice")):
                path = Path(dist.locate_file(item))
                if path.is_file() and path.stat().st_size < 1_000_000:
                    chunks.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(chunks)


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise SystemExit("Build on Windows x64 using 64-bit Python 3.13")
    manifest = json.loads((ROOT / "packaging" / "windows-release.json").read_text(encoding="utf-8"))
    role, version = manifest["role"], manifest["version"]
    assert role in {"server", "client"}
    assert all(part.isdigit() for part in version.split(".")) and len(version.split(".")) == 3
    OUT.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    name = f"BACnet-{role.title()}-windows-x64"
    entry = BUILD / "entry.py"
    entry.write_text(f"from windows_launcher import main\nif __name__ == '__main__':\n    main({role!r})\n", encoding="utf-8")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console", "--noupx",
        "--name", name, "--distpath", str(OUT), "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD),
        "--paths", str(ROOT / "packaging"), "--collect-all", "workbench", "--collect-all", "bacpypes3",
        "--collect-all", "ifaddr", "--collect-all", "websockets", "--collect-submodules", "uvicorn",
        "--recursive-copy-metadata", "bacnet-workbench-core", str(entry))
    exe = OUT / (name + ".exe")
    try:
        evidence = smoke(exe, role)
    except BaseException:
        for log in sorted(OUT.glob("smoke-*.log")):
            print(log.name + "\n" + log.read_text(encoding="utf-8", errors="replace"), flush=True)
        raise
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    core_lock = ROOT / "core.lock.json"
    build_info = {"version": version, "role": role, "source_commit": commit,
        "core_commit": json.loads(core_lock.read_text(encoding="utf-8"))["commit"] if core_lock.exists() else commit,
        "built_at_utc": datetime.now(timezone.utc).isoformat(), "python": sys.version,
        "pyinstaller": metadata.version("pyinstaller"), "smoke_test": evidence,
        "dependencies": {d.metadata["Name"]: d.version for d in metadata.distributions()}}
    (OUT / "BUILD-INFO.json").write_text(json.dumps(build_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT / "THIRD-PARTY-NOTICES.txt").write_text(notices(), encoding="utf-8")
    shutil.copyfile(ROOT / "packaging" / "README-Windows.txt", OUT / "README-Windows.txt")
    archive = OUT / f"BACnet-{role.title()}-{version}-windows-x64.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in (exe, OUT / "README-Windows.txt", OUT / "BUILD-INFO.json", OUT / "THIRD-PARTY-NOTICES.txt"):
            bundle.write(path, arcname=f"BACnet-{role.title()}/{path.name}")
    sums = []
    for path in (exe, archive, OUT / "BUILD-INFO.json", OUT / "THIRD-PARTY-NOTICES.txt"):
        with path.open("rb") as stream:
            sums.append(hashlib.file_digest(stream, "sha256").hexdigest() + "  " + path.name)
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="ascii")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
