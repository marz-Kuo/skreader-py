"""Opt-in checks of the built service without Python or Conda on PATH."""

import json
import os
import socket
import subprocess
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import pytest


@pytest.fixture
def executable():
    exe_path = os.environ.get("SKREADER_EXE")
    if not exe_path:
        pytest.skip("Set SKREADER_EXE to the built executable")
    executable = Path(exe_path).resolve()
    assert executable.is_file(), executable
    return executable


@pytest.fixture
def standalone_env():
    env = os.environ.copy()
    if os.name == "nt":
        env = {name.upper(): value for name, value in env.items()}
    for name in list(env):
        if name.startswith(("PYTHON", "CONDA")):
            del env[name]
    if os.name == "nt":
        env["PATH"] = str(Path(env["SYSTEMROOT"]) / "System32")
    else:
        env["PATH"] = "/usr/bin:/bin"
    return env


def test_help(executable, standalone_env, tmp_path):
    process = subprocess.run(
        [str(executable), "--help"],
        cwd=tmp_path,
        env=standalone_env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert process.returncode == 0, process.stderr
    assert "--host" in process.stdout
    assert "--port" in process.stdout


def wait_for_status(process, port):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        assert process.poll() is None, "Executable exited before serving HTTP"
        try:
            with urlopen(f"http://127.0.0.1:{port}/status", timeout=1) as reply:
                return json.load(reply)
        except (URLError, TimeoutError):
            time.sleep(0.1)
    pytest.fail("Executable did not serve /status within 60 seconds")


def stop_service(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        # A one-file Windows bundle has a bootloader and a server process.
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        subprocess.run(
            [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=True,
            timeout=10,
        )
    else:
        process.terminate()
    process.wait(timeout=45)


def test_http_endpoints(executable, standalone_env, tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with (tmp_path / "server.log").open("w+") as log:
        process = subprocess.Popen(
            [str(executable), "--port", str(port)],
            cwd=tmp_path,
            env=standalone_env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            status = wait_for_status(process, port)
            assert status["code"] == 0
            assert isinstance(status["data"]["measuring"], bool)
            assert status["data"]["last_error"] != "device worker failed"
            for route in ("/docs", "/openapi.json"):
                with urlopen(f"http://127.0.0.1:{port}{route}") as reply:
                    assert reply.status == 200
        finally:
            stop_service(process)
            log.seek(0)
            output = log.read()
            assert "No backend available" not in output, output
            assert "Traceback" not in output, output


def test_occupied_port_exits(executable, standalone_env, tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        process = subprocess.run(
            [str(executable), "--port", str(listener.getsockname()[1])],
            cwd=tmp_path,
            env=standalone_env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    assert process.returncode != 0
    assert (
        "address already in use" in process.stderr.lower()
        or "10048" in process.stderr
    )
