"""Stage the Windows runtime, source archive, notices and checksums."""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
from pathlib import Path
import shutil
import sys
import zipfile

NAME = "SocialWorkPrivacyTool"
VERSION = "v1.1.0"
SOURCE_ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    ".gitignore", "AGENTS.md", "PROJECT_STATUS.md", ".env.example",
    "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md",
    "requirements.txt", "requirements-build.txt", "samples/synthetic_test.pdf",
)
SOURCE_FOLDERS = {
    "src": {".py"},
    "tests": {".py"},
    "docs": {".md", ".txt"},
    "scripts": {".ps1", ".py"},
    ".github/workflows": {".yml", ".yaml"},
}
DISTRIBUTIONS = (
    "PyMuPDF", "PySide6-Essentials", "shiboken6", "cryptography", "cffi",
    "pycparser", "pypdf", "PyInstaller",
)


def source_files():
    for relative in SOURCE_FILES:
        yield SOURCE_ROOT / relative
    for folder, extensions in SOURCE_FOLDERS.items():
        yield from sorted(
            path for path in (SOURCE_ROOT / folder).rglob("*")
            if path.is_file() and path.suffix in extensions and not path.is_symlink()
        )


def copy_license_files(target: Path) -> None:
    target.mkdir()
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file():
        raise RuntimeError("Missing CPython LICENSE.txt in the Windows Python installation.")
    shutil.copy2(python_license, target / "CPython.txt")

    versions = []
    for name in DISTRIBUTIONS:
        distribution = metadata.distribution(name)
        versions.append(f"{name}=={distribution.version}")
        folder = target / name
        for entry in distribution.files or ():
            if any(part.endswith(".dist-info") for part in entry.parts) and entry.name.upper().startswith(
                ("LICENSE", "COPYING", "NOTICE", "AUTHORS")
            ):
                folder.mkdir(exist_ok=True)
                shutil.copy2(distribution.locate_file(entry), folder / entry.name)
    (target / "versions.txt").write_text("\n".join(versions) + "\n", encoding="utf-8")
    shutil.copytree(SOURCE_ROOT / "docs" / "licenses", target / "reference-texts")


def archive(source: Path, destination: Path) -> None:
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for entry in sorted(source.rglob("*")):
            if entry.is_file():
                if entry.is_symlink():
                    raise RuntimeError("Staging contains a symbolic link.")
                output.write(entry, entry.relative_to(source.parent).as_posix())
    with zipfile.ZipFile(destination) as output:
        if output.testzip() is not None:
            raise RuntimeError("Archive integrity check failed.")


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def stage(runtime: Path, destination: Path, compliance: Path | None) -> None:
    internal = runtime / "_internal"
    launcher = runtime / f"{NAME}.exe"
    if not launcher.is_file() or not internal.is_dir():
        raise RuntimeError("The onedir output must contain its exe and _internal directory.")
    with launcher.open("rb") as executable:
        is_pe = executable.read(2) == b"MZ"
    if not is_pe or not any(internal.rglob("qwindows.dll")):
        raise RuntimeError("Missing the Windows PE launcher or Qt Windows platform plugin.")

    source = runtime.parent / f"{NAME}-Source-{VERSION}"
    source.mkdir()
    for path in source_files():
        if path.is_symlink():
            raise RuntimeError("Source archive contains a symbolic link.")
        localized = source / path.relative_to(SOURCE_ROOT)
        localized.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, localized)
    copy_license_files(runtime / "licenses")
    for filename in ("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md"):
        shutil.copy2(SOURCE_ROOT / filename, runtime / filename)
    shutil.copytree(source / "docs", runtime / "docs")
    shutil.copytree(source / "samples", runtime / "samples")

    destination.mkdir()
    source_zip = destination / f"{source.name}.zip"
    archive(source, source_zip)
    suffix = "-test" if compliance is None else ""
    windows_zip = destination / f"{NAME}-Windows-x64-{VERSION}{suffix}.zip"
    files = [windows_zip, source_zip]
    if compliance is not None:
        upstream = compliance / "Corresponding-Source.zip"
        manifest = compliance / "SOURCE-MANIFEST.md"
        notices = compliance / "licenses"
        if (
            not manifest.is_file() or manifest.stat().st_size == 0 or not upstream.is_file()
            or not notices.is_dir() or not any(entry.is_file() for entry in notices.rglob("*"))
        ):
            raise RuntimeError("Missing reviewed corresponding source, manifest or license notices.")
        if any(entry.is_symlink() for entry in notices.rglob("*")):
            raise RuntimeError("License notices contain a symbolic link.")
        with zipfile.ZipFile(upstream) as source_contents:
            if not source_contents.namelist() or source_contents.testzip() is not None:
                raise RuntimeError("The reviewed corresponding source ZIP is empty or damaged.")
        shutil.copy2(manifest, runtime / manifest.name)
        shutil.copy2(source_zip, runtime / source_zip.name)
        shutil.copytree(notices, runtime / "licenses" / "reviewed")
        files.append(Path(shutil.copy2(upstream, destination / upstream.name)))
        files.append(Path(shutil.copy2(manifest, destination / manifest.name)))
    archive(runtime, windows_zip)
    (destination / "SHA256SUMS.txt").write_text(
        "".join(f"{sha256(path)}  {path.name}\n" for path in files),
        encoding="ascii",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--compliance", type=Path)
    arguments = parser.parse_args()
    stage(arguments.runtime, arguments.destination, arguments.compliance)
