"""Create a source-only transfer archive when GitHub publishing is pending."""

import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sources():
    yield from (ROOT / "edge").glob("*.py")
    yield from (ROOT / "scripts").glob("*.sh")
    for relative in (
        "models/manifest.json",
        "tools/benchmark.py",
        "tools/prompts.json",
        "dashboard/index.html",
        "dashboard/app.js",
        "dashboard/style.css",
        "dashboard/GALLERY-ATTRIBUTION.md",
        "dashboard/GALLERY-LICENSE",
        "docs/TOMORROW_REALME_RUNBOOK.md",
        "docs/DEMO_2026-11-29.md",
        "docs/FINAL_PRE_DEVICE_AUDIT.md",
        "README.md",
        "LICENSE",
        "Makefile",
    ):
        yield ROOT / relative


def main():
    dest = ROOT / "output/junkyard-edge-ai.tar.gz"
    dest.parent.mkdir(exist_ok=True)
    with tarfile.open(dest, "w:gz") as archive:
        for file in sorted(sources()):
            if file.is_symlink() or not file.is_file():
                raise ValueError(f"Expected regular source file: {file.relative_to(ROOT)}")
            archive.add(file, arcname=str(file.relative_to(ROOT)), recursive=False)
    print(dest)


if __name__ == "__main__":
    main()
