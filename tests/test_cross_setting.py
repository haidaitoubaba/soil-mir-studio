"""Cross-setting comparison: every pair of settings measured on one sample."""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from soil_mir.qc import Criteria
from soil_mir.services import spectral_qc
from soil_mir.services.qc_manifest import batch_settings, review_selection

BRUKER_AXIS = np.linspace(3998., 399., 2520)
PE_AXIS = np.linspace(4000., 450., 3551)
GOLDEN = Path(__file__).parent / "fixtures" / "cross_setting_golden_pr1k.json"
BRUKER, PE, NOCO2 = "Bruker", "PerkinElmer", "PerkinElmer · noCO2"
PAIRS = [(BRUKER, PE), (BRUKER, NOCO2), (PE, NOCO2)]
CROSS_TABLES = {"Cross-setting summary", "Cross-setting QC", "Cross-setting mean diff"}


def _golden_atol(column):
    # Different vector math libraries round dot products differently. Near parallel
    # spectra, arccos amplifies this in degrees, then division amplifies it again.
    if column == "Cross ÷ replicate SAM":
        return 3e-10
    if column.endswith("SAM (degrees)"):
        return 2e-11
    if column == "Mean difference (preprocessed units)":
        return 2e-17
    return 0.0


def _signal(axis, shift=0., noise=0.):
    return 1 + .3 * np.sin(axis / 150. + shift) + noise * np.cos(axis / 37.)


def _two_settings():
    """The fixture the pr1k golden values were computed from (Bruker + PerkinElmer)."""
    raw = {f"NSDA-1_{i}_A{i}.0": (_signal(BRUKER_AXIS, noise=.002 * i), BRUKER_AXIS)
           for i in (1, 2, 3)}
    raw.update({f"NSDA-2_{i}_B{i}.0": (_signal(BRUKER_AXIS, 1., .002 * i), BRUKER_AXIS)
                for i in (1, 2, 3)})
    raw.update({f"NSDA-1_{i}.sp": (_signal(PE_AXIS, .05, .004 * i), PE_AXIS) for i in (1, 2)})
    raw.update({f"NSDA-2_{i}.sp": (_signal(PE_AXIS, 1.03, .003 * i), PE_AXIS) for i in (1, 2, 3)})
    return raw


def _three_settings():
    raw = _two_settings()
    # NSDA-1 has a single noCO2 scan: no within-setting replicate for that setting.
    raw["NSDA-1-noCO2_1.sp"] = (_signal(PE_AXIS, .08, .001), PE_AXIS)
    raw.update({f"NSDA-2_noCO2_{i}.sp": (_signal(PE_AXIS, 1.06, .002 * i), PE_AXIS)
                for i in (1, 2)})
    return raw


def _batch(path, monkeypatch, raw, metadata=None, **kwargs):
    path.mkdir()
    for name in raw:
        (path / name).write_bytes(b"fixture")

    def load(directory, files, cache_root, **_):
        return {name: raw[name] for name in files}, None

    monkeypatch.setattr(spectral_qc, "load_spectra_cached", load)
    monkeypatch.setattr(spectral_qc, "_sp_metadata", lambda directory, names: metadata or {})
    return spectral_qc.prepare_batch(path, expected=None, **kwargs)


@pytest.fixture
def batches(tmp_path, monkeypatch):
    two = _batch(tmp_path / "two", monkeypatch, _two_settings())
    three = _batch(tmp_path / "three", monkeypatch, _three_settings())
    return two, three


def _pair(frame, a, b):
    if "Settings compared" in frame:
        rows = frame[frame["Settings compared"] == f"{a} vs {b}"]
        return rows.drop(columns=["Settings compared"]).reset_index(drop=True)
    rows = frame[(frame["Setting A"] == a) & (frame["Setting B"] == b)]
    return rows.drop(columns=["Setting A", "Setting B"]).reset_index(drop=True)


def test_settings_and_pairs(batches):
    two, three = batches
    assert batch_settings(two) == [BRUKER, PE]
    assert batch_settings(three) == [BRUKER, PE, NOCO2]
    assert spectral_qc.cross_setting_pairs(two) == [(BRUKER, PE)]
    assert spectral_qc.cross_setting_pairs(three) == PAIRS
    assert sorted(three.cross_setting) == sorted(
        (sample, a, b) for sample in ("NSDA-1", "NSDA-2") for a, b in PAIRS)
    settings = spectral_qc.setting_list(three)
    assert settings.to_dict("records") == [
        {"Setting": BRUKER, "Instrument": "Bruker", "Tag": "", "Samples": 2, "Scans": 6},
        {"Setting": PE, "Instrument": "PerkinElmer", "Tag": "", "Samples": 2, "Scans": 5},
        {"Setting": NOCO2, "Instrument": "PerkinElmer", "Tag": "noCO2", "Samples": 2, "Scans": 3},
    ]


def test_three_settings_give_three_pairs_per_sample(batches):
    _, three = batches
    tables = spectral_qc.evaluate_batch(three, Criteria())
    assert CROSS_TABLES | {"Setting list"} <= set(tables)
    summary = tables["Cross-setting summary"]
    assert list(zip(summary["Setting A"], summary["Setting B"], summary["Sample ID"])) == [
        (a, b, sample) for a, b in PAIRS for sample in ("NSDA-1", "NSDA-2")]
    single = summary.set_index(["Sample ID", "Setting A", "Setting B"]).loc[("NSDA-1", PE, NOCO2)]
    assert (single["Scans A"], single["Scans B"], single["Cross-setting pairs"]) == (2, 1, 2)
    assert pd.isna(single["Median replicate NRMSE B (%)"])
    assert single["Median replicate NRMSE (%)"] == pytest.approx(
        single["Median replicate NRMSE A (%)"])
    assert single["Reason"] == "" and single["Cross ÷ replicate NRMSE"] > 0
    pairs = tables["Cross-setting QC"]
    counts = _pair(pairs, PE, NOCO2).query("`Sample ID` == 'NSDA-1'")["Comparison"]
    assert counts.value_counts().to_dict() == {"Cross-setting": 2, "PerkinElmer replicate": 1}
    diff = tables["Cross-setting mean diff"]
    assert set(zip(diff["Setting A"], diff["Setting B"])) == set(PAIRS)


@pytest.mark.parametrize("method", ["Raw Spectra", "SNV", "MSC", "1st Derivative"])
def test_adding_a_setting_leaves_other_pairs_unchanged(batches, method):
    two, three = batches
    left = spectral_qc.cross_setting_tables(two, method)
    right = spectral_qc.cross_setting_tables(three, method)
    for name in CROSS_TABLES:
        pd.testing.assert_frame_equal(_pair(left[name], BRUKER, PE),
                                      _pair(right[name], BRUKER, PE), check_dtype=False)


RENAMES = {
    "Instrument A": "Setting A", "Instrument B": "Setting B",
    "Bruker scans": "Scans A", "PerkinElmer scans": "Scans B",
    "Cross-instrument pairs": "Cross-setting pairs",
    "Median cross-instrument Pearson r (%)": "Median cross-setting Pearson r (%)",
    "Median cross-instrument NRMSE (%)": "Median cross-setting NRMSE (%)",
    "Median cross-instrument SAM (degrees)": "Median cross-setting SAM (degrees)",
    "Median Bruker replicate NRMSE (%)": "Median replicate NRMSE A (%)",
    "Median PerkinElmer replicate NRMSE (%)": "Median replicate NRMSE B (%)",
}
TABLES = {"Cross-instrument summary": "Cross-setting summary",
          "Cross-instrument QC": "Cross-setting QC",
          "Cross-instrument mean diff": "Cross-setting mean diff"}


@pytest.mark.parametrize("method", ["Raw Spectra", "SNV", "MSC", "1st Derivative",
                                    "2nd Deriv + MSC"])
def test_bruker_perkinelmer_results_match_pr1k(batches, method):
    two, _ = batches
    golden = json.loads(GOLDEN.read_text())[method]
    tables = spectral_qc.cross_setting_tables(two, method)
    for old_name, new_name in TABLES.items():
        expected = pd.DataFrame(golden[old_name]).rename(columns=RENAMES)
        actual = tables[new_name]
        if "Comparison" in expected:
            expected["Comparison"] = expected["Comparison"].replace(
                "Cross-instrument", "Cross-setting")
        for column in expected:
            assert column in actual, (new_name, column)
            left, right = expected[column].tolist(), actual[column].tolist()
            if expected[column].dtype.kind in "fi" or actual[column].dtype.kind == "f":
                np.testing.assert_allclose(np.array(right, dtype=float),
                                           np.array(left, dtype=float),
                                           rtol=1e-12, atol=_golden_atol(column), equal_nan=True,
                                           err_msg=f"{new_name}: {column}")
            else:
                assert right == left, (new_name, column)


def test_method_comparison_has_rows_per_pair(batches):
    two, three = batches
    comparison = spectral_qc.cross_method_comparison(spectral_qc.cross_method_samples(three))
    methods = spectral_qc.DISPLAY_METHODS
    keys = comparison[["Setting A", "Setting B", "Preprocessing"]].itertuples(index=False)
    assert [tuple(row) for row in keys] == [(a, b, method) for a, b in PAIRS for method in methods]
    golden = pd.DataFrame(json.loads(GOLDEN.read_text())["methods"]).rename(columns=RENAMES)
    first = _pair(comparison, BRUKER, PE)
    for column in golden:
        if column == "Status":
            assert first[column].tolist() == golden[column].tolist()
        elif column != "Preprocessing":
            np.testing.assert_allclose(first[column].astype(float), golden[column].astype(float),
                                       rtol=1e-12, atol=_golden_atol(column),
                                       equal_nan=True, err_msg=column)


def test_overlay_and_mean_difference_for_any_settings(batches):
    _, three = batches
    axis, spectra, settings = spectral_qc.cross_setting_spectra(
        three, "NSDA-2", [BRUKER, PE, NOCO2])
    assert list(settings.values()) == [BRUKER] * 3 + [PE] * 3 + [NOCO2] * 2
    assert axis[0] > axis[-1] and all(len(v) == len(axis) for v in spectra.values())
    pair_axis, pair_spectra, pair_settings = spectral_qc.cross_setting_spectra(
        three, "NSDA-2", [PE, NOCO2])
    assert set(pair_settings.values()) == {PE, NOCO2}
    difference = spectral_qc.setting_mean_difference(pair_spectra, pair_settings, NOCO2, PE)
    expected = (np.mean([pair_spectra[n] for n, s in pair_settings.items() if s == NOCO2], axis=0)
                - np.mean([pair_spectra[n] for n, s in pair_settings.items() if s == PE], axis=0))
    np.testing.assert_allclose(difference, expected)
    with pytest.raises(ValueError):
        spectral_qc.setting_mean_difference(pair_spectra, pair_settings, BRUKER, PE)
    # A pair's display uses the same grid as its statistics.
    grid = three.cross_setting[("NSDA-2", PE, NOCO2)][2][0]
    np.testing.assert_allclose(pair_axis, grid[::-1])


def test_atmospheric_correction_is_checked_within_each_setting(tmp_path, monkeypatch):
    raw = _three_settings()
    meta = {name: SimpleNamespace(sample_name="", atmospheric_correction="noCO2" not in name)
            for name in raw if name.endswith(".sp")}
    # One noCO2 file records correction on: grouped by its tag, with a note.
    meta["NSDA-2_noCO2_1.sp"] = SimpleNamespace(sample_name="", atmospheric_correction=True)
    batch = _batch(tmp_path / "meta", monkeypatch, raw, meta)
    assert ("NSDA-2", PE, NOCO2) in batch.cross_setting
    warnings = spectral_qc.evaluate_batch(batch, Criteria())["Spectrum metadata warnings"]
    atmospheric = warnings[warnings["Warning"].str.contains("Atmospheric correction")]
    assert atmospheric["File Name"].tolist() == ["NSDA-2_noCO2_1.sp"]
    assert "PerkinElmer · noCO2" in atmospheric["Detail"].iloc[0]


def test_calibration_uses_one_setting(batches):
    _, three = batches
    tables = spectral_qc.evaluate_batch(three, Criteria())
    with pytest.raises(ValueError, match="Choose the setting"):
        review_selection(three, tables, {}, freeze=True)
    _, selection = review_selection(three, tables, {}, setting=NOCO2)
    assert selection["setting"] == NOCO2
    # The single noCO2 scan of NSDA-1 is an incomplete group and waits for review.
    assert sorted(selection["retained"] + selection["pending"] + selection["excluded"]) == [
        "NSDA-1-noCO2_1.sp", "NSDA-2_noCO2_1.sp", "NSDA-2_noCO2_2.sp"]
    assert len(selection["not_included"]) == 11


def test_a_fourth_setting_gives_six_pairs_without_code_changes(tmp_path, monkeypatch):
    raw = _three_settings()
    raw.update({f"NSDA-2_well_{i}_C{i}.0": (_signal(BRUKER_AXIS, 1.01, .002 * i), BRUKER_AXIS)
                for i in (1, 2)})
    batch = _batch(tmp_path / "four", monkeypatch, raw)
    pairs = spectral_qc.cross_setting_pairs(batch)
    assert len(pairs) == 6 and (BRUKER, "Bruker · well") in pairs
    summary = spectral_qc.cross_setting_tables(batch)["Cross-setting summary"]
    assert summary.groupby("Sample ID").size().to_dict() == {"NSDA-1": 3, "NSDA-2": 6}
