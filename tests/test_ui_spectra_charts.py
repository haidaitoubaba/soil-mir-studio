import numpy as np
import pytest

from soil_mir.qc import pair_metrics
from soil_mir.services.metric_guide import REGION_NOTES
from soil_mir.ui_spectra_charts import (
    SAMPLE_AVERAGE, clip_spectra, cross_overlay_chart, difference_chart, range_cross_summary,
    range_pair_stats,
    region_ranges, sample_overlay_chart, spectra_frame,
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


def test_theme_coloured_spectra_use_svg_to_inherit_text_colour():
    axis = np.array([600., 601.])
    values = np.array([0.1, 0.2])
    spectrum = spectra_frame({"File": (axis, values)})
    average = spectra_frame({"File": (axis, values), SAMPLE_AVERAGE: (axis, values)})
    specs = [
        difference_chart(spectrum, "Instrument means", "Absorbance (AU)").to_dict(),
        sample_overlay_chart(average, "Sample", "Absorbance (AU)", ["File"], None).to_dict(),
    ]
    for spec in specs:
        assert spec["usermeta"]["embedOptions"]["renderer"] == "svg"
    assert "usermeta" not in sample_overlay_chart(
        spectrum, "Sample", "Absorbance (AU)", ["File"], None,
    ).to_dict()


def test_legends_sit_below_plots_without_truncation():
    frame = spectra_frame({"a": (np.array([1000.0, 900.0]), np.array([1.0, 2.0])),
                           "b": (np.array([1000.0, 900.0]), np.array([1.5, 2.5]))})
    charts = [
        sample_overlay_chart(frame, "t", "u", ["a", "b"], None),
        difference_chart(frame, "t", "u", by_file=True),
        cross_overlay_chart(frame, "t", "u", {"a": "Bruker", "b": "PerkinElmer"}),
    ]
    for chart in charts:
        legends = [layer["encoding"]["color"]["legend"] for layer in chart.to_dict()["layer"]
                   if "field" in layer.get("encoding", {}).get("color", {})]
        assert legends
        assert all(layer["encoding"]["y"]["axis"]["minExtent"] == 64
                   for layer in chart.to_dict()["layer"] if "y" in layer.get("encoding", {})
                   and "field" in layer["encoding"]["y"])
        assert all(legend["orient"] == "bottom" and legend["labelLimit"] == 0
                   for legend in legends)
