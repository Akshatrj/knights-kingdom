"""Create a source-only transfer archive when GitHub publishing is pending."""

import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = (
    "edge",
    "scripts",
    "models",
    "tools",
    "dashboard",
    "docs",
    "README.md",
    "LICENSE",
    "Makefile",
)


def main():
    dest = ROOT / "output/junkyard-edge-ai.tar.gz"
    dest.parent.mkdir(exist_ok=True)
    with tarfile.open(dest, "w:gz") as archive:
        for name in INCLUDE:
            path = ROOT / name
            files = path.rglob("*") if path.is_dir() else [path]
            for file in files:
                if (
                    file.is_file()
                    and "__pycache__" not in file.parts
                    and file.suffix not in (".pyc", ".gguf", ".log")
                ):
                    archive.add(file, arcname=str(file.relative_to(ROOT)))
    print(dest)


if __name__ == "__main__":
    main()
