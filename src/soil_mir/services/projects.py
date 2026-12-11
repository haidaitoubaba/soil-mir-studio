"""Optional local projects and output-folder checks."""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from threading import Lock

from soil_mir.io.spectra import spectra_source_folder

from .local_paths import path_preferences_file


PROJECT_FOLDERS = {
    "qc": Path("Spectral_QC"),
    "cleanup": Path("Cleanup"),
    "results": Path("Results"),
    "predictions": Path("Results", "predictions"),
}
_RECENTS_LOCK = Lock()
_WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"
}


def documents_directory() -> Path:
    if sys.platform == "darwin":
        command = ["/usr/bin/osascript", "-e", "POSIX path of (path to documents folder)"]
    elif sys.platform == "win32":
        command = [
            "powershell.exe", "-NoProfile", "-Command",
            "$path = [Environment]::GetFolderPath('MyDocuments'); "
            "[Console]::Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($path)))",
        ]
    else:
        return Path.home() / "Documents"
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        value = result.stdout.strip()
        if sys.platform == "win32":
            value = base64.b64decode(value, validate=True).decode("utf-8")
        if value:
            return Path(value)
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        raise ValueError("Could not find your system Documents folder.") from exc
    raise ValueError("Could not find your system Documents folder.")


def projects_directory() -> Path:
    return documents_directory() / "Soil MIR Studio" / "Projects"


def protect_spectra(path, *spectra_folders):
    """Reject writes inside the folder containing input spectra, including via symlinks."""
    target = Path(path).expanduser().resolve()
    for spectra in spectra_folders:
        if not spectra or not str(spectra).strip():
            continue
        try:
            source = Path(spectra).expanduser().resolve()
        except (OSError, ValueError, RuntimeError):
            continue
        if target.is_relative_to(spectra_source_folder(source)):
            raise ValueError("Choose an output folder outside the original spectra folder.")


def check_output_directory(path, *spectra_folders, allow_missing=False):
    """Probe write access without creating an output directory before the user runs a task."""
    protect_spectra(path, *spectra_folders)
    try:
        folder = Path(path).expanduser().resolve()
        while allow_missing and not folder.exists() and folder != folder.parent:
            folder = folder.parent
        with TemporaryFile(dir=folder):
            pass
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("Choose an output folder you can write to.") from exc


def prepare_project(value: str, *, create: bool, spectra_folders=()) -> Path:
    value = value.strip()
    if not value:
        raise ValueError("Enter a project name." if create else "Choose a project folder.")
    if create:
        if (any(char in value for char in '<>:"/\\|?*') or any(ord(char) < 32 for char in value)
                or value.endswith(".") or value.split(".")[0].rstrip().upper() in _WINDOWS_DEVICES):
            raise ValueError("Enter a valid folder name for the project.")
        root = projects_directory() / value
    else:
        root = Path(value).expanduser()
        if not root.is_dir():
            raise ValueError("Choose an existing project folder.")
    root = root.resolve()
    for path in (root, *(root / folder for folder in PROJECT_FOLDERS.values())):
        protect_spectra(path, *spectra_folders)
    try:
        if create:
            root.mkdir(parents=True, exist_ok=False)
        for folder in PROJECT_FOLDERS.values():
            (root / folder).mkdir(parents=True, exist_ok=True)
    except FileExistsError as exc:
        message = ("A project with that name already exists. Open it or choose another name."
                   if create and Path(exc.filename) == root else
                   "A project output path is already used by a file.")
        raise ValueError(message) from exc
    except OSError as exc:
        raise ValueError(
            "Could not set up the project folders. Choose a location you can write to."
        ) from exc
    return root


def _recent_projects_file() -> Path:
    return path_preferences_file().with_name("projects.json")


def recent_projects() -> list[str]:
    try:
        entries = json.loads(_recent_projects_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(entries, list):
        return []
    return list(dict.fromkeys(path for path in entries if isinstance(path, str) and path.strip()))


def remember_project(root: Path):
    config = _recent_projects_file()
    with _RECENTS_LOCK:
        path = str(root)
        entries = [path, *(item for item in recent_projects() if item != path)]
        config.parent.mkdir(parents=True, exist_ok=True)
        stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=config.parent, delete=False)
        temp_path = Path(stream.name)
        try:
            with stream:
                json.dump(entries, stream, indent=2)
            temp_path.replace(config)
        finally:
            temp_path.unlink(missing_ok=True)
