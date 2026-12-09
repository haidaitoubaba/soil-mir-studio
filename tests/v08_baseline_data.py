"""Small deterministic inputs shared by the v0.8 contracts and path measurements."""
from pathlib import Path

import pandas as pd

from test_validation_flow import _dataset

ROOT = Path(__file__).resolve().parents[1]


def paired_inputs(root, properties=("STC", "STN"), *, sample_count=8):
    """Write the existing synthetic modeling data as paired scans and references."""
    spectra = root / "scans"
    spectra.mkdir(parents=True)
    X, y, samples, groups, axis = _dataset(sample_count=sample_count)
    names = [f"{sample}_{index % 2 + 1}.csv" for index, sample in enumerate(samples)]
    for name, values in zip(names, X):
        write_csv_scan(spectra / name, axis, values)
    reference = root / "reference.xlsx"
    with pd.ExcelWriter(reference, engine="openpyxl") as writer:
        for index, prop in enumerate(properties):
            pd.DataFrame({
                "Sample": samples, "File Name": names, "Group": groups,
                "Reference Value": y + index * 2,
            }).to_excel(writer, sheet_name=prop, index=False)
    return spectra, reference


def write_csv_scan(path, axis, values):
    pd.DataFrame({"wavenumber_cm_1": axis, "absorbance": values}).to_csv(path, index=False)
