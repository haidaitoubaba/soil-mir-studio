import json
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from soil_mir.reporting import (
    finalize_run_manifest,
    initialize_run_manifest,
    list_run_history,
    read_run_manifest,
    record_run_failure,
    record_run_result,
    resume_run_manifest,
)
from modeling_app import section
from test_model_catalog import create_run


def history_run_table(app):
    table, = [item for item in app.dataframe if (item.key or "").startswith("history_run_table_")]
    return table


def select_history_run(app, run_id):
    table = history_run_table(app)
    row = table.value["Run ID"].tolist().index(run_id)
    states = app._tree.get_widget_states()
    event = states.widgets.add(id=table.proto.id)
    event.string_value = json.dumps({"selection": {"rows": [row], "columns": [], "cells": []}})
    app._run(states)
    assert not app.exception


def test_library_filters_and_row_selection_share_run_across_sections(tmp_path):
    first, _ = create_run(tmp_path, "first", "TC")
    second, _ = create_run(tmp_path, "second", "TN")
    page = Path(__file__).resolve().parents[1] / "app/pages/6_Run_History.py"
    app = AppTest.from_file(page, default_timeout=30).run()
    app.text_input(key="_rc6_value_history_root").set_value(str(tmp_path)).run()

    filters, = [item for item in app.expander if item.label == "Filters"]
    assert not filters.proto.expanded
    assert [item.label for item in filters.multiselect] == [
        "Status filter", "Property filter", "Validation method filter",
    ]
    assert [item.label for item in filters.button] == ["Select all", "Unselect all"] * 3
    assert not any(item.label == "Select run" for item in app.selectbox)
    assert any(item.value == "2 of 2 runs match." for item in app.caption)
    table = history_run_table(app)
    assert list(table.proto.selection_mode) == [table.proto.SelectionMode.SINGLE_ROW]

    select_history_run(app, second.name)
    assert any("Run: second" in item.value for item in app.caption)
    query = next(item for item in app.text_input if item.label.startswith("Search run"))
    query.set_value(first.name).run()
    assert history_run_table(app).value["Run ID"].tolist() == [first.name]
    assert any(item.value == "1 of 2 runs match." for item in app.caption)

    for name in ("Run Details", "Saved Models", "Management"):
        section(app, name, "history")
        picker, = [item for item in app.selectbox if item.label == "Select run"]
        assert picker.value == second.name
        assert any("Run: second" in item.value for item in app.caption)
        if name == "Run Details":
            assert any(str(second) in item.value for item in app.markdown)

    picker.set_value(first.name).run()
    section(app, "Run Library", "history")
    table = history_run_table(app)
    assert json.loads(table.proto.selection_default)["selection"]["rows"] == [0]
    assert any("Run: first" in item.value for item in app.caption)


def _result():
    return {
        "property": "202_STC",
        "method": "kfold",
        "summary": pd.DataFrame(
            {
                "Metric": ["R2", "RMSE", "RPIQ", "Bias"],
                "Value": [0.82, 0.41, 2.3, -0.02],
            }
        ),
        "final_settings": {
            "Preprocessing": "1st Deriv + SNV",
            "Region": "W01 + W03",
            "Rank": 4,
        },
        "unique_validation_samples": 24,
        "elapsed_seconds": 12.5,
    }


def test_run_manifest_lifecycle(tmp_path: Path):
    run_dir = tmp_path / "20260923_120000_000000"
    run_dir.mkdir()

    initialize_run_manifest(
        run_dir,
        properties=["202_STC", "202_STN"],
        methods=["kfold"],
        spectra_dir="/data/spectra",
        reference_excel="/data/reference.xlsx",
    )
    record_run_result(
        run_dir,
        _result(),
        {
            "model": "/results/model.joblib",
            "workbook": "/results/results.xlsx",
        },
    )
    finalize_run_manifest(
        run_dir,
        status="completed",
    )

    manifest = read_run_manifest(run_dir)
    assert manifest["status"] == "completed"
    assert manifest["failures"] == []
    assert len(manifest["results"]) == 1
    assert manifest["results"][0]["metrics"]["R2"] == 0.82
    assert manifest["results"][0]["final_model"]["rank"] == 4


def test_run_manifest_records_partial_failure(tmp_path: Path):
    run_dir = tmp_path / "20260923_130000_000000"
    run_dir.mkdir()

    initialize_run_manifest(
        run_dir,
        properties=["202_STC", "202_STN"],
        methods=["kfold"],
        spectra_dir="/data/spectra",
        reference_excel="/data/reference.xlsx",
    )
    record_run_result(
        run_dir,
        _result(),
        {
            "model": "/results/model.joblib",
            "workbook": "/results/results.xlsx",
        },
    )
    record_run_failure(
        run_dir,
        property_name="202_STN",
        method="kfold",
        error="synthetic failure",
    )
    finalize_run_manifest(
        run_dir,
        status="completed_with_errors",
    )

    manifest = read_run_manifest(run_dir)
    assert manifest["status"] == "completed_with_errors"
    assert len(manifest["results"]) == 1
    assert len(manifest["failures"]) == 1
    assert manifest["failures"][0]["property"] == "202_STN"
    assert manifest["failures"][0]["method"] == "kfold"
    assert manifest["failures"][0]["error"] == "synthetic failure"


def test_run_history_is_newest_first_and_skips_hidden_dirs(tmp_path: Path):
    older = tmp_path / "20260922_120000_000000"
    newer = tmp_path / "20260923_120000_000000"
    hidden = tmp_path / ".soil_mir_cache"
    older.mkdir()
    newer.mkdir()
    hidden.mkdir()

    initialize_run_manifest(
        older,
        properties=["202_STC"],
        methods=["kfold"],
        spectra_dir="/data/spectra",
        reference_excel="/data/reference.xlsx",
    )
    initialize_run_manifest(
        newer,
        properties=["202_STN"],
        methods=["logo"],
        spectra_dir="/data/spectra",
        reference_excel="/data/reference.xlsx",
    )

    history = list_run_history(tmp_path)
    assert [Path(item["run_dir"]).name for item in history] == [
        newer.name,
        older.name,
    ]
    assert all(
        not Path(item["run_dir"]).name.startswith(".")
        for item in history
    )
    assert [Path(item["run_dir"]).name for item in list_run_history(newer)] == [newer.name]



def test_retry_replaces_failure_and_does_not_duplicate_result(
    tmp_path: Path,
):
    run_dir = tmp_path / "retry"
    run_dir.mkdir()
    initialize_run_manifest(
        run_dir,
        properties=["202_STC"],
        methods=["kfold"],
        spectra_dir="/data/spectra",
        reference_excel="/data/reference.xlsx",
    )
    record_run_failure(
        run_dir,
        property_name="202_STC",
        method="kfold",
        error="first failure",
    )
    record_run_failure(
        run_dir,
        property_name="202_STC",
        method="kfold",
        error="second failure",
    )

    manifest = read_run_manifest(
        run_dir
    )
    assert len(manifest["failures"]) == 1
    assert manifest["failures"][0]["error"] == "second failure"

    record_run_result(
        run_dir,
        _result(),
        {
            "model": "/results/model.joblib",
            "workbook": "/results/results.xlsx",
        },
    )
    record_run_result(
        run_dir,
        _result(),
        {
            "model": "/results/model.joblib",
            "workbook": "/results/results.xlsx",
        },
    )

    manifest = read_run_manifest(
        run_dir
    )
    assert manifest["failures"] == []
    assert len(manifest["results"]) == 1


def test_resume_manifest_preserves_completed_results(
    tmp_path: Path,
):
    run_dir = tmp_path / "resume"
    run_dir.mkdir()
    initialize_run_manifest(
        run_dir,
        properties=["202_STC"],
        methods=["kfold"],
        spectra_dir="/data/spectra",
        reference_excel="/data/reference.xlsx",
    )
    record_run_result(
        run_dir,
        _result(),
        {
            "model": "/results/model.joblib",
            "workbook": "/results/results.xlsx",
        },
    )
    finalize_run_manifest(
        run_dir,
        status="cancelled",
    )

    resumed = resume_run_manifest(
        run_dir
    )

    assert resumed["status"] == "running"
    assert len(resumed["results"]) == 1
    assert "finished_at" not in resumed


def test_run_manifest_records_new_performance_metrics(tmp_path: Path):
    run_dir = tmp_path / "20261111_120000_000000"
    run_dir.mkdir()
    initialize_run_manifest(
        run_dir,
        properties=["202_STC"],
        methods=["kfold"],
        spectra_dir="/data/spectra",
        reference_excel="/data/reference.xlsx",
    )
    result = _result()
    result["summary"] = pd.concat(
        [
            result["summary"],
            pd.DataFrame(
                {
                    "Metric": ["RPD", "MAE", "CCC"],
                    "Value": [2.5, 0.3, 0.91],
                }
            ),
        ],
        ignore_index=True,
    )
    record_run_result(run_dir, result, {})
    manifest = read_run_manifest(run_dir)
    assert manifest["results"][0]["metrics"]["RPD"] == 2.5
    assert manifest["results"][0]["metrics"]["MAE"] == 0.3
    assert manifest["results"][0]["metrics"]["CCC"] == 0.91
