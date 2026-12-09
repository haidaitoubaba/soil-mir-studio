"""Tables keep their header and identity columns in view, in the app and in Excel."""
from io import BytesIO
from pathlib import Path
import re

import pandas as pd
from openpyxl import load_workbook

from soil_mir.table_layout import excel_writer, pinned_columns
from soil_mir.ui_tables import _pin

ROOT = Path(__file__).resolve().parents[1]


def _frame(*columns, first="x"):
    return pd.DataFrame([[first, *range(1, len(columns))]], columns=list(columns))


def test_pins_leading_identity_columns_up_to_three():
    assert pinned_columns(_frame("Sample ID", "Raw Spectra", "SNV")) == ["Sample ID"]
    assert pinned_columns(_frame("Setting A", "Setting B", "Sample ID", "Preprocessing",
                                 "Ratio")) == ["Setting A", "Setting B", "Sample ID"]
    assert pinned_columns(_frame("Property", "Method", "R²")) == ["Property", "Method"]
    # No identity column first: a text label column is pinned, a numeric one is not.
    assert pinned_columns(_frame("Field", "Value")) == ["Field"]
    assert pinned_columns(_frame("Threshold (%)", "Samples", first=95.0)) == []
    assert pinned_columns(_frame("Sample ID")) == ["Sample ID"]


def test_app_pinning_keeps_existing_column_settings():
    frame = _frame("Sample ID", "File Name", "Score", "Hidden")
    config = _pin(frame, {"Sample ID": "Sample", "Score": {"format": "%.2f"},
                          "File Name": {"help": "Scan file"}, "Hidden": None})
    assert config["Sample ID"] == {"label": "Sample", "pinned": True}
    assert config["File Name"] == {"help": "Scan file", "pinned": True}
    assert config["Score"] == {"format": "%.2f"}
    assert config["Hidden"] is None
    assert _pin(frame.style, None) == {"Sample ID": {"pinned": True},
                                       "File Name": {"pinned": True}}


def test_excel_sheets_freeze_header_and_identity_columns():
    buffer = BytesIO()
    with excel_writer(buffer) as writer:
        _frame("Setting A", "Setting B", "Sample ID", "Ratio").to_excel(
            writer, sheet_name="Pairs", index=False)
        _frame("Metric", "Value").to_excel(writer, sheet_name="Labels", index=False)
        _frame("Threshold (%)", "Samples", first=95.0).to_excel(
            writer, sheet_name="Numbers", index=False)
    book = load_workbook(BytesIO(buffer.getvalue()))
    assert [book[name].freeze_panes for name in ("Pairs", "Labels", "Numbers")] == \
        ["D2", "B2", "A2"]


def test_tables_and_workbooks_use_the_shared_helpers():
    """Direct calls skip the frozen header and columns; use the shared helpers instead."""
    rules = [
        (re.compile(r"\.(dataframe|data_editor)\("), "src/soil_mir/ui_tables.py",
         "show a table with soil_mir.ui_tables.show_table / edit_table"),
        (re.compile(r"ExcelWriter\("), "src/soil_mir/table_layout.py",
         "write workbooks with soil_mir.table_layout.excel_writer"),
        (re.compile(r"\.to_excel\((?!\s*writer\b)"), None,
         "write sheets with .to_excel(writer, ...) inside excel_writer"),
    ]
    problems = []
    for path in sorted([*ROOT.glob("app/**/*.py"), *ROOT.glob("src/**/*.py")]):
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(ROOT).as_posix()
        for pattern, allowed, advice in rules:
            if relative == allowed:
                continue
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                problems.append(f"{relative}:{line}: {advice}")
    assert not problems, "\n".join(problems)
