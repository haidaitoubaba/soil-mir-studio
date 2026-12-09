"""Small deterministic inputs shared by the v0.8 contracts and path measurements."""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.cross_decomposition import PLSRegression

from soil_mir.preprocessing import fit_preprocessor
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


def legacy_prediction_model(path):
    """Fit a small model in the bundle format predating General A and OPUS axis metadata."""
    X, y, _, _, axis = _dataset()
    preparation = "Raw Spectra"
    joblib.dump({
        "preprocessing_state": fit_preprocessor(
            preparation, X, {"sg_window": 9, "sg_polyorder": 2},
        ),
        "pls_model": PLSRegression(n_components=2).fit(X, y),
        "wavenumbers": axis,
        "response_transform": "none",
        "response_transform_parameter": None,
        "property_name": "STC",
        "units": "g C/kg soil",
        "selected_rank": 2,
        "selected_preprocessing": preparation,
        "exclude_co2": False,
    }, path)
    return path


def external_prediction_inputs(root, *, upper_gap=0.0):
    """Write new scan IDs and measured values for three external samples with replicates."""
    spectra = root / "scans"
    spectra.mkdir(parents=True)
    X, y, _, _, axis = _dataset()
    records = []
    for index, row in enumerate((5, 4, 0, 1, 10, 11)):
        name = f"external_{index + 1}.csv"
        sample = f"EXT-{index // 2 + 1}"
        measured_axis = axis.copy()
        if index == 0:
            measured_axis[-1] -= upper_gap
        values = np.interp(measured_axis, axis, X[row]) + .0004 * np.cos(measured_axis / 130)
        write_csv_scan(spectra / name, measured_axis, values)
        records.append({"Sample": sample, "File Name": name, "Reference Value": y[row] + .15})
    reference = root / "external_reference.xlsx"
    pd.DataFrame(records).to_excel(reference, sheet_name="STC", index=False)
    return spectra, reference
