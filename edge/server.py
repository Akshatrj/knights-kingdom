"""Manual lifecycle supervisor. Stores no prompts, API keys, or raw llama logs."""

import argparse
import contextlib
import fcntl
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time

from .client import Client
from .config import ROOT, Config, EdgeError, atomic_json, key_path, read_key, state_dir
from .models import model_info, model_path, validate
from .preflight import collect


def settings():
    try:
        threads = int(os.environ.get("LLM_THREADS", "4"))
        context = int(os.environ.get("LLM_CTX", "1024"))
        port = int(os.environ.get("LLM_PORT", "8081"))
        startup = float(os.environ.get("LLM_START_TIMEOUT", "180"))
        if not (
            1 <= threads <= 8 and 256 <= context <= 8192 and 1024 <= port <= 65535 and startup > 0
        ):
            raise ValueError
    except ValueError:
        raise EdgeError(
            "Invalid threads (1–8), context (256–8192), port or startup timeout"
        ) from None
    host = os.environ.get("LLM_HOST", "127.0.0.1")
    if host != "127.0.0.1" and os.environ.get("LLM_ALLOW_NETWORK") != "1":
        raise EdgeError(
            "Non-loopback binding requires LLM_ALLOW_NETWORK=1; HTTP exposes keys on untrusted LANs"
        )
    if not re.fullmatch(r"[0-9.]+", host):
        raise EdgeError("Server bind host must be an IPv4 address; default 127.0.0.1")
    return dict(host=host, port=port, threads=threads, context=context, startup=startup)


def build_command(binary, help_text, info, config, host):
    # Fail closed when core controls are absent; optional flags only when advertised.
    required = [
        "--model",
        "--host",
        "--port",
        "--ctx-size",
        "--threads",
        "--n-gpu-layers",
        "--api-key-file",
    ]
    flags = set(re.findall(r"--[a-z][a-z0-9-]*", help_text))
    missing = [f for f in required if f not in flags]
    if missing:
        raise EdgeError(
            "Unsupported llama-server flags: "
            + ", ".join(missing)
            + "; update llama-cpp and save --help output"
        )
    cmd = [
        binary,
        "--model",
        str(model_path(info)),
        "--host",
        host,
        "--port",
        str(config["port"]),
        "--ctx-size",
        str(config["context"]),
        "--threads",
        str(config["threads"]),
        "--n-gpu-layers",
        "0",
        "--api-key-file",
        str(key_path()),
    ]
    for flag, value in (("--parallel", "1"), ("--batch-size", "128"), ("--ubatch-size", "128")):
        if flag in flags:
            cmd.extend([flag, value])
    for flag in ("--metrics", "--log-disable", "--no-webui", "--perf"):
        if flag in flags:
            cmd.append(flag)
    return cmd


def load_state():
    try:
        return json.loads((state_dir() / "server.json").read_text())
    except (OSError, ValueError):
        return {}


def owned(state):
    pid = state.get("pid", 0)
    token = state.get("token", "")
    if not isinstance(pid, int) or pid <= 1 or not token:
        return False
    try:
        cmd = subprocess.check_output(["ps", "-p", str(pid), "-o", "args="], text=True, timeout=3)
        return "edge.server" in cmd and f"--supervise {token}" in cmd
    except (OSError, subprocess.SubprocessError):
        return False


@contextlib.contextmanager
def lock():
    with (state_dir() / "lifecycle.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def status():
    state = load_state()
    alive = owned(state)
    return {
        k: v
        for k, v in {
            **state,
            "running": alive,
            "status": state.get("status", "stopped") if alive else "stopped",
        }.items()
        if k != "token"
    }


def start():
    with lock():
        old = load_state()
        if owned(old):
            raise EdgeError("Server already running; use status-server.sh or stop-server.sh")
        config = settings()
        info = model_info(os.environ.get("LLM_MODEL_ID"))
        if not validate(model_path(info), info):
            raise EdgeError("Model integrity failed or missing; run scripts/download-model.sh")
        ram = collect()["available_ram_mb"]
        if ram is not None and ram < info["min_available_mb"]:
            raise EdgeError(
                "Insufficient available RAM for this profile; "
                "use 0.6B, close apps and rerun preflight"
            )
        if info["min_available_mb"] > 1536 and ram is None:
            raise EdgeError("Optional 1.7B profile requires measured available RAM")
        read_key(create=True)
        binary = shutil.which(os.environ.get("LLAMA_SERVER_BIN", "llama-server"))
        if not binary:
            raise EdgeError("llama-server not found; run scripts/install-termux.sh")
        try:
            help_text = subprocess.check_output(
                [binary, "--help"], text=True, stderr=subprocess.STDOUT, timeout=15
            )
        except (OSError, subprocess.SubprocessError):
            raise EdgeError("Could not inspect llama-server --help") from None
        build_command(binary, help_text, info, config, "127.0.0.1")
        try:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(("127.0.0.1", config["port"]))
        except OSError:
            raise EdgeError(
                "Server port already in use; stop the old server or change LLM_PORT"
            ) from None
        token = secrets.token_hex(16)
        atomic_json(
            state_dir() / "launch.json",
            {"binary": binary, "help": help_text, "config": config, "info": info},
        )
        proc = subprocess.Popen(
            [sys.executable, "-m", "edge.server", "--supervise", token],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = time.monotonic() + config["startup"] * 2 + 10
        while time.monotonic() < deadline:
            state = load_state()
            if state.get("token") == token:
                if state.get("status") == "ready" and owned(state):
                    return status()
                if state.get("status") in ("failed", "stopped"):
                    raise EdgeError(state.get("error", "Server stopped during startup"))
            if proc.poll() is not None:
                raise EdgeError("Supervisor exited; inspect the private server state")
            time.sleep(0.1)
        proc.terminate()
        raise EdgeError(
            "Startup timed out; try LLM_THREADS=2, smaller context and check available RAM"
        )


def stop():
    with lock():
        state = load_state()
        if not owned(state):
            return {
                "status": "stopped",
                "note": "No owned live process; stale PID was not signalled",
            }
        os.kill(state["pid"], signal.SIGTERM)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if not owned(state):
                return {"status": "stopped"}
            time.sleep(0.1)
        raise EdgeError(
            "Supervisor did not stop; inspect it manually (no unrelated PID was killed)"
        )


def supervise(token):
    launch = json.loads((state_dir() / "launch.json").read_text())
    config, info = launch["config"], launch["info"]
    state = dict(
        pid=os.getpid(),
        token=token,
        status="starting",
        started_at=time.time(),
        model=info["filename"],
        **config,
    )
    child = None
    stopping = False

    def save():
        atomic_json(state_dir() / "server.json", state)

    def terminate(*_):
        nonlocal stopping
        stopping = True
        if child and child.poll() is None:
            child.terminate()

    def finish_child():
        if child and child.poll() is None:
            child.terminate()
            try:
                child.wait(5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(5)

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    save()
    try:
        # Always validate real authentication on loopback before permitting a LAN/tailnet bind.
        hosts = ["127.0.0.1"] if config["host"] == "127.0.0.1" else ["127.0.0.1", config["host"]]
        for host in hosts:
            cmd = build_command(launch["binary"], launch["help"], info, config, host)
            child = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            probe_host = "127.0.0.1" if host == "0.0.0.0" else host
            client = Client(Config(f"http://{probe_host}:{config['port']}", read_key(), 3))
            deadline = time.monotonic() + config["startup"]
            ready = False
            while time.monotonic() < deadline and not stopping:
                if child.poll() is not None:
                    raise EdgeError(
                        f"llama-server exited ({child.returncode}); "
                        "check RAM, port, model and --help"
                    )
                try:
                    client.health()
                    ready = True
                    break
                except EdgeError:
                    time.sleep(0.2)
            if stopping:
                break
            if not ready:
                raise EdgeError(
                    "Model load timeout; reduce threads/context and inspect available RAM"
                )
            # Health can be open; only an inference call establishes auth behavior.
            client.config.timeout = config["startup"]
            client.auth_check()
            if host != hosts[-1]:
                finish_child()
        if not stopping:
            state["status"] = "ready"
            save()
            child.wait()
            if not stopping:
                raise EdgeError(
                    f"llama-server exited ({child.returncode}); Android/OOM termination is possible"
                )
        state["status"] = "stopped"
    except (EdgeError, OSError) as e:
        state.update(status="failed", error=str(e))
    finally:
        finish_child()
        state["stopped_at"] = time.time()
        save()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", nargs="?", choices=["start", "stop", "status", "keygen"])
    p.add_argument("--supervise")
    args = p.parse_args()
    try:
        if args.supervise:
            supervise(args.supervise)
        elif args.action == "keygen":
            read_key(create=True)
            print("Private API key is ready; contents are never printed")
        else:
            print(
                json.dumps(
                    {"start": start, "stop": stop, "status": status}[args.action](), indent=2
                )
            )
    except (EdgeError, OSError) as e:
        p.exit(1, f"error: {e}\n")


if __name__ == "__main__":
    main()
