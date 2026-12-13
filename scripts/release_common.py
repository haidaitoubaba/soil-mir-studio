"""Shared helpers for deterministic Soil MIR release bundles."""

from __future__ import annotations

import os
import re
import subprocess
import tomllib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from soil_mir import user_manual


ROOT = Path(__file__).resolve().parents[1]
PROJECT_FILE = ROOT / "pyproject.toml"
PACKAGE_INIT = ROOT / "src" / "soil_mir" / "__init__.py"
CORE_REQUIRED_FILES = (
    ROOT / "app" / "Home.py",
    ROOT / ".streamlit" / "config.toml",
    PROJECT_FILE,
    PACKAGE_INIT,
    ROOT / "scripts" / "launch_app.py",
)
EXAMPLE_DATA_FOLDER = "example-data"
# Bundle paths that show the manual and its example data arrived (checked in both archives).
MANUAL_REQUIRED_NAMES = (
    user_manual.FILE_NAME,
    f"{EXAMPLE_DATA_FOLDER}/calibration_reference.xlsx",
    f"{EXAMPLE_DATA_FOLDER}/external_reference.xlsx",
    f"{EXAMPLE_DATA_FOLDER}/README.txt",
)
CORE_INCLUDE_ENTRIES = (
    ROOT / "app",
    ROOT / ".streamlit" / "config.toml",
    ROOT / "src",
    PROJECT_FILE,
    ROOT / "README.md",
    ROOT / "scripts" / "launch_app.py",
)


def project_version() -> str:
    with PROJECT_FILE.open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


def package_version() -> str:
    text = PACKAGE_INIT.read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not match:
        raise RuntimeError("Could not read __version__ from src/soil_mir/__init__.py")
    return match.group(1)


def validate_release_inputs(additional_required=()) -> str:
    required = (*CORE_REQUIRED_FILES, *additional_required)
    missing = [str(path.relative_to(ROOT)) for path in required if not path.exists()]
    if missing:
        raise RuntimeError(f"Missing required release files: {', '.join(missing)}")

    pyproject_version = project_version()
    init_version = package_version()
    if pyproject_version != init_version:
        raise RuntimeError(
            "Release version mismatch: "
            f"pyproject.toml={pyproject_version}, soil_mir.__version__={init_version}"
        )
    manual_version = user_manual.software_version()
    if manual_version != pyproject_version:
        raise RuntimeError(
            f"The User Manual describes v{manual_version} but this is v{pyproject_version}. "
            "Update the 'Software v…' line in docs/user-manual/README.md and the chapters."
        )
    start = (user_manual.SOURCE / "01-start-here.md").read_text(encoding="utf-8")
    for name in ("mac.tar.gz", "windows.zip"):
        expected = f"soil-mir-studio-v{pyproject_version}-{name}"
        if expected not in start:
            raise RuntimeError(f"Update the User Manual download example to {expected}.")
    user_manual.Manual().build()
    return pyproject_version


def iter_release_files(additional_entries=()) -> list[Path]:
    files: list[Path] = []
    entries = (*CORE_INCLUDE_ENTRIES, *additional_entries)
    for entry in entries:
        if entry.is_file():
            files.append(entry)
            continue
        for path in sorted(entry.rglob("*")):
            if not path.is_file():
                continue
            if any(part.endswith(".egg-info") for part in path.parts):
                continue
            if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            files.append(path)
    return sorted(set(files))


def safe_label(value: str) -> str:
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-")
    if not label:
        raise ValueError("Release label cannot be empty")
    return label


def release_identity(version: str, label: str) -> tuple[str, str, bool]:
    clean_label = safe_label(label)
    is_final_release = clean_label in {version, f"v{version}"}
    version_tag = f"v{version}"
    if is_final_release:
        bundle_root = f"soil-mir-studio-{version_tag}"
    elif clean_label.startswith(f"{version_tag}-"):
        bundle_root = f"soil-mir-studio-{clean_label}"
    elif clean_label.startswith(f"{version}-"):
        bundle_root = f"soil-mir-studio-v{clean_label}"
    else:
        bundle_root = f"soil-mir-studio-{version_tag}-{clean_label}"
    return clean_label, bundle_root, is_final_release



def release_timestamp() -> int:
    """Use the checked-out commit's timestamp, never the build wall clock."""
    ci_timestamp = os.environ.get("CI_COMMIT_TIMESTAMP")
    if ci_timestamp:
        value = datetime.fromisoformat(ci_timestamp.replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError("CI_COMMIT_TIMESTAMP must include a timezone")
        timestamp = int(value.timestamp())
    else:
        timestamp = int(subprocess.check_output(
            ["git", "log", "-1", "--format=%ct", "HEAD"],
            cwd=ROOT, text=True,
        ).strip())
    # Both tar/gzip and ZIP must represent the same release date.
    year = datetime.fromtimestamp(timestamp, timezone.utc).year
    if not 1980 <= year <= 2107 or timestamp > 0xFFFFFFFF:
        raise ValueError("Release commit timestamp is outside the supported archive range")
    return timestamp


def release_contents(additional_entries=()) -> dict[str, Path | bytes]:
    """Map each path inside the bundle to its source file, or to generated bytes.

    Besides the app, every bundle carries the offline User Manual and its example data at its
    root, so users can read it even when the app does not start.
    """
    contents: dict[str, Path | bytes] = {
        path.relative_to(ROOT).as_posix(): path for path in iter_release_files(additional_entries)
    }
    contents[user_manual.FILE_NAME] = user_manual.Manual().build().encode("utf-8")
    for path in sorted(user_manual.EXAMPLE_DATA.rglob("*")):
        relative = path.relative_to(user_manual.EXAMPLE_DATA)
        if path.is_file() and not any(part.startswith(".") for part in relative.parts):
            contents[f"{EXAMPLE_DATA_FOLDER}/{relative.as_posix()}"] = path
    return dict(sorted(contents.items()))


def release_directories(bundle_root: str, names) -> list[str]:
    """List explicit parent directories in deterministic parent-first order."""
    directories = {bundle_root}
    for name in names:
        relative = PurePosixPath(name)
        for parent in relative.parents:
            if parent != PurePosixPath("."):
                directories.add(f"{bundle_root}/{parent.as_posix()}")
    return sorted(directories, key=lambda name: (name.count("/"), name))
