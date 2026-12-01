import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from .adb_util import get_resource_root
from .config import EdgeError


def manifest():
    data = json.loads((get_resource_root() / "models/manifest.json").read_text())
    for m in data["models"].values():
        if (
            not re.fullmatch(r"[0-9a-f]{64}", m["sha256"])
            or not re.fullmatch(r"[0-9a-f]{40}", m["revision"])
            or m["size"] <= 0
            or Path(m["filename"]).name != m["filename"]
        ):
            raise EdgeError(
                "Invalid model manifest: size, filename, revision and SHA256 are required"
            )
    return data


def model_info(name=None):
    data = manifest()
    try:
        return data["models"][name or data["default"]]
    except KeyError:
        raise EdgeError("Unknown model; choose " + ", ".join(data["models"])) from None


def model_path(info):
    return Path(
        os.environ.get(
            "LLM_MODEL",
            Path(os.environ.get("EDGE_MODEL_DIR", Path.home() / "models")) / info["filename"],
        )
    )


def required_ram(info, context=1024):
    try:
        extra = int(os.environ.get("EDGE_EXTRA_RAM_MIB", "0"))
        if extra < 0:
            raise ValueError
    except ValueError:
        raise EdgeError("EDGE_EXTRA_RAM_MIB must be a nonnegative integer") from None
    override = os.environ.get("LLM_MIN_RAM_MIB")
    if override is not None:
        try:
            base = max(512, int(override))
        except ValueError:
            raise EdgeError("LLM_MIN_RAM_MIB must be a positive integer") from None
        return base + extra
    return info["min_available_mb"] + max(0, context - 1024) // 4 + extra


class InsufficientRAM(EdgeError):
    """A measured memory shortfall, eligible for an explicit smaller-model fallback."""


def require_ram(info, available, context=1024):
    needed = required_ram(info, context)
    if available is None and needed:
        raise EdgeError("This profile requires measured available RAM")
    if available is not None and available < needed:
        raise InsufficientRAM(
            f"Insufficient available RAM: {available} MiB measured; need at least {needed} MiB. "
            "Close ordinary apps, rerun preflight, or choose a smaller model."
        )


def select_for_memory(profile, available, context, allow_fallback=False):
    info = model_info(profile)
    try:
        require_ram(info, available, context)
    except InsufficientRAM:
        if not allow_fallback or profile != "qwen2.5-3b" or "LLM_MODEL" in os.environ:
            raise
        fallback = "qwen3-1.7b"
        info = model_info(fallback)
        require_ram(info, available, context)
        return fallback, info
    return profile, info


def import_transferred(info, directory):
    """Stage a verified shared-storage copy in the private model directory."""
    dest = model_path(info)
    if dest.exists() or dest.is_symlink():
        if dest.is_symlink() or not validate(dest, info):
            raise EdgeError("Existing model fails integrity; move it aside before retrying")
        return "already_verified"
    source = Path(directory) / info["filename"]
    try:
        size = source.stat().st_size
    except PermissionError:
        raise EdgeError(
            "Downloads cannot be read; run termux-setup-storage and grant access"
        ) from None
    except FileNotFoundError:
        raise EdgeError(
            "Model missing; transfer the exact GGUF to Downloads or set EDGE_MODEL_DIR"
        ) from None
    if size != info["size"]:
        raise EdgeError("Transferred model size is wrong; complete the USB transfer and retry")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(dest.parent).free < size + 256 * 1024**2:
        raise EdgeError("Insufficient storage for the model copy plus 256 MiB headroom")
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".gguf-", delete=False) as target:
            partial = Path(target.name)
            try:
                with source.open("rb") as origin:
                    shutil.copyfileobj(origin, target, 1024 * 1024)
                target.flush()
                if not validate(partial, info):
                    raise EdgeError("Transferred model failed SHA256 or GGUF verification")
                try:
                    os.link(partial, dest)
                except FileExistsError:
                    raise EdgeError(
                        "Model destination appeared during import; retry verification"
                    ) from None
            finally:
                partial.unlink(missing_ok=True)
    except PermissionError:
        raise EdgeError(
            "Cannot read Downloads or write models; use private Termux storage"
        ) from None
    return "imported_verified"


def url_for(info):
    return f"https://huggingface.co/{info['repo']}/resolve/{info['revision']}/{info['filename']}"


def validate(path, info):
    path = Path(path)
    try:
        if path.stat().st_size != info["size"]:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as f:
            if f.read(4) != b"GGUF":
                return False
            f.seek(0)
            for block in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest() == info["sha256"]
    except OSError:
        return False


def download(info, dest, url=None):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if validate(dest, info):
        return "Already verified; no download needed"
    if dest.exists():
        raise EdgeError("Existing model fails integrity; move it aside before downloading again")
    part = dest.with_suffix(dest.suffix + ".part")
    offset = part.stat().st_size if part.exists() else 0
    if offset > info["size"]:
        raise EdgeError("Partial file is oversized; remove only the .part file and retry")
    if offset == info["size"]:
        if validate(part, info):
            part.replace(dest)
            return "Verified complete partial file"
        part.unlink()
        raise EdgeError("Partial checksum mismatch; removed corrupt partial, retry")
    if shutil.disk_usage(dest.parent).free < info["size"] - offset + 256 * 1024**2:
        raise EdgeError("Insufficient disk space: need remaining model bytes plus 256 MiB headroom")
    req = urllib.request.Request(
        url or url_for(info), headers={"Range": f"bytes={offset}-"} if offset else {}
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            if offset and response.status == 206:
                expected = f"bytes {offset}-{info['size'] - 1}/{info['size']}"
                if response.headers.get("Content-Range") != expected:
                    raise EdgeError("Invalid resume range; partial file retained")
            elif response.status == 200:
                offset = 0  # Server ignored Range: safely restart the partial file.
            else:
                raise EdgeError("Unexpected download status; partial file retained")
            with part.open("ab" if offset else "wb") as f:
                count = offset
                while block := response.read(1024 * 1024):
                    count += len(block)
                    if count > info["size"]:
                        raise EdgeError("Download exceeds manifest size; remove .part and retry")
                    f.write(block)
    except (OSError, urllib.error.URLError):
        raise EdgeError("Download interrupted; rerun to resume the .part file") from None
    if not validate(part, info):
        if part.stat().st_size == info["size"]:
            part.unlink()
        raise EdgeError("Size, GGUF magic or SHA256 mismatch; no model installed. Retry download")
    part.replace(dest)
    return "Downloaded and verified SHA256, exact size and GGUF header"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("profile", nargs="?")
    p.add_argument("--model")
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    try:
        info = model_info(args.model or args.profile)
        path = model_path(info)
        if args.verify:
            if not validate(path, info):
                raise EdgeError("Model verification failed; run scripts/download-model.sh")
            print("Model verified")
        else:
            print(download(info, path))
    except (EdgeError, OSError) as e:
        p.exit(1, f"error: {e}\n")


if __name__ == "__main__":
    main()
