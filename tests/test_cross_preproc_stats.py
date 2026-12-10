from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest
from test_cross_instrument_qc import CROSS_TABLES, PE_AXIS, _batch, _mixed, _signal

from soil_mir.preprocessing import NO_SG_METHODS, PREPROCESSING_NAMES, fit_transform_preprocessor
from soil_mir.qc import Criteria, pair_metrics
from soil_mir.services import spectral_qc
from soil_mir.services.metric_guide import (
    BAND_COLUMN, BAND_EXCEL_FILLS, MEDIAN_RATIO_COLUMN, RATIO_COLUMN, REPLICATE_R_COLUMN,
    column_help,
)
from soil_mir.ui_navigation import section_key

METHODS = ["Raw Spectra", *(m for m in PREPROCESSING_NAMES if m != "Raw Spectra")]
SUMMARY = "Cross-setting summary"
PAIRS = "Cross-setting QC"
DIFFERENCES = "Cross-setting mean diff"
SETTING = "Cross-setting statistics preprocessing"
PREPROCESSED = " (preprocessed units)"


@pytest.fixture
def mixed_batch(tmp_path, monkeypatch):
    return _batch(tmp_path, monkeypatch, _mixed(), expected=None)


def test_raw_tables_equal_evaluated_tables(mixed_batch):
    raw = spectral_qc.cross_setting_tables(mixed_batch)
    evaluated = spectral_qc.evaluate_batch(mixed_batch, Criteria())
    assert set(raw) == CROSS_TABLES
    for sheet, frame in raw.items():
        pd.testing.assert_frame_equal(frame, evaluated[sheet], check_exact=True)


@pytest.mark.parametrize("method", METHODS)
def test_each_preprocessing_computes_pairs_and_ratios(mixed_batch, method):
    tables = spectral_qc.cross_setting_tables(mixed_batch, method)
    assert tables[PAIRS]["Reason"].eq("").all()
    assert tables[PAIRS]["NRMSE (%)"].notna().all()
    for sheet in (SUMMARY, PAIRS):
        assert tables[sheet][RATIO_COLUMN].notna().any()
        assert tables[sheet][BAND_COLUMN].notna().any()
    if method == "SNV":
        raw = spectral_qc.cross_setting_tables(mixed_batch)
        assert not np.allclose(tables[PAIRS]["NRMSE (%)"], raw[PAIRS]["NRMSE (%)"])


def test_msc_uses_all_aligned_scans_for_pairs_and_mean_difference(mixed_batch):
    entries, _, (grid, aligned) = mixed_batch.cross_setting["NSDA-1", "Bruker", "PerkinElmer"]
    names = sorted(aligned, key=lambda name: (name.endswith(".sp"), name))
    matrix = np.stack([aligned[name][::-1] for name in names])
    fitted, transformed = fit_transform_preprocessor(
        "MSC", matrix, {"sg_window": 11, "sg_polyorder": 2},
    )
    np.testing.assert_allclose(fitted["msc_reference"], matrix.mean(axis=0))
    by_name = dict(zip(names, transformed[:, ::-1]))
    tables = spectral_qc.cross_setting_tables(mixed_batch, "MSC")
    pairs = tables[PAIRS].set_index(["File A", "File B"])
    for a, b, _, _, axis in entries:
        expected = pair_metrics(by_name[a.filename], by_name[b.filename], axis)
        row = pairs.loc[(a.filename, b.filename)]
        assert row["RMSE" + PREPROCESSED] == pytest.approx(expected["rmse"])
        assert row["NRMSE (%)"] == pytest.approx(expected["nrmse"])
        edge = (grid >= 450) & (grid <= 600)
        delta = by_name[a.filename][edge] - by_name[b.filename][edge]
        assert row["RMSE 450–600 cm⁻¹" + PREPROCESSED] == pytest.approx(
            np.sqrt(np.mean(delta ** 2))
        )
    delta = transformed[:3].mean(axis=0) - transformed[3:].mean(axis=0)
    whole = tables[DIFFERENCES].iloc[0]
    assert whole["Mean difference" + PREPROCESSED] == pytest.approx(delta.mean())
    assert whole["RMS difference" + PREPROCESSED] == pytest.approx(np.sqrt(np.mean(delta ** 2)))
    assert whole["Largest absolute difference" + PREPROCESSED] == pytest.approx(abs(delta).max())


def test_units_change_only_au_columns_and_keep_header_help(mixed_batch):
    raw = spectral_qc.cross_setting_tables(mixed_batch)
    smooth = spectral_qc.cross_setting_tables(mixed_batch, "SG Smoothing")
    snv = spectral_qc.cross_setting_tables(mixed_batch, "SNV")
    assert spectral_qc.cross_unit("Raw Spectra") == spectral_qc.cross_unit("SG Smoothing") == "AU"
    assert spectral_qc.cross_unit("SNV") == "preprocessed units"
    for sheet in CROSS_TABLES:
        assert list(smooth[sheet]) == list(raw[sheet])
        assert list(snv[sheet]) == [c.replace(" (AU)", PREPROCESSED) for c in raw[sheet]]
        assert all(column_help(c) for c in snv[sheet] if c.endswith(PREPROCESSED))
    assert "RMSE" + PREPROCESSED in snv[PAIRS]
    assert "Mean difference" + PREPROCESSED in snv[DIFFERENCES]


def test_comparison_summarizes_sample_medians_in_display_order(tmp_path, monkeypatch):
    raw = _mixed()
    raw["NSDA-2_1.sp"] = (_signal(PE_AXIS, 1.05, .004), PE_AXIS)
    batch = _batch(tmp_path, monkeypatch, raw, expected=None)
    samples = spectral_qc.cross_method_samples(batch, window=13, polyorder=3)
    comparison = spectral_qc.cross_method_comparison(samples)
    assert list(comparison) == [
        "Setting A", "Setting B", "Preprocessing",
        "Median cross ÷ replicate NRMSE", "Median replicate Pearson r (%)",
        "Median cross-setting NRMSE (%)", "Median replicate NRMSE A (%)",
        "Median replicate NRMSE B (%)", "Median cross-setting Pearson r (%)",
        "Median cross-setting SAM (degrees)", "SG window", "SG polynomial order", "Samples",
        "Cross-setting pairs", "Status",
    ]
    assert comparison["Preprocessing"].tolist() == METHODS
    assert comparison["Status"].eq("").all()
    no_sg = comparison["Preprocessing"].isin(NO_SG_METHODS)
    assert comparison.loc[no_sg, ["SG window", "SG polynomial order"]].isna().all().all()
    assert comparison.loc[~no_sg, "SG window"].eq(13).all()
    assert comparison.loc[~no_sg, "SG polynomial order"].eq(3).all()
    row = comparison.set_index("Preprocessing").loc["SG Smoothing"]
    summary = spectral_qc.cross_setting_tables(batch, "SG Smoothing", 13, 3)[SUMMARY]
    assert row["Samples"] == 2
    assert row["Cross-setting pairs"] == 9
    for column in comparison.columns[3:10]:
        if column == "Median replicate Pearson r (%)":
            continue
        source = RATIO_COLUMN if column == MEDIAN_RATIO_COLUMN else column
        assert row[column] == pytest.approx(summary[source].median())
    pairs = spectral_qc.cross_setting_tables(batch, "SG Smoothing", 13, 3)["Cross-setting QC"]
    replicate = pairs[pairs["Comparison"] != "Cross-setting"]
    assert row["Median replicate Pearson r (%)"] == pytest.approx(
        replicate.groupby("Sample ID")["Pearson r (%)"].median().median())
    assert all(column_help(c) for c in comparison)


def test_sample_rows_are_the_summary_rows_of_each_method(tmp_path, monkeypatch):
    raw = _mixed()
    raw["NSDA-2_1.sp"] = (_signal(PE_AXIS, 1.05, .004), PE_AXIS)
    batch = _batch(tmp_path, monkeypatch, raw, expected=None)
    samples = spectral_qc.cross_method_samples(batch, window=13, polyorder=3)
    assert list(samples)[:4] == ["Setting A", "Setting B", "Sample ID", "Preprocessing"]
    assert samples["Preprocessing"].tolist() == [m for m in METHODS for _ in range(2)]
    assert all(column_help(c) for c in spectral_qc.SAMPLE_METHOD_METRICS)
    for method in METHODS:
        rows = samples.loc[samples["Preprocessing"] == method].set_index("Sample ID")
        tables = spectral_qc.cross_setting_tables(batch, method, 13, 3)
        summary = tables[SUMMARY].set_index("Sample ID")
        for column in (*spectral_qc.SAMPLE_METHOD_METRICS[2:], RATIO_COLUMN, BAND_COLUMN,
                       "Replicate basis", "Cross-setting pairs"):
            pd.testing.assert_series_equal(rows[column], summary[column], check_dtype=False,
                                           check_names=False)
        pairs = tables[PAIRS]
        replicate = pairs[pairs["Comparison"] != "Cross-setting"]
        expected = replicate.groupby("Sample ID")["Pearson r (%)"].median()
        np.testing.assert_allclose(rows[REPLICATE_R_COLUMN].astype(float),
                                   expected.reindex(rows.index).astype(float), equal_nan=True)
    comparison = spectral_qc.cross_method_comparison(samples).set_index("Preprocessing")
    for metric, median in ((RATIO_COLUMN, MEDIAN_RATIO_COLUMN),
                           (REPLICATE_R_COLUMN, REPLICATE_R_COLUMN)):
        matrix = spectral_qc.sample_method_matrix(samples, metric).set_index("Sample ID")
        assert matrix.index.tolist() == ["NSDA-1", "NSDA-2", "Median"]
        for method in METHODS:
            assert matrix.loc["Median", method] == pytest.approx(comparison.loc[method, median])
    ratio = spectral_qc.sample_method_matrix(samples, RATIO_COLUMN)
    assert list(ratio)[1:3] == ["Raw Spectra", "Raw Spectra replicate r (%)"]
    assert len(ratio.columns) == 1 + 2 * len(METHODS)
    assert ratio.set_index("Sample ID").loc["Median", "SNV replicate r (%)"] == pytest.approx(
        comparison.loc["SNV", REPLICATE_R_COLUMN])


def test_sg_failure_preserves_sample_rows_and_original_pair_errors(tmp_path, monkeypatch):
    raw = _mixed()
    full_path = tmp_path / "full"
    full_path.mkdir()
    full = _batch(full_path, monkeypatch, raw, expected=None)
    short = {name.replace("NSDA-1", "NSDA-3"): values for name, values in raw.items()
             if name.startswith("NSDA-1")}
    short["NSDA-3_3.sp"] = (np.ones_like(PE_AXIS), PE_AXIS)
    short_path = tmp_path / "short"
    short_path.mkdir()
    narrow = _batch(short_path, monkeypatch, short, expected=None,
                    range_mode="manual", lower=600., upper=620.)
    batch = replace(full, groups={**full.groups, **narrow.groups},
                    cross_setting={**full.cross_setting, **narrow.cross_setting})
    original = spectral_qc.cross_setting_tables(batch)
    processed = spectral_qc.cross_setting_tables(batch, "1st Derivative", window=21)
    summary = processed[SUMMARY].set_index("Sample ID")
    assert summary.loc["NSDA-1", "Cross-setting pairs"] == 6
    assert summary.loc["NSDA-3", "Cross-setting pairs"] == 0
    reason = summary.loc["NSDA-3", "Reason"]
    assert "odd SG window" in reason
    pairs = processed[PAIRS].loc[lambda frame: frame["Sample ID"] == "NSDA-3"]
    assert pairs["NRMSE (%)"].isna().all()
    invalid = original[PAIRS]["Reason"].eq("Constant spectrum")
    assert pairs.loc[invalid.reindex(pairs.index), "Reason"].eq("Constant spectrum").sum() == 5
    assert pairs["Reason"].eq(reason).sum() == 10
    differences = processed[DIFFERENCES]
    assert differences["Sample ID"].tolist() == original[DIFFERENCES]["Sample ID"].tolist()
    assert differences.loc[differences["Sample ID"] == "NSDA-3",
                           "Mean difference" + PREPROCESSED].isna().all()
    comparison = spectral_qc.cross_method_comparison(
        spectral_qc.cross_method_samples(batch, window=21)).set_index("Preprocessing")
    assert comparison.loc["1st Derivative", "Status"] == ""
    failed = spectral_qc.cross_method_comparison(
        spectral_qc.cross_method_samples(narrow, window=21)).set_index("Preprocessing")
    assert failed.loc["1st Derivative", "Status"] == reason


def _open_qc(tmp_path, monkeypatch, raw):
    source = tmp_path / "source"
    source.mkdir()
    _batch(source, monkeypatch, raw)
    output = tmp_path / "reports"
    page = Path(__file__).resolve().parents[1] / "app/pages/1_Spectral_QC.py"
    app = AppTest.from_file(page, default_timeout=60).run()
    app.text_input(key="_rc6_value_qc_dir").set_value(str(source)).run()
    app.text_input(key="_rc6_value_qc_output").set_value(str(output)).run()
    app.selectbox(key="_rc6_value_qc_count_mode").set_value("Planned count unknown").run()
    _click(app, "Run QC")
    return app, output


def _click(app, label):
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception


def test_statistics_selector_comparison_and_excel_report(tmp_path, monkeypatch):
    app, output = _open_qc(tmp_path, monkeypatch, _mixed())
    app.button(key=section_key("qc", "Compare")).click().run()
    app.button(key=section_key("qc_compare", "Cross-setting")).click().run()
    stats = app.selectbox(key="_rc6_value_qc_cross_stats_method")
    assert stats.label == "Statistics preprocessing" and stats.value == "Raw Spectra"
    stats.select("SNV").run()
    assert not app.exception
    assert app.selectbox(key="_rc6_value_qc_cross_method").value == "Raw Spectra"
    pair_frame = next(frame.value for frame in app.dataframe if "File A" in frame.value)
    assert "RMSE" + PREPROCESSED in pair_frame
    assert any("Mean difference" + PREPROCESSED in frame.value for frame in app.dataframe)
    _click(app, "Preprocessing methods")
    assert not app.dataframe and not app.get("plotly_chart")
    assert not app.session_state["qc_cross_comparison_cache"]
    _click(app, "Compare all preprocessing methods")
    summary, = app.dataframe
    methods = summary.value
    assert methods["Preprocessing"].tolist() == METHODS
    assert list(summary.proto.column_order[3:6]) == [
        MEDIAN_RATIO_COLUMN, REPLICATE_R_COLUMN, "Samples",
    ]
    config = json.loads(summary.proto.columns)
    assert config[MEDIAN_RATIO_COLUMN]["type_config"]["format"] == "%.2f"
    assert len(app.get("plotly_chart")) == 1
    _click(app, "Per-sample values")
    matrix, = app.dataframe
    assert list(matrix.proto.column_order) == ["Sample ID", *METHODS]
    assert matrix.value["Sample ID"].tolist()[-1] == "Median"
    app.toggle(key="_rc6_value_qc_method_show_replicate_r").set_value(True).run()
    matrix, = app.dataframe
    assert list(matrix.proto.column_order[1:5]) == [
        "Raw Spectra", "Raw Spectra replicate r (%)", METHODS[1], f"{METHODS[1]} replicate r (%)",
    ]
    app.toggle(key="_rc6_value_qc_method_show_replicate_r").set_value(False).run()
    app.selectbox(key="_rc6_value_qc_method_samples_metric").select(
        "Median cross-setting SAM (degrees)").run()
    assert not app.exception
    matrix = next(frame.value for frame in app.dataframe
                  if "Sample ID" in frame.value and "SNV" in frame.value)
    assert list(matrix) == ["Sample ID", *METHODS]
    app.button(key=section_key("qc", "Samples")).click().run()
    inspector = next(frame.value for frame in app.dataframe
                     if {"Sample ID", "Preprocessing", "Ratio band"} <= set(frame.value))
    assert inspector["Preprocessing"].tolist() == METHODS
    assert inspector["Sample ID"].nunique() == 1
    app.button(key=section_key("qc", "Compare")).click().run()
    assert app.session_state["rc6_section_qc_compare"] == "Cross-setting"
    assert app.session_state["rc6_section_qc_cross"] == "Preprocessing methods"
    assert app.session_state["rc6_section_qc_method_values"] == "Per-sample values"
    app.number_input(key="_rc6_value_qc_method_window").set_value(13).run()
    assert not app.dataframe and not app.get("plotly_chart")
    assert all(key[1:] != (13, 2) for key in app.session_state["qc_cross_comparison_cache"])
    _click(app, "Compare all preprocessing methods")
    assert len(app.dataframe) == 1 and len(app.get("plotly_chart")) == 1
    # The report uses the SG settings shown on the Preprocessing methods page.
    by_sample, methods = next(value for key, value
                              in app.session_state["qc_cross_comparison_cache"].items()
                              if key[1:] == (13, 2))
    # Switch panels to exercise the remembered selection and the report's on-demand comparison.
    app.session_state["qc_cross_comparison_cache"].clear()
    app.button(key=section_key("qc", "Export")).click().run()
    _click(app, "Save Excel QC report")
    report, = output.glob("Spectral_QC_Report_*.xlsx")
    with pd.ExcelFile(report) as book:
        assert set(book.sheet_names) >= CROSS_TABLES | {"Cross-setting methods",
                                                         "Cross-setting methods by sample"}
        exported_samples = pd.read_excel(book, sheet_name="Cross-setting methods by sample",
                                         keep_default_na=False, na_values=[""])
        assert list(exported_samples) == list(by_sample)
        assert len(exported_samples) == len(by_sample)
        np.testing.assert_allclose(exported_samples[RATIO_COLUMN].astype(float),
                                   by_sample[RATIO_COLUMN].astype(float), equal_nan=True)
        settings = pd.read_excel(book, sheet_name="Settings").set_index("Field")
        assert settings.loc[SETTING, "Value"] == "SNV"
        assert (settings.loc["Preprocessing method comparison SG", "Value"]
                == "SG window 13, polynomial order 2")
        assert "RMSE" + PREPROCESSED in pd.read_excel(book, sheet_name=PAIRS)
        assert "Mean difference" + PREPROCESSED in pd.read_excel(book, sheet_name=DIFFERENCES)
        exported = pd.read_excel(book, sheet_name="Cross-setting methods", keep_default_na=False)
        for column in ("SG window", "SG polynomial order"):
            exported[column] = pd.to_numeric(exported[column]).astype("Int64")
        sg = ["SG window", "SG polynomial order"]
        pd.testing.assert_frame_equal(exported.drop(columns=sg), methods.drop(columns=sg),
                                      check_dtype=False)
        pd.testing.assert_frame_equal(exported[sg], methods[sg], check_dtype=False)
        assert exported[sg].isna().sum().sum() == 2 * 3
    with report.open("rb") as stream:
        workbook = load_workbook(stream)
    # Header row and the leading identity columns stay in view.
    assert workbook["Cross-setting methods by sample"].freeze_panes == "D2"
    assert workbook["Cross-setting methods"].freeze_panes == "D2"
    assert workbook[SUMMARY].freeze_panes == "D2"
    sheet = workbook[PAIRS]
    band_column = list(cell.value for cell in sheet[1]).index(BAND_COLUMN) + 1
    band = next(cell for (cell,) in sheet.iter_rows(min_row=2, min_col=band_column,
                                                   max_col=band_column) if cell.value)
    assert band.fill.fgColor.rgb.endswith(BAND_EXCEL_FILLS[band.value])
    workbook.close()


def test_opus_only_excel_report_has_the_original_frames(tmp_path, monkeypatch):
    opus = {name: values for name, values in _mixed().items() if name.endswith(".0")}
    app, output = _open_qc(tmp_path, monkeypatch, opus)
    _, criteria, _ = app.session_state["rc6_qc_setup"]
    tables = spectral_qc.evaluate_batch(app.session_state["qc_data"], criteria)
    # Reuse the UI run's timestamp so the report comparison can stay exact.
    settings = tables["Settings"].set_index("Field")
    reviewed = app.session_state["rc6_qc_tables"]["Settings"].set_index("Field")
    settings.loc["Timestamp UTC", "Value"] = reviewed.loc["Timestamp UTC", "Value"]
    tables["Settings"] = settings.reset_index()
    expected = spectral_qc.report_bytes(tables, criteria)
    app.button(key=section_key("qc", "Export")).click().run()
    _click(app, "Save Excel QC report")
    report, = output.glob("Spectral_QC_Report_*.xlsx")
    with pd.ExcelFile(BytesIO(expected)) as before, pd.ExcelFile(report) as after:
        assert before.sheet_names == after.sheet_names
        assert not set(after.sheet_names) & (CROSS_TABLES | {
            "Cross-setting methods", "Cross-setting methods by sample"})
        for sheet in before.sheet_names:
            pd.testing.assert_frame_equal(pd.read_excel(before, sheet_name=sheet),
                                          pd.read_excel(after, sheet_name=sheet), check_exact=True)
        assert SETTING not in pd.read_excel(after, sheet_name="Settings")["Field"].values
