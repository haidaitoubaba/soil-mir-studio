"""Matched, fixed-recipe soil-level LOSO without candidate selection."""

from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from soil_mir.io.reference import discover_property_sheets
from soil_mir.metrics import regression_metrics
from soil_mir.model_grid import align, bounded, working_axis
from soil_mir.quant2 import derivative
from soil_mir.quant2_cv import _rank_predictions, validation_plan
from soil_mir.services.calibration import load_calibration_dataset
from soil_mir.table_layout import excel_writer
from soil_mir.transforms import apply_transform, back_transform

METHODS = ("1st Derivative", "1st Deriv + SNV", "1st Deriv + SLS", "Absorbance")


def discover(root):
    groups = {}
    sheets = None
    for folder in sorted(Path(root).expanduser().iterdir()):
        scans = folder / "Spectra"
        if not scans.is_dir():
            continue
        books = [p for p in folder.glob("*.xlsx") if not p.name.startswith("~$")]
        if len(books) != 1:
            raise ValueError(f"{folder.name} needs exactly one reference workbook.")
        names = discover_property_sheets(books[0])
        sheets = names if sheets is None else [n for n in sheets if n in names]
        groups[folder.name] = (scans, books[0])
    if len(groups) < 2 or not sheets:
        raise ValueError("Choose at least two group folders with matching property sheets.")
    return groups, sheets


def soil_matrix(data, ids, axis, bounds):
    rows = {key: [] for key in ids}
    values = {}
    for key, y, (x, source) in zip(data.sample_ids, data.y, data.raw_spectra, strict=True):
        if values.setdefault(key, y) != y:
            raise ValueError(f"Conflicting replicate references for {key}.")
        if source[0] < source[-1]:
            x, source = x[::-1], source[::-1]
        cut = bounded(source, bounds)
        rows[key].append(align(x[None, cut], source[cut], axis)[0])
    return np.stack([np.mean(rows[k], axis=0) for k in ids]), np.array([values[k] for k in ids])


def fixed_matrix(x, axis, bands, method, window):
    if method not in METHODS:
        raise ValueError("Unknown fixed preprocessing.")
    parts = []
    for lo, hi in bands:
        mask = (axis >= lo) & (axis <= hi)
        if not mask.any():
            raise ValueError("A fixed interval has no shared channels.")
        block = x[:, mask]
        if method != "Absorbance":
            block = derivative(block, axis[mask], window)
        parts.append(block)
    result = np.hstack(parts)
    if method.endswith("SNV"):
        sd = result.std(axis=1, keepdims=True, ddof=1)
        if np.any(sd == 0):
            raise ValueError("SNV requires varying spectra.")
        result = (result - result.mean(axis=1, keepdims=True)) / sd
    if method.endswith("SLS"):
        for part in parts:
            design = np.column_stack((np.ones(part.shape[1]), np.arange(part.shape[1])))
            part -= (design @ np.linalg.lstsq(design, part.T, rcond=None)[0]).T
        result = np.hstack(parts)
    return result


def loso(x, y, transform, maximum):
    if len(y) < 3 or maximum < 1:
        raise ValueError("LOSO requires at least three soils and a positive rank.")
    automatic = transform in ("boxcox", "yeojohnson")
    response = y if automatic else apply_transform(y, transform)[0]
    plan = validation_plan(
        response,
        np.zeros(len(y)),
        np.arange(len(y)),
        False,
        transform=transform,
        sample_ids=np.arange(len(y)),
    )
    with threadpool_limits(limits=1, user_api="blas"):
        path, reason = _rank_predictions(x, plan, maximum)
    for i in range(len(y)):
        path[:, i] = back_transform(path[:, i], transform, plan.lambdas.get(i))
    if not np.isfinite(path).all():
        raise ValueError("Invalid inverse transform. Check the transform and maximum rank.")
    return path, reason


def compare(groups, properties, bounds, bands, method, window, minimum, maximum, exclude):
    lo, hi = bounds
    if not 1 <= minimum <= maximum or lo >= hi or not properties or len(groups) < 2:
        raise ValueError("Check the groups, properties, spectral bounds and rank limits.")
    regions = sorted(bands or [bounds], reverse=True)
    previous = np.inf
    for a, b in regions:
        if not lo <= a < b <= hi or b >= previous:
            raise ValueError("Use separate, non-overlapping intervals inside the training range.")
        previous = a
    metrics, predictions, settings, grids, roster = [], [], [], [], []
    for name in properties:
        datasets = {
            g: load_calibration_dataset(folder, book, name, lo, hi, exclude)
            for g, (folder, book) in groups.items()
        }
        first = next(iter(datasets.values()))
        ids = sorted(set(first.sample_ids))
        axes = [a for d in datasets.values() for _, a in d.raw_spectra]
        axis = working_axis(axes, bounds)
        used = []
        for a, b in regions:
            mask = (axis >= a) & (axis <= b)
            if first.exclude_co2:
                mask &= (axis < 2300) | (axis > 2400)
            idx = np.flatnonzero(mask)
            if not len(idx):
                raise ValueError("A region falls outside usable shared coverage.")
            for part in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
                used.append((axis[part[-1]], axis[part[0]]))
                grids.extend((name, len(used), axis[j]) for j in part)
        reference = None
        for group, data in datasets.items():
            if set(data.sample_ids) != set(ids):
                raise ValueError(f"{name}: soil IDs differ in {group}. Check the reference sheets.")
            if (data.transform, data.units, data.exclude_co2) != (
                first.transform,
                first.units,
                first.exclude_co2,
            ):
                raise ValueError(f"{name}: match units, transform and CO2 settings across groups.")
            x, y = soil_matrix(data, ids, axis, bounds)
            if reference is not None and not np.allclose(reference, y, atol=1e-10, rtol=0):
                raise ValueError(f"{name}: measured values differ in {group}.")
            reference = y
            matrix = fixed_matrix(x, axis, used, method, window)
            path, reason = loso(matrix, y, data.transform, maximum)
            if len(path) < minimum:
                raise ValueError(f"{group}: minimum rank exceeds available rank {len(path)}.")
            settings.append(
                dict(
                    Property=name,
                    Group=group,
                    Units=data.units,
                    Transform=data.transform,
                    Preprocessing=method,
                    CO2_excluded=data.exclude_co2,
                    SG_points=window if method != "Absorbance" else None,
                    Requested=str(regions),
                    Channels=matrix.shape[1],
                    Step=axis[0] - axis[1],
                    Min_rank=minimum,
                    Max_rank=maximum,
                    Available=len(path),
                    Limit=reason,
                    Workbook=str(groups[group][1]),
                    Spectra=str(groups[group][0]),
                )
            )
            roster.extend((name, group, k, f) for k, f in zip(data.sample_ids, data.scan_names))
            for rank in range(minimum, len(path) + 1):
                pred = path[rank - 1]
                scores = regression_metrics(y, pred)
                scores["RMSECV"] = scores.pop("RMSE")
                metrics.append(dict(Property=name, Group=group, Rank=rank, N=len(ids), **scores))
                predictions.extend(
                    (name, group, rank, k, v, p, v - p) for k, v, p in zip(ids, y, pred)
                )
    return {
        "Rank metrics": pd.DataFrame(metrics),
        "LOSO predictions": pd.DataFrame(
            predictions,
            columns=["Property", "Group", "Rank", "Sample", "Measured", "Predicted", "Residual"],
        ),
        "Settings": pd.DataFrame(settings),
        "Grid": pd.DataFrame(grids, columns=["Property", "Band", "Wavenumber"]),
        "Scans": pd.DataFrame(roster, columns=["Property", "Group", "Sample", "File Name"]),
    }


def workbook(tables):
    output = BytesIO()
    with excel_writer(output) as writer:
        for sheet, frame in tables.items():
            frame.to_excel(writer, sheet_name=sheet, index=False)
    return output.getvalue()
