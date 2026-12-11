import csv
import shutil
from unittest.mock import patch
from urllib.parse import unquote

import numpy as np
import pandas as pd
import pytest

from pe_sp_fixture import write_pe_sp
from soil_mir.io.scan_sources import scan_inventory, source_hashes
from soil_mir.io.spectra import (
    csv_identities, inspect_spectra_directory, list_spectrum_names, load_spectra_cached,
    read_spectrum, source_path,
)
from soil_mir.qc import Criteria
from soil_mir.quick_compare import read_scan_weights
from soil_mir.services.calibration import source_format
from soil_mir.services.qc_manifest import (
    SCANS_AS_ROWS, WAVENUMBERS_AS_ROWS, _write_spectra_tables, digest_file, resolve_groups,
    scan_setting,
)
from soil_mir.services.spectral_qc import evaluate_batch, prepare_batch


def _write(path, rows, *, delimiter=","):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        csv.writer(stream, delimiter=delimiter).writerows(rows)


def _wide(path, columns, labels, rows):
    records = [labels, *rows]
    _write(path, zip(*records) if columns else records)


@pytest.mark.parametrize("columns", [False, True], ids=["by-row", "by-column"])
def test_wide_scan_metadata_and_invalid_point_are_local(tmp_path, columns):
    path = tmp_path / "spectra.csv"
    axis = list(range(4000, 3950, -1))
    labels = ["SAMPLE_id", "2023", "File_Name", "Setting", *axis,
              "Decision", "Replicate ID", "Measurement Position", "notes"]
    values = [i / 10 for i in range(len(axis))]
    with_gap = values.copy()
    with_gap[5] = ""
    invalid = values.copy()
    invalid[10] = "sensor error"
    rows = [
        ["001", "extra", "S_1.0", "Bruker", *with_gap, "Keep", "Rep01", "D4", "note"],
        ["001", "extra", "S_2.0", "Bruker", *values, "Keep", "2", "D5", "note"],
        ["001", "extra", "S_1.sp", "PerkinElmer · atmcorr", *invalid,
         "Exclude", "1", "A1", "note"],
    ]
    _wide(path, columns, labels, rows)
    keys = list_spectrum_names(tmp_path)
    assert keys == [f"{path.name}::{row[2]}" for row in rows]
    y, x = read_spectrum(tmp_path / keys[0])
    np.testing.assert_array_equal(y, np.delete(values, 5))
    np.testing.assert_array_equal(x, np.delete(axis, 5))
    np.testing.assert_array_equal(read_spectrum(tmp_path / keys[1]), (values, axis))
    with pytest.raises(ValueError, match=r"spectra\.csv::S_1\.sp: .*Invalid absorbance at 3990"):
        read_spectrum(tmp_path / keys[2])
    identities = csv_identities(tmp_path, keys)
    assert identities[keys[0]] == dict(sample_id="001", source_replicate="1",
                                       setting="Bruker", measurement_position="D4")
    groups, unmatched, _ = resolve_groups(keys, "Auto", embedded=identities)
    assert not unmatched
    assert {key: [(s.sample, s.replicate, scan_setting(s)) for s in scans]
            for key, scans in groups.items()} == {
        "001 [Bruker]": [("001", 1, "Bruker"), ("001", 2, "Bruker")],
        "001 [PerkinElmer · atmcorr]": [("001", 1, "PerkinElmer · atmcorr")],
    }


@pytest.mark.parametrize(("columns", "location"), [(False, "rows"), (True, "columns")])
@pytest.mark.parametrize("name_label", ["File Name", "Sample ID"])
def test_wide_duplicate_name_reports_physical_locations(tmp_path, columns, location, name_label):
    path = tmp_path / "duplicate.csv"
    axis = list(range(3000, 3050))
    _wide(path, columns, [name_label, *axis], [["same", *axis], ["same", *axis]])
    assert list_spectrum_names(tmp_path) == [path.name]
    with pytest.raises(ValueError, match=rf"Duplicate scan names: 'same' \({location} 2, 3\)"):
        read_spectrum(path)


@pytest.mark.parametrize("columns", [False, True])
def test_short_axis_is_not_wide(tmp_path, columns):
    path = tmp_path / "too_short.csv"
    axis = list(range(3000, 3049))
    _wide(path, columns, ["File Name", *axis], [["S1", *axis], ["S2", *axis]])
    assert list_spectrum_names(tmp_path) == [path.name]
    with pytest.raises(ValueError, match="at least 50"):
        read_spectrum(path)


def test_wide_name_priority_and_mixed_folder(tmp_path, monkeypatch):
    axis = list(range(3000, 3050))
    wide = tmp_path / "wide.csv"
    _write(wide, [["2023", "scan_id", "spectrum_id", *axis], ["unused", "scan", "spec", *axis]])
    long_path = tmp_path / "long.csv"
    long_path.write_text("spectrum_id,cm-1,A\nlong,3000,.1\nlong,2999,.2\n")
    (tmp_path / "Exported_Spectra.csv").write_text("File Name,Sample\nabc,def\n")
    (tmp_path / "Export_Settings.json").write_text("{}")
    (tmp_path / "sample.0").touch()
    write_pe_sp(tmp_path / "sample.sp", [0.1, 0.2], 3000, 2999)
    opus = {"AB": [0.1, 0.2], "AB Data Parameter": {"FXV": 3000, "LXV": 2999}}
    monkeypatch.setattr("brukeropusreader.read_file", lambda _: opus)
    names = ["long.csv::long", "sample.0", "sample.sp", "wide.csv::spec"]
    assert list_spectrum_names(tmp_path) == names
    assert source_path(tmp_path, names[-1]) == wide
    data, stats = load_spectra_cached(tmp_path, names)
    assert list(data) == names and stats.hits == stats.misses == 2
    np.testing.assert_array_equal(data[names[-1]][1], axis)
    np.testing.assert_array_equal(data["sample.0"], data["sample.sp"])


@pytest.mark.parametrize(("suffix", "delimiter", "header"), [
    ("csv", ",", []), ("csv", ",", [["Wavenumber", "Absorbance"]]),
    ("csv", ";", [["X", "Y"]]), ("dpt", "\t", []),
])
def test_two_column_native_scan(tmp_path, suffix, delimiter, header):
    path = tmp_path / f"S_1.{suffix}"
    axis = np.linspace(4000, 600, 51)
    values = np.arange(len(axis)) / 100
    _write(path, [*header, *zip(axis, values)], delimiter=delimiter)
    names = list_spectrum_names(tmp_path)
    assert names == [path.name]
    assert inspect_spectra_directory(tmp_path).extension_counts == {path.suffix: 1}
    assert source_format(names) == suffix
    data, _ = load_spectra_cached(tmp_path, names)
    np.testing.assert_array_equal(data[path.name], (values, axis))
    assert list_spectrum_names(path) == names
    single, _ = load_spectra_cached(path, names)
    np.testing.assert_array_equal(single[path.name], data[path.name])
    assert csv_identities(path, names) == csv_identities(tmp_path, names)
    assert scan_inventory(path) == scan_inventory(tmp_path)
    assert source_hashes(path, names, digest_file) == source_hashes(tmp_path, names, digest_file)
    groups, unmatched, _ = resolve_groups(names, "Auto")
    assert not unmatched and groups["S"][0].replicate == 1
    assert read_scan_weights(tmp_path, names)[path.name][0] == 1


@pytest.mark.parametrize(("low", "high"), [(400, 2499), (4000, 12500), (99, 4000)])
def test_non_mir_two_column_scan_reports_axis_range(tmp_path, low, high):
    path = tmp_path / "range.dpt"
    _write(path, zip(np.linspace(low, high, 50), range(50)))
    message = rf"range\.dpt: The x-axis runs from {low} to {high}\."
    with pytest.raises(ValueError, match=message) as exc:
        read_spectrum(path)
    assert "Soil MIR Studio currently supports MIR spectra only" in str(exc.value)


def test_mir_max_can_equal_2500(tmp_path):
    path = tmp_path / "boundary.csv"
    _write(path, zip(np.linspace(400, 2500, 50), range(50)))
    assert read_spectrum(path)[1][-1] == 2500


def test_non_mir_binary_spectra_fail_on_direct_and_cached_reads(tmp_path, monkeypatch):
    opus = tmp_path / "scan.0"
    opus.touch()
    sp = tmp_path / "scan.sp"
    write_pe_sp(sp, [0.1, 0.2], 12500, 4000)
    data = {"AB": [0.1, 0.2], "AB Data Parameter": {"FXV": 12500, "LXV": 4000}}
    monkeypatch.setattr("brukeropusreader.read_file", lambda _: data)
    for path in (opus, sp):
        with pytest.raises(ValueError, match="The x-axis runs from 4000 to 12500"):
            read_spectrum(path)
        with pytest.raises(ValueError, match="The x-axis runs from 4000 to 12500"):
            load_spectra_cached(tmp_path, [path.name], tmp_path / "cache")


@pytest.mark.parametrize("orientation", [SCANS_AS_ROWS, WAVENUMBERS_AS_ROWS])
def test_qc_wide_export_round_trip(tmp_path, orientation):
    source = tmp_path / "source"
    target = tmp_path / "export"
    source.mkdir()
    target.mkdir()
    axis = np.linspace(4000.123456789, 600.123456789, 71)
    values = np.sin(axis / 100)
    raw = {name: (values + i, axis) for i, name in enumerate([
        "S_1.0", "S_2.0", "S_1.sp", "S_2.sp", "S-atmcorr_1.sp", "S-atmcorr_2.sp",
    ])}
    for name in raw:
        (source / name).touch()
    with patch("soil_mir.services.spectral_qc.load_spectra_cached", return_value=(raw, None)):
        original = prepare_batch(source)
    identities = {scan.filename: scan for scans in original.groups.values() for scan in scans}
    group_of = {scan.filename: key for key, scans in original.groups.items() for scan in scans}
    rows = [{"File Name": name, "Sample": "S", "Decision": "Keep"} for name in raw]
    _write_spectra_tables(target, rows, original, identities, group_of, orientation)
    imported = prepare_batch(target)
    assert not imported.read_errors and not imported.unmatched
    assert imported.groups.keys() == original.groups.keys()
    for key, scans in imported.groups.items():
        assert [(scan_setting(s), s.sample, s.replicate) for s in scans] == [
            (scan_setting(s), s.sample, s.replicate) for s in original.groups[key]
        ]
    rounded_axis = [float(format(x, ".10g")) for x in axis]
    for key, (y, x) in imported.raw.items():
        name = unquote(key.split("::", 1)[1])
        np.testing.assert_array_equal(y, raw[name][0])
        np.testing.assert_array_equal(x, rounded_axis)

    path = target / "Spectra_Bruker.csv"
    isolated = tmp_path / "single_table"
    isolated.mkdir()
    shutil.copy2(path, isolated / path.name)
    names = list_spectrum_names(path)
    assert names == list_spectrum_names(isolated) == [
        f"{path.name}::S_1.0", f"{path.name}::S_2.0",
    ]
    assert csv_identities(path, names) == csv_identities(isolated, names)
    assert scan_inventory(path) == scan_inventory(isolated)
    assert source_hashes(path, names, digest_file) == source_hashes(isolated, names, digest_file)
    single, folder = prepare_batch(path), prepare_batch(isolated)
    assert single.groups == folder.groups
    assert list(single.raw) == list(folder.raw) == names
    for name in names:
        np.testing.assert_array_equal(single.raw[name], folder.raw[name])
    criteria = Criteria()
    tables, folder_tables = evaluate_batch(single, criteria), evaluate_batch(folder, criteria)
    for table in ("Sample QC", "Pairwise QC", "File QC", "USDA Scan Scores", "Rescan List"):
        pd.testing.assert_frame_equal(tables[table], folder_tables[table], check_exact=True)
