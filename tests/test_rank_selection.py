from pathlib import Path
from shutil import copy2

import joblib
import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from soil_mir.io.quant2_spectra import Roster, acquisition_batches, prepare_bases
from soil_mir.modeling import fit_calibration_model
from soil_mir.plotting import selected_rank_path
from soil_mir.quant2_prediction import calibration_statistics, fit_predictor
from soil_mir.rank_selection import (
    RANK_SELECTION_COLUMNS,
    rank_selection_for_result,
    rank_selection_table,
)
from soil_mir.services.calibration import load_calibration_dataset
from soil_mir.services.history import load_saved_result
from soil_mir.services.run_execution import execute_validation_run
from soil_mir.transforms import apply_transform, back_transform
from test_quant2_training import dataset as quant2_dataset
from v08_baseline_data import paired_inputs


@pytest.fixture(scope="module")
def rank_run(tmp_path_factory):
    root = tmp_path_factory.mktemp("rank-selection")
    spectra, reference = paired_inputs(root, properties=("STC",))
    dataset = load_calibration_dataset(spectra, reference, "STC", 600, 4000, False)
    outcome = execute_validation_run(
        datasets={"STC": dataset}, properties=["STC"], methods=["kfold"],
        settings=dict(wn_min=600, wn_max=4000, max_rank=2, sg_window=9, sg_polyorder=2,
                      random_seed=42, internal_cv_folds=2, outer_cv_folds=2, n_repeats=2,
                      validation_fraction=.25, ks_representation="raw", ks_pca_variance=.99,
                      preprocessing_methods=["Raw Spectra", "SNV"]),
        spectra_dir=str(spectra), reference_excel=str(reference), output_dir=str(root / "results"),
        reference_ranges={}, fallback_exclude_co2=False,
    )
    assert outcome["status"] == "completed", outcome["message"]
    return dataset, outcome["results"]["STC::kfold"]


def _calibration_roster(acquisitions, y, transform, predictor):
    rec = predictor.spectral_recipe
    spectra, differentiated = prepare_bases(
        acquisition_batches(acquisitions), predictor.axis, predictor.window,
        (rec.order,) if rec.uses_window else (),
    )
    reference, lam = apply_transform(y, transform)
    roster = Roster(predictor.component, (), np.zeros(len(y), dtype=int), np.zeros(len(y)),
                    reference, predictor.axis, spectra, predictor.window, False)
    return roster, differentiated, lam


def _assert_cv(table, search, settings):
    curve = selected_rank_path(search, settings)
    np.testing.assert_array_equal(table["Rank"], curve["Rank"])
    np.testing.assert_array_equal(table["RMSECV"], curve["RMSECV"])
    np.testing.assert_array_equal(table["CV R² (%)"], 100 * search.loc[curve.index, "R2_CV"])


def _assert_rpd_and_differences(table, reference):
    sd = np.std(reference, ddof=1)
    np.testing.assert_array_equal(table["Calibration RPD"], sd / table["RMSEE"])
    np.testing.assert_array_equal(table["CV RPD"], sd / table["RMSECV"])
    np.testing.assert_array_equal(table["RMSE diff"], table["RMSECV"] - table["RMSEE"])
    np.testing.assert_array_equal(table["RPD diff"], table["CV RPD"] - table["Calibration RPD"])


def test_final_candidate_rank_selection_matches_refits(rank_run):
    dataset, result = rank_run
    bundle = result["final_model"]
    table = rank_selection_for_result(result)
    assert tuple(table) == RANK_SELECTION_COLUMNS
    assert table.attrs == {"Scale": "method", "Scoring unit": "spectrum"}
    _assert_cv(table, result["final_search"], result["final_settings"])
    selected = bundle["quant2_predictor"]
    roster, differentiated, _ = _calibration_roster(
        dataset.raw_spectra, dataset.y, bundle["response_transform"], selected
    )
    recommended = bundle["recommended_rank"]
    assert table.loc[table["Recommended"], "Rank"].tolist() == [recommended]
    other = next(rank for rank in table["Rank"] if rank != recommended)
    for rank in (recommended, other):
        refit = fit_predictor(roster, selected.regions, selected.method, rank, differentiated)
        stats = calibration_statistics(roster, refit, differentiated)
        row = table.set_index("Rank").loc[rank]
        for column in ("RMSEE", "Calibration R² (%)"):
            assert row[column] == pytest.approx(stats[column], rel=1e-12, abs=0)
    _assert_rpd_and_differences(table, roster.reference)
    rounded = [
        (rank, *(float(f"{value:.10g}") for value in values), recommended)
        for rank, *values, recommended in table.itertuples(index=False, name=None)
    ]
    assert rounded == [
        (1, 99.89507797, 0.03967153185, 29.82531557, 99.40051503, 0.08870310178,
         13.33905955, 0.04903156993, -16.48625602, True),
        (2, 99.93903739, 0.03138121473, 37.70459387, 98.14262455, 0.1561347262,
         7.578172936, 0.1247535115, -30.12642094, False),
    ]


def test_workbook_and_history_with_and_without_rank_selection(rank_run, tmp_path):
    _, result = rank_run
    paths = {}
    for key in ("workbook", "model", "metadata"):
        original = Path(result["artifacts"][key])
        paths[key] = str(copy2(original, tmp_path / original.name))
    record = {"property": "STC", "method": "kfold", "artifacts": paths}
    saved = load_saved_result(record)
    table = rank_selection_for_result(result)
    assert "rank_selection" in saved
    pd.testing.assert_frame_equal(saved["rank_selection"], table, rtol=1e-14, atol=0)
    assert saved["rank_selection"].attrs == table.attrs
    _assert_cv(saved["rank_selection"], saved["final_search"], saved["final_settings"])

    workbook = load_workbook(paths["workbook"])
    del workbook["Rank Selection"]
    workbook.save(paths["workbook"])
    workbook.close()
    older = load_saved_result(record)
    assert "rank_selection" not in older
    rebuilt = rank_selection_for_result(older)
    _assert_cv(rebuilt, older["final_search"], older["final_settings"])
    pd.testing.assert_frame_equal(rebuilt, table, rtol=1e-14, atol=0)
    assert rebuilt.attrs == table.attrs

    old_bundle = joblib.load(paths["model"])
    del old_bundle["rank_selection_calibration"]
    joblib.dump(old_bundle, paths["model"])
    with pytest.raises(ValueError, match="lacks the calibration spectra"):
        rank_selection_for_result(load_saved_result(record))


@pytest.mark.parametrize("transform", ["sqrt", "boxcox", "yeojohnson"])
def test_calibration_and_cv_use_the_same_response_scale(transform):
    x, y, groups, axis, cfg, labels = quant2_dataset()
    cfg.update(transform=transform, preprocessing_methods=["2nd Derivative"],
               fixed_regions_cm1=[(1150, 650)], _method_axis=axis[3:-3])
    bundle, settings, _, search = fit_calibration_model(x, y, groups, axis, cfg, labels)
    table = rank_selection_table(bundle, search, settings)
    _assert_cv(table, search, settings)

    predictor = bundle["quant2_predictor"]
    roster, differentiated, lam = _calibration_roster(
        ((row, axis) for row in x), y, transform, predictor
    )
    soil_scale = transform != "sqrt"
    reference = y if soil_scale else roster.reference
    assert table.attrs == ({"Scale": "original", "Scoring unit": "soil"} if soil_scale else
                           {"Scale": "method", "Scoring unit": "spectrum"})
    for rank in table["Rank"]:
        refit = fit_predictor(roster, predictor.regions, predictor.method, rank, differentiated)
        estimate = refit.predict_prepared(roster.spectra, differentiated)
        if soil_scale:
            estimate = back_transform(estimate, transform, lam)
        sse = np.sum((reference - estimate) ** 2)
        sst = np.sum((reference - reference.mean()) ** 2)
        row = table.set_index("Rank").loc[rank]
        assert row["RMSEE"] == pytest.approx(np.sqrt(sse / (len(y) - rank - 1)), rel=1e-12, abs=0)
        assert row["Calibration R² (%)"] == pytest.approx(100 * (1 - sse / sst), rel=1e-12, abs=0)
    _assert_rpd_and_differences(table, reference)


def test_manual_rank_refit_is_labelled_and_saves_its_rank_table(rank_run):
    from soil_mir.rank_selection import MANUAL_RANK_NOTE
    from soil_mir.services.model_catalog import list_model_catalog
    from soil_mir.services.refit import refit_saved_run_rank

    _, result = rank_run
    run_dir = Path(result["artifacts"]["directory"]).parents[1]
    recommended = int(result["final_model"]["recommended_rank"])
    manual = 2 if recommended == 1 else 1
    refit = refit_saved_run_rank(run_dir, property_name="STC", method="kfold", saved_rank=manual)
    assert refit["final_model"]["rank_chosen_manually"] is True
    sheet = pd.read_excel(refit["artifacts"]["workbook"], sheet_name="Rank Selection")
    assert sheet["Recommended"].tolist() == (sheet["Rank"] == recommended).tolist()
    entry = next(item for item in list_model_catalog(run_dir.parent)
                 if item["record"].get("refit_saved_rank") == manual)
    assert entry["record"]["rank_chosen_manually"] is True
    assert entry["variant"].endswith("· rank chosen manually")
    assert MANUAL_RANK_NOTE == "Rank chosen manually; outer validation reflects the automatic choice."

    same = refit_saved_run_rank(run_dir, property_name="STC", method="kfold",
                                saved_rank=recommended)
    assert same["final_model"]["rank_chosen_manually"] is False
