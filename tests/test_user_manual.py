"""The User Manual must build, match this version and keep up with the app it describes.

Each failure names the chapter or file to change.
"""
import html
import importlib.util
import re
import shutil
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from soil_mir import user_manual
from soil_mir.config import ColumnConfig
from soil_mir.methods import VALIDATION_METHOD_LABELS
from soil_mir.qc import COMPARISON_METHODS, DECISION_STRATEGIES, Criteria
from soil_mir.ui_navigation import PAGES
from soil_mir.ui_state import SECTIONS
from soil_mir.user_manual import Manual, ManualError

ROOT = Path(__file__).resolve().parents[1]
CHAPTER_OF_SECTION = {"modeling": "06-modeling.md", "qc": "04-spectral-qc.md",
                      "predict": "07-predict.md", "history": "08-run-history.md"}
# Bold text in the manual that is not a label in this app's code: system dialogs, Streamlit's
# own menu, labels the code assembles from parts, example data names and lead-in phrases.
NOT_APP_LABELS = {
    "Add python.exe to PATH", "Extract All…", "More info", "Run anyway",
    "Windows protected your PC", "Open Anyway", "Privacy & Security", "System Settings", "Done",
    "Download ZIP", "⋮", "Theme", "Dark",
    "Calculate Half A", "Calculate Half B",
    "Open Run Details", "Open Saved Models", "Open Management",
    "SOC", "Clay",
    "Close a project", "Collapse the sidebar", "Internet access", "To restart", "To stop the app",
    "Model validation", "Your choices are remembered", "mid-infrared absorbance",
    "single CSV or `.dpt` file", "wavenumbers (cm⁻¹)",
}


@pytest.fixture(scope="module")
def page():
    return Manual().build()


def chapter(name):
    """Chapter text with line breaks inside paragraphs read as spaces."""
    return re.sub(r"\s+", " ", (user_manual.SOURCE / name).read_text(encoding="utf-8"))


def code_text():
    files = [p for folder in ("src", "app") for p in (ROOT / folder).rglob("*")
             if p.suffix in {".py", ".mjs", ".html"}]
    files += [ROOT / "scripts" / "launch_app.py", ROOT / "run_app.bat", ROOT / "run_app.command"]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def load_script(name):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    return module


def test_manual_builds_with_every_picture_used(page):
    pictures = list((user_manual.SOURCE / "images").glob("*.png"))
    assert page.count("<section") == len(user_manual.CHAPTERS) == 10
    assert page.count("data:image/png;base64,") == len(pictures)


def test_broken_link_and_unused_picture_stop_the_build(tmp_path):
    source = tmp_path / "manual"
    shutil.copytree(user_manual.SOURCE, source)
    (source / "05-cleanup.md").write_text(
        "# 5. Cleanup\n\nSee [QC](04-spectral-qc.md#no-such-heading).\n")
    with pytest.raises(ManualError, match="no-such-heading"):
        Manual(source).build()
    shutil.copytree(user_manual.SOURCE, source, dirs_exist_ok=True)
    shutil.copy(source / "images" / "home.png", source / "images" / "spare.png")
    with pytest.raises(ManualError, match="spare.png"):
        Manual(source).build()


def test_manual_describes_this_version():
    version = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(), re.M)[1]
    assert user_manual.software_version() == version, (
        "Update 'Software v…' in docs/user-manual/README.md and check the chapters "
        "for this release.")


def test_every_page_and_step_has_its_place_in_the_manual(page):
    for identifier, title, _, _ in PAGES:
        anchor = user_manual.PAGE_CHAPTERS[identifier]
        assert f'id="{anchor}"' in page, f"Help for {title} points to a missing chapter {anchor}"
    for key, steps in SECTIONS.items():
        name = CHAPTER_OF_SECTION[key.split("_")[0]]
        missing = [step for step in steps if f"**{step}**" not in chapter(name)]
        assert not missing, f"docs/user-manual/{name}: describe the steps {missing} in bold"


def test_bold_names_in_the_manual_exist_in_the_app(page):
    code = code_text()
    stale = []
    for match in re.finditer(r"<strong>(.+?)</strong>", page):
        text = re.sub(r"</?code>", "`", html.unescape(match[1]))
        if text.endswith((".", ":", "?")):  # lead-in sentence such as **Replicate plan.**
            continue
        for part in (p.strip() for p in text.split(" → ")):
            if part and part not in NOT_APP_LABELS and part.strip("`") not in code:
                stale.append(part)
    assert not stale, (
        "These bold names are not in the app's code; rename them in docs/user-manual to "
        f"match the app, or add a non-app label to NOT_APP_LABELS: {sorted(set(stale))}")


def test_manual_facts_match_the_code():
    data, qc, predict, modeling = (chapter(n) for n in (
        "03-prepare-your-data.md", "04-spectral-qc.md", "07-predict.md", "06-modeling.md"))
    columns = ColumnConfig()
    for column in (*columns.required, columns.group):
        assert f"`{column}`" in data, f"03-prepare-your-data.md: reference column {column}"
    for label in VALIDATION_METHOD_LABELS.values():
        assert f"**{label}**" in modeling, f"06-modeling.md: validation method {label}"
    for label in (*DECISION_STRATEGIES, *COMPARISON_METHODS):
        assert label in qc, f"04-spectral-qc.md: QC option {label}"
    assert f"default {Criteria().similarity:g}" in qc, "04-spectral-qc.md: default threshold"
    sheets = re.findall(r'sheet_name="([^"]+)"',
                        (ROOT / "src/soil_mir/services/prediction.py").read_text())
    assert sheets
    for label in ("Working points", "Working step (cm⁻¹)", "Lower limit file", "Upper limit file"):
        assert label in modeling and label in code_text(), f"Check the grid field {label}"
    for label in ("Required intervals (cm⁻¹)", "Required coverage (%)", "Interpolation"):
        assert label in predict and label in code_text(), f"Check the coverage field {label}"
    for sheet in sheets:
        assert f"*{sheet}*" in predict, f"07-predict.md: prediction workbook sheet {sheet}"


def test_help_serves_the_manual_over_http_at_each_page_chapter(monkeypatch, page):
    opened = []
    monkeypatch.setattr(user_manual.webbrowser, "open_new_tab",
                        lambda url: opened.append(url) or True)
    for identifier, *_ in PAGES:
        target = user_manual.open_manual(identifier)
        assert opened[-1] == target
        assert target.startswith("http://127.0.0.1:")
        assert target.endswith(f"/User_Manual.html#{user_manual.PAGE_CHAPTERS[identifier]}")
    address = target.split("#")[0]
    with urllib.request.urlopen(address) as response:
        assert response.headers["Content-Type"] == "text/html; charset=utf-8"
        assert response.read().decode("utf-8") == page
    for other in ("/", "/../pyproject.toml", "/User_Manual.html/x"):
        with pytest.raises(urllib.error.HTTPError, match="404"):
            urllib.request.urlopen(address.rsplit("/", 1)[0] + other)


@pytest.mark.parametrize("platform", ["mac", "windows"])
def test_release_bundles_carry_the_manual_and_example_data(tmp_path, page, platform):
    builder = load_script(f"build_{platform}_release")
    archive = builder.build_bundle(tmp_path, "test", "test")
    root = "soil-mir-studio-v" + user_manual.software_version() + "-test"
    if platform == "mac":
        with tarfile.open(archive) as handle:
            names = set(handle.getnames())
            bundled = handle.extractfile(f"{root}/User_Manual.html").read()
    else:
        with zipfile.ZipFile(archive) as handle:
            names = set(handle.namelist())
            bundled = handle.read(f"{root}/User_Manual.html")
    assert bundled.decode("utf-8") == page
    examples = {p.relative_to(user_manual.EXAMPLE_DATA).as_posix()
                for p in user_manual.EXAMPLE_DATA.rglob("*") if p.is_file()}
    assert {f"{root}/example-data/{name}" for name in examples} <= names
