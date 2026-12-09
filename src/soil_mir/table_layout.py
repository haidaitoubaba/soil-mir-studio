"""Which leading columns stay visible while a table scrolls, in the app and in Excel."""
from __future__ import annotations

from contextlib import contextmanager

import pandas as pd

# Columns that say which sample, scan, setting, run or method a row is about.
IDENTITY_COLUMNS = frozenset({
    "Sample ID", "Sample", "Replicate ID", "File Name", "Filename", "File", "File / scan ID",
    "File A", "File B", "Setting A", "Setting B", "Settings compared", "Setting", "Comparison",
    "Preprocessing", "Property", "Method", "Scan ID", "Spectrum ID", "Run name", "Run ID",
})
MAX_PINNED = 3


def pinned_columns(frame: pd.DataFrame) -> list[str]:
    """The leading identity columns, at most three; else the first column when it is text."""
    pinned = []
    for column in frame.columns:
        if str(column) not in IDENTITY_COLUMNS or len(pinned) == MAX_PINNED:
            break
        pinned.append(str(column))
    if not pinned and len(frame.columns) > 1:
        first = frame.iloc[:, 0]
        if pd.api.types.is_object_dtype(first) or pd.api.types.is_string_dtype(first):
            pinned.append(str(frame.columns[0]))
    return pinned



@contextmanager
def excel_writer(path):
    """pd.ExcelWriter whose sheets get a frozen header row and identity columns on close."""
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        yield writer
        for sheet in writer.book.worksheets:
            freeze_sheet(sheet)


def freeze_sheet(sheet) -> None:
    """Freeze the header row and the sheet's leading identity columns."""
    from openpyxl.utils import get_column_letter

    rows = list(sheet.iter_rows(max_row=6, values_only=True))
    if not rows:
        return
    header = [str(value) if value is not None else "" for value in rows[0]]
    sample = pd.DataFrame(rows[1:], columns=header) if len(set(header)) == len(header) \
        else pd.DataFrame(columns=[])
    sheet.freeze_panes = f"{get_column_letter(len(pinned_columns(sample)) + 1)}2"
