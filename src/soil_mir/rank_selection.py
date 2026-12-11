"""Compare calibration fits and internal CV for the saved final candidate."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from pickle import UnpicklingError

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from soil_mir.io.quant2_spectra import Roster
from soil_mir.plotting import RANK_CANDIDATE_FIELDS, selected_candidate_rows
from soil_mir.quant2_pls import calibration_fit_rule
from soil_mir.quant2_prediction import Quant2Predictor, calibration_statistics, fit_predictor_path
from soil_mir.quant2_recipes import RECIPE_VERSION
from soil_mir.transforms import back_transform


MANUAL_RANK_NOTE = "Rank chosen manually; outer validation reflects the automatic choice."

RANK_SELECTION_COLUMNS = (
    "Rank",
    "Calibration R² (%)",
    "RMSEE",
    "Calibration RPD",
    "CV R² (%)",
    "RMSECV",
    "CV RPD",
    "RMSE diff",
    "RPD diff",
    "Recommended",
)


def rank_selection_table(
    final_model: Mapping | str | Path,
    final_search: pd.DataFrame,
    final_settings: Mapping,
) -> pd.DataFrame:
    """Build the table from a bundle or joblib and the two final selection tables."""
    if isinstance(final_model, (str, Path)):
        try:
            final_model = joblib.load(final_model)
        except (OSError, EOFError, ValueError, ImportError, UnpicklingError, AttributeError) as exc:
            raise ValueError("The saved final model could not be loaded.") from exc
    if not isinstance(final_model, Mapping):
        raise ValueError("Rank Selection needs the saved final model.")

    state = final_model.get("rank_selection_calibration")
    assignment = final_model.get("inner_fold_assignments")
    predictor = final_model.get("quant2_predictor")
    if (not isinstance(state, Mapping) or "spectral_base" not in state
            or not isinstance(assignment, pd.DataFrame)
            or not isinstance(predictor, Quant2Predictor)):
        raise ValueError(
            "The saved final model lacks the calibration spectra needed for Rank Selection."
        )
    if (predictor.recipe_version != RECIPE_VERSION
            or predictor.fit_rule != calibration_fit_rule(predictor.method)):
        raise ValueError("Rank Selection cannot refit this saved predictor version.")

    scale = final_model.get("scoring_scale")
    unit = final_model.get("scoring_unit")
    if (scale, unit) not in (("method", "spectrum"), ("original", "soil")):
        raise ValueError("The saved final model lacks a supported internal scoring scale.")
    required = {"Filename", "Inner Fold", "Role", "Method Reference"}
    if scale == "original":
        required.add("Reference")
    base = np.asarray(state["spectral_base"], dtype=float)
    if (not required <= set(assignment) or len(assignment) < 2
            or base.shape != (len(assignment), len(predictor.axis))
            or not assignment["Role"].eq("Calibration").all() or not np.isfinite(base).all()):
        raise ValueError("The saved final model lacks a complete calibration roster.")
    method_reference = assignment["Method Reference"].to_numpy(dtype=float)
    reference = (
        method_reference if scale == "method" else assignment["Reference"].to_numpy(dtype=float)
    )
    if not (np.isfinite(method_reference).all() and np.isfinite(reference).all()):
        raise ValueError("The saved calibration references must be finite.")

    path = _final_candidate_path(final_search, final_settings)
    recommended = final_model.get("recommended_rank")
    if recommended not in path.index or not np.isfinite(path.loc[recommended, "RMSECV"]):
        raise ValueError("The saved final model lacks a validated recommended rank.")

    rec = predictor.spectral_recipe
    roster = Roster(predictor.component, tuple(assignment["Filename"]),
                    np.zeros(len(assignment), dtype=int), assignment["Inner Fold"].to_numpy(),
                    method_reference, predictor.axis, base, predictor.window, False)
    # A filtered recipe reads the prepared SG base in place of the aligned spectra.
    differentiated = {rec.order: base} if rec.uses_window else None
    scoring_roster = roster
    to_scoring_scale = None
    if scale == "original":
        transform = final_model.get("response_transform")
        lam = final_model.get("response_transform_parameter")
        if transform not in ("boxcox", "yeojohnson") or lam is None or not np.isfinite(lam):
            raise ValueError("The saved final model lacks its fitted response transform.")
        scoring_roster = replace(roster, reference=reference)

        def to_scoring_scale(predicted):
            with np.errstate(invalid="ignore", over="ignore", divide="ignore"):
                return back_transform(predicted, transform, lam)

    limit = state.get("thread_limit")
    predictors = fit_predictor_path(
        roster, predictor.regions, predictor.method, int(path.index[-1]), differentiated,
        thread_limit=limit,
    )
    with threadpool_limits(limits=limit, user_api="blas"):
        statistics = [
            calibration_statistics(scoring_roster, fit, differentiated,
                                   prediction_to_reference=to_scoring_scale)
            for fit in predictors
        ]
    calibration = pd.DataFrame(
        statistics, columns=["Rank", "Calibration R² (%)", "RMSEE"]
    ).set_index("Rank").reindex(path.index)
    sd = reference.std(ddof=1)
    table = calibration.assign(**{
        "Calibration RPD": sd / calibration["RMSEE"],
        "CV R² (%)": 100 * path["R2_CV"],
        "RMSECV": path["RMSECV"],
        "CV RPD": sd / path["RMSECV"],
        "Recommended": path.index == recommended,
    })
    table["RMSE diff"] = table["RMSECV"] - table["RMSEE"]
    table["RPD diff"] = table["CV RPD"] - table["Calibration RPD"]
    table = table.reset_index().loc[:, list(RANK_SELECTION_COLUMNS)]
    table.attrs.update({"Scale": scale, "Scoring unit": unit})
    return table


def _final_candidate_path(search: pd.DataFrame, settings: Mapping) -> pd.DataFrame:
    if (not isinstance(search, pd.DataFrame) or not isinstance(settings, Mapping)
            or not {"Region", "Preprocessing", "Status", "Rank", "RMSECV", "R2_CV"} <= set(search)
            or any(field in search and field not in settings for field in RANK_CANDIDATE_FIELDS)):
        raise ValueError("Rank Selection needs the saved final search and candidate settings.")
    candidate = selected_candidate_rows(search, settings)
    finite = candidate["Status"].eq("Success") & np.isfinite(candidate["RMSECV"].astype(float))
    if not finite.any():
        raise ValueError("The final candidate has no finite internal cross-validation results.")
    ranks = pd.RangeIndex(1, int(candidate.loc[finite, "Rank"].max()) + 1, name="Rank")
    path = candidate.loc[candidate["Rank"].isin(ranks), ["Rank", "RMSECV", "R2_CV"]]
    if not path["Rank"].is_unique or len(path) != len(ranks):
        raise ValueError("The final search must have one row per rank for the saved candidate.")
    return path.set_index("Rank").reindex(ranks).astype(float)


def rank_selection_for_result(result: Mapping) -> pd.DataFrame:
    """Use the loaded workbook table or compute it from the final model and search."""
    table = result.get("rank_selection")
    if isinstance(table, pd.DataFrame):
        return table
    model = result.get("final_model") or result.get("artifacts", {}).get("model")
    return rank_selection_table(model, result.get("final_search"), result.get("final_settings"))
