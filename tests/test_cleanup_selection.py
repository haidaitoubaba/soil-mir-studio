"""Shift-click range rule used by the Cleanup review table and property lists."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "src/soil_mir/cleanup/workbench/selection.mjs"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_range_selection_follows_visible_order_and_target_state(tmp_path):
    module = tmp_path / "selection.cjs"
    module.write_text(SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    probe = f"""
const {{rangeSelection}} = require({json.dumps(str(module))});
const order = ["a", "b", "c", "d", "e"];
const picked = new Set(["c"]);
const has = file => picked.has(file);
console.log(JSON.stringify([
  rangeSelection(order, "b", "d", has),
  rangeSelection(order, "e", "c", has),
  rangeSelection(order, "hidden", "c", has),
]));
"""
    out = subprocess.run(["node", "-e", probe], check=True, capture_output=True, text=True)
    forward, backward, missing = json.loads(out.stdout)
    assert forward == {"items": ["b", "c", "d"], "select": True}
    assert backward == {"items": ["c", "d", "e"], "select": False}
    assert missing is None


def test_workbench_loads_selection_helpers_first():
    page = (SCRIPT.parent.parent / "workbench_page.py").read_text(encoding="utf-8")
    assert page.index('"selection.mjs"') < page.index('"workbench.mjs"')
    for name in ("workbench.mjs", "auto-cleanup.mjs", "new-session.mjs"):
        text = (SCRIPT.parent / name).read_text(encoding="utf-8")
        assert "rangeSelection" in text or "shiftCheckboxes" in text
