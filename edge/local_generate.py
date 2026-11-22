import os
import re
import shutil
import subprocess
import sys

from .config import EdgeError
from .models import model_info, model_path, validate
from .preflight import collect


def main():
    try:
        info = model_info(os.environ.get("LLM_MODEL_ID"))
        path = model_path(info)
        if not validate(path, info):
            raise EdgeError("Model integrity failed; run scripts/download-model.sh")
        ram = collect()["available_ram_mb"]
        if ram is not None and ram < info["min_available_mb"]:
            raise EdgeError("Insufficient available RAM; close apps and rerun preflight")
        if ram is None and info["min_available_mb"] > 1536:
            raise EdgeError("Optional 1.7B requires measured available RAM")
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
            "1024",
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
        sys.exit(subprocess.call(cmd))
    except (EdgeError, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
