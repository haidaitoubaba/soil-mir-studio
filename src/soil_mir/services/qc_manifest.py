"""Auditable, local QC snapshots and explicit calibration selections."""
from __future__ import annotations

from copy import deepcopy

from soil_mir.io.scan_sources import match_scan_keys, source_hashes
from soil_mir.io.spectra import source_path, spectra_source_folder
import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd

from soil_mir import __version__
from soil_mir.quick_compare import read_scan_weights
from soil_mir.qc import (
    LEGACY_PEARSON_VERSION, QUICK_COMPARE_VERSION, Criteria, Scan, group_filenames,
    group_issues, pattern_has_setting, validate_expected,
)
from soil_mir.setting_tags import (
    BRUKER, CSV_SOURCE, PERKINELMER, SETTING_SEPARATOR, detect_tags, setting_label,
    setting_sort_key, split_setting,
)

SCHEMA = 2
SUPPORTED_SCHEMAS = (1, SCHEMA)
DECISIONS = {"Pending review", "Keep", "Exclude", "Rescan required"}


def read_mapping(source, *, excel=False, sheet_name=0):
    """Read scan identities and optional planned counts, preserving textual IDs."""
    reader = pd.read_excel if excel else pd.read_csv
    kwargs = {"sheet_name": sheet_name} if excel else {}
    frame = reader(source, dtype=str, keep_default_na=False, **kwargs)
    required = {"File Name", "Sample"}
    if not required <= set(frame.columns):
        raise ValueError("Mapping needs File Name and Sample; Replicate is recommended.")
    for column in ("Lab", "Instrument", "Batch"):
        if column in frame and frame[column].nunique() > 1:
            raise ValueError(f"Mapping contains multiple {column} values. Run separate batches.")
    result = {}
    for row in frame.to_dict("records"):
        name, sample = row["File Name"], row["Sample"]
        if not name or not sample.strip() or name in result:
            raise ValueError(f"Empty or duplicate mapping identity: {name!r}")
        rep = row.get("Replicate", "").strip()
        if rep and (not rep.isdecimal() or int(rep) < 1):
            raise ValueError(f"Replicate must be a positive integer: {name}")
        result[name] = {"sample": sample, "replicate": int(rep) if rep else 0,
                        "well": row.get("Well", "")}
        count = row.get("Expected replicates", "").strip()
        if count:
            if not count.isdecimal() or int(count) < 2:
                raise ValueError(f"Expected replicates must be an integer >= 2: {name}")
            result[name]["expected"] = int(count)
    _mapping_expectations(result)
    return result


def _mapping_expectations(mapping):
    plans = {}
    sources = {}
    for name, row in (mapping or {}).items():
        if "expected" not in row:
            continue
        sample, count = row["sample"], row["expected"]
        validate_expected(count)
        if sample in plans and plans[sample] != count:
            raise ValueError(
                f"Conflicting expected replicates for {sample}: {sources[sample]} "
                f"specifies {plans[sample]}, {name} specifies {count}."
            )
        plans[sample] = count
        sources[sample] = name
    return plans


def resolve_expected(
    groups, expected=3, mapping=None, expected_overrides=None, instrument_expected=None,
):
    """Apply setting defaults, mapping plans and explicit per-sample edits in order."""
    validate_expected(expected)
    setting_targets = instrument_expected or {}
    for count in setting_targets.values():
        validate_expected(count)
    plans = _mapping_expectations(mapping)
    for sample, count in (expected_overrides or {}).items():
        if sample not in groups:
            raise ValueError(f"Expected replicates override refers to an absent sample: {sample}")
        validate_expected(count)
    # A setting group inherits the mapping plan of its physical sample.
    resolved = {}
    for sample, scans in groups.items():
        fallback = setting_targets.get(resolved_group_setting(sample, scans), expected)
        physical = scans[0].sample if scans else sample
        resolved[sample] = plans.get(sample, plans.get(physical, fallback))
    resolved.update(expected_overrides or {})
    return resolved


def scan_instrument(name):
    """Identify the instrument from the source file format."""
    suffix = source_path(".", name).suffix.lower()
    if suffix == ".sp":
        return PERKINELMER
    return BRUKER if suffix[1:].isdigit() else CSV_SOURCE


def scan_setting(scan: Scan) -> str:
    return scan.setting or setting_label(scan_instrument(scan.filename), scan.tag)


def group_setting(key: str) -> str | None:
    """Read a recognized setting from a split QC group key."""
    _, delimiter, label = key.rpartition(" [")
    if delimiter and label.endswith("]"):
        label = label[:-1]
        if split_setting(label)[0] in (BRUKER, PERKINELMER, CSV_SOURCE):
            return label
    return None


def resolved_group_setting(key: str, scans: list[Scan]) -> str | None:
    if scans and scans[0].setting:
        return scans[0].setting if key != scans[0].sample else None
    return group_setting(key)


def batch_settings(batch) -> list[str]:
    settings = {resolved_group_setting(key, scans) for key, scans in batch.groups.items()
                if scans and key != scans[0].sample}
    return sorted(settings - {None}, key=setting_sort_key)


def split_settings(groups):
    labels = {scan.filename: scan_setting(scan) for scans in groups.values() for scan in scans}
    settings = {split_setting(label) for label in set(labels.values())}
    explicit = any(scan.setting for scans in groups.values() for scan in scans)
    if len(settings) < 2 or not (explicit or any(i == PERKINELMER or tag for i, tag in settings)):
        return groups
    split = defaultdict(list)
    for sample, scans in groups.items():
        for scan in scans:
            split[f"{sample} [{labels[scan.filename]}]"].append(scan)
    return dict(split)


class ExpectedGuess(NamedTuple):
    count: int
    consistent: bool
    counts: dict[int, int]


def detect_expected(groups: dict[str, list[Scan]]) -> dict[str | None, ExpectedGuess]:
    """Estimate the planned count from observed sample groups."""
    distributions: dict[str | None, Counter[int]] = defaultdict(Counter)
    for key, scans in groups.items():
        setting = resolved_group_setting(key, scans) if scans and key != scans[0].sample else None
        distributions[setting][len(scans)] += 1
    guesses = {}
    for setting, counts in distributions.items():
        ranked = sorted(counts, key=lambda count: (counts[count], count), reverse=True)
        mode = ranked[0]
        runner_up = counts[ranked[1]] if len(ranked) > 1 else 0
        consistent = mode >= 2 and runner_up < counts[mode] and runner_up * 5 < sum(counts.values())
        guesses[setting] = ExpectedGuess(max(2, mode), consistent, dict(counts))
    return guesses


def resolve_groups(names, pattern, mapping=None, *, embedded=None, disabled_tags=()):
    groups, unmatched, detected = _resolve_groups(names, pattern, mapping, embedded=embedded)
    if mapping is None and not pattern_has_setting(pattern):
        groups, _ = detect_tags(groups, disabled=disabled_tags)
    if embedded:
        for sample, scans in groups.items():
            groups[sample] = [
                replace(scan, setting=setting)
                if (setting := embedded.get(scan.filename, {}).get("setting")) else scan
                for scan in scans
            ]
    return split_settings(groups), unmatched, detected


def tag_candidates(names, pattern, mapping=None, *, embedded=None) -> dict[str, int]:
    if mapping is not None:
        return {}
    groups, _, _ = _resolve_groups(names, pattern, embedded=embedded)
    if pattern_has_setting(pattern):
        return dict(Counter(scan.tag for scans in groups.values() for scan in scans if scan.tag))
    return detect_tags(groups)[1]


def _resolve_groups(names, pattern, mapping=None, *, embedded=None):
    if mapping is None and embedded and pattern == "Auto":
        native = {name: row for name, row in embedded.items() if row.get("sample_id")}
        if native:
            groups, unmatched, detected = group_filenames(set(names) - native.keys(), pattern)
            for name, row in native.items():
                sample = row["sample_id"]
                label = str(row.get("source_replicate") or "").strip()
                rep = (int(label) if label.isdecimal() and int(label) > 0 else -1) if label else 0
                scan = Scan(name, sample, rep,
                            row.get("measurement_position", ""), rule="CSV metadata")
                groups.setdefault(sample, []).append(scan)
            label = "CSV metadata" if len(native) == len(names) else f"CSV metadata + {detected}"
            return groups, unmatched, label
    if mapping is not None:
        resolved = match_scan_keys(mapping, names)
        mapping = {resolved[key]: row for key, row in mapping.items()}
    if mapping is None:
        return group_filenames(names, pattern)
    unknown = set(mapping) - set(names)
    if unknown:
        raise ValueError(f"Mapping references absent filenames: {sorted(unknown)[:10]}")
    groups = defaultdict(list)
    for name in sorted(mapping):
        row = mapping[name]
        groups[row["sample"]].append(Scan(name, row["sample"], row["replicate"], row["well"]))
    return dict(groups), sorted(set(names) - set(mapping)), "Explicit mapping"


def criteria_dict(criteria):
    return {
        "similarity": criteria.similarity, "advanced": criteria.advanced,
        "nrmse_pass": criteria.nrmse_pass, "nrmse_fail": criteria.nrmse_fail,
        "decision_strategy": criteria.decision_strategy,
        "comparison_method": criteria.comparison_method,
        "reference_mode": criteria.reference_mode,
        "usda_algorithm": criteria.usda_algorithm,
        "regional_limits": [
            [list(region), list(limits)] for region, limits in sorted(
                criteria.regional_limits.items()
            )
        ],
    }


def criteria_from_dict(payload):
    data = dict(payload)
    # Existing snapshots predate Quick Compare. Keep their original interpretation.
    data.setdefault("usda_algorithm", LEGACY_PEARSON_VERSION)
    data["regional_limits"] = {
        tuple(region): tuple(limits) for region, limits in data.get("regional_limits", [])
    }
    return Criteria(**data)


def saved_score_method(payload):
    criteria = criteria_from_dict(payload["criteria"])
    if criteria.comparison_method == "All-pairwise":
        return "All-pairwise Pearson (strict >)"
    if criteria.usda_algorithm == LEGACY_PEARSON_VERSION:
        return "Historical Pearson against replicate 1 (strict >)"
    return f"OPUS Quick Compare · {criteria.reference_mode} (≥)"


def review_matches_criteria(payload, criteria):
    """Check the exact rules before applying a saved decision to the active run."""
    return criteria_from_dict(payload["criteria"]) == criteria


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def manifest_id(payload):
    return hashlib.sha256(canonical({
        key: value for key, value in payload.items() if key != "manifest_id"
    }).encode("utf-8")).hexdigest()


def input_settings(batch):
    return {
        **({"laboratory": batch.laboratory} if batch.laboratory is not None else {}),
        "directory": batch.directory, "pattern": batch.pattern, "batch_label": batch.batch_label,
        "expected": batch.expected, "lower": batch.lower, "upper": batch.upper,
        **({"instrument_expected": batch.instrument_expected}
           if batch.instrument_expected is not None else {}),
        **({"disabled_tags": sorted(batch.disabled_tags)} if batch.disabled_tags else {}),
        **({"expected_overrides": batch.expected_overrides} if batch.expected_overrides else {}),
        "exclude_co2": batch.exclude_co2, "regions": [list(r) for r in batch.regions],
        "mapping": batch.mapping, "opus_axis_mode": "native_npt",
        "range_mode": batch.range_mode, "effective_lower": batch.effective_lower,
        "effective_upper": batch.effective_upper,
    }


def review_matches_inputs(payload, batch):
    """Allow the retired NSSH preset only when every resolved identity still agrees."""
    current = input_settings(batch)
    saved = dict(payload["input"])
    if saved.get("pattern") == "NSSH":
        saved["pattern"] = current["pattern"]
    if saved != current:
        return False
    groups = {
        scan.filename: (scan.sample, scan.replicate, scan.well, scan.tag)
        for scans in batch.groups.values() for scan in scans
    }
    old = {
        name: (row["sample"], row.get("replicate") or 0, row.get("well") or "", row.get("tag", ""))
        for name, row in payload["groups"].items()
    }
    return old == groups


def _inventory(directory, laboratory=None):
    # Lazy import avoids a dependency cycle.
    from soil_mir.services.spectral_qc import file_inventory

    return file_inventory(directory, laboratory)


def fingerprints(batch):
    if _inventory(batch.directory, batch.laboratory) != batch.inventory:
        raise ValueError("Spectra files changed since QC; rerun before saving.")
    result = []
    hashes = source_hashes(batch.directory, batch.content_hashes, digest_file)
    for name, size, mtime in batch.inventory:
        result.append({"filename": name, "size": size, "mtime_ns": mtime,
                       "sha256": hashes[name]})
        if result[-1]["sha256"] != batch.content_hashes[name]:
            raise ValueError(f"Source file content changed since QC: {name}")
    if _inventory(batch.directory, batch.laboratory) != batch.inventory:
        raise ValueError("Spectra files changed during fingerprinting; rerun QC.")
    return result


DECISION_ORDER = ("Pending review", "Keep", "Exclude", "Rescan required")
EXPORT_FOLDERS = {
    "Pending review": "Pending_review", "Keep": "Keep", "Exclude": "Exclude",
    "Rescan required": "Rescan_required",
}


def review_history_push(current, updated, history, *, limit=20):
    """Record one prior state per effective saved action, including bulk changes."""
    if current == updated:
        return history
    return [*history, deepcopy(current)][-limit:]


def review_history_undo(current, history):
    """Return the last saved decision state and remaining undo history."""
    if not history:
        return current, history
    return deepcopy(history[-1]), history[:-1]


def decision_source(record):
    """Distinguish unreviewed files from explicit manual or applied decisions."""
    return record.get("source", "Manual" if record else "Not reviewed")


def apply_review_edits(file_table, decisions, edits):
    """Apply exact filename edits atomically, without changing unedited records."""
    diagnoses = dict(zip(file_table["File Name"], file_table["File Diagnosis"]))
    result = dict(decisions)
    seen = set()
    timestamp = datetime.now(timezone.utc).isoformat()
    for edit in edits:
        name, choice = edit["File Name"], edit["Manual decision"]
        if name not in diagnoses or name in seen or choice not in DECISIONS:
            raise ValueError(f"Invalid or duplicate review edit: {name}")
        seen.add(name)
        previous = decisions.get(name, {})
        old_choice = previous.get("decision", "Pending review")
        old_reason = previous.get("reason", "")
        reason = edit.get("Manual reason", "")
        if not isinstance(reason, str):
            reason = "" if pd.isna(reason) else str(reason)
        if choice == old_choice and reason == old_reason:
            continue
        if choice == "Keep" and diagnoses[name] in {"Invalid", "Unmatched"}:
            raise ValueError(f"Cannot Keep an invalid or unmatched spectrum: {name}")
        # Do not carry an outdated reason forward when changing a decision in a table.
        if choice != old_choice and reason == old_reason:
            reason = ""
        result[name] = {
            "decision": choice, "reason": reason, "timestamp": timestamp, "source": "Manual",
        }
    return result


def decision_export_rows(file_table, decisions, choices):
    """Select explicit current decisions; absent decisions remain Pending review."""
    chosen = set(choices)
    if not chosen or not chosen <= DECISIONS:
        raise ValueError("Select at least one valid decision to export.")
    names = set(file_table["File Name"])
    if set(decisions) - names:
        raise ValueError("Review contains files outside the batch.")
    rows = []
    for row in file_table.to_dict("records"):
        name = row["File Name"]
        record = decisions.get(name, {})
        choice = record.get("decision", "Pending review")
        if choice not in DECISIONS:
            raise ValueError(f"Invalid review decision for {name}")
        if choice not in chosen:
            continue
        if choice == "Keep" and row["File Diagnosis"] in {"Invalid", "Unmatched"}:
            raise ValueError(f"Cannot export invalid or unmatched spectrum as Keep: {name}")
        sample = row.get("Sample ID", "")
        rows.append({
            "File Name": name, "Sample": "" if pd.isna(sample) else sample,
            "Decision": choice, "Reason": record.get("reason", ""),
            "Decision source": decision_source(record),
            "Review timestamp": record.get("timestamp", ""),
        })
    return rows


CSV_TABLE = "CSV table"
ORIGINAL_FILES = "Original files"
SCANS_AS_ROWS = "One row per scan"
WAVENUMBERS_AS_ROWS = "One row per wavenumber"
TABLE_ID_COLUMNS = ("Sample ID", "File Name", "Replicate ID", "Setting", "Decision")


def _table_name(setting):
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", setting.replace(SETTING_SEPARATOR, "-")).strip("_")
    return f"Spectra_{stem or 'scans'}.csv"


def _write_spectra_tables(target, rows, batch, identities, group_of, orientation):
    """Raw absorbance in one CSV per setting.

    The wavenumbers shared by most scans of a setting are the table's columns. Scans measured
    on other wavenumbers are linearly interpolated onto them; points outside a scan's measured
    range stay empty. No other change is made to the absorbance.
    """
    unreadable = [row["File Name"] for row in rows if row["File Name"] not in batch.raw]
    if unreadable:
        raise ValueError("Cannot export unreadable spectra as a table: "
                         + ", ".join(unreadable[:5]) + (" …" if len(unreadable) > 5 else ""))
    groups = defaultdict(list)
    for row in rows:
        name = row["File Name"]
        values, axis = batch.raw[name]
        order = np.argsort(axis)[::-1]  # High to low wavenumber, as OPUS shows it.
        axis, values = np.asarray(axis, float)[order], np.asarray(values, float)[order]
        scan = identities.get(name)  # Unmatched files have no sample identity.
        setting = (resolved_group_setting(group_of[name], [scan]) or scan_setting(scan)
                   if scan else scan_instrument(name))
        identity = {"Sample ID": scan.sample if scan else row["Sample"], "File Name": name,
                    "Replicate ID": scan.replicate if scan and scan.replicate > 0 else "",
                    "Setting": setting, "Decision": row["Decision"]}
        groups[setting].append((row, identity, axis, values))
    for setting in sorted(groups, key=setting_sort_key):
        scans = groups[setting]
        counts = Counter(axis.tobytes() for _, _, axis, _ in scans)
        common = counts.most_common(1)[0][0]
        grid = next(axis for _, _, axis, _ in scans if axis.tobytes() == common)
        table = []
        for row, identity, axis, values in scans:
            interpolated = axis.tobytes() != common
            if interpolated:  # np.interp needs increasing wavenumbers.
                values = np.interp(grid[::-1], axis[::-1], values[::-1],
                                   left=np.nan, right=np.nan)[::-1]
            table.append(values)
            row.update({"Wavenumber points": len(axis), "Highest wavenumber": float(axis[0]),
                        "Lowest wavenumber": float(axis[-1]),
                        "Interpolated": "Yes" if interpolated else "No"})
        path = target / _table_name(setting)
        labels = [format(value, ".10g") for value in grid]
        identity = pd.DataFrame([identity for _, identity, *_ in scans])
        if orientation == WAVENUMBERS_AS_ROWS:
            frame = pd.DataFrame(np.column_stack(table), index=labels).astype(object)
            header = identity.T.set_axis(range(len(scans)), axis=1)
            pd.concat([header, frame]).to_csv(path, header=False, encoding="utf-8-sig",
                                              mode="x")
        else:
            frame = pd.DataFrame(np.vstack(table), columns=labels)
            pd.concat([identity, frame], axis=1).to_csv(
                path, index=False, encoding="utf-8-sig", mode="x")
        digest = digest_file(path)
        for row, *_ in scans:
            row.update({"Relative path": path.name, "SHA-256": digest})


def export_decision_spectra(batch, tables, decisions, choices, destination, criteria,
                            file_format=ORIGINAL_FILES, orientation=SCANS_AS_ROWS):
    """Export reviewed scans to a new directory: original files or raw-absorbance CSV tables."""
    if file_format not in (ORIGINAL_FILES, CSV_TABLE) or orientation not in (
            SCANS_AS_ROWS, WAVENUMBERS_AS_ROWS):
        raise ValueError("Unknown export format.")
    rows = decision_export_rows(tables["File QC"], decisions, choices)
    if not rows:
        raise ValueError("No spectra match the selected decisions.")
    scan_scores = tables["USDA Scan Scores"].set_index("File Name").to_dict("index")
    for row in rows:
        score = scan_scores.get(row["File Name"], {})
        for column in ("Reference mode", "Reference file", "USDA score (%)", "Score status",
                       "Threshold (%)", "Weight", "Weight source", "Used minimum", "Used maximum",
                       "Points"):
            row[column] = score.get(column)
    source = Path(batch.directory).resolve()
    target = Path(destination).expanduser().resolve()
    if target.is_relative_to(spectra_source_folder(source)):
        raise ValueError("Choose an export location outside the original spectra directory.")
    if _inventory(source, batch.laboratory) != batch.inventory:
        raise ValueError("Spectra files changed since QC; rerun before exporting.")
    hashes = source_hashes(source, [row["File Name"] for row in rows], digest_file)
    for row in rows:
        name = row["File Name"]
        if Path(name).name != name or name not in batch.content_hashes:
            raise ValueError(f"Invalid source filename: {name}")
        if hashes[name] != batch.content_hashes[name]:
            raise ValueError(f"Source file content changed since QC: {name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.mkdir(exist_ok=False)
    try:
        identities = {scan.filename: scan for scans in batch.groups.values() for scan in scans}
        group_of = {scan.filename: key for key, scans in batch.groups.items() for scan in scans}
        mapping_rows = defaultdict(list)
        matrix_folders = set()
        matrix_weights = read_scan_weights(source, [row["File Name"] for row in rows
                                                    if "::" in row["File Name"]])
        reserved = {row["File Name"].casefold() for row in rows if "::" not in row["File Name"]}
        if file_format == CSV_TABLE:
            for row in rows:
                row["Source SHA-256"] = hashes[row["File Name"]]
            _write_spectra_tables(target, rows, batch, identities, group_of, orientation)
        for row in rows if file_format == ORIGINAL_FILES else ():
            name = row["File Name"]
            folder = target / EXPORT_FOLDERS[row["Decision"]]
            folder.mkdir(exist_ok=True)
            if "::" in name:
                # The parent table also contains unselected scans. Export just this record.
                token = hashlib.sha256(name.encode()).hexdigest()
                copied = folder / f"scan_{token}.csv"
                while copied.name.casefold() in reserved or copied.exists():
                    copied = copied.with_name("_" + copied.name)
                matrix_folders.add(folder)
                if name not in batch.raw:
                    raise ValueError(f"Cannot export unreadable CSV scan: {name}")
                values, axis = batch.raw[name]
                spectrum = pd.DataFrame({"wavenumber_cm_1": axis, "absorbance": values})
                weight, weight_source = matrix_weights[name]
                if weight_source == "CSV ASS":
                    spectrum["ASS"] = weight
                spectrum.to_csv(copied, index=False, mode="x")
                row["Source SHA-256"] = hashes[name]
            else:
                copied = folder / name
                shutil.copy2(source_path(source, name), copied)
                if digest_file(copied) != batch.content_hashes[name]:
                    raise ValueError(f"Copy verification failed: {name}")
            row["SHA-256"] = digest_file(copied)
            row["Relative path"] = copied.relative_to(target).as_posix()
            if name in identities:
                scan = identities[name]
                row["Sample"] = scan.sample
                mapping_rows[folder].append({
                    "File Name": copied.name, "Sample": scan.sample,
                    "Replicate": scan.replicate if scan.replicate > 0 else "",
                    "Well": scan.well, "Expected replicates": batch.expected_for(group_of[name]),
                    "Source scan key": name,
                })
        for folder in matrix_folders:
            if not mapping_rows[folder]:
                continue
            mapping_file = folder / "Identity_mapping.csv"
            while mapping_file.exists():
                mapping_file = mapping_file.with_name("_" + mapping_file.name)
            pd.DataFrame(mapping_rows[folder]).to_csv(mapping_file, index=False, mode="x")
        if _inventory(source, batch.laboratory) != batch.inventory:
            raise ValueError("Spectra files changed during export; rerun QC.")
        pd.DataFrame(rows).to_csv(
            target / "Exported_Spectra.csv", index=False, encoding="utf-8-sig"
        )
        with (target / "Export_Settings.json").open("x", encoding="utf-8") as stream:
            json.dump({
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "input": input_settings(batch), "criteria": criteria_dict(criteria),
                "selected_decisions": sorted(set(choices)), "files": len(rows),
                "file_format": file_format,
                **({"orientation": orientation,
                    "values": "raw absorbance; scans off the setting's most common "
                              "wavenumbers are linearly interpolated onto them"}
                   if file_format == CSV_TABLE else {}),
                "note": "Decision-filtered copy, not a frozen calibration selection.",
            }, stream, ensure_ascii=False, indent=2, allow_nan=False)
    except Exception:
        shutil.rmtree(target)
        raise
    return target, len(rows)


def review_selection(batch, tables, decisions, *, freeze=False,
                     min_retained=2, allow_single=False, setting=None):
    available_settings = batch_settings(batch)
    if ((setting is not None and setting not in available_settings)
            or (freeze and available_settings and setting is None)):
        raise ValueError("Choose the setting to use for calibration.")
    names = {row[0] for row in batch.inventory}
    if set(decisions) - names:
        raise ValueError("Review contains files outside the batch.")
    for name, decision in decisions.items():
        choice = decision.get("decision")
        if choice not in DECISIONS:
            raise ValueError(f"Invalid review decision for {name}")
        if not isinstance(decision.get("reason", ""), str):
            raise ValueError(f"Invalid review reason for {name}")
    groups = {
        scan.filename: {
            "sample": scan.sample, "replicate": scan.replicate if scan.replicate > 0 else None,
            "well": scan.well, **({"tag": scan.tag} if scan.tag else {}),
        }
        for scans in batch.groups.values() for scan in scans
    }
    group_of = {scan.filename: key for key, scans in batch.groups.items() for scan in scans}
    statuses = dict(zip(tables["Sample QC"].get("Sample ID", []),
                        tables["Sample QC"].get("Sample QC", [])))
    file_status = dict(zip(tables["File QC"]["File Name"], tables["File QC"]["File Diagnosis"]))
    retained, excluded, pending, not_included = [], [], [], []
    for name in sorted(names):
        key = group_of.get(name)
        if setting is not None:
            if key is None or resolved_group_setting(key, batch.groups[key]) != setting:
                not_included.append(name)
                continue
        decision = decisions.get(name, {})
        choice = decision.get("decision", "Pending review")
        if choice in {"Exclude", "Rescan required"}:
            excluded.append(name)
        elif choice == "Keep":
            if key is None or file_status[name] == "Invalid":
                raise ValueError(f"Unmatched or unreadable file cannot be approved: {name}")
            retained.append(name)
        elif name not in decisions and statuses.get(key) == "Pass":
            retained.append(name)  # only frozen by explicit batch confirmation
        else:
            pending.append(name)
    counts = {
        key: 0 for key in batch.groups
        if setting is None or resolved_group_setting(key, batch.groups[key]) == setting
    }
    for name in retained:
        counts[group_of[name]] += 1
    if min_retained < 2:
        raise ValueError("Minimum retained replicates must be at least 2.")
    single_exceptions = []
    if freeze:
        if pending:
            raise ValueError(f"{len(pending)} unresolved files; review or exclude them first.")
        if not retained:
            raise ValueError("No retained spectra.")
        settings = dict(zip(tables["Settings"]["Field"], tables["Settings"]["Value"]))
        routine = settings.get("Review strategy") == "Routine QC"
        routine_quick = (routine and settings.get("Active comparison method") == "USDA-style"
                         and settings.get("USDA algorithm") == QUICK_COMPARE_VERSION)
        if routine:
            for key, count in counts.items():
                # Unknown plans still require every observed scan for Routine QC.
                target = batch.expected_for(key)
                whole = target if target is not None else len(batch.groups[key])
                if count and (count != whole or statuses.get(key) != "Pass"):
                    raise ValueError(
                        f"Routine QC requires whole passing samples: {key}. "
                        "Use spectral screening to approve a subset."
                    )
        for key, count in counts.items():
            if not count:
                continue
            keep = [name for name in retained if group_of[name] == key]
            target = batch.expected_for(key)
            included = set(keep)
            scans = [s for s in batch.groups[key] if s.filename in included]
            issues = group_issues(scans, target)
            if any(values for issue, values in issues.items() if issue != "missing"):
                raise ValueError(f"Resolve missing, extra or duplicate replicate IDs: {key}")
            if routine_quick:
                # The whole group passed its reference comparisons and any active gates.
                # Diagnostic all-pair alignments have an independent coverage policy.
                continue
            if key not in batch.aligned:
                raise ValueError(f"Retained spectra lack valid alignment: {key}")
            if any(m is None for a, b, m, _ in batch.pair_data[key][0]
                   if a.filename in keep and b.filename in keep):
                raise ValueError(f"Retained spectra contain invalid comparisons: {key}")
        for key, count in counts.items():
            if not 0 < count < min_retained:
                continue
            keep = [name for name in retained if group_of[name] == key]
            if (not allow_single or len(keep) != 1
                    or decisions.get(keep[0], {}).get("decision") != "Keep"):
                raise ValueError(f"Insufficient retained spectra for {key}; review the sample.")
            single_exceptions.append(groups[keep[0]]["sample"])
    selection = {
        "frozen": freeze, "retained": retained, "excluded": excluded, "pending": pending,
        "retained_counts": counts, "min_retained": min_retained,
        "single_exceptions": single_exceptions,
    }
    if available_settings:
        selection.update(setting=setting, not_included=not_included)
    return groups, selection


def build_manifest(batch, criteria, tables, decisions, *, freeze=False,
                   min_retained=2, allow_single=False, setting=None):
    groups, selection = review_selection(
        batch, tables, decisions, freeze=freeze,
        min_retained=min_retained, allow_single=allow_single, setting=setting,
    )
    payload = {
        "schema": SCHEMA, "software_version": __version__,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "input": input_settings(batch), "criteria": criteria_dict(criteria),
        "score_rules": {
            "USDA algorithm": criteria.usda_algorithm,
            "USDA reference": criteria.reference_mode,
            "USDA comparison": ">=" if criteria.usda_algorithm == QUICK_COMPARE_VERSION else ">",
            "All-pairwise Pearson comparison": ">",
            "Score unit": "percent", "Decision precision": "unrounded",
        },
        "files": fingerprints(batch), "groups": groups, "decisions": decisions,
        "automatic_results": {
            name: json.loads(tables[name].to_json(orient="records", double_precision=15))
            for name in ("Sample QC", "Pairwise QC", "Regional QC", "File QC", "Rescan List",
                         "Agreed Spectra", "Review decisions", "Method Comparison",
                         "Threshold Sensitivity", "Sample Rescan List", "USDA Scan Scores")
        },
        "selection": selection,
    }
    payload["manifest_id"] = manifest_id(payload)
    return payload


def save_manifest(path, payload):
    path = Path(path)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, ensure_ascii=False, allow_nan=False)
    return path


def read_manifest(path):
    payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema") not in SUPPORTED_SCHEMAS:
        raise ValueError("Unsupported QC manifest schema.")
    if payload.get("manifest_id") != manifest_id(payload):
        raise ValueError("QC manifest content does not match its fingerprint.")
    return payload


def validate_manifest(payload, directory, *, frozen=False):
    if (payload.get("schema") not in SUPPORTED_SCHEMAS
            or payload.get("manifest_id") != manifest_id(payload)):
        raise ValueError("Invalid QC manifest identity.")
    directory = str(Path(directory).expanduser().resolve())
    if directory != payload["input"]["directory"]:
        raise ValueError("QC manifest belongs to a different spectra source.")
    if frozen and not payload["selection"]["frozen"]:
        raise ValueError("QC selection is not frozen and approved.")
    expected = {item["filename"]: item for item in payload["files"]}
    if frozen:
        selection = payload["selection"]
        retained, excluded = set(selection["retained"]), set(selection["excluded"])
        not_included = set(selection.get("not_included", []))
        if (not retained or retained & excluded or (retained | excluded) & not_included
                or retained | excluded | not_included != set(expected)
                or selection["pending"] or not retained <= set(payload["groups"])):
            raise ValueError("QC selection is incomplete or inconsistent.")
    inventory = _inventory(directory, payload["input"].get("laboratory"))
    if set(expected) != {name for name, _, _ in inventory}:
        raise ValueError("The scans in the spectra source changed; QC review is stale.")
    hashes = source_hashes(directory, expected, digest_file)
    for name, size, _mtime in inventory:
        row = expected[name]
        if size != row["size"] or hashes[name] != row["sha256"]:
            raise ValueError(f"Source file content changed: {name}")
    if _inventory(directory, payload["input"].get("laboratory")) != inventory:
        raise ValueError("Spectra files changed during validation.")
    return payload


def filter_reference(frame, columns, payload):
    """Filter exact file names; never replace authoritative reference Sample IDs."""
    retained = set(payload["selection"]["retained"])
    excluded = set(payload["selection"]["excluded"])
    not_included = set(payload["selection"].get("not_included", []))
    names = frame[columns.reference_file].astype(str)
    samples = frame[columns.sample_id].astype(str)
    unknown = set(names) - retained - excluded - not_included
    if unknown:
        raise ValueError(f"Reference contains files not covered by QC: {sorted(unknown)[:5]}")
    for name, sample in zip(names, samples):
        group = payload["groups"].get(name)
        if group is not None and group["sample"] != sample:
            raise ValueError(f"QC Sample ID conflicts with reference for {name}; correct mapping.")
    filtered = frame.loc[names.isin(retained)].copy()
    if filtered.empty:
        raise ValueError("No reference rows retained by the QC selection.")
    return filtered, int((~names.isin(retained)).sum())


def check_retained_counts(frame, columns, payload):
    """Property-specific joins and range filters must not bypass minimum scan policy."""
    selection = payload["selection"]
    grouped = frame.groupby(columns.sample_id)[columns.reference_file].nunique()
    minimum = selection["min_retained"]
    allowed = set(selection["single_exceptions"])
    for sample, count in grouped.items():
        if count < minimum and not (count == 1 and str(sample) in allowed):
            raise ValueError(
                f"Property reference rows retain only {count} scan(s) for {sample}; "
                "review the reference table or QC exceptions."
            )
