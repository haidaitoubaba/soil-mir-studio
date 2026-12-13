"""Measured channels required by an optimized predictor, in saved grid order."""
from dataclasses import replace

import numpy as np

from soil_mir.io.quant2_spectra import (
    _aligned_slice, _positions, _quadratic, acquisition_matrix, uniform_axis,
)
from soil_mir.quant2 import derivative, region_slices

GRID_VERSION = "bounded-grid-v1"


def bounded(source, bounds):
    lo, hi = bounds
    ids = np.flatnonzero((source >= lo) & (source <= hi))
    if len(ids) < 3:
        raise ValueError("Fewer than three measured points inside the requested range.")
    return slice(ids[0], ids[-1] + 1)


def working_axis(axes, bounds, reference=None):
    """Fix a reproducible reference before splitting samples into validation folds."""
    axes = [uniform_axis(axis) for axis in axes]
    standard = uniform_axis(reference) if reference is not None else max(
        axes, key=lambda a: ((a[0] - a[-1]) / (len(a) - 1), a[0], a[-1])
    )
    cuts = [a[bounded(a, bounds)] for a in axes]
    overlap = (max(a[-1] for a in cuts), min(a[0] for a in cuts))
    return standard[bounded(standard, overlap)]


def align(matrix, source, target):
    pos = _positions(source, target)
    segment = _aligned_slice(pos)
    return matrix[:, segment] if segment is not None else _quadratic(matrix, pos)


def dependencies(predictor):
    """Include the full postprocessing regions and all original SG edge stencils."""
    axis = predictor.axis
    spans = region_slices(axis, predictor.regions)
    required = np.zeros(len(axis), dtype=bool)
    half = predictor.window // 2 if predictor.spectral_recipe.uses_window else 0
    for span in spans:
        start = max(0, min(span.start - half, len(axis) - 2 * half - 1))
        stop = min(len(axis), max(span.stop + half, 2 * half + 1))
        required[start:stop] = True
    return required


def intervals(axis, mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return [(float(axis[i]), float(axis[j - 1])) for i, j in edges.reshape(-1, 2)]


class MissingChannels(ValueError):
    def __init__(self, message, coverage_percent):
        super().__init__(message)
        self.coverage_percent = coverage_percent


def prediction_grid(bundle, source):
    """Return source and target slices. Never change the saved model or channel order."""
    p = bundle["quant2_predictor"]
    axis = p.axis
    if not np.array_equal(axis, bundle.get("wavenumbers", axis)):
        raise ValueError("The saved predictor and model grids disagree.")
    if bundle.get("grid_version") not in (None, GRID_VERSION):
        raise ValueError("Unknown saved grid version. Use the matching application release.")
    cut = slice(None)
    if bundle.get("grid_version") == GRID_VERSION:
        cut = bounded(source, bundle["grid_bounds"])
    measured = source[cut]
    tol = 1e-6 * (measured[0] - measured[-1]) / (len(measured) - 1)
    present = (axis >= measured[-1] - tol) & (axis <= measured[0] + tol)
    need = dependencies(p)
    missing = need & ~present
    if missing.any():
        raise MissingChannels(
            f"Insufficient measured coverage: source does not cover {p.spectral_recipe.name} "
            f"inputs {intervals(axis, missing)} cm⁻¹. Check the crop or scan a wider range.",
            100.0 * (1 - int(missing.sum()) / int(need.sum())),
        )
    # Keep gaps between selected bands intact. Never join segments before filtering.
    indices = np.flatnonzero(present)
    target = slice(indices[0], indices[-1] + 1)
    pos = _positions(measured, axis[target])
    return cut, target, need, _aligned_slice(pos) is None


def predict_batch(bundle, source, matrix):
    p = bundle["quant2_predictor"]
    cut, target, _, _ = prediction_grid(bundle, source)
    rec = p.spectral_recipe
    axis = p.axis[target]
    window = p.window if rec.uses_window else None
    if bundle.get("grid_version") == GRID_VERSION:
        aligned = align(matrix[:, cut], source[cut], axis)
        dx = None if window is None else derivative(
            aligned, axis, window, rec.order, recipe_version=p.recipe_version
        )
    else:
        # v1/v2 filter native acquisitions before slicing when grids coincide.
        aligned, dx = acquisition_matrix(
            matrix, source, axis, window, order=rec.order, recipe_version=p.recipe_version
        )
    view = p if len(axis) == len(p.axis) else replace(p, axis=axis)
    return view.predict_prepared(aligned, dx)
