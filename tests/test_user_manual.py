import importlib.util
import shutil
from pathlib import Path

import pytest

BUILDER = Path(__file__).resolve().parents[1] / "scripts" / "build_user_manual.py"


def load_builder():
    spec = importlib.util.spec_from_file_location("build_user_manual", BUILDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_user_manual_builds_with_valid_links_and_pictures():
    builder = load_builder()
    page = builder.Manual().build()
    pictures = list((builder.SOURCE / "images").glob("*.png"))
    assert page.count("<section") == len(builder.CHAPTERS) == 10
    assert page.count("data:image/png;base64,") == len(pictures)


def test_broken_manual_link_is_reported(tmp_path):
    builder = load_builder()
    shutil.copytree(builder.SOURCE, tmp_path / "manual")
    chapter = tmp_path / "manual" / "05-cleanup.md"
    chapter.write_text("# 5. Cleanup\n\nSee [QC](04-spectral-qc.md#no-such-heading).\n")
    with pytest.raises(builder.ManualError, match="no-such-heading"):
        builder.Manual(tmp_path / "manual").build()
