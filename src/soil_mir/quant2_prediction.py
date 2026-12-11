"""Fit, serialize and apply a single-component model from the QUANT2 workflow."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from io import BytesIO

import numpy as np
from sklearn.cross_decomposition import PLSRegression
from threadpoolctl import threadpool_limits

from soil_mir.io.opus import validate_wavenumbers
from soil_mir.io.quant2_spectra import acquisition_matrix, read_absorbance
from soil_mir.quant2 import _base, preprocess, region_slices
from soil_mir.quant2_pls import (
    calibration_centers,
    calibration_coefficients,
    calibration_fit_rule,
    center_spectra,
    supported_fit_rules,
)
from soil_mir.quant2_recipes import RECIPE_VERSION, V1_METHODS, recipe


@dataclass
class Quant2Predictor:
    component: str
    axis: np.ndarray
    regions: tuple
    method: int
    window: int
    rank: int
    msc_reference: np.ndarray
    mean: np.ndarray
    coefficient: np.ndarray
    mean_y: float
    recipe_version: int = 1
    recipe_id: str = ""
    fit_rule: str = ""

    @property
    def spectral_recipe(self):
        rec = recipe(self.method)
        if self.recipe_version == 1 and self.method in V1_METHODS:
            return rec
        if self.recipe_version in (2, RECIPE_VERSION) and self.recipe_id == rec.identifier:
            return rec
        raise ValueError("The saved predictor's preprocessing recipe or version does not match.")

    def predict_file(self, path):
        values, axis = read_absorbance(path)
        rec = self.spectral_recipe
        window = self.window if rec.uses_window else None
        aligned, dx = acquisition_matrix(values[None, :], axis, self.axis, window, order=rec.order,
                                         recipe_version=self.recipe_version)
        return self.predict_prepared(aligned, dx)[0]

    def predict_prepared(self, aligned, differentiated):
        rec = self.spectral_recipe
        base = aligned
        if rec.uses_window:
            base = (differentiated.get((rec.order, self.window), differentiated.get(rec.order))
                    if isinstance(differentiated, Mapping) else differentiated)
            if base is None:
                raise ValueError(f"Provide prepared SG order {rec.order} for {rec.name}.")
        x, _ = preprocess(base, self.axis, self.regions, self.method, None, self.msc_reference,
                          recipe_version=self.recipe_version)
        return self.predict(x)

    def predict(self, preprocessed):
        """Apply the fitted mean-centered regression to processed model channels."""
        centered = center_spectra(preprocessed, self.mean, self.fit_rule)
        return centered @ self.coefficient + self.mean_y

    def to_bytes(self):
        stream = BytesIO()
        np.savez_compressed(stream, format_version=self.recipe_version,
                            recipe_id=self.spectral_recipe.identifier,
                            component=self.component, axis=self.axis,
                            regions=self.regions, method=self.method, window=self.window,
                            rank=self.rank, msc_reference=self.msc_reference, mean=self.mean,
                            coefficient=self.coefficient, mean_y=self.mean_y,
                            fit_rule=self.fit_rule)
        return stream.getvalue()

    @classmethod
    def from_file(cls, path):
        try:
            with np.load(path, allow_pickle=False) as f:
                version = int(f["format_version"])
                if version not in (1, 2, RECIPE_VERSION):
                    raise ValueError("Unsupported QUANT2 predictor version.")
                model = cls(str(f["component"]), validate_wavenumbers(f["axis"]),
                            tuple(map(tuple, f["regions"])), int(f["method"]), int(f["window"]),
                            int(f["rank"]), f["msc_reference"], f["mean"], f["coefficient"],
                            float(f["mean_y"]), version,
                            str(f["recipe_id"]) if version != 1 else "",
                            str(f["fit_rule"]) if "fit_rule" in f else "")
            rec = model.spectral_recipe
            if model.fit_rule not in supported_fit_rules(model.method):
                raise ValueError("Unsupported predictor fitting rule for this method.")
            parts = region_slices(model.axis, model.regions)
            width = sum(s.stop - s.start for s in parts)
            if (not 1 <= model.rank <= width
                    or (rec.uses_window and (model.window > len(model.axis) or model.window < 3
                                            or model.window % 2 == 0))
                    or model.axis[0] <= model.axis[-1] or model.mean.shape != (width,)
                    or model.coefficient.shape != (width,)
                    or model.msc_reference.shape != (
                        (width,) if rec.post == "segment_msc" else (0,)
                    )
                    or not all(np.isfinite(k).all() for k in
                               (model.mean_y, model.msc_reference, model.mean, model.coefficient))):
                raise ValueError("Invalid predictor parameters.")
        except (KeyError, IndexError, TypeError, OSError, ValueError) as exc:
            raise ValueError(f"Invalid QUANT2 predictor: {exc}") from exc
        return model


def fit_predictor(model, regions, method, rank, differentiated=None, *, thread_limit=2):
    predictors = _fit_predictors(model, regions, method, (rank,), differentiated, thread_limit)
    if not predictors:
        raise ValueError("The calibration has too few independent PLS components.")
    return predictors[0]


def fit_predictor_path(model, regions, method, max_rank, differentiated=None, *, thread_limit=2):
    """Fit the available calibration ranks using the same fits as fit_predictor."""
    return _fit_predictors(
        model, regions, method, range(1, max_rank + 1), differentiated, thread_limit
    )


def _fit_predictors(model, regions, method, ranks, differentiated, thread_limit):
    calibration = model.roles == 0
    rec = recipe(method)
    x = _base(model, method, differentiated)[calibration]
    with threadpool_limits(limits=thread_limit, user_api="blas"):
        train, reference = preprocess(x, model.axis, regions, method, slice(None))
        if not ranks or not 1 <= ranks[-1] <= min(len(train) - 1, train.shape[1]):
            raise ValueError("Rank exceeds the calibration data.")
        y = model.reference[calibration].astype(float)
        fit_rule = calibration_fit_rule(method)
        coefficients = []
        if fit_rule:
            # PLSRegression would recompute both centers, even with scaling disabled.
            mean, mean_y = calibration_centers(train, y)
            path = calibration_coefficients(train, y, mean, mean_y, ranks[-1], fit_rule)
            coefficients = [(rank, coef) for rank, coef in enumerate(path, 1) if rank in ranks]
        else:
            mean, mean_y = train.mean(axis=0), float(y.mean())
            for rank in ranks:
                pls = PLSRegression(n_components=rank, scale=False).fit(train, y)
                if not np.all(np.linalg.norm(pls.x_weights_, axis=0) > 0):
                    break
                coefficients.append((rank, pls.coef_.ravel()))
    return [
        Quant2Predictor(model.component, model.axis, tuple(regions), method, model.smoothing,
                        rank, reference if reference is not None else np.empty(0),
                        mean, coefficient, mean_y, RECIPE_VERSION, rec.identifier, fit_rule)
        for rank, coefficient in coefficients
    ]


def calibration_statistics(model, predictor, differentiated=None, *, prediction_to_reference=None):
    calibration = model.roles == 0
    y = model.reference[calibration].astype(float)
    x = model.spectra[calibration]
    dx = None
    if predictor.spectral_recipe.uses_window:
        dx = _base(model, predictor.method, differentiated)[calibration]
    predicted = predictor.predict_prepared(x, dx)
    if prediction_to_reference is not None:
        predicted = prediction_to_reference(predicted)
        if not np.isfinite(predicted).all():
            predicted = np.full_like(predicted, np.nan)
    residual = y - predicted
    sse = residual @ residual
    centered = y - y.mean()
    sst = centered @ centered
    df = len(y) - predictor.rank - 1
    return {"Calibration spectra": len(y), "Rank": predictor.rank,
            "RMSEE": np.sqrt(sse / df) if df > 0 else np.nan,
            "Calibration R² (%)": 100 * (1 - sse / sst) if sst > 0 else np.nan}
