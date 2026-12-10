"""Golden scientific outputs recorded from the v0.7.4 production entry points."""
import csv
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from pe_sp_fixture import write_pe_sp
from soil_mir.qc import Criteria
from soil_mir.services import spectral_qc
from soil_mir.services.calibration import load_calibration_dataset
from soil_mir.services.prediction import PredictionCompatibilityError, predict_opus_directory
from soil_mir.services.qc_manifest import (
    CSV_TABLE, SCANS_AS_ROWS, TABLE_ID_COLUMNS, WAVENUMBERS_AS_ROWS, export_decision_spectra,
)
from soil_mir.services.run_execution import execute_validation_run
from test_cross_instrument_qc import _signal
from test_validation_flow import _dataset
from v08_baseline_data import (
    ROOT, external_prediction_inputs, legacy_prediction_model, paired_inputs,
)
from v08_snapshot import assert_snapshot, frame_snapshot

QC_METADATA_FIELDS = {"Directory", "Timestamp UTC"}


def _qc_inputs(source, monkeypatch):
    source.mkdir()
    opus = {}
    for sample, phase in (("NSDA-1", 0.0), ("NSDA-2", 1.0)):
        for rep in (1, 2, 3):
            axis = np.linspace(3998, 399, 111)
            name = f"{sample}_{rep}_A{rep}.0"
            (source / name).touch()
            shift = phase + (0.6 if sample == "NSDA-2" and rep == 3 else 0)
            opus[name] = {
                "AB": _signal(axis, shift, .002 * rep),
                "AB Data Parameter": {"FXV": axis[0], "LXV": axis[-1], "NPT": len(axis)},
            }
        for tag, shift, count in (("", .05, 2), ("atmcorr", .10, 1)):
            if tag and sample == "NSDA-2":
                continue
            for rep in range(1, count + 1):
                identifier = sample + tag
                name = f"{identifier}_{rep}.sp"
                axis = np.linspace(4000, 450, 126 if rep == 1 else 121)
                write_pe_sp(source / name, _signal(axis, phase + shift, .004 * rep),
                            axis[0], axis[-1], sample_name=identifier)
    # Exercise the OPUS adapter using the vendor reader's decoded block layout.
    monkeypatch.setattr("brukeropusreader.read_file", lambda path: opus[Path(path).name])


def _table_without_metadata(name, frame):
    if name == "Settings":
        frame = frame.copy()
        frame.loc[frame["Field"].isin(QC_METADATA_FIELDS), "Value"] = None
    return _without_runtime_columns(frame, "Review timestamp")


def _without_runtime_columns(frame, *columns):
    """Preserve exported headers while excluding runtime values from comparisons."""
    return frame.assign(**{name: None for name in columns if name in frame})


def _workbook_snapshot(path, *, qc=False):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        tables = {}
        for name in workbook.sheetnames:
            rows = list(workbook[name].values)
            columns = list(rows[0]) if rows else []
            frame = pd.DataFrame(rows[1:], columns=columns, dtype=object)
            if qc:
                frame = _table_without_metadata(name, frame)
            elif name == "Outer Results":
                frame = _without_runtime_columns(frame, "Seconds")
            tables[name] = frame_snapshot(frame)
        return {"sheet_order": workbook.sheetnames, "sheets": tables}
    finally:
        workbook.close()


def _csv_table(path, orientation):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    ids = len(TABLE_ID_COLUMNS)
    if orientation == SCANS_AS_ROWS:
        fields = rows[0][:ids]
        axis = rows[0][ids:]
        scans = [row[:ids] for row in rows[1:]]
        values = [row[ids:] for row in rows[1:]]
    else:
        fields = [row[0] for row in rows[:ids]]
        axis = [row[0] for row in rows[ids:]]
        scans = list(map(list, zip(*(row[1:] for row in rows[:ids]), strict=True)))
        values = list(zip(*(row[1:] for row in rows[ids:]), strict=True))
    return {
        "fields": fields, "axis": [float(value) for value in axis], "scans": scans,
        "absorbance": [[float(value) if value else None for value in row] for row in values],
    }


def test_qc_outputs(request, tmp_path, monkeypatch):
    source = tmp_path / "qc"
    _qc_inputs(source, monkeypatch)
    batch = spectral_qc.prepare_batch(
        source, expected=None, instrument_expected={"Bruker": 3, "PerkinElmer": 2,
                                                   "PerkinElmer · atmcorr": 2},
        expected_overrides={"NSDA-2 [PerkinElmer]": None},
    )
    assert len(spectral_qc.cross_setting_pairs(batch)) == 3
    criteria = Criteria()
    names = [scan.filename for scans in batch.groups.values() for scan in scans]
    decisions = {
        name: {"decision": "Keep" if name != "NSDA-2_3_A3.0" else "Exclude",
               "reason": "Baseline review"}
        for name in names
    }
    tables = spectral_qc.evaluate_batch(batch, criteria, decisions)
    assert set(tables["Sample QC"]["Plan completeness"]) == {"Complete", "Missing", "Unknown"}
    method_samples = spectral_qc.cross_method_samples(batch)
    report_tables = {
        **tables, **spectral_qc.cross_setting_tables(batch, "SNV"),
        "Cross-setting methods": spectral_qc.cross_method_comparison(method_samples),
        "Cross-setting methods by sample": method_samples,
    }
    exports = {}
    for index, orientation in enumerate((SCANS_AS_ROWS, WAVENUMBERS_AS_ROWS)):
        out, count = export_decision_spectra(
            batch, tables, decisions, ["Keep", "Exclude"], tmp_path / f"export-{index}",
            criteria, file_format=CSV_TABLE, orientation=orientation,
        )
        assert count == len(names)
        exports[orientation] = {
            path.name: _csv_table(path, orientation) for path in sorted(out.glob("Spectra_*.csv"))
        }
        assert len(exports[orientation]) == 3

    actual = {
        "groups": {name: [scan.filename for scan in scans] for name, scans in batch.groups.items()},
        "group_order": list(batch.groups),
        "unmatched": batch.unmatched,
        "tables": {name: frame_snapshot(_table_without_metadata(name, frame))
                   for name, frame in tables.items()},
        "workbook": _workbook_snapshot(BytesIO(spectral_qc.report_bytes(report_tables, criteria)),
                                       qc=True),
        "csv_exports": exports,
    }
    assert_snapshot(request, "qc.json", actual)


@pytest.fixture(scope="session")
def calibration_run(tmp_path_factory):
    root = tmp_path_factory.mktemp("v08-scientific")
    spectra, reference = paired_inputs(root)
    properties = ["STN", "STC"]
    datasets = {
        prop: load_calibration_dataset(spectra, reference, prop, 600, 4000, False)
        for prop in properties
    }
    outcome = execute_validation_run(
        datasets=datasets, properties=properties, methods=["kfold"],
        settings=dict(wn_min=600, wn_max=4000, max_rank=2, sg_window=9, sg_polyorder=2,
                      random_seed=42, internal_cv_folds=2, outer_cv_folds=2, n_repeats=2,
                      validation_fraction=.25, ks_representation="raw", ks_pca_variance=.99,
                      preprocessing_methods=["Raw Spectra", "SNV"]),
        spectra_dir=str(spectra), reference_excel=str(reference), output_dir=str(root / "results"),
        reference_ranges={}, fallback_exclude_co2=False,
    )
    assert outcome["status"] == "completed", outcome["message"]
    return datasets, outcome["results"]


def modeling_snapshot(datasets, results):
    actual = {"property_order": list(results), "properties": {}}
    for key, result in results.items():
        prop = result["property"]
        dataset = datasets[prop]
        assert set(result["summary"]["Metric"]) == {
            "R2", "RMSE", "RPIQ", "Bias", "RPD", "MAE", "CCC",
        }
        actual["properties"][key] = {
            "sample_ids": dataset.sample_ids.tolist(),
            "scan_names": list(dataset.scan_names),
            "group_labels": dataset.group_labels.tolist(),
            "reference_values": dataset.y.tolist(),
            "final_settings": {field: val.item() if isinstance(val, np.generic) else val
                               for field, val in result["final_settings"].items()},
            "tables": {
                table: frame_snapshot(_without_runtime_columns(result[table], "Seconds"))
                for table in ("assignments", "folds", "optimization_results", "final_search",
                              "predictions", "summary")
            },
            "workbook": _workbook_snapshot(result["artifacts"]["workbook"]),
        }
    return actual


def test_modeling_outputs(request, calibration_run):
    assert_snapshot(request, "modeling.json", modeling_snapshot(*calibration_run))


def _compatibility(report):
    return {
        **{key: report[key] for key in (
            "metadata", "files", "compatible", "requires_confirmation", "tolerance", "reason",
        )},
        "model_axis": report["model_axis"].tolist(),
        "aligned_axis": report["aligned_axis"].tolist(),
    }


def test_prediction_outputs(request, tmp_path, calibration_run):
    _, results = calibration_run
    model = results["STC::kfold"]["artifacts"]["model"]
    X, y, _, _, axis = _dataset()
    reference = []
    for index, row in enumerate((3, 2, 0, 1)):
        name = f"external_scan_{index + 1}.sp"
        sample = f"External-{index // 2 + 1}"
        write_pe_sp(tmp_path / name, X[row] + .0004 * np.cos(axis / 130),
                    axis[0], axis[-1], sample_name=sample)
        reference.append({"Sample": sample, "File Name": name, "Reference Value": y[row]})
    result = predict_opus_directory(model, tmp_path, reference=pd.DataFrame(reference))
    assert result["compatibility"]["compatible"]
    assert len(result["file_predictions"]) == 4 and len(result["sample_predictions"]) == 2

    short = tmp_path / "short"
    short.mkdir()
    write_pe_sp(short / "short.sp", X[0, :-1], axis[0], axis[-2])
    with pytest.raises(PredictionCompatibilityError, match="Insufficient measured coverage") as exc:
        predict_opus_directory(model, short)
    report = exc.value.report
    assert report["metadata"]["Upper endpoint gap (cm⁻¹)"] > 0
    assert not report["compatible"]
    actual = {
        "file_predictions": frame_snapshot(result["file_predictions"]),
        "sample_predictions": frame_snapshot(result["sample_predictions"]),
        "metrics": result["metrics"],
        "compatibility": _compatibility(result["compatibility"]),
        "insufficient_coverage": _compatibility(report),
    }
    assert_snapshot(request, "prediction.json", actual)


@pytest.mark.parametrize("scenario", ("covered", "extrapolation", "rejected"))
def test_predict_page_outputs(request, tmp_path, calibration_run, monkeypatch, scenario):
    """Compare the prediction UI and both downloads to main at 8531abf."""
    _, results = calibration_run
    model = (Path(results["STC::kfold"]["artifacts"]["model"]) if scenario == "covered"
             else legacy_prediction_model(tmp_path / "Legacy_Model.joblib"))
    gap = {"covered": 0.0, "extrapolation": 5.5, "rejected": 18.0}[scenario]
    spectra, reference = external_prediction_inputs(tmp_path / "external", upper_gap=gap)
    output = tmp_path / "results"
    downloads = {}
    original_download = st.download_button

    def capture(label, data, **kwargs):
        downloads[label] = data
        return original_download(label, data, **kwargs)

    monkeypatch.setattr(st, "download_button", capture)
    app = AppTest.from_file(ROOT / "app/pages/5_Predict.py", default_timeout=60).run()

    def action(label):
        button, = [button for button in app.button if button.label == label]
        assert not button.disabled
        button.click().run()
        assert not app.exception

    def path(key, value):
        app.text_input(key=f"_rc6_predict_path_{key}").set_value(str(value)).run()
        assert not app.exception

    app.radio(key="_rc6_value_predict_source").set_value("Browse model file").run()
    path("rc6_predict_manual_path", model)
    action("Preview selected model")
    action("Use selected model file")
    assert app.session_state["rc6_section_predict"] == "Input and run"
    path("soil_mir_predict_spectra_input", spectra)
    path("soil_mir_predict_reference_input", reference)
    page = list(app.main)
    mode = app.radio(key="_rc6_value_predict_mode")
    spectra_input = app.text_input(key="_rc6_predict_path_soil_mir_predict_spectra_input")
    reference_input = app.text_input(key="_rc6_predict_path_soil_mir_predict_reference_input")
    assert page.index(mode) < page.index(spectra_input) < page.index(reference_input)
    app.selectbox(key="_rc6_value_predict_reference_sheet").set_value("STC").run()
    path("soil_mir_predict_output_input", output)
    if scenario == "covered":
        path("soil_mir_predict_output_input", reference)
        action("Run prediction")
        assert [message.value for message in app.error] == [
            "Choose a prediction results folder you can write to."
        ]
        path("soil_mir_predict_output_input", output)
    if scenario != "covered":
        action("Run prediction")
        assert app.session_state["rc6_section_predict"] == "Input and run"
        assert "soil_mir_prediction_result" not in app.session_state
        assert not list(output.glob("predictions/*"))
        report = app.session_state["soil_mir_prediction_compatibility"]["report"]
        run, = [button for button in app.button if button.label == "Run prediction"]
        details, = [item for item in app.expander if item.label == "Spectral coverage details"]
        page = [item for item in app.main if not hasattr(item, "children")]
        verdict, = [item for item in (*app.success, *app.error)
                    if item.value.startswith(report["reason"])]
        assert run.disabled
        assert not details.proto.expanded
        assert page.index(verdict) < page.index(run) < page.index(details.dataframe[0])
        if scenario == "rejected":
            assert not report["compatible"] and app.error
            assert page[page.index(run) - 1] == verdict
            assert_snapshot(request, "predict_page_rejected.json", _compatibility(report))
            return
        assert report["compatible"] and report["requires_confirmation"]
        confirm, = [item for item in app.checkbox if item.label.startswith("Confirm calculated")]
        assert page[page.index(run) - 1] == confirm
        assert not confirm.value
        confirm.check().run()
        action("Check only")
        assert "soil_mir_prediction_result" not in app.session_state
        assert not list(output.glob("predictions/*"))
        confirm, = [item for item in app.checkbox if item.label.startswith("Confirm calculated")]
        assert not confirm.value
        confirm.check().run()
        app.number_input(key="_rc6_value_predict_automatic_limit").set_value(9.75).run()
        assert "rc6_predict_confirmation" not in app.session_state
        app.number_input(key="_rc6_value_predict_automatic_limit").set_value(10.0).run()
        action("Run prediction")
        confirm, = [item for item in app.checkbox if item.label.startswith("Confirm calculated")]
        assert not confirm.value
        confirm.check().run()
    action("Run prediction")
    assert not app.error
    assert app.session_state["rc6_section_predict"] == "Results"
    result = app.session_state["soil_mir_prediction_result"]
    workbook = _workbook_snapshot(result["workbook_path"])
    assert downloads["Download prediction results Excel"] == result["workbook_path"].read_bytes()
    for row in workbook["sheets"]["Model Info"]["rows"]:
        if row[0] == "Source model":
            assert row[1] == str(model.resolve())
            row[1] = "<model path>"
    csv_data = downloads["Download sample predictions CSV"]
    assert csv_data == result["sample_predictions"].to_csv(index=False).encode()
    assert_snapshot(request, f"predict_page_{scenario}.json", {
        "file_predictions": frame_snapshot(result["file_predictions"]),
        "sample_predictions": frame_snapshot(result["sample_predictions"]),
        "metrics": result["metrics"],
        "compatibility": _compatibility(result["compatibility"]),
        "workbook": workbook,
        "sample_csv": frame_snapshot(pd.read_csv(BytesIO(csv_data))),
    })
