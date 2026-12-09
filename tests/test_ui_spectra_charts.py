from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from soil_mir.qc import pair_metrics
from soil_mir.services.metric_guide import REGION_NOTES
from soil_mir.ui_spectra_charts import (
    PLOTLY_CONFIG, SAMPLE_AVERAGE, TABLEAU_10, WAVENUMBER_TITLE, clip_spectra,
    cross_setting_figure, histogram_chart, range_cross_summary, range_pair_stats,
    region_ranges, sample_figure, setting_colors, spectra_frame,
)


def test_spectra_frame_keeps_file_order_and_native_wavenumber_grids():
    frame = spectra_frame({
        "A.0": (np.array([550, 500, 450]), np.array([1., 2., 3.])),
        "A.sp": (np.array([500, 600]), np.array([.5, 1.])),
    })
    assert frame.columns.tolist() == ["File", "Wavenumber", "Value"]
    assert list(frame.itertuples(index=False, name=None)) == [
        ("A.0", 550, 1.), ("A.0", 500, 2.), ("A.0", 450, 3.),
        ("A.sp", 500, .5), ("A.sp", 600, 1.),
    ]
    clipped = clip_spectra(frame, (500, 550))
    assert clipped["Wavenumber"].tolist() == [550, 500, 500]
    assert clip_spectra(frame, (501, 549)).empty
    assert clip_spectra(spectra_frame({}), (450, 600)).columns.tolist() == frame.columns.tolist()


def test_region_choices_clip_to_data_and_label_overlapping_regions():
    choices = region_ranges(((3600, 4000), (600, 1500), (400, 600), (900, 2200)),
                            (475, 1250))
    assert choices == {
        (600, 1500): ((600, 1250), f"600–1250 cm⁻¹ — {REGION_NOTES[600, 1500]}"),
        (400, 600): ((475, 600), f"475–600 cm⁻¹ — {REGION_NOTES[400, 600]}"),
        (900, 2200): ((900, 1250), "900–1250 cm⁻¹ — Batch QC region"),
    }
    assert region_ranges(((2800, 3000),), (475, 1250)) == {}


def test_range_pair_stats_match_pair_metrics_on_the_masked_grid():
    axis = np.arange(2500., 2200., -2.)
    a = np.sin(axis / 270.)
    b = 1.1 * np.cos(axis / 300.)
    bounds = 2280., 2440.
    mask = (axis >= bounds[0]) & (axis <= bounds[1])
    metrics = pair_metrics(a[mask], b[mask], axis[mask], exclude_co2=True, regions=())
    frame, message = range_pair_stats(
        axis, {"a": a, "b": b}, bounds, exclude_co2=True, unit="preprocessed units",
    )
    assert message is None
    assert frame[["File A", "File B"]].iloc[0].tolist() == ["a", "b"]
    assert frame.iloc[0, 2:].tolist() == pytest.approx([
        metrics["r"] * 100, metrics["nrmse"], metrics["sam"], metrics["mean_difference"],
    ])
    assert frame.columns[-1] == "Mean difference (preprocessed units)"


def test_range_stats_require_ten_points_after_co2_exclusion():
    axis = np.arange(2291., 2310.)
    spectra = {"a": axis, "b": axis + 1.}
    bounds = axis[0], axis[-1]
    instruments = {"a": "Bruker", "b": "PerkinElmer"}
    message = "Choose a range with at least 10 spectral points to compute statistics."
    assert range_pair_stats(axis, spectra, bounds, exclude_co2=True, unit="AU") == (None, message)
    assert range_cross_summary(
        axis, spectra, instruments, bounds, exclude_co2=True, unit="AU",
    ) == (None, None, message)
    frame, reason = range_pair_stats(axis, spectra, (2291., 2300.), exclude_co2=False, unit="AU")
    assert len(frame) == 1 and reason is None


def test_range_stats_report_failed_pairs_and_omit_ratio_without_replicates():
    axis = np.arange(1000., 1011.)
    spectra = {"a": np.ones_like(axis), "b": axis}
    bounds = axis[0], axis[-1]
    instruments = {"a": "Bruker", "b": "PerkinElmer"}
    frame, message = range_pair_stats(axis, spectra, bounds, exclude_co2=False, unit="AU")
    assert message is None
    reason = "Constant spectrum or near-zero metric denominator."
    assert frame["Reason"].tolist() == [reason]
    assert frame["NRMSE (%)"].isna().all()
    summary, ratio, message = range_cross_summary(
        axis, spectra, instruments, bounds, exclude_co2=False, unit="AU",
    )
    assert ratio is None and message is None
    assert summary["Pairs"].tolist() == [0, 0, 0]
    assert summary["Reason"].tolist() == [f"a − b: {reason}", "", ""]

    spectra["a"] = axis + 1.
    summary, ratio, message = range_cross_summary(
        axis, spectra, instruments, bounds, exclude_co2=False, unit="AU",
    )
    assert ratio is None and message is None
    assert summary["Pairs"].tolist() == [1, 0, 0]


def assert_paired_axes(fig, legend_title):
    layout = fig.layout
    assert layout.dragmode == "zoom" and layout.hovermode == "x unified"
    # A fixed high → low range; double-click reset cannot restore reversed autorange here.
    assert layout.xaxis.autorange is False and layout.xaxis2.autorange is False
    assert layout.xaxis2.range[0] > layout.xaxis2.range[1]
    assert layout.xaxis.matches == "x2"
    assert layout.xaxis.showticklabels and layout.xaxis2.showticklabels
    assert layout.xaxis.title.text is None
    assert layout.xaxis2.title.text == WAVENUMBER_TITLE
    assert (layout.yaxis.title.text, layout.yaxis2.title.text) == ("AU", "Difference: AU")
    assert layout.legend.title.text == legend_title
    assert layout.legend.orientation == "h" and layout.legend.y < 0
    zero, = layout.shapes
    assert zero.yref == "y2" and zero.y0 == zero.y1 == 0
    assert (zero.line.dash, zero.line.color) == ("dash", "#808080")
    assert all(t.type == "scatter" and "%{y:.5g}" in t.hovertemplate for t in fig.data)


@pytest.mark.parametrize(("dark", "color"), [(False, "#263238"), (True, "#E4ECE8")])
def test_cross_figure_groups_replicates_and_shares_wavenumber(dark, color):
    instruments = {**dict.fromkeys(["a", "b", "c", "d"], "Bruker"), "e": "PerkinElmer"}
    points = ([800, 700], [0.1, 0.2])
    overlay = spectra_frame(dict.fromkeys(instruments, points))
    colors = setting_colors(["Bruker", "PerkinElmer"])
    fig = cross_setting_figure(overlay, spectra_frame({"mean difference": points}),
                               "S1", "Raw Spectra", "AU", instruments, colors,
                               ("Bruker", "PerkinElmer"), dark=dark)
    assert_paired_axes(fig, "Setting")
    assert fig.layout.annotations[0].text == "S1 — Bruker and PerkinElmer scans (Raw Spectra)"
    assert fig.layout.annotations[1].text == "S1 — Bruker mean minus PerkinElmer mean (Raw Spectra)"
    *scans, mean = fig.data
    assert [t.line.color for t in scans] == ["#1F77B4"] * 4 + ["#FF7F0E"]
    assert [t.line.dash for t in scans] == ["solid", "dash", "dot", "dashdot", "solid"]
    assert [t.meta for t in scans] == list(instruments)
    assert [t.name for t in scans if t.showlegend] == ["Bruker", "PerkinElmer"]
    assert all(t.mode == "lines" and t.xaxis == "x" for t in scans)
    assert mean.xaxis == "x2" and mean.line.color == color and not mean.showlegend


@pytest.mark.parametrize(("dark", "color"), [(False, "#263238"), (True, "#E4ECE8")])
def test_sample_figure_styles_files_average_and_pairwise_differences(dark, color):
    points = ([900, 800], [1, 2])
    overlay = spectra_frame({"b": ([900], [2]), "a": points, SAMPLE_AVERAGE: points})
    diff = spectra_frame({"a - b": points})
    fig = sample_figure(overlay, diff, "Raw Spectra", "AU", ["a", "b"], "b",
                        reference=SAMPLE_AVERAGE, dark=dark)
    assert_paired_axes(fig, "File")
    panel, grid, ticks = ("#17211D", "#33473D", "#A9BDB1") if dark else (
        "#FFFFFF", "#D6E2DA", "#52645B",
    )
    assert fig.layout.paper_bgcolor == fig.layout.plot_bgcolor == panel
    for axis in (fig.layout.xaxis, fig.layout.yaxis, fig.layout.xaxis2, fig.layout.yaxis2):
        assert axis.gridcolor == grid
        assert axis.tickfont.color == ticks
    assert fig.layout.legend2.title.text == "Difference"
    assert fig.layout.legend2.orientation == "h" and fig.layout.legend2.y < fig.layout.legend.y
    b, a, average, pair = fig.data
    assert (b.line.color, b.line.width, b.line.dash, b.mode) == (
        TABLEAU_10[1], 3, "solid", "lines+markers",
    )
    assert (a.line.color, a.line.width, a.opacity, a.mode) == (TABLEAU_10[0], 1, 0.5, "lines")
    assert (average.line.color, average.line.dash) == (color, "dash")
    assert [t.name for t in fig.data] == [
        "b (selected)", "a (other)", f"{SAMPLE_AVERAGE} (reference)", "a - b",
    ]
    assert [t.legend for t in fig.data] == ["legend", "legend", "legend", "legend2"]


def test_selected_reference_is_a_single_thick_dashed_trace():
    overlay = spectra_frame({"a": ([900, 800], [1, 2]), "b": ([900, 800], [2, 3])})
    fig = sample_figure(overlay, None, "Raw Spectra", "AU", ["a", "b"], "a",
                        reference="a", dark=False)
    selected, other = fig.data
    assert (selected.name, selected.line.width, selected.line.dash) == (
        "a (selected / reference)", 3, "dash",
    )
    assert other.name == "b (other)"
    hidden = sample_figure(overlay.loc[overlay["File"] == "b"], None, "Raw Spectra", "AU",
                           ["a", "b"], "b", reference="a", dark=False)
    assert [trace.name for trace in hidden.data] == ["b (selected)"]


@pytest.mark.parametrize("difference", [None, spectra_frame({})])
def test_missing_difference_keeps_one_row(difference):
    overlay = spectra_frame({"a": ([600], [1])})
    for fig in (
        sample_figure(overlay, difference, "SNV", "AU", ["a"], None, dark=False),
        cross_setting_figure(overlay, difference, "S", "SNV", "AU", {"a": "Bruker"},
                             {"Bruker": "#1F77B4"}, ("Bruker", "PerkinElmer"), dark=False),
    ):
        assert "xaxis2" not in fig.to_dict()["layout"]
        assert fig.layout.xaxis.title.text == WAVENUMBER_TITLE
        assert len(fig.layout.annotations) == len(fig.data) == 1
        assert not fig.layout.shapes


@pytest.mark.parametrize("n", [1, 35])
def test_histogram_preserves_bin_counts_and_edges(n):
    values = pd.Series(np.arange(n))
    fig = histogram_chart(values, "Max NRMSE (%)")
    bars, = fig.data
    counts, edges = np.histogram(values, bins=min(n, 20))
    np.testing.assert_array_equal(bars.y, counts)
    np.testing.assert_allclose(np.asarray(bars.x) - np.asarray(bars.width) / 2, edges[:-1])
    np.testing.assert_allclose(np.asarray(bars.x) + np.asarray(bars.width) / 2, edges[1:])
    assert bars.type == "bar" and fig.layout.dragmode == "zoom"
    assert fig.layout.xaxis.title.text == "Max NRMSE (%)"
    assert fig.layout.yaxis.title.text == "Samples"


def test_plotly_config_and_no_altair_charts_in_app():
    assert PLOTLY_CONFIG == {
        "displayModeBar": True, "scrollZoom": True, "doubleClick": "reset+autosize",
        "displaylogo": False, "modeBarButtonsToRemove": ["select2d", "lasso2d"],
    }
    root = Path(__file__).resolve().parents[1]
    for directory in ("app", "src"):
        for path in (root / directory).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            assert "altair_chart" not in source and "import altair" not in source, path


def test_cross_setting_figure_gives_each_setting_one_colour():
    settings = {"a": "Bruker", "b": "PerkinElmer", "c": "PerkinElmer · noCO2",
                "d": "PerkinElmer · noCO2"}
    points = ([800, 700], [0.1, 0.2])
    colors = setting_colors(["Bruker", "PerkinElmer", "PerkinElmer · noCO2"])
    fig = cross_setting_figure(spectra_frame(dict.fromkeys(settings, points)), None, "S", "SNV",
                               "AU", settings, colors, ("PerkinElmer", "PerkinElmer · noCO2"),
                               dark=False)
    assert [t.line.color for t in fig.data] == list(TABLEAU_10[:3]) + [TABLEAU_10[2]]
    assert [t.name for t in fig.data if t.showlegend] == [
        "Bruker", "PerkinElmer", "PerkinElmer · noCO2"]
    assert fig.layout.annotations[0].text == (
        "S — Bruker, PerkinElmer, PerkinElmer · noCO2 scans (SNV)")


def test_range_cross_summary_names_the_two_settings():
    axis = np.linspace(1000., 900., 50)
    spectra = {name: np.sin(axis / (10. + i)) + i * .01
               for i, name in enumerate(["p1", "p2", "n1", "n2"])}
    settings = {"n1": "PerkinElmer · noCO2", "n2": "PerkinElmer · noCO2",
                "p1": "PerkinElmer", "p2": "PerkinElmer"}
    summary, ratio, _ = range_cross_summary(axis, spectra, settings, (900., 1000.),
                                            exclude_co2=False, unit="AU")
    assert summary["Comparison"].tolist() == [
        "Cross-setting", "PerkinElmer · noCO2 replicate", "PerkinElmer replicate"]
    assert summary["Pairs"].tolist() == [4, 1, 1] and ratio is not None
