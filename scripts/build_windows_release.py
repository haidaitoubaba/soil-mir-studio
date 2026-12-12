"""Build a deterministic Windows Soil MIR release bundle."""

from __future__ import annotations

import argparse
import os
import struct
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from release_common import (
    ROOT,
    MANUAL_REQUIRED_NAMES,
    release_contents,
    release_directories,
    release_identity,
    release_timestamp,
    validate_release_inputs,
)


WINDOWS_REQUIRED_FILES = (
    ROOT / "run_app.bat",
    ROOT / "run_app.ps1",
    ROOT / "WINDOWS_RELEASE_CHECKLIST.md",
)
WINDOWS_INCLUDE_ENTRIES = WINDOWS_REQUIRED_FILES


def zip_info(name: str, timestamp: int) -> zipfile.ZipInfo:
    date_time = datetime.fromtimestamp(timestamp, timezone.utc).timetuple()[:6]
    info = zipfile.ZipInfo(name, date_time=date_time)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 0
    # Extended timestamp records UTC seconds, beyond DOS's two-second precision.
    info.extra = struct.pack("<HHBI", 0x5455, 5, 1, timestamp)
    if name.endswith("/"):
        info.external_attr = 0x10
    return info


def add_bytes(handle: zipfile.ZipFile, name: str, content: bytes, timestamp: int) -> None:
    handle.writestr(zip_info(name, timestamp), content)


def windows_file_bytes(path: Path) -> bytes:
    content = path.read_bytes()
    if path.suffix.lower() not in {".bat", ".ps1"}:
        return content

    text = content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "\r\n").encode("utf-8")


def build_bundle(output_dir: Path, label: str, commit: str) -> Path:
    version = validate_release_inputs(WINDOWS_REQUIRED_FILES)
    label, bundle_root, is_final_release = release_identity(version, label)
    commit = commit.strip() or "unknown"
    archive = output_dir / f"{bundle_root}-windows.zip"
    output_dir.mkdir(parents=True, exist_ok=True)

    release_kind = "release" if is_final_release else "release candidate"
    release_readme = f"""Soil MIR Studio v{version} - Windows {release_kind}

This {release_kind} is the local-first Python distribution, not a standalone installer.

Requirements
------------
- 64-bit Windows 10 or Windows 11
- Python 3.11 or newer
- Internet access on first launch so Python dependencies can be installed

Start
-----
1. Extract the ZIP archive to a normal writable folder.
2. Double-click run_app.bat. This is the recommended Windows launcher.
3. Keep the command window open while using Soil MIR Studio.
4. The first launch creates a private .venv beside the app and installs dependencies.
5. Later launches reuse that environment unless pyproject.toml changes.

Help
----
Open User_Manual.html in this folder with any web browser, even if the app does not start.
In the app, click Help at the bottom of the sidebar. The example-data folder holds the
synthetic data used in the manual's worked example.

run_app.ps1 is included as an optional PowerShell launcher. If PowerShell execution
policy blocks it, use run_app.bat instead.

Build
-----
Label: {label}
Commit: {commit}

For release validation, see WINDOWS_RELEASE_CHECKLIST.md.
"""

    build_info = f"version={version}\nlabel={label}\ncommit={commit}\n"

    timestamp = release_timestamp()
    contents = release_contents(WINDOWS_INCLUDE_ENTRIES)
    with zipfile.ZipFile(archive, "w") as handle:
        for name in release_directories(bundle_root, contents):
            add_bytes(handle, f"{name}/", b"", timestamp)
        for relative, source in contents.items():
            add_bytes(
                handle,
                f"{bundle_root}/{relative}",
                source if isinstance(source, bytes) else windows_file_bytes(source),
                timestamp,
            )

        add_bytes(
            handle,
            f"{bundle_root}/WINDOWS_RELEASE_README.txt",
            release_readme.encode("utf-8"),
            timestamp,
        )
        add_bytes(
            handle,
            f"{bundle_root}/BUILD_INFO.txt",
            build_info.encode("utf-8"),
            timestamp,
        )

    os.utime(archive, (timestamp, timestamp))
    verify_bundle(archive, bundle_root)
    return archive


def verify_bundle(archive: Path, bundle_root: str) -> None:
    with zipfile.ZipFile(archive) as handle:
        names = set(handle.namelist())
        required = {
            f"{bundle_root}/app/Home.py",
            f"{bundle_root}/pyproject.toml",
            f"{bundle_root}/run_app.bat",
            f"{bundle_root}/run_app.ps1",
            f"{bundle_root}/scripts/launch_app.py",
            f"{bundle_root}/src/soil_mir/__init__.py",
            f"{bundle_root}/WINDOWS_RELEASE_README.txt",
            f"{bundle_root}/BUILD_INFO.txt",
            *(f"{bundle_root}/{name}" for name in MANUAL_REQUIRED_NAMES),
        }
        missing = sorted(required - names)
        if missing:
            raise RuntimeError(f"Release bundle is missing: {', '.join(missing)}")

        forbidden_prefixes = (
            f"{bundle_root}/tests/",
            f"{bundle_root}/.git/",
            f"{bundle_root}/.venv/",
        )
        if any(name.startswith(forbidden_prefixes) for name in names):
            raise RuntimeError("Release bundle contains development-only content")

        if f"{bundle_root}/.gitlab-ci.yml" in names:
            raise RuntimeError("Release bundle contains .gitlab-ci.yml")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="dist")
    parser.add_argument("--label", default="rc")
    parser.add_argument("--commit", default="local")
    parser.add_argument("--check-only", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    version = validate_release_inputs(WINDOWS_REQUIRED_FILES)
    if args.check_only:
        print(f"Windows release inputs are valid for v{version}.")
        return 0

    archive = build_bundle(ROOT / args.output_dir, args.label, args.commit)
    print(archive)
    return 0


if __name__ == "__main__":
    sys.exit(main())
