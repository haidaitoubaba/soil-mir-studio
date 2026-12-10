import numpy as np

from soil_mir import preprocessing
from soil_mir.cleanup import calibration
from soil_mir.preprocessing import (
    SLS_BASELINE_KEY,
    SLS_END_POINTS,
    SLS_LEAST_SQUARES,
    fit_transform_preprocessor,
    straight_line_subtraction,
    transform_preprocessor,
)

RNG = np.random.default_rng(7)
SPECTRA = np.cumsum(RNG.normal(size=(5, 120)), axis=1) + np.linspace(0, 3, 120)
CFG = {"sg_window": 11, "sg_polyorder": 2, "_segment_lengths": [70, 50]}


def test_sls_subtracts_the_least_squares_line():
    x = np.arange(SPECTRA.shape[1])
    expected = np.array([row - np.polyval(np.polyfit(x, row, 1), x) for row in SPECTRA])
    np.testing.assert_allclose(straight_line_subtraction(SPECTRA), expected, atol=1e-10)


def test_sls_ignores_any_added_line():
    tilted = SPECTRA + 4.0 + 0.3 * np.arange(SPECTRA.shape[1])
    np.testing.assert_allclose(
        straight_line_subtraction(tilted), straight_line_subtraction(SPECTRA), atol=1e-9
    )


def test_new_models_record_least_squares_sls():
    fitted, train = fit_transform_preprocessor("1st Deriv + SLS", SPECTRA, CFG)
    assert fitted[SLS_BASELINE_KEY] == SLS_LEAST_SQUARES
    np.testing.assert_allclose(transform_preprocessor(fitted, SPECTRA), train)


def test_models_saved_before_the_change_keep_end_point_sls():
    fitted, _ = fit_transform_preprocessor("1st Deriv + SLS", SPECTRA, CFG)
    del fitted[SLS_BASELINE_KEY]
    base = preprocessing.spectral_preprocessing_base("1st Deriv + SLS", SPECTRA, CFG)
    x = np.arange(70, dtype=float)
    first = base[:, :70]
    end_points = first - (first[:, :1] + (first[:, -1:] - first[:, :1]) / 69 * x)
    old = transform_preprocessor(fitted, SPECTRA)
    np.testing.assert_allclose(old[:, :70], end_points, atol=1e-12)
    np.testing.assert_allclose(
        old[:, 70:], straight_line_subtraction(base[:, 70:], SLS_END_POINTS), atol=1e-12
    )


def test_cleanup_uses_the_same_sls():
    assert calibration.straight_line_subtraction is straight_line_subtraction
