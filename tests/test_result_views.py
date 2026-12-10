from io import BytesIO
import json
from pathlib import Path

from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
import numpy as np
import pandas as pd
from PIL import Image
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from soil_mir.methods import validation_method_label
from soil_mir.reporting import _export_validation_plots
from soil_mir.ui_navigation import section_key
from soil_mir.ui_spectra_charts import PLOTLY_CONFIG
from test_v08_baseline_outputs import calibration_run  # noqa: F401
from v08_baseline_data import ROOT


METRICS = {"R²", "RMSE", "RPIQ", "Bias", "RPD", "MAE", "CCC"}
RESIDUAL_LABEL = "Residual (measured - predicted)"


def switch(app, page, label):
    app.button(key=section_key(page, label)).click().run()
    assert not app.exception and not app.error


@pytest.fixture
def png_downloads(monkeypatch):
    saved = {}
    download = st.download_button

    def capture(label, data, **kwargs):
        if label == "Download figure (PNG)":
            assert kwargs["mime"] == "image/png"
            saved[kwargs["file_name"]] = data
        return download(label, data, **kwargs)

    monkeypatch.setattr(st, "download_button", capture)
    return saved


def charts(app, count):
    assert not app.get("imgs") and not app.get("image")
    plots = app.get("plotly_chart")
    assert len(plots) == count
    for plot in plots:
        assert plot.proto.theme == "streamlit"
        assert json.loads(plot.proto.config) == PLOTLY_CONFIG
    buttons = app.get("download_button")
    assert [button.proto.label for button in buttons] == ["Download figure (PNG)"] * count
    return [json.loads(plot.proto.spec) for plot in plots]


def assert_scatter(fit, frame, predicted_label, title):
    points, line = fit["data"]
    assert points["x"] == frame["Measured"].tolist()
    assert points["y"] == frame["Predicted"].tolist()
    assert line["x"] == line["y"] and line["name"] == "1:1 line"
    layout = fit["layout"]
    assert layout["title"]["text"] == title
    assert layout["xaxis"]["title"]["text"] == "Measured"
    assert layout["yaxis"]["title"]["text"] == predicted_label
    assert layout["yaxis"]["scaleanchor"] == "x"


def assert_residuals(scatter, histogram, frame, residual, predicted_label, title):
    points, = scatter["data"]
    assert points["x"] == frame["Predicted"].tolist()
    assert points["y"] == residual.tolist()
    expected, _ = np.histogram(residual, bins=min(12, len(residual)))
    assert histogram["data"][0]["y"] == expected.tolist()
    for spec, x_axis, y_axis, suffix, reference_axis in (
        (scatter, predicted_label, RESIDUAL_LABEL, "residuals", "y"),
        (histogram, RESIDUAL_LABEL, "Count", "residual distribution", "x"),
    ):
        layout = spec["layout"]
        assert layout["title"]["text"] == f"{title} {suffix}"
        assert layout["xaxis"]["title"]["text"] == x_axis
        assert layout["yaxis"]["title"]["text"] == y_axis
        line, = layout["shapes"]
        assert line[reference_axis + "0"] == line[reference_axis + "1"] == 0


def assert_pngs(downloads, prefix):
    assert set(downloads) == {f"{prefix}-{plot}.png" for plot in (
        "fit", "residuals", "residual-distribution",
    )}
    for data in downloads.values():
        with Image.open(BytesIO(data)) as image:
            assert image.format == "PNG"
            assert image.size == (2100, 1800)
            assert image.info["dpi"] == pytest.approx((300, 300), abs=0.01)
            assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)


def test_modeling_results_order_unique_metrics_and_remembered_views(calibration_run, png_downloads):
    _, results = calibration_run
    result = next(iter(results.values()))
    run_dir = Path(result["artifacts"]["workbook"]).parents[2]
    app = AppTest.from_file(ROOT / "app/pages/2_Modeling.py", default_timeout=60)
    app.session_state["soil_mir_results"] = results
    app.session_state["soil_mir_last_run_dir"] = str(run_dir)
    app.session_state["rc6_requested_section_modeling"] = "Results"
    app.run()
    assert not app.exception and not app.error
    assert app.session_state["rc6_section_modeling_results"] == "Overview"

    def assert_one_run_path():
        text = [*app.caption, *app.success, *app.code]
        assert sum(str(run_dir) in item.value for item in text) == 1

    assert_one_run_path()
    title = f"{result['property']} — {validation_method_label(result['method'])}"
    attribution = title.replace(" — ", " · ")
    conclusion, = [item for item in app.markdown if attribution in item.value]
    order = list(app._tree)
    metrics = [metric for metric in app.metric if metric.label in METRICS]
    assert {metric.label for metric in metrics} == METRICS and len(metrics) == 7
    comparison, = [item for item in app.expander if item.label == "Validation comparison"]
    final, = [item for item in app.expander if item.label == "Final calibration details"]
    assert order.index(conclusion) < min(order.index(metric) for metric in metrics)
    assert max(order.index(metric) for metric in metrics) < order.index(comparison)
    assert not comparison.proto.expanded and not final.proto.expanded
    assert not final.expander
    assert any(button.label == "Fit and save final model" for button in final.button)

    switch(app, "modeling_results", "Diagnostics")
    assert_one_run_path()
    assert app.session_state["rc6_section_modeling_diagnostics"] == "Fit"
    predictions = result["predictions"]
    fit, = charts(app, 1)
    assert_scatter(fit, predictions, "Validation predicted", title)
    switch(app, "modeling_diagnostics", "Residuals")
    scatter, histogram = charts(app, 2)
    assert_residuals(scatter, histogram, predictions, predictions["Residual"],
                     "Validation predicted", title)
    assert_pngs(png_downloads, "modeling")
    switch(app, "modeling_diagnostics", "Rank & splits")
    charts(app, 0)
    assert {heading.value for heading in app.subheader} == {
        "Selected model rank path", "Outer-split RMSE",
    }

    switch(app, "modeling_results", "Detailed Results")
    assert app.session_state["rc6_section_modeling_detailed_results"] == "Validation predictions"
    for label, field in (("Validation predictions", "predictions"),
                         ("Outer split details", "folds"),
                         ("Final calibration search", "final_search")):
        switch(app, "modeling_detailed_results", label)
        table, = app.dataframe
        pd.testing.assert_frame_equal(table.value, result[field])
        assert not app.metric and not any(item.value == "Validation summary" for item in app.subheader)
    switch(app, "modeling_results", "Diagnostics")
    assert app.session_state["rc6_section_modeling_diagnostics"] == "Rank & splits"
    switch(app, "modeling_results", "Detailed Results")
    assert app.session_state["rc6_section_modeling_detailed_results"] == "Final calibration search"


def test_predict_results_default_validation_availability_and_coverage(png_downloads):
    app = AppTest.from_file(ROOT / "app/pages/5_Predict.py", default_timeout=60)
    app.context["theme"] = "dark"
    frame = pd.DataFrame({"Sample": ["A", "B", "C"], "Measured": [1., 2., 3.],
                          "Predicted": [1.2, 1.7, 2.4]})
    result = {
        "mode": "External validation", "bundle": {"property_name": "STC", "selected_rank": 2},
        "sample_predictions": frame, "file_predictions": frame,
        "compatibility": {"metadata": {"Compatible": True}},
        "metrics": {"R2": 0.9, "Samples": len(frame)},
        "rc6_model_path": "model.joblib", "rc6_spectra_dir": "scans", "reference_sheet": "STC",
    }
    app.session_state["soil_mir_prediction_result"] = result
    app.session_state["rc6_requested_section_predict"] = "Results"
    app.run()
    assert not app.exception and not app.error
    assert app.session_state["rc6_section_predict_results"] == "Predictions"
    assert any("Historical result" in warning.value for warning in app.warning)
    provenance, = [item for item in app.caption if item.value.startswith("Source model:")]
    predictions_button = app.button(key=section_key("predict_results", "Predictions"))
    order = list(app._tree)
    assert order.index(provenance) < order.index(predictions_button)
    assert [item.value for item in app.subheader] == ["Sample predictions"]
    pd.testing.assert_frame_equal(app.dataframe[0].value, frame)
    assert not app.metric and not app.get("plotly_chart")

    switch(app, "predict_results", "Validation")
    fit, scatter, histogram = charts(app, 3)
    assert not app.dataframe
    assert {metric.label for metric in app.metric} == METRICS | {"Samples", "Spectra"}
    title = "STC — external validation"
    assert_scatter(fit, frame, "Predicted", title)
    assert_residuals(scatter, histogram, frame, frame["Measured"] - frame["Predicted"],
                     "Predicted", title)
    assert all(plot["layout"]["paper_bgcolor"] == "#17211D" for plot in (fit, scatter, histogram))
    assert_pngs(png_downloads, "predict")

    switch(app, "predict_results", "Model & coverage")
    assert not app.get("plotly_chart") and not app.get("download_button")
    assert {metric.label for metric in app.metric} == {"Property", "PLS rank", "Preprocessing", "Transform"}
    details, = app.expander
    assert details.label == "Saved compatibility and extrapolation details"
    assert details.dataframe[0].value.to_dict("records") == [{"Check": "Compatible", "Value": "True"}]

    switch(app, "predict_results", "Validation")
    app.session_state["soil_mir_prediction_result"] = {
        **result, "mode": "Predict only", "sample_predictions": frame.drop(columns="Measured"),
    }
    app.run()
    assert not app.exception and not app.error
    assert not any(button.key == section_key("predict_results", "Validation") for button in app.button)
    assert [item.value for item in app.subheader] == ["Sample predictions"]
    assert not app.get("plotly_chart") and not app.metric


def test_validation_pdf_still_uses_matplotlib_figures(tmp_path, monkeypatch):
    save = PdfPages.savefig
    figures = []

    def capture(pdf, figure, **kwargs):
        assert isinstance(figure, Figure) and kwargs["facecolor"] == "white"
        figures.append(figure.axes[0].get_title())
        return save(pdf, figure, **kwargs)

    monkeypatch.setattr(PdfPages, "savefig", capture)
    pdf = tmp_path / "validation.pdf"
    _export_validation_plots({
        "property": "STC", "method": "kfold",
        "predictions": pd.DataFrame({"Measured": [1., 2.], "Predicted": [1.1, 1.9]}),
    }, pdf)
    assert figures == [f"STC — kfold — {plot}" for plot in (
        "measured vs predicted", "residuals", "residual distribution",
    )]
    assert pdf.read_bytes().startswith(b"%PDF-")
