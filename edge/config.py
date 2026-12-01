import json
import math
import os
import secrets
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def get_writable_data_dir() -> Path:
    """Return a user-writable base directory for runtime data and artifacts."""
    override = os.environ.get("JUNKYARD_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif getattr(sys, "frozen", False):
        if sys.platform == "darwin":
            path = Path.home() / "Library" / "Application Support" / "Junkyard Command Center"
        else:
            path = Path.home() / ".local" / "share" / "junkyard-edge"
    else:
        path = ROOT
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_output_dir() -> Path:
    """Return the writable output/ directory for runtime archives, reports, and artifacts."""
    override = os.environ.get("JUNKYARD_OUTPUT_DIR")
    if override:
        path = Path(override).expanduser()
    else:
        path = get_writable_data_dir() / "output"
    path.mkdir(parents=True, exist_ok=True)
    return path


class EdgeError(Exception):
    """An actionable error safe to display without request bodies or credentials."""


def private_dir(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)
    return path


def state_dir():
    return private_dir(os.environ.get("EDGE_STATE_DIR", Path.home() / ".local/state/junkyard-edge"))


def key_path():
    return Path(os.environ.get("LLM_KEYFILE", Path.home() / ".config/junkyard-edge/api-key"))


def read_key(path=None, create=False):
    path = Path(path or key_path())
    if create and not path.exists():
        private_dir(path.parent)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32) + "\n")
        except FileExistsError:
            pass
    if path.is_symlink():
        raise EdgeError("API key file must not be a symlink")
    try:
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise EdgeError("API key file is too open; run chmod 600 on your key file")
        key = path.read_text().strip()
    except OSError:
        raise EdgeError("Cannot read API key file; configure LLM_KEYFILE") from None
    if len(key) < 32 or any(c.isspace() for c in key):
        raise EdgeError("API key must contain at least 32 characters and no whitespace")
    return key


@dataclass
class Config:
    base: str
    key: str = field(repr=False)
    timeout: float = 120

    def __post_init__(self):
        parts = urlsplit(self.base)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or parts.path not in ("", "/")
        ):
            raise EdgeError("LLM_BASE_URL must be an http(s) origin without credentials or a path")
        try:
            _ = parts.port
        except ValueError:
            raise EdgeError("Invalid server port") from None
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise EdgeError("Timeout must be positive")
        self.base = self.base.rstrip("/")

    @classmethod
    def env(cls):
        try:
            port = int(os.environ.get("LLM_PORT", "8081"))
            if not 1024 <= port <= 65535:
                raise ValueError
            base = os.environ.get(
                "LLM_BASE_URL", f"http://{os.environ.get('LLM_HOST', '127.0.0.1')}:{port}"
            )
            key = os.environ.get("LLM_API_KEY") or read_key()
            return cls(base, key, float(os.environ.get("LLM_TIMEOUT", "120")))
        except ValueError:
            raise EdgeError("Invalid LLM_PORT or LLM_TIMEOUT") from None


def atomic_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as f:
        json.dump(data, f, indent=2)
    tmp.chmod(0o600)
    tmp.replace(path)
