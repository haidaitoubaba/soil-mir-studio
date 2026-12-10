import numpy as np
import pandas as pd
import pytest

from soil_mir.preprocessing import PREPROCESSING_NAMES
from soil_mir.qc import Criteria, Scan, pair_metrics
from soil_mir.services import spectral_qc
from soil_mir.services.calibration import source_format
from soil_mir.services.qc_manifest import (
    resolve_expected, resolve_groups, scan_instrument, split_settings,
)
from soil_mir.ui_spectra_charts import range_cross_summary, range_pair_stats

SETTINGS = ("Bruker", "PerkinElmer")
BRUKER_AXIS = np.linspace(3998., 399., 2520)
PE_AXIS = np.linspace(4000., 450., 3551)
CROSS_TABLES = {"Cross-setting summary", "Cross-setting QC", "Cross-setting mean diff"}
BASE_TABLES = {
    "Overview", "Sample QC", "Pairwise QC", "Regional QC", "File QC", "Replicate Diagnosis",
    "Rescan List", "Agreed Spectra", "Review decisions", "Sample Rescan List",
    "Method Comparison", "USDA Scan Scores", "Threshold Sensitivity", "Settings",
    "Threshold diagnostics",
}


def _signal(axis, shift=0., noise=0.):
    return 1 + .3 * np.sin(axis / 150. + shift) + noise * np.cos(axis / 37.)


def _batch(tmp_path, monkeypatch, raw, **kwargs):
    for name in raw:
        (tmp_path / name).write_bytes(b"fixture")
    def load(directory, files, cache_root, **_):
        return {name: raw[name] for name in files}, None

    monkeypatch.setattr(spectral_qc, "load_spectra_cached", load)
    monkeypatch.setattr(spectral_qc, "_sp_metadata", lambda directory, names: {})
    return spectral_qc.prepare_batch(tmp_path, **kwargs)


def _mixed():
    raw = {f"NSDA-1_{i}_A{i}.0": (_signal(BRUKER_AXIS, noise=.002 * i), BRUKER_AXIS)
           for i in (1, 2, 3)}
    raw.update({f"NSDA-2_{i}_B{i}.0": (_signal(BRUKER_AXIS, 1., .002 * i), BRUKER_AXIS)
                for i in (1, 2, 3)})
    raw.update({f"NSDA-1_{i}.sp": (_signal(PE_AXIS, .05, .004 * i), PE_AXIS) for i in (1, 2)})
    return raw


def test_instrument_follows_file_format():
    assert scan_instrument("NSDA-1030_1_D4.0") == "Bruker"
    assert scan_instrument("NSDA-1030_1.SP") == "PerkinElmer"
    assert scan_instrument("batch.csv::NSDA-1030_1.sp") == "CSV"
    opus_csv = {"1": [Scan("1_1.0", "1", 1), Scan("1_2.csv", "1", 2)]}
    assert split_settings(opus_csv) is opus_csv
    sp_only = {"1": [Scan("1_1.sp", "1", 1), Scan("1_2.sp", "1", 2)]}
    assert split_settings(sp_only) is sp_only


def test_mixed_folder_keeps_replicate_qc_within_each_instrument():
    names = ["NSDA-1030_1_D4.0", "NSDA-1030_2_D5.0", "NSDA-1030_1.sp", "NSDA-1030_2.sp"]
    groups, unmatched, _ = resolve_groups(names, "Auto")
    assert not unmatched
    assert {key: sorted(s.filename for s in scans) for key, scans in groups.items()} == {
        "NSDA-1030 [Bruker]": ["NSDA-1030_1_D4.0", "NSDA-1030_2_D5.0"],
        "NSDA-1030 [PerkinElmer]": ["NSDA-1030_1.sp", "NSDA-1030_2.sp"],
    }
    mapping = {name: {"sample": "NSDA-1030", "replicate": i % 2 + 1, "well": "", "expected": 2}
               for i, name in enumerate(names)}
    mapped, _, _ = resolve_groups(names, "Auto", mapping)
    assert resolve_expected(mapped, 3, mapping) == {
        "NSDA-1030 [Bruker]": 2, "NSDA-1030 [PerkinElmer]": 2,
    }
    assert resolve_expected(mapped, 3, mapping, {"NSDA-1030 [PerkinElmer]": 3}) == {
        "NSDA-1030 [Bruker]": 2, "NSDA-1030 [PerkinElmer]": 3,
    }


def test_cross_setting_table_uses_common_range_and_never_votes(tmp_path, monkeypatch):
    raw = _mixed()
    (tmp_path / "mixed").mkdir()
    batch = _batch(tmp_path / "mixed", monkeypatch, raw, expected=None)
    assert set(batch.groups) == {"NSDA-1 [Bruker]", "NSDA-1 [PerkinElmer]", "NSDA-2 [Bruker]"}
    # The automatic range is the coverage shared by both instruments.
    assert (batch.effective_lower, batch.effective_upper) == (450., 3998.)
    tables = spectral_qc.evaluate_batch(batch, Criteria())
    assert set(tables) == BASE_TABLES | CROSS_TABLES | {"Setting list"}
    summary = tables["Cross-setting summary"]
    assert summary["Sample ID"].tolist() == ["NSDA-1"]
    row = summary.iloc[0]
    assert (row["Scans A"], row["Scans B"], row["Cross-setting pairs"]) == (
        3, 2, 6)
    assert row["Aligned minimum"] >= 450 and row["Aligned maximum"] <= 3998
    assert row["Median cross-setting NRMSE (%)"] > row["Median replicate NRMSE (%)"] > 0
    assert row["Cross ÷ replicate NRMSE"] == pytest.approx(
        row["Median cross-setting NRMSE (%)"] / row["Median replicate NRMSE (%)"])
    pairs = tables["Cross-setting QC"]
    assert pairs["Comparison"].value_counts().to_dict() == {
        "Cross-setting": 6, "Bruker replicate": 3, "PerkinElmer replicate": 1,
    }
    cross = pairs.loc[pairs["Comparison"] == "Cross-setting"]
    assert set(cross["Setting A"]) == {"Bruker"} and set(cross["Setting B"]) == {
        "PerkinElmer"}
    assert cross["Reason"].eq("").all() and cross["NRMSE (%)"].notna().all()
    # Edge regions use the part both instruments cover; the label shows that range.
    assert not any(c in pairs for c in ("RMSE 3600–4000 cm⁻¹ (AU)", "RMSE 400–600 cm⁻¹ (AU)"))
    for column in ("RMSE 3600–3998 cm⁻¹ (AU)", "RMSE 450–600 cm⁻¹ (AU)",
                   "RMSE 600–1500 cm⁻¹ (AU)"):
        assert pairs[column].notna().all()
    assert "Pass" not in set(pairs.columns) and "Pair QC" not in set(pairs.columns)
    # Replicate QC of the Bruker scans is identical to a Bruker-only folder on the same range.
    bruker = {name: value for name, value in raw.items() if name.endswith(".0")}
    (tmp_path / "bruker").mkdir()
    alone = _batch(tmp_path / "bruker", monkeypatch, bruker, expected=None)
    assert set(alone.groups) == {"NSDA-1", "NSDA-2"} and not alone.cross_setting
    mixed_manual = _batch(tmp_path / "mixed", monkeypatch, raw, expected=None,
                          range_mode="manual", lower=600., upper=3998.)
    alone_manual = _batch(tmp_path / "bruker", monkeypatch, bruker, expected=None,
                          range_mode="manual", lower=600., upper=3998.)
    for criteria in (Criteria(), Criteria(decision_strategy="Best passing pair", similarity=99.99)):
        left = spectral_qc.evaluate_batch(mixed_manual, criteria)
        right = spectral_qc.evaluate_batch(alone_manual, criteria)
        for table in ("Sample QC", "File QC", "Pairwise QC"):
            a = left[table].loc[left[table]["Sample ID"].isin(["NSDA-1 [Bruker]",
                                                              "NSDA-2 [Bruker]"])]
            b = right[table].copy()
            b["Sample ID"] = b["Sample ID"] + " [Bruker]"
            pd.testing.assert_frame_equal(a.reset_index(drop=True), b.reset_index(drop=True))


def test_manual_range_beyond_bruker_coverage_still_compares_instruments(tmp_path, monkeypatch):
    batch = _batch(tmp_path, monkeypatch, _mixed(), expected=None, range_mode="manual",
                   lower=600., upper=4000.)
    tables = spectral_qc.evaluate_batch(batch, Criteria())
    # Bruker replicate QC keeps its existing coverage error; the comparison uses 600-3998.
    bruker = tables["Sample QC"].set_index("Sample ID").loc["NSDA-1 [Bruker]"]
    assert bruker["Sample QC"] == "Incomplete"
    row = tables["Cross-setting summary"].iloc[0]
    assert (row["Aligned minimum"], row["Aligned maximum"]) == (600., pytest.approx(3998.))
    assert row["Cross-setting pairs"] == 6


def test_cross_regional_rmse_uses_the_partial_overlap(tmp_path, monkeypatch):
    batch = _batch(tmp_path, monkeypatch, _mixed(), expected=None)
    tables = spectral_qc.evaluate_batch(batch, Criteria())
    entries, _, (grid, aligned) = batch.cross_setting["NSDA-1", *SETTINGS]
    a, b = "NSDA-1_1_A1.0", "NSDA-1_2.sp"
    row = tables["Cross-setting QC"].set_index(["File A", "File B"]).loc[(a, b)]
    for low, high, label in ((3600, 4000, "3600–3998"), (400, 600, "450–600")):
        mask = (grid >= max(low, grid.min())) & (grid <= min(high, grid.max()))
        expected = np.sqrt(np.mean((aligned[a][mask] - aligned[b][mask]) ** 2))
        assert row[f"RMSE {label} cm⁻¹ (AU)"] == pytest.approx(expected, rel=1e-12)
    # Fully covered regions keep the value pair QC gives them.
    metrics = next(m for x, y, m, *_ in entries if (x.filename, y.filename) == (a, b))
    assert row["RMSE 600–1500 cm⁻¹ (AU)"] == metrics["regional"][(600, 1500)]
    assert row["Reason"] == ""
    diff = tables["Cross-setting mean diff"]
    assert ((diff["Lower"] == 3600) & np.isclose(diff["Upper"], 3998.)).sum() == 1
    assert ((diff["Lower"] == 450) & (diff["Upper"] == 600)).sum() == 1


def test_cross_region_outside_the_compared_range_stays_empty(tmp_path, monkeypatch):
    batch = _batch(tmp_path, monkeypatch, _mixed(), expected=None, range_mode="manual",
                   lower=600., upper=3998.)
    tables = spectral_qc.evaluate_batch(batch, Criteria())
    pairs = tables["Cross-setting QC"]
    assert pairs["RMSE 400–600 cm⁻¹ (AU)"].isna().all()
    assert pairs["RMSE 3600–3998 cm⁻¹ (AU)"].notna().all()
    assert pairs["Reason"].str.contains(
        "Regional RMSE 400–600 cm⁻¹ not computed: fewer than 10 points of it lie in the "
        "compared range 600–3998 cm⁻¹").all()
    assert not (tables["Cross-setting mean diff"]["Upper"] == 600).any()
    # A sliver of overlap below the minimum point count is reported, not computed.
    narrow = _batch(tmp_path, monkeypatch, _mixed(), expected=None, range_mode="manual",
                    lower=595., upper=3998.)
    column = spectral_qc.evaluate_batch(narrow, Criteria())["Cross-setting QC"]
    assert column["RMSE 595–600 cm⁻¹ (AU)"].isna().all()


def test_single_instrument_batches_report_no_cross_setting_tables(tmp_path, monkeypatch):
    raw = {f"S-1_{i}.sp": (_signal(PE_AXIS, noise=.001 * i), PE_AXIS) for i in (1, 2, 3)}
    batch = _batch(tmp_path, monkeypatch, raw)
    assert set(batch.groups) == {"S-1"} and batch.cross_setting == {}
    assert set(spectral_qc.evaluate_batch(batch, Criteria())) == BASE_TABLES


def test_model_records_its_spectral_file_format():
    assert source_format(["A_1.sp", "A_2.SP"]) == "perkinelmer_sp"
    assert source_format(["A_1_H1.0", "A_2_H2.12"]) == "bruker_opus"
    assert source_format(["table.csv::A_1.0"]) == "csv"
    assert source_format(["A_1.sp", "A_1_H1.0"]) == "mixed"
    assert source_format([]) == "unknown"


def test_perkinelmer_metadata_checks_warn_without_changing_results(tmp_path):
    from pe_sp_fixture import write_pe_sp

    axis = np.linspace(4000., 450., 3551)
    corrected = "Corrección atmosférica"
    write_pe_sp(tmp_path / "NSDA-1030_1.sp", _signal(axis), 4000., 450.,
                sample_name="nsda-1030a", history=corrected)
    write_pe_sp(tmp_path / "NSDA-1030_2.sp", _signal(axis, noise=.001), 4000., 450.,
                sample_name="nsda-1031b", history=corrected)
    write_pe_sp(tmp_path / "NSDA-1031_1.sp", _signal(axis, 1.), 4000., 450.,
                sample_name="nsda-1031a", history="Scan acquired")
    coarse = np.linspace(4000., 450., 1776)
    write_pe_sp(tmp_path / "NSDA-1031_2.sp", _signal(coarse, 1., .001), 4000., 450.,
                sample_name="NSDA-1031_2", history=corrected)
    batch = spectral_qc.prepare_batch(tmp_path, expected=2)
    tables = spectral_qc.evaluate_batch(batch, Criteria())
    warnings = tables["Spectrum metadata warnings"]
    assert sorted(zip(warnings["File Name"], warnings["Warning"])) == [
        ("NSDA-1030_2.sp", "Sample name in file differs from file name"),
        ("NSDA-1031_1.sp", "Atmospheric correction differs within the setting"),
        ("NSDA-1031_2.sp", "Wavenumber spacing differs within the setting"),
    ]
    assert "Cross-setting summary" not in tables
    assert set(tables) - {"Spectrum metadata warnings"} == BASE_TABLES
    assert tables["Sample QC"]["Sample QC"].tolist() == ["Pass", "Pass"]


def test_cross_setting_display_shares_one_grid_and_difference(tmp_path, monkeypatch):
    raw = _mixed()
    batch = _batch(tmp_path, monkeypatch, raw, expected=None)
    assert sorted(batch.cross_setting) == [("NSDA-1", *SETTINGS)]
    axis, spectra, instruments = spectral_qc.cross_setting_spectra(batch, "NSDA-1", SETTINGS)
    assert list(instruments.values()) == ["Bruker"] * 3 + ["PerkinElmer"] * 2
    assert axis[0] > axis[-1] and axis.max() <= 3998 and axis.min() >= 450
    assert all(values.shape == axis.shape for values in spectra.values())
    np.testing.assert_allclose(
        spectra["NSDA-1_1.sp"],
        np.interp(axis[::-1], PE_AXIS[::-1], raw["NSDA-1_1.sp"][0][::-1])[::-1])
    difference = spectral_qc.setting_mean_difference(spectra, instruments, *SETTINGS)
    bruker = np.mean([spectra[f"NSDA-1_{i}_A{i}.0"] for i in (1, 2, 3)], axis=0)
    pe = np.mean([spectra[f"NSDA-1_{i}.sp"] for i in (1, 2)], axis=0)
    np.testing.assert_allclose(difference, bruker - pe)
    snv = spectral_qc.cross_setting_spectra(batch, "NSDA-1", SETTINGS, "SNV")[1]
    for values in snv.values():
        assert abs(values.mean()) < 1e-12 and values.std() == pytest.approx(1, rel=1e-3)
    derivative = spectral_qc.cross_setting_spectra(
        batch, "NSDA-1", SETTINGS, "1st Derivative", 11, 2,
    )[1]
    assert set(derivative) == set(spectra)
    with pytest.raises(ValueError, match="odd SG window"):
        spectral_qc.cross_setting_spectra(batch, "NSDA-1", SETTINGS, "1st Derivative", 10, 2)
    with pytest.raises(ValueError, match="Both settings"):
        spectral_qc.setting_mean_difference(
            {"a.sp": spectra["NSDA-1_1.sp"]}, {"a.sp": "PerkinElmer"}, *SETTINGS)
    table = spectral_qc.evaluate_batch(batch, Criteria())["Cross-setting mean diff"]
    whole = table.loc[(table["Lower"] == axis.min()) & (table["Upper"] == axis.max())].iloc[0]
    assert whole["Mean difference (AU)"] == pytest.approx(difference.mean())
    assert (whole["Scans A"], whole["Scans B"]) == (3, 2)
    assert not ((table["Lower"] == 3600) & (table["Upper"] == 4000)).any()


def test_cross_setting_display_preprocessing_preserves_grid_and_qc(tmp_path, monkeypatch):
    batch = _batch(tmp_path, monkeypatch, _mixed(), expected=None)
    raw_axis, _, raw_instruments = spectral_qc.cross_setting_spectra(batch, "NSDA-1", SETTINGS)
    assert raw_axis.min() == pytest.approx(PE_AXIS.min())
    criteria = Criteria()
    before = spectral_qc.evaluate_batch(batch, criteria)

    for method in PREPROCESSING_NAMES:
        axis, spectra, instruments = spectral_qc.cross_setting_spectra(
            batch, "NSDA-1", SETTINGS, method, 11, 2
        )
        np.testing.assert_array_equal(axis, raw_axis, err_msg=method)
        assert instruments == raw_instruments, method
        assert spectra.keys() == raw_instruments.keys(), method
        for values in spectra.values():
            assert values.shape == raw_axis.shape and np.isfinite(values).all(), method
        difference = spectral_qc.setting_mean_difference(spectra, instruments, *SETTINGS)
        assert difference.shape == raw_axis.shape and np.isfinite(difference).all(), method

        after = spectral_qc.evaluate_batch(batch, criteria)
        assert before.keys() == after.keys(), method
        for name, frame in before.items():
            if name != "Settings":
                pd.testing.assert_frame_equal(frame, after[name], obj=f"{name} after {method}")


@pytest.mark.parametrize("exclude_co2", [False, True])
def test_full_raw_range_stats_match_main_cross_setting_pairs(tmp_path, monkeypatch, exclude_co2):
    batch = _batch(tmp_path, monkeypatch, _mixed(), expected=None, exclude_co2=exclude_co2)
    axis, spectra, _ = spectral_qc.cross_setting_spectra(batch, "NSDA-1", SETTINGS)
    frame, message = range_pair_stats(
        axis, spectra, (axis.min(), axis.max()), exclude_co2=batch.exclude_co2, unit="AU",
    )
    assert message is None
    main = spectral_qc.evaluate_batch(batch, Criteria())["Cross-setting QC"]
    expected = main.loc[main["Sample ID"] == "NSDA-1", frame.columns].reset_index(drop=True)
    pd.testing.assert_frame_equal(frame, expected, atol=1e-10)


def test_mixed_fixture_range_cross_summary_medians_and_ratio(tmp_path, monkeypatch):
    batch = _batch(tmp_path, monkeypatch, _mixed(), expected=None)
    method = "SNV"
    axis, spectra, instruments = spectral_qc.cross_setting_spectra(
        batch, "NSDA-1", SETTINGS, method,
    )
    bounds = 600., 1500.
    mask = (axis >= bounds[0]) & (axis <= bounds[1])
    main = spectral_qc.cross_setting_tables(batch)["Cross-setting QC"]
    groups = {}
    for _, row in main.iterrows():
        a, b = row["File A"], row["File B"]
        m = pair_metrics(spectra[a][mask], spectra[b][mask], axis[mask], regions=())
        groups.setdefault(row["Comparison"], []).append([
            m["r"] * 100, m["nrmse"], m["sam"], m["mean_difference"],
        ])
    summary, ratio, message = range_cross_summary(
        axis, dict(reversed(spectra.items())), instruments, bounds,
        exclude_co2=batch.exclude_co2, unit=spectral_qc.cross_unit(method),
    )
    assert message is None
    comparisons = ["Cross-setting", "Bruker replicate", "PerkinElmer replicate"]
    assert summary["Comparison"].tolist() == comparisons
    assert summary["Pairs"].tolist() == [6, 3, 1]
    assert summary.columns[-1] == "Median mean difference (preprocessed units)"
    np.testing.assert_allclose(
        summary.iloc[:, 2:].to_numpy(), [np.median(groups[kind], axis=0) for kind in comparisons],
        atol=1e-10,
    )
    replicate = groups["Bruker replicate"] + groups["PerkinElmer replicate"]
    assert ratio == pytest.approx(
        np.median(np.array(groups["Cross-setting"])[:, 1]) / np.median(np.array(replicate)[:, 1])
    )


def test_spectral_qc_page_plots_both_instruments(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    from pe_sp_fixture import write_pe_sp
    from streamlit.testing.v1 import AppTest

    from soil_mir.io import cache
    from soil_mir.ui_navigation import section_key

    raw = _mixed()
    for name, (values, axis) in raw.items():
        if name.endswith(".sp"):
            write_pe_sp(tmp_path / name, values, 4000., 450., sample_name=name[:-5])
        else:
            (tmp_path / name).write_bytes(b"opus")
    monkeypatch.setattr(cache, "read_opus_spectrum",
                        lambda path, **_: raw[Path(path).name])
    monkeypatch.setattr(cache, "cache_path_for_directory",
                        lambda *args, **kwargs: tmp_path / "qc_cache" / "spectra.joblib")
    page = Path(__file__).resolve().parents[1] / "app/pages/1_Spectral_QC.py"
    app = AppTest.from_file(page, default_timeout=60).run()
    app.text_input(key="_rc6_value_qc_dir").set_value(str(tmp_path)).run()
    app.selectbox(key="_rc6_value_qc_count_mode").set_value("Planned count unknown").run()
    next(w for w in app.button if w.label == "Run QC").click().run()
    assert not app.exception
    def open_section(name):
        app.button(key=section_key("qc", name)).click().run()
        assert not app.exception

    open_section("Compare")
    assert not app.exception
    guides = [e for e in app.expander if e.label == "Metric definitions and thresholds"]
    assert len(guides) == 1 and len(guides[0].markdown) == 1
    assert len(app.metric) == 3
    charts = app.get("plotly_chart")
    assert len(charts) == 2
    similarity = json.loads(charts[0].proto.spec)["layout"]
    assert similarity["xaxis"]["title"]["text"].endswith(" (%)")
    assert similarity["yaxis"]["title"]["text"] == "QC groups (count)"
    cutoff = app.session_state["rc6_qc_setup"][1].similarity
    assert similarity["shapes"][0]["x0"] == similarity["shapes"][0]["x1"] == cutoff
    app.button(key=section_key("qc_compare", "Cross-setting")).click().run()
    assert not app.exception and not app.metric
    assert app.selectbox(key="_rc6_value_qc_cross_sample").options == ["NSDA-1"]
    methods = ["Raw Spectra"] + [m for m in PREPROCESSING_NAMES if m != "Raw Spectra"]
    assert app.selectbox(key="_rc6_value_qc_cross_method").options == methods
    for method in methods:
        app.selectbox(key="_rc6_value_qc_cross_method").set_value(method).run()
        assert not app.exception, method
        assert not [w.value for w in app.warning if "Cannot plot" in w.value], method
    # The caption follows both plots and reports the shared range.
    assert any("Overlay range: 450–3998" in c.value and "Difference range: 450–3998" in c.value
               for c in app.caption)
    # The shared guide follows the selected part; band text stays visible without colour.
    assert sum(e.label == "Metric definitions and thresholds" for e in app.expander) == 1
    assert any("rules of thumb" in m.value for m in app.markdown)
    toggle = app.toggle(key="_rc6_value_qc_cross_colour")
    assert toggle.value is True
    toggle.set_value(False).run()
    assert not app.exception
    summary = next(table for table in app.dataframe if "Replicate basis" in table.value)
    assert "Ratio band" in summary.proto.column_order

    def capture_sections():
        current = app.session_state["rc6_section_qc"]
        panels = {}
        for name in ("Compare", "Samples"):
            if app.session_state["rc6_section_qc"] != name:
                open_section(name)
            panels[name] = list(app.main)
        if app.session_state["rc6_section_qc"] != current:
            open_section(current)
        return panels

    def plotted_axes(charts):
        assert len(charts) == 2
        assert not app.get("arrow_vega_lite_chart") and not app.get("vega_lite_chart")
        axes = {}
        for chart in charts:
            assert chart.proto.theme == "streamlit"
            config = json.loads(chart.proto.config)
            assert config["scrollZoom"] and config["displayModeBar"]
            assert config["doubleClick"] == "reset+autosize"
            spec = json.loads(chart.proto.spec)
            layout = spec["layout"]
            assert layout["xaxis"]["matches"] == "x2"
            for annotation, xaxis in zip(layout["annotations"], ("x", "x2"), strict=True):
                axes[annotation["text"]] = pd.Series([
                    x for trace in spec["data"] if trace["xaxis"] == xaxis for x in trace["x"]
                ])
        assert len(axes) == 4
        return axes

    def is_range_stats(frame):
        return "Median Pearson r (%)" in frame or list(frame.columns[:3]) == [
            "File A", "File B", "Pearson r (%)",
        ]

    def charts_and_tables(panels):
        nodes = panels["Compare"] + panels["Samples"]
        return ([node for node in nodes if node.type == "plotly_chart"],
                [node.value for node in nodes if node.type == "dataframe"])

    def check_plots(group, bounds, range_index):
        assert not app.exception
        charts, current = charts_and_tables(capture_sections())
        for name, axis in plotted_axes(charts).items():
            if name in group:
                assert not axis.empty and axis.between(*bounds).all()
                assert len(axis) < len(full_axes[name])
            else:
                pd.testing.assert_series_equal(axis, full_axes[name])
        main = [frame for frame in current if not is_range_stats(frame)]
        assert len(main) == len(main_tables)
        for before, after in zip(main_tables, main):
            pd.testing.assert_frame_equal(before, after)
        stats = [frame for frame in current if is_range_stats(frame)]
        assert len(stats) == 2
        assert not stats[range_index].equals(full_stats[range_index])
        pd.testing.assert_frame_equal(stats[1 - range_index], full_stats[1 - range_index])
        low, high = bounds
        assert any(c.value.startswith(f"Statistics for {low}–{high} cm⁻¹") for c in app.caption)

    app.selectbox(key="_rc6_value_qc_cross_method").set_value("Raw Spectra").run()
    panels = capture_sections()
    charts, tables = charts_and_tables(panels)
    full_axes = plotted_axes(charts)
    main_tables = [frame for frame in tables if not is_range_stats(frame)]
    full_stats = [frame for frame in tables if is_range_stats(frame)]
    for elements in panels.values():
        chart_positions = [i for i, node in enumerate(elements) if node.type == "plotly_chart"]
        table_position, = [i for i, node in enumerate(elements)
                           if node.type == "dataframe" and is_range_stats(node.value)]
        assert chart_positions[-1] < table_position
    assert full_stats[0]["Pairs"].tolist() == [6, 3, 1]
    ratio_text = "Cross ÷ replicate NRMSE for Bruker vs PerkinElmer in this range: "
    assert any(m.value.startswith(ratio_text) for m in app.markdown)
    cross_charts = {name for name in full_axes if name.startswith("NSDA-1")}
    sample_charts = set(full_axes) - cross_charts
    assert len(cross_charts) == len(sample_charts) == 2
    for index, (section_name, key, group) in enumerate([
        ("Compare", "qc_cross_range", cross_charts), ("Samples", "qc_preview_range", sample_charts),
    ]):
        open_section(section_name)
        control = f"_rc6_value_{key}"
        select = app.selectbox(key=control)
        assert select.options[0] == "Full range" and select.options[-1] == "Custom"
        assert any(label.startswith("600–1500 cm⁻¹ — ") for label in select.options)
        select.set_value((600., 1500.)).run()
        check_plots(group, (600, 1500), index)
        app.selectbox(key=control).set_value("Custom").run()
        slider = app.slider(key=f"{control}_custom")
        assert slider.step == 1
        slider.set_range(1700., 1900.).run()
        check_plots(group, (1700, 1900), index)
        app.slider(key=f"{control}_custom").set_range(1700., 1704.).run()
        assert not app.exception
        message = "Choose a range with at least 10 spectral points to compute statistics."
        assert message in [w.value for w in app.info]
        _, tables = charts_and_tables(capture_sections())
        assert sum(is_range_stats(frame) for frame in tables) == 1
        app.selectbox(key=control).set_value("Full range").run()

    scans = next(w for w in app.multiselect if w.label == "Show spectra")
    visible = scans.options[:2]
    scans.set_value(visible).run()
    app.selectbox(key="_rc6_value_qc_preview_method").set_value("SNV").run()
    assert not app.exception
    _, tables = charts_and_tables(capture_sections())
    stats = [frame for frame in tables if is_range_stats(frame)]
    assert stats[1][["File A", "File B"]].to_numpy().tolist() == [visible]
    assert "Mean difference (preprocessed units)" in stats[1]

    next(w for w in app.multiselect if w.label == "Show spectra").set_value(visible[:1]).run()
    assert not app.exception
    sample = json.loads(app.get("plotly_chart")[-1].proto.spec)
    assert "xaxis2" not in sample["layout"] and len(sample["data"]) == 1
    assert any("Pairwise difference needs two selected spectra" in w.value for w in app.info)
    next(w for w in app.multiselect if w.label == "Show spectra").set_value([]).run()
    remaining_charts, _ = charts_and_tables(capture_sections())
    assert not app.exception and len(remaining_charts) == 1
    assert any("No points from the selected spectra" in w.value for w in app.info)


def test_ratio_bands_edges_and_help():
    from soil_mir.services.metric_guide import column_help, ratio_band

    assert [ratio_band(v) for v in (0., 1.5, 1.5000001, 3., 3.0000001, 50.)] == [
        "Consistent", "Consistent", "Systematic offset", "Systematic offset",
        "Large difference", "Large difference"]
    assert ratio_band(None) is None and ratio_band(float("nan")) is None
    assert "clay" in column_help("RMSE 3600–3998 cm⁻¹ (AU)")
    assert "CO₂" in column_help("RMSE 2300–2400 cm⁻¹ (AU)")
    assert column_help("File A") is None


def test_cross_ratio_uses_sample_replicates_or_batch_median(tmp_path, monkeypatch):
    raw = _mixed()
    # NSDA-2 gets one PerkinElmer scan, so it has no PerkinElmer replicate pair;
    # dropping two Bruker scans leaves it no replicate pair at all.
    raw["NSDA-2_1.sp"] = (_signal(PE_AXIS, 1.05, .004), PE_AXIS)
    for name in ("NSDA-2_2_B2.0", "NSDA-2_3_B3.0"):
        del raw[name]
    batch = _batch(tmp_path, monkeypatch, raw, expected=None)
    tables = spectral_qc.evaluate_batch(batch, Criteria())
    summary = tables["Cross-setting summary"].set_index("Sample ID")
    pairs = tables["Cross-setting QC"]
    own = summary.loc["NSDA-1"]
    assert own["Replicate basis"] == "This sample"
    assert own["Cross ÷ replicate NRMSE"] == pytest.approx(
        own["Median cross-setting NRMSE (%)"] / own["Median replicate NRMSE (%)"])
    fallback = summary.loc["NSDA-2"]
    assert fallback["Replicate basis"] == "Batch median"
    replicate = pairs.loc[pairs["Comparison"] != "Cross-setting", "NRMSE (%)"]
    assert fallback["Cross ÷ replicate NRMSE"] == pytest.approx(
        fallback["Median cross-setting NRMSE (%)"] / replicate.median())
    cross = pairs.loc[pairs["Sample ID"] == "NSDA-1"]
    rows = cross["Comparison"] == "Cross-setting"
    np.testing.assert_allclose(cross.loc[rows, "Cross ÷ replicate NRMSE"],
                               cross.loc[rows, "NRMSE (%)"] / own["Median replicate NRMSE (%)"])
    assert cross.loc[~rows, "Cross ÷ replicate NRMSE"].isna().all()
    assert set(pairs["Ratio band"].dropna()) <= {
        "Consistent", "Systematic offset", "Large difference"}


def test_report_explains_metrics_and_colours_bands(tmp_path, monkeypatch):
    from io import BytesIO

    from openpyxl import load_workbook

    batch = _batch(tmp_path, monkeypatch, _mixed(), expected=None)
    criteria = Criteria(nrmse_pass=3., nrmse_fail=6.)
    tables = spectral_qc.evaluate_batch(batch, criteria)
    data = spectral_qc.report_bytes(tables, criteria)
    guide = pd.read_excel(BytesIO(data), sheet_name="How to read").fillna("")
    text = " ".join(guide.astype(str).to_numpy().ravel())
    assert "Pass at or below 3%" in text and "Fail above 6%" in text
    assert "not a published standard" in text and "Systematic offset" in text
    sheet = load_workbook(BytesIO(data))["Cross-setting summary"]
    header = [c.value for c in sheet[1]]
    band = sheet.cell(row=2, column=header.index("Ratio band") + 1)
    assert band.fill.fgColor.rgb.endswith(
        {"Consistent": "C6EFCE", "Systematic offset": "FFEB9C",
         "Large difference": "FFC7CE"}[band.value])
    assert "How to read" not in pd.ExcelFile(BytesIO(spectral_qc.report_bytes(tables))).sheet_names
