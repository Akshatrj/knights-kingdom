import os
import re
import shutil
import subprocess
import sys

from . import recorder
from .config import EdgeError
from .models import model_info, model_path, require_ram, validate
from .preflight import collect


def main():
    try:
        info = model_info(os.environ.get("LLM_MODEL_ID"))
        path = model_path(info)
        if not validate(path, info):
            raise EdgeError("Model integrity failed; run scripts/download-model.sh")
        context = int(os.environ.get("LLM_CTX", "1024"))
        if not 256 <= context <= 8192:
            raise EdgeError("LLM_CTX must be 256–8192")
        require_ram(info, collect()["available_ram_mb"], context)
        binary = shutil.which("llama-cli")
        if not binary:
            raise EdgeError("llama-cli missing; run scripts/install-termux.sh")
        help_text = subprocess.check_output(
            [binary, "--help"], text=True, stderr=subprocess.STDOUT, timeout=15
        )
        flags = set(re.findall(r"--[a-z][a-z0-9-]*", help_text))
        required = (
            "--model",
            "--ctx-size",
            "--threads",
            "--n-gpu-layers",
            "--n-predict",
            "--prompt",
        )
        if any(flag not in flags for flag in required):
            raise EdgeError(
                "Unsupported llama-cli flags; save llama-cli --help and update llama-cpp"
            )
        threads = int(os.environ.get("LLM_THREADS", "4"))
        if not 1 <= threads <= 8:
            raise EdgeError("LLM_THREADS must be 1–8; try 2 for fallback")
        cmd = [
            binary,
            "--model",
            str(path),
            "--ctx-size",
            str(context),
            "--threads",
            str(threads),
            "--n-gpu-layers",
            "0",
            "--n-predict",
            "48",
            "--prompt",
            "Say hello in one short sentence. /no_think",
        ]
        for optional in ("--single-turn", "--no-conversation", "--log-disable"):
            if optional in flags:
                cmd.append(optional)
        # Output is shown in the terminal only. No transcript file is created.
        telemetry = recorder.device_telemetry(
            {
                "model_name": info["filename"],
                "model_sha256": info["sha256"],
                "execution_backend": "CPU",
                "cpu_threads": threads,
                "gpu_layers": 0,
                "context_size": context,
            }
        )
        observation = recorder.observe(
            {**(telemetry.context if telemetry else {}), **recorder.sample(telemetry, "before")},
            "local_cli",
        )
        try:
            status = subprocess.call(cmd)
        except BaseException:
            recorder.finish(
                observation, error="interrupted", after=recorder.sample(telemetry, "after")
            )
            raise
        else:
            recorder.finish(
                observation,
                error=None if status == 0 else "process_exit",
                after=recorder.sample(telemetry, "after"),
            )
        finally:
            if telemetry:
                telemetry.close()
        sys.exit(status)
    except (EdgeError, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
