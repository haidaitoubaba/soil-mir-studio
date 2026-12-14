"""Phase 1 invariants: preserve saved predictors and bound new preprocessing."""
import hashlib

import joblib
import numpy as np
import pytest

from soil_mir.model_grid import dependencies, working_axis
from soil_mir.modeling import fit_calibration_model
from soil_mir.quant2_training import predict_method_scale
from soil_mir.services.prediction import (
    PredictionCompatibilityError, predict_opus_directory,
)
from test_quant2_training import dataset


def fit(method, *, bounded=False, change=False):
    x, y, ids, axis, cfg, labels = dataset()
    if change:
        x[:, (axis < 600) | (axis > 1200)] += 1000
    cfg.update(preprocessing_methods=[method], saved_rank=1,
               fixed_regions_cm1=[(1100, 1000), (850, 720)])
    if bounded:
        cfg.update(wn_min=600.0, wn_max=1200.0)
    return fit_calibration_model(x, y, ids, axis, cfg, labels)[0], x, axis


@pytest.mark.parametrize("method", [
    "1st Derivative", "1st Deriv + MSC", "1st Deriv + SLS",
    "SNV", "Raw Spectra", "2nd Derivative", "SG Smoothing",
])
def test_original_channel_order_and_stencils(method):
    model, x, axis = fit(method)
    p = model["quant2_predictor"]
    expected = predict_method_scale(model, zip(x, [axis] * len(x)))
    required = dependencies(p)[::-1]
    first, last = np.flatnonzero(required)[[0, -1]]
    assert not required[first:last].all()
    cut = slice(last, first - 1, -1)
    result = predict_method_scale(model, [(row[cut], axis[cut]) for row in x])
    np.testing.assert_allclose(expected, result, atol=1e-10, rtol=1e-10)
    with pytest.raises(ValueError, match="does not cover"):
        predict_method_scale(model, [(x[0, first + 1:], axis[first + 1:])])


def test_bounded_fit_filters_only_measured_points_inside_range():
    m, x, a = fit("1st Derivative", bounded=True)
    changed, _, _ = fit("1st Derivative", bounded=True, change=True)
    assert m["grid_version"] == "bounded-grid-v1"
    assert m["required_intervals"] == changed["required_intervals"]
    assert 600 <= m["wavenumbers"][-1] < m["wavenumbers"][0] <= 1200
    np.testing.assert_array_equal(m["rank_selection_calibration"]["spectral_base"],
                                  changed["rank_selection_calibration"]["spectral_base"])
    np.testing.assert_array_equal(m["quant2_predictor"].coefficient,
                                  changed["quant2_predictor"].coefficient)
    keep = (a >= 600) & (a <= 1200)
    np.testing.assert_array_equal(
        predict_method_scale(m, [(x[0], a)]),
        predict_method_scale(m, [(x[0, keep], a[keep])]),
    )


def test_predict_and_preflight_agree_without_rewriting_model(tmp_path):
    model, x, axis = fit("1st Derivative")
    path = tmp_path / "saved.joblib"
    joblib.dump(model, path)
    digest = hashlib.sha256(path.read_bytes()).digest()
    folder = tmp_path / "scans"
    folder.mkdir()
    # The MIR reader requires a high endpoint above 2500 cm⁻¹.
    a = np.arange(660., 4001., 2.)
    np.savetxt(folder / "ok.csv", np.c_[a, np.sin(a / 80)], delimiter=",")
    check = predict_opus_directory(path, folder, inspect_only=True)["compatibility"]
    result = predict_opus_directory(path, folder)
    assert check["signature"] == result["compatibility"]["signature"]
    assert check["compatible"] and check["files"][0]["Interpolation"] == "Quadratic"
    assert check["metadata"]["Extrapolated model points"] == 0
    assert hashlib.sha256(path.read_bytes()).digest() == digest
    a = a[a > 800]
    np.savetxt(folder / "short.csv", np.c_[a, np.sin(a / 80)], delimiter=",")
    check = predict_opus_directory(path, folder, inspect_only=True)["compatibility"]
    assert not check["compatible"] and "short.csv" in check["reason"]
    with pytest.raises(PredictionCompatibilityError, match="short.csv"):
        predict_opus_directory(path, folder)


def test_shared_axis_is_order_independent_and_rejects_internal_gap():
    a, b = np.arange(420., 4001., 2.), np.arange(450.5, 4000.)
    bounds = 600.25, 3999.25
    expected = working_axis([a, b], bounds)
    np.testing.assert_array_equal(expected, working_axis([b[::-1], a], bounds))
    assert expected[-1] >= 600.5 and expected[0] <= b[-1]
    with pytest.raises(ValueError, match="uniformly"):
        working_axis([a, np.delete(b, 2000)], bounds)


def test_mixed_grid_uses_bruker_when_pe_is_coarser():
    from types import SimpleNamespace
    from soil_mir.services.calibration import calibration_axis

    master = np.arange(4000., 499., -1.)
    satellite = np.arange(3999., 449., -2.)
    for count in [1, 4]:
        dataset = SimpleNamespace(
            scan_names=["soil.0"] + [f"s{i}.sp" for i in range(count)],
            raw_spectra=[(None, master)] + [(None, satellite)] * count,
        )
        np.testing.assert_array_equal(
            calibration_axis(dataset, 600., 4000.), np.arange(3999., 600., -1.)
        )


@pytest.mark.parametrize("step", [0.5, 1.425828, 2.0])
@pytest.mark.parametrize("end", ["lower", "upper"])
def test_training_range_review_at_two_intervals(step, end):
    from soil_mir.ui_modeling_train import needs_range_review

    for count in (0, 1.39, 2, 2.001, 3):
        offset = step * count
        axis = np.arange(8001) * step
        axis = 600 + offset + axis if end == "lower" else 4000 - offset - axis
        assert needs_range_review(axis, 600, 4000) == (count > 2)
