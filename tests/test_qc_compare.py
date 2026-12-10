import json
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from soil_mir.services.metric_guide import BAND_COLORS, RATIO_COLUMN, REPLICATE_R_COLUMN
from soil_mir.ui_navigation import section_key
from soil_mir.ui_qc_compare import UNRELIABLE_RATIO_FILL, ratio_band_styles
from test_v08_baseline_outputs import _qc_inputs


def test_ratio_colour_uses_replicate_r_without_changing_band_or_value():
    frame = pd.DataFrame({
        RATIO_COLUMN: [1.0, 1.0, 2.0, 4.0, None],
        REPLICATE_R_COLUMN: pd.Series([89.9, 90.0, None, 91.0, 89.9], dtype="Float64"),
    })
    original = frame.copy()
    styles = ratio_band_styles(frame[RATIO_COLUMN], frame[REPLICATE_R_COLUMN])
    fills = [UNRELIABLE_RATIO_FILL, BAND_COLORS["Consistent"],
             BAND_COLORS["Systematic offset"], BAND_COLORS["Large difference"]]
    assert styles.tolist() == [*(f"background-color: {fill}" for fill in fills), ""]
    pd.testing.assert_frame_equal(frame, original)


def test_cross_summary_selection_updates_spectra_for_the_physical_sample(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    source = tmp_path / "spectra"
    _qc_inputs(source, monkeypatch)
    page = Path(__file__).resolve().parents[1] / "app/pages/1_Spectral_QC.py"
    app = AppTest.from_file(page, default_timeout=60).run()
    app.text_input(key="_rc6_value_qc_dir").set_value(str(source)).run()
    next(button for button in app.button if button.label == "Run QC").click().run()
    app.button(key=section_key("qc", "Compare")).click().run()
    app.button(key=section_key("qc_compare", "Cross-setting")).click().run()
    table, = [table for table in app.dataframe if "Replicate basis" in table.value]
    config = json.loads(table.proto.columns)
    assert config["Sample ID"]["pinned"] and "width" not in config["Sample ID"]
    assert config["Median cross-setting Pearson r (%)"]["label"] == "Shape match r (%)"
    assert "replicate r < 90%" in config[RATIO_COLUMN]["help"]

    # Select the first row under a descending sample sort using its original position.
    samples = table.value["Sample ID"].reset_index(drop=True)
    row = int(samples.sort_values(ascending=False).index[0])
    assert row != 0
    widgets = app._tree.get_widget_states()
    event = widgets.widgets.add(id=table.proto.id)
    event.string_value = json.dumps({"selection": {"rows": [row], "columns": [], "cells": []}})
    app._run(widgets)
    assert not app.exception
    selector = app.selectbox(key="_rc6_value_qc_cross_sample")
    assert selector.value == samples.iloc[row] == "NSDA-2"
    chart, = app.get("plotly_chart")
    layout = json.loads(chart.proto.spec)["layout"]
    assert "NSDA-2" in layout["annotations"][0]["text"]

    app.button(key=section_key("qc_cross", "Preprocessing methods")).click().run()
    next(b for b in app.button if b.label == "Compare all preprocessing methods").click().run()
    assert len(app.dataframe) == 1 and len(app.get("plotly_chart")) == 3
    app.button(key=section_key("qc_method_values", "Per-sample values")).click().run()
    matrix, = app.dataframe
    assert list(matrix.proto.column_order[:3]) == ["Sample ID", "Setting A", "Setting B"]
    assert matrix.value["Sample ID"].eq("Median").sum() == 3
