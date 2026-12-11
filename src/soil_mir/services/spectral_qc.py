"""Reference-free batch QC, with one shared result for UI and reports."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from io import BytesIO
from itertools import combinations
from pathlib import Path
import re

import numpy as np
import pandas as pd

from soil_mir.io.scan_sources import scan_inventory, source_hashes
from soil_mir.io.spectra import csv_identities, load_spectra_cached, read_spectrum, scan_path, source_path
from soil_mir.io.opus import resample_spectrum, validate_wavenumbers
from soil_mir.quick_compare import REPLICATE_1, SAMPLE_AVERAGE, read_scan_weights, score_group
from soil_mir.preprocessing import NO_SG_METHODS, PREPROCESSING_NAMES, fit_transform_preprocessor
from soil_mir.services.metric_guide import (
    BAND_COLUMN, BAND_EXCEL_FILLS, MEDIAN_RATIO_COLUMN, RATIO_COLUMN, REPLICATE_R_COLUMN,
    guide_table, ratio_band,
)
from soil_mir.services.qc_manifest import (
    PERKINELMER, batch_settings, decision_source, digest_file, resolve_expected,
    resolve_groups, resolved_group_setting, scan_instrument, scan_setting,
)
from soil_mir.setting_tags import setting_sort_key, split_setting
from soil_mir.qc import (
    QUICK_COMPARE_VERSION, REGIONS, align_group, classify_advanced, classify_pair,
    compare_strategies, diagnose, group_issues, mad_threshold, pair_metrics,
    plan_completeness, policy_decisions, quick_outcome,
)
from soil_mir.table_layout import excel_writer


def file_inventory(directory, laboratory=None):
    inventory = scan_inventory(directory)
    if laboratory is None:
        return inventory
    metadata = csv_identities(directory, [row[0] for row in inventory])
    return tuple(row for row in inventory
                 if metadata.get(row[0], {}).get("laboratory", "") == laboratory)


@dataclass
class Batch:
    directory: str
    inventory: tuple
    pattern: str
    batch_label: str
    expected: int | None
    lower: float | None
    upper: float | None
    exclude_co2: bool
    regions: tuple
    groups: dict
    unmatched: list
    raw: dict
    errors: dict
    aligned: dict
    pair_data: dict
    mapping: dict | None = None
    content_hashes: dict | None = None
    range_mode: str = "auto"
    effective_lower: float | None = None
    effective_upper: float | None = None
    read_errors: dict | None = None
    native_range_count: int = 0
    native_envelope_lower: float | None = None
    native_envelope_upper: float | None = None
    expected_overrides: dict | None = None

    laboratory: str | None = None
    raw_errors: dict = field(default_factory=dict)
    quick_groups: dict = field(default_factory=dict)
    # (physical sample, setting A, setting B) -> (entries, error, (grid, spectra)).
    cross_setting: dict = field(default_factory=dict)
    # PerkinElmer .sp file -> metadata read from the file, for QC warnings only.
    sp_metadata: dict = field(default_factory=dict)
    instrument_expected: dict | None = None
    disabled_tags: tuple[str, ...] = ()

    def expected_for(self, sample):
        setting = resolved_group_setting(sample, self.groups.get(sample, []))
        fallback = (self.instrument_expected or {}).get(setting, self.expected)
        return (self.expected_overrides or {}).get(sample, fallback)


def prepare_batch(
    directory, *, pattern="Auto", batch_label="", expected=3,
    lower=600., upper=4000., exclude_co2=False, regions=REGIONS,
    cache_root=None, progress=None, mapping=None, range_mode="auto", expected_overrides=None,
    laboratory=None, instrument_expected=None, disabled_tags=(),
):
    batch = prepare_review_batch(
        directory, pattern=pattern, batch_label=batch_label, expected=expected,
        lower=lower, upper=upper, exclude_co2=exclude_co2, regions=regions,
        cache_root=cache_root, progress=progress, mapping=mapping, range_mode=range_mode,
        expected_overrides=expected_overrides, laboratory=laboratory,
        instrument_expected=instrument_expected, disabled_tags=disabled_tags,
    )
    return prepare_cross_setting(batch)


def prepare_review_batch(
    directory, *, pattern="Auto", batch_label="", expected=3,
    lower=600., upper=4000., exclude_co2=False, regions=REGIONS,
    cache_root=None, progress=None, mapping=None, range_mode="auto", expected_overrides=None,
    laboratory=None, instrument_expected=None, disabled_tags=(),
):
    """Prepare the scans and within-setting evidence used for QC decisions."""
    directory = str(Path(directory).expanduser().resolve())
    inventory = file_inventory(directory, laboratory)
    if not inventory:
        raise ValueError("No OPUS, CSV, .dpt or PerkinElmer .sp spectra found for this source.")
    names = [name for name, _, _ in inventory]
    content_hashes = source_hashes(directory, names, digest_file)
    embedded = csv_identities(directory, names)
    labs = {embedded.get(name, {}).get("laboratory", "") for name in names}
    if laboratory is None and len(labs) > 1:
        raise ValueError("Select one laboratory in the source before running QC.")
    disabled_tags = tuple(sorted(set(disabled_tags)))
    groups, unmatched, detected = resolve_groups(
        names, pattern, mapping, embedded=embedded, disabled_tags=disabled_tags,
    )
    if range_mode not in {"auto", "manual"}:
        raise ValueError("QC range mode must be auto or manual.")
    if range_mode == "auto":
        # No nominal bounds are imposed on a native-range comparison.
        lower, upper = None, None
    elif (lower is None or upper is None
          or not np.isfinite([lower, upper]).all() or lower >= upper):
        raise ValueError("QC spectral minimum must be below maximum.")
    plans = resolve_expected(groups, expected, mapping, expected_overrides, instrument_expected)
    setting_targets = instrument_expected or {}
    raw, errors, aligned, pair_data = {}, {}, {}, {}
    if progress:
        progress(0., "Reading spectra")
    # A broken file must never prevent valid groups from being evaluated.
    try:
        raw, _ = load_spectra_cached(
            directory, names, cache_root, require_absorbance=True,
            **({"content_hashes": content_hashes} if cache_root else {}),
        )
    except Exception:
        for name in names:
            try:
                raw[name] = read_spectrum(scan_path(directory, name), require_absorbance=True)
            except Exception as exc:
                errors[name] = str(exc)
    read_errors = errors.copy()
    raw_errors = read_errors.copy()
    # Establish one shared measured interval for the batch, not separate intervals
    # for each pair or sample. Unmatched/unreadable scans cannot define this interval.
    matched = {scan.filename for scans in groups.values() for scan in scans}
    native_bounds = {}
    for name, (values, axis) in raw.items():
        try:
            axis = validate_wavenumbers(axis)
            values = np.asarray(values, dtype=float)
            if values.shape != axis.shape or not np.isfinite(values).all():
                raise ValueError("Invalid absorbance values")
        except ValueError as exc:
            errors[name] = raw_errors[name] = str(exc)
            continue
        if np.all(values == values[0]):
            errors[name] = raw_errors[name] = "Constant spectrum"
            continue
        if np.linalg.norm(values - values.mean()) <= 1e-12:
            errors[name] = "Constant spectrum"
            continue
        if name in matched:
            native_bounds[name] = (float(axis.min()), float(axis.max()))
    effective_lower, effective_upper = lower, upper
    if range_mode == "auto" and native_bounds:
        effective_lower = max(v[0] for v in native_bounds.values())
        effective_upper = min(v[1] for v in native_bounds.values())
        if effective_lower >= effective_upper:
            effective_lower = effective_upper = None
            for name in native_bounds:
                errors[name] = "No shared measured range across matched spectra for diagnostics"
    for name, (values, axis) in raw.items():
        if name in errors or name not in matched or effective_lower is None:
            continue
        low, high = float(axis.min()), float(axis.max())
        if low > effective_lower or high < effective_upper:
            errors[name] = (
                f"Requested range {effective_lower:.4f}–{effective_upper:.4f} cm⁻¹ not fully "
                f"covered by native range {low:.4f}–{high:.4f} cm⁻¹"
            )
            continue
        mask = (axis >= effective_lower) & (axis <= effective_upper)
        if exclude_co2:
            mask &= (axis < 2300) | (axis > 2400)
        retained = values[mask]
        if len(retained) < 2 or np.linalg.norm(retained - retained.mean()) <= 1e-12:
            errors[name] = "Constant spectrum or insufficient valid spectral points"
    count = max(1, len(groups))
    for i, (sample, scans) in enumerate(groups.items(), 1):
        available = {s.filename: raw[s.filename] for s in scans
                     if s.filename in raw and s.filename not in errors}
        axis, spectra = None, {}
        group_error = ""
        if available:
            try:
                axis, spectra = align_group(available, effective_lower, effective_upper)
                aligned[sample] = (axis, spectra)
            except ValueError as exc:
                group_error = str(exc)
        entries = []
        for a, b in combinations(sorted(scans, key=lambda s: s.filename), 2):
            metrics, error = None, group_error
            if a.filename in errors or b.filename in errors:
                error = "; ".join(dict.fromkeys(
                    errors[n] for n in (a.filename, b.filename) if n in errors
                ))
            elif a.filename in spectra and b.filename in spectra:
                try:
                    metrics = pair_metrics(
                        spectra[a.filename], spectra[b.filename], axis,
                        exclude_co2=exclude_co2, regions=regions,
                    )
                except ValueError as exc:
                    error = str(exc)
            else:
                error = error or "Spectrum unavailable"
            entries.append((a, b, metrics, error))
        pair_data[sample] = (entries, group_error)
        if progress:
            progress(i / count, f"Comparing sample {i}/{count}")
    sp_metadata = _sp_metadata(directory, names)
    if file_inventory(directory, laboratory) != inventory:
        raise ValueError("Files changed during QC. Please rerun.")
    return Batch(
        directory, inventory, detected, batch_label, expected, lower, upper,
        exclude_co2, tuple(regions), groups, unmatched, raw, errors, aligned, pair_data,
        mapping, content_hashes, range_mode,
        effective_lower if native_bounds else None,
        effective_upper if native_bounds else None, read_errors,
        len(set(native_bounds.values())),
        min((v[0] for v in native_bounds.values()), default=None),
        max((v[1] for v in native_bounds.values()), default=None),
        expected_overrides={sample: count for sample, count in plans.items()
                            if count != setting_targets.get(
                                resolved_group_setting(sample, groups[sample]), expected)
                            or sample in (expected_overrides or {})},
        laboratory=laboratory, raw_errors=raw_errors,
        sp_metadata=sp_metadata,
        instrument_expected=instrument_expected, disabled_tags=disabled_tags,
    )


def prepare_cross_setting(batch):
    """Add the cross-setting pair evidence used for comparisons and reports."""
    return replace(batch, cross_setting=_cross_setting(
        batch.groups, batch.raw, batch.raw_errors, batch.effective_lower,
        batch.effective_upper, batch.exclude_co2, batch.regions,
    ))


DISPLAY_METHODS = ["Raw Spectra", *(m for m in PREPROCESSING_NAMES if m != "Raw Spectra")]


def _aligned_scans(scans, raw, invalid, lower, upper):
    usable = {s.filename: raw[s.filename] for s in scans
              if s.filename in raw and s.filename not in invalid}
    if not usable:
        raise ValueError("No scans could be aligned on a shared grid.")
    low = max(float(np.min(axis)) for _, axis in usable.values())
    high = min(float(np.max(axis)) for _, axis in usable.values())
    if lower is not None and upper is not None:
        low, high = max(low, lower), min(high, upper)
    return align_group(usable, low, high)


def _compare_settings(scans, raw, invalid, lower, upper, exclude_co2, regions):
    error = ""
    try:
        grid, aligned = _aligned_scans(scans, raw, invalid, lower, upper)
    except ValueError as exc:
        grid, aligned, error = None, {}, str(exc)
    entries = []
    for a, b in combinations(scans, 2):
        metrics, reason = None, error
        if a.filename in invalid or b.filename in invalid:
            reason = "; ".join(dict.fromkeys(
                invalid[n] for n in (a.filename, b.filename) if n in invalid
            ))
        elif a.filename in aligned and b.filename in aligned:
            try:
                metrics = pair_metrics(aligned[a.filename], aligned[b.filename], grid,
                                       exclude_co2=exclude_co2, regions=regions)
            except ValueError as exc:
                reason = str(exc)
        else:
            reason = reason or "Spectrum unavailable"
        entries.append((a, b, metrics, reason, grid))
    return entries, error, (grid, aligned)


def _cross_setting(groups, raw, invalid, lower, upper, exclude_co2, regions):
    samples = defaultdict(dict)
    for key, scans in groups.items():
        if scans and key != scans[0].sample:
            setting = resolved_group_setting(key, scans)
            samples[scans[0].sample][setting] = sorted(scans, key=lambda s: s.filename)
    result = {}
    for sample, parts in samples.items():
        for a, b in combinations(sorted(parts, key=setting_sort_key), 2):
            result[sample, a, b] = _compare_settings(
                parts[a] + parts[b], raw, invalid, lower, upper, exclude_co2, regions,
            )
    return result


def cross_setting_pairs(batch: Batch) -> list[tuple[str, str]]:
    pairs = {(a, b) for _, a, b in batch.cross_setting}
    return sorted(pairs, key=lambda pair: (setting_sort_key(pair[0]), setting_sort_key(pair[1])))


def setting_list(batch: Batch) -> pd.DataFrame:
    samples, counts = defaultdict(set), Counter()
    for key, scans in batch.groups.items():
        setting = resolved_group_setting(key, scans)
        if scans and key != scans[0].sample:
            samples[setting].update(scan.sample for scan in scans)
            counts[setting] += len(scans)
    rows = [(s, *split_setting(s), len(samples[s]), counts[s]) for s in batch_settings(batch)]
    return pd.DataFrame(rows, columns=["Setting", "Instrument", "Tag", "Samples", "Scans"])


def cross_setting_spectra(batch, sample, settings, method="Raw Spectra", window=11, polyorder=2):
    """Display the selected settings on one grid, fitting MSC to the displayed scans."""
    selected = sorted(set(settings), key=setting_sort_key)
    scans = {}
    for setting in selected:
        members = batch.groups.get(f"{sample} [{setting}]", ())
        # A single setting can also be displayed for an unsplit QC group.
        if not members:
            members = [s for s in batch.groups.get(sample, ())
                       if scan_setting(s) == setting]
        for scan in sorted(members, key=lambda s: s.filename):
            scans[scan.filename] = (scan, setting)
    pair_key = (sample, *selected)
    if pair_key in batch.cross_setting:
        _, error, (grid, aligned) = batch.cross_setting[pair_key]
        if grid is None or not aligned:
            raise ValueError(error or "No scans could be aligned on a shared grid.")
    else:
        grid, aligned = _aligned_scans(
            (scan for scan, _ in scans.values()), batch.raw, batch.raw_errors,
            batch.effective_lower, batch.effective_upper,
        )
    names = [name for name in scans if name in aligned]
    axis, spectra = _display_transform(grid, names, aligned, method, window, polyorder)
    return axis, spectra, {name: scans[name][1] for name in names}


def setting_mean_difference(spectra, settings_by_file, a, b):
    """Mean spectrum of setting A minus the mean spectrum of setting B."""
    left = [values for name, values in spectra.items() if settings_by_file[name] == a]
    right = [values for name, values in spectra.items() if settings_by_file[name] == b]
    if not left or not right:
        raise ValueError("Both settings need at least one spectrum.")
    return np.mean(left, axis=0) - np.mean(right, axis=0)


def _sp_metadata(directory, names):
    names = [name for name in names if scan_instrument(name) == PERKINELMER]
    if not names:
        return {}
    from soil_mir.io.perkinelmer import read_pe_sp_metadata

    metadata = {}
    for name in names:
        try:
            metadata[name] = read_pe_sp_metadata(source_path(directory, name))
        except (OSError, ValueError):
            continue  # The read error is already reported for this scan.
    return metadata


def _label_tokens(text):
    return re.findall(r"[0-9a-z]+", text.casefold())


def _internal_name_matches(internal, sample, filename):
    """True when the name stored in the file still names the sample in the file name.

    Each token of the sample ID must start the corresponding stored token, so the
    stored "nsda-1030a" (replicate letter) matches NSDA-1030 but "nsda-1031a" does not.
    """
    stored = _label_tokens(internal)
    if stored == _label_tokens(Path(filename).stem):
        return True
    expected = _label_tokens(sample)
    if not expected or len(stored) < len(expected):
        return False
    for want, have in zip(expected, stored):
        rest = have[len(want):]
        if not have.startswith(want) or (want[-1].isdigit() and rest[:1].isdigit()):
            return False
    return True


def _metadata_warnings(batch):
    """PerkinElmer metadata checks; empty unless the batch holds .sp scans with an issue."""
    if not batch.sp_metadata:
        return []
    samples = {scan.filename: scan.sample for scans in batch.groups.values() for scan in scans}
    rows = []
    for name, meta in sorted(batch.sp_metadata.items()):
        if (name in samples and meta.sample_name
                and not _internal_name_matches(meta.sample_name, samples[name], name)):
            rows.append({
                "File Name": name, "Sample ID": samples[name],
                "Warning": "Sample name in file differs from file name",
                "Detail": f"The file stores the sample name {meta.sample_name!r}.",
            })
    metadata = defaultdict(dict)
    for key, scans in batch.groups.items():
        for scan in scans:
            if scan.filename in batch.sp_metadata:
                setting = (resolved_group_setting(key, scans) if key != scan.sample
                           else scan_setting(scan))
                metadata[setting][scan.filename] = batch.sp_metadata[scan.filename]
    for setting, group in sorted(metadata.items(), key=lambda item: setting_sort_key(item[0])):
        corrected, spacings = {}, {}
        for name, meta in sorted(group.items()):
            if meta.atmospheric_correction is not None:
                corrected[name] = meta.atmospheric_correction
            if name in batch.raw:
                axis = np.asarray(batch.raw[name][1], dtype=float)
                if axis.size >= 2 and np.isfinite(axis).all():
                    spacings[name] = round(float(np.median(np.abs(np.diff(axis)))), 6)
        counts = Counter(corrected.values())
        if len(counts) > 1:
            common = counts.most_common(1)[0][0]
            for name, value in corrected.items():
                if value != common:
                    state = "on" if value else "off"
                    rows.append({
                        "File Name": name, "Sample ID": samples[name],
                        "Warning": "Atmospheric correction differs within the setting",
                        "Detail": (f"This file records atmospheric correction {state}, unlike "
                                   f"{counts[common]} of the {len(corrected)} scans in the "
                                   f"setting '{setting}'. It is grouped by its file name."),
                    })
        steps = Counter(spacings.values())
        if len(steps) > 1:
            common = steps.most_common(1)[0][0]
            for name, step in spacings.items():
                if step != common:
                    rows.append({
                        "File Name": name, "Sample ID": samples[name],
                        "Warning": "Wavenumber spacing differs within the setting",
                        "Detail": (f"Spacing {step:g} cm⁻¹; the most common spacing in the "
                                   f"setting '{setting}' is {common:g} cm⁻¹."),
                    })
    return rows


# Fewest shared grid points for a regional value in the cross-setting tables.
CROSS_REGION_MIN_POINTS = 10


def _cross_regions(batch):
    """QC regions clipped to the range every cross-setting sample shares.

    Returns (region, used bounds or None, label). Labels show the range actually used,
    so every row of a table shares one set of columns. A region with no shared range
    keeps its nominal label and stays empty.
    """
    grids = [grid for _, _, (grid, _) in batch.cross_setting.values() if grid is not None]
    low_all = max((float(g.min()) for g in grids), default=None)
    high_all = min((float(g.max()) for g in grids), default=None)
    regions = []
    for low, high in batch.regions:
        used = None
        if grids and max(low, low_all) < min(high, high_all):
            used = (max(low, low_all), min(high, high_all))
        shown = used or (low, high)
        regions.append(((low, high), used, f"{shown[0]:.0f}–{shown[1]:.0f} cm⁻¹"))
    return regions


def _region_mask(grid, used):
    if grid is None or used is None:
        return None
    mask = (grid >= used[0]) & (grid <= used[1])
    return mask if mask.sum() >= CROSS_REGION_MIN_POINTS else None


# The pair of settings a scan pair belongs to; replicate pairs appear under each pair.
PAIR_COLUMN = "Settings compared"


def _pair_tables(samples, settings_by_file, regions, setting_a, setting_b):
    pair_rows, summary_rows = [], []
    for sample, (entries, error, (_, aligned)) in samples:
        within = {setting_a: [], setting_b: []}
        cross = []
        for a, b, m, reason, grid in entries:
            first, second = settings_by_file[a.filename], settings_by_file[b.filename]
            kind = "Cross-setting" if first != second else f"{first} replicate"
            row = {
                "Sample ID": sample, PAIR_COLUMN: f"{setting_a} vs {setting_b}",
                "Comparison": kind, "Setting A": first, "File A": a.filename,
                "Setting B": second, "File B": b.filename,
                RATIO_COLUMN: None, BAND_COLUMN: None,
                "Pearson r (%)": m["r"] * 100 if m else None,
                "RMSE (AU)": m["rmse"] if m else None,
                "NRMSE (%)": m["nrmse"] if m else None,
                "SAM (degrees)": m["sam"] if m else None,
                "Mean difference (AU)": m["mean_difference"] if m else None,
                "Points": m["points"] if m else None,
                "Aligned minimum": float(grid.min()) if grid is not None else None,
                "Aligned maximum": float(grid.max()) if grid is not None else None,
                "Aligned spacing": float(np.median(np.diff(grid))) if grid is not None else None,
            }
            skipped = []
            for _, used, label in regions:
                mask = _region_mask(grid, used)
                value = None
                if m and mask is not None:
                    delta = aligned[a.filename][mask] - aligned[b.filename][mask]
                    value = float(np.sqrt(np.mean(delta ** 2)))
                elif m:
                    skipped.append(label)
                row[f"RMSE {label} (AU)"] = value
            if skipped:
                reason = "; ".join(filter(None, [reason, (
                    f"Regional RMSE {', '.join(skipped)} not computed: fewer than "
                    f"{CROSS_REGION_MIN_POINTS} points of it lie in the compared range "
                    f"{grid.min():.0f}–{grid.max():.0f} cm⁻¹"
                )]))
            row["Reason"] = reason
            pair_rows.append(row)
            if m is not None:
                (cross if first != second else within[first]).append(m)

        def median(metrics, key, scale=1.):
            return float(np.median([m[key] for m in metrics])) * scale if metrics else None

        replicate = within[setting_a] + within[setting_b]
        cross_nrmse, rep_nrmse = median(cross, "nrmse"), median(replicate, "nrmse")
        cross_sam, rep_sam = median(cross, "sam"), median(replicate, "sam")
        names = {scan.filename for a, b, *_ in entries for scan in (a, b)}
        summary_rows.append({
            "Sample ID": sample, "Setting A": setting_a, "Setting B": setting_b,
            "Scans A": sum(settings_by_file[n] == setting_a for n in names),
            "Scans B": sum(settings_by_file[n] == setting_b for n in names),
            "Cross-setting pairs": len(cross),
            RATIO_COLUMN: None, BAND_COLUMN: None, "Replicate basis": None,
            "Median cross-setting Pearson r (%)": median(cross, "r", 100),
            "Median cross-setting NRMSE (%)": cross_nrmse,
            "Median cross-setting SAM (degrees)": cross_sam,
            "Median replicate NRMSE A (%)": median(within[setting_a], "nrmse"),
            "Median replicate NRMSE B (%)": median(within[setting_b], "nrmse"),
            "Median replicate NRMSE (%)": rep_nrmse,
            "Median replicate SAM (degrees)": rep_sam,
            "Cross ÷ replicate SAM": cross_sam / rep_sam
            if cross_sam is not None and rep_sam else None,
            "Aligned minimum": next((float(g.min()) for *_, g in entries if g is not None), None),
            "Aligned maximum": next((float(g.max()) for *_, g in entries if g is not None), None),
            "Reason": error,
        })
    _add_cross_ratios(pair_rows, summary_rows)
    return pair_rows, summary_rows


def _add_cross_ratios(pair_rows, summary_rows):
    """Cross ÷ replicate NRMSE; samples without replicate pairs use the batch median."""
    replicate = [row["NRMSE (%)"] for row in pair_rows
                 if row["Comparison"] != "Cross-setting" and row["NRMSE (%)"] is not None]
    batch_median = float(np.median(replicate)) if replicate else None
    denominators = {}
    for row in summary_rows:
        own = row["Median replicate NRMSE (%)"]
        basis, denominator = ("This sample", own) if own else ("Batch median", batch_median)
        if not denominator:
            basis, denominator = "None available", None
        denominators[row["Sample ID"]] = denominator
        cross = row["Median cross-setting NRMSE (%)"]
        ratio = cross / denominator if cross is not None and denominator else None
        row.update({RATIO_COLUMN: ratio, BAND_COLUMN: ratio_band(ratio),
                    "Replicate basis": basis})
    for row in pair_rows:
        denominator = denominators.get(row["Sample ID"])
        if row["Comparison"] == "Cross-setting" and row["NRMSE (%)"] is not None \
                and denominator:
            ratio = row["NRMSE (%)"] / denominator
            row.update({RATIO_COLUMN: ratio, BAND_COLUMN: ratio_band(ratio)})


def _mean_differences(samples, settings_by_file, regions, a, b, failed):
    """Regional differences on the same pair grid used for QC."""
    rows = []
    regions = [used for _, used, _ in regions if used is not None]
    for sample, (_, _, (grid, aligned)) in samples:
        if grid is None:
            continue
        axis = grid[::-1]
        spectra = {name: values[::-1] for name, values in aligned.items()}
        counts = Counter(settings_by_file[name] for name in spectra)
        if not counts[a] or not counts[b]:
            continue
        difference = (None if (sample, a, b) in failed
                      else setting_mean_difference(spectra, settings_by_file, a, b))
        for low, high in ((float(axis.min()), float(axis.max())), *regions):
            mask = _region_mask(axis, (low, high))
            if mask is None:
                continue
            values = difference[mask] if difference is not None else None
            rows.append({
                "Sample ID": sample, "Setting A": a, "Setting B": b, "Lower": low, "Upper": high,
                "Scans A": counts[a], "Scans B": counts[b],
                "Mean difference (AU)": float(values.mean()) if values is not None else None,
                "RMS difference (AU)": float(np.sqrt(np.mean(values ** 2)))
                if values is not None else None,
                "Largest absolute difference (AU)": float(np.max(np.abs(values)))
                if values is not None else None,
                "Points": int(mask.sum()),
            })
    return rows


def _preprocessed_cross_batch(batch, method, window, polyorder):
    cross = {}
    failed = set()
    for key, (entries, error, (grid, aligned)) in batch.cross_setting.items():
        if grid is None or not aligned:
            cross[key] = (entries, error, (grid, aligned))
            continue
        try:
            _, spectra = _display_transform(grid, list(aligned), aligned, method, window, polyorder)
            # The display transform runs high to low. Metrics use the original grid order.
            aligned = {name: values[::-1] for name, values in spectra.items()}
        except ValueError as exc:
            error = str(exc)
            failed.add(key)

        pairs = []
        for a, b, metrics, reason, pair_grid in entries:
            if metrics is not None:
                metrics = None
                if key in failed:
                    reason = error
                else:
                    try:
                        metrics = pair_metrics(
                            aligned[a.filename], aligned[b.filename], pair_grid,
                            exclude_co2=batch.exclude_co2, regions=batch.regions,
                        )
                    except ValueError as exc:
                        reason = str(exc)
            pairs.append((a, b, metrics, reason, pair_grid))
        cross[key] = (pairs, error, (grid, aligned))
    return replace(batch, cross_setting=cross), failed


def cross_unit(method: str) -> str:
    return "AU" if method in ("Raw Spectra", "SG Smoothing") else "preprocessed units"


def _pair_results(batch, method, window, polyorder):
    failed = set()
    if method != "Raw Spectra":
        batch, failed = _preprocessed_cross_batch(batch, method, window, polyorder)
    regions = _cross_regions(batch)
    settings_by_file = {scan.filename: resolved_group_setting(key, group)
                        for key, group in batch.groups.items() for scan in group}
    by_pair = defaultdict(list)
    for (sample, a, b), result in sorted(batch.cross_setting.items()):
        by_pair[a, b].append((sample, result))
    for a, b in cross_setting_pairs(batch):
        samples = by_pair[a, b]
        qc, summary = _pair_tables(samples, settings_by_file, regions, a, b)
        differences = _mean_differences(samples, settings_by_file, regions, a, b, failed)
        yield (a, b), qc, summary, differences


def cross_setting_tables(
    batch: Batch, method: str = "Raw Spectra", window: int = 11, polyorder: int = 2,
) -> dict[str, pd.DataFrame]:
    """Cross-setting diagnostics on each pair's shared grid."""
    qc, summary, differences = [], [], []
    for _, pair_qc, pair_summary, pair_diff in _pair_results(batch, method, window, polyorder):
        qc.extend(pair_qc)
        summary.extend(pair_summary)
        differences.extend(pair_diff)
    tables = {
        "Cross-setting summary": pd.DataFrame(summary),
        "Cross-setting QC": pd.DataFrame(qc),
        "Cross-setting mean diff": pd.DataFrame(differences, columns=[
            "Sample ID", "Setting A", "Setting B", "Lower", "Upper", "Scans A", "Scans B",
            "Mean difference (AU)", "RMS difference (AU)", "Largest absolute difference (AU)",
            "Points",
        ]),
    }
    unit = cross_unit(method)
    if unit != "AU":
        for frame in tables.values():
            frame.columns = [f"{column.removesuffix(' (AU)')} ({unit})"
                             if column.endswith(" (AU)") else column for column in frame]
    return tables


REPLICATE_R_SHORT = "replicate r (%)"
SAMPLE_METHOD_METRICS = [
    RATIO_COLUMN, REPLICATE_R_COLUMN, "Median cross-setting NRMSE (%)",
    "Median replicate NRMSE A (%)", "Median replicate NRMSE B (%)",
    "Median cross-setting Pearson r (%)", "Median cross-setting SAM (degrees)",
]


def cross_method_samples(batch: Batch, window: int = 11, polyorder: int = 2) -> pd.DataFrame:
    """One row per setting pair, preprocessing method and sample, in display order."""
    rows = defaultdict(list)
    for method in DISPLAY_METHODS:
        sg = method not in NO_SG_METHODS
        for pair, qc, summary, _ in _pair_results(batch, method, window, polyorder):
            replicate = pd.DataFrame(qc)
            replicate = replicate.loc[replicate["Comparison"] != "Cross-setting"].dropna(
                subset=["Pearson r (%)"]
            )
            replicate_r = replicate.groupby("Sample ID")["Pearson r (%)"].median()
            for row in summary:
                rows[pair].append({
                    "Setting A": pair[0], "Setting B": pair[1], "Sample ID": row["Sample ID"],
                    "Preprocessing": method,
                    **{column: row[column] for column in (RATIO_COLUMN, BAND_COLUMN,
                                                          "Replicate basis")},
                    REPLICATE_R_COLUMN: replicate_r.get(row["Sample ID"]),
                    **{column: row[column] for column in SAMPLE_METHOD_METRICS[2:]},
                    "SG window": window if sg else None,
                    "SG polynomial order": polyorder if sg else None,
                    "Cross-setting pairs": row["Cross-setting pairs"],
                    "Aligned minimum": row["Aligned minimum"],
                    "Aligned maximum": row["Aligned maximum"], "Reason": row["Reason"] or "",
                })
    columns = ["Setting A", "Setting B", "Sample ID", "Preprocessing", RATIO_COLUMN,
               BAND_COLUMN, "Replicate basis", *SAMPLE_METHOD_METRICS[1:], "SG window",
               "SG polynomial order", "Cross-setting pairs", "Aligned minimum",
               "Aligned maximum", "Reason"]
    return pd.DataFrame([row for group in rows.values() for row in group], columns=columns).astype(
        {"SG window": "Int64", "SG polynomial order": "Int64"}
    )


def cross_method_comparison(samples: pd.DataFrame) -> pd.DataFrame:
    """Median of the sample-level metrics of cross_method_samples() per pair and method."""
    metrics = [
        "Median cross-setting NRMSE (%)", "Median replicate NRMSE A (%)",
        "Median replicate NRMSE B (%)", "Median cross-setting Pearson r (%)",
        "Median cross-setting SAM (degrees)",
    ]
    rows = []
    keys = ["Setting A", "Setting B", "Preprocessing"]
    for (a, b, method), frame in samples.groupby(keys, sort=False):
        errors = frame.loc[frame["Aligned minimum"].notna(), "Reason"]
        status = ""
        if method != "Raw Spectra" and not errors.empty and errors.ne("").all():
            status = "; ".join(errors.unique())
        ratios = frame[RATIO_COLUMN].dropna()
        replicate_r = frame[REPLICATE_R_COLUMN].dropna()
        medians = {}
        for column in metrics:
            values = frame[column].dropna()
            medians[column] = values.median() if not values.empty else None
        first = frame.iloc[0]
        rows.append({
            "Setting A": a, "Setting B": b, "Preprocessing": method,
            MEDIAN_RATIO_COLUMN: ratios.median() if len(ratios) else None,
            REPLICATE_R_COLUMN: replicate_r.median() if len(replicate_r) else None,
            **medians,
            "SG window": first["SG window"], "SG polynomial order": first["SG polynomial order"],
            "Samples": len(ratios),
            "Cross-setting pairs": int(frame["Cross-setting pairs"].sum()), "Status": status,
        })
    columns = [*keys, MEDIAN_RATIO_COLUMN, REPLICATE_R_COLUMN, *metrics, "SG window",
               "SG polynomial order", "Samples", "Cross-setting pairs", "Status"]
    return pd.DataFrame(rows, columns=columns).astype(
        {"SG window": "Int64", "SG polynomial order": "Int64"}
    )


def sample_method_matrix(samples: pd.DataFrame, metric: str) -> pd.DataFrame:
    """Samples × methods for one metric of a single setting pair, with a Median row.

    The cross ÷ replicate ratio is paired with each method's replicate Pearson r, because a
    low ratio only means agreement while repeat scans still agree.
    """
    paired = metric == RATIO_COLUMN
    values = [metric, REPLICATE_R_COLUMN] if paired else [metric]
    methods = list(dict.fromkeys(samples["Preprocessing"]))
    wide = samples.pivot(index="Sample ID", columns="Preprocessing", values=values)
    wide = wide.reindex(list(dict.fromkeys(samples["Sample ID"]))).astype(float)
    columns = {}
    for method in methods:
        columns[method] = wide[metric, method]
        if paired:
            columns[f"{method} {REPLICATE_R_SHORT}"] = wide[REPLICATE_R_COLUMN, method]
    frame = pd.DataFrame(columns)
    frame.loc["Median"] = frame.median()
    return frame.rename_axis("Sample ID").reset_index()


def _extreme(metrics, key, function, multiplier=1.):
    values = [m[key] * multiplier for m in metrics if m is not None]
    return function(values) if values else None


def preview_spectra(batch, sample, method="Raw Spectra", window=11, polyorder=2):
    """Visual-only transforms; MSC reference uses all aligned scans, not visible subset."""
    axis, spectra = batch.aligned[sample]
    return _display_transform(axis, list(spectra), spectra, method, window, polyorder)


def _display_transform(axis, names, spectra, method, window, polyorder):
    # Match the modeling convention: high-to-low wavenumber, derivative per point.
    axis = axis[::-1]
    matrix = np.stack([spectra[name][::-1] for name in names])
    if method != "Raw Spectra":
        if method not in ("SNV", "MSC"):
            order = 2 if method.startswith("2nd Deriv") else 1
            if method == "SG Smoothing":
                order = 0
            if not (window >= 3 and window % 2 and order <= polyorder < window
                    and window <= matrix.shape[1]):
                raise ValueError("Use an odd SG window within the spectrum and valid polynomial.")
        _, matrix = fit_transform_preprocessor(
            method, matrix, {"sg_window": window, "sg_polyorder": polyorder}
        )
    if not np.isfinite(matrix).all():
        raise ValueError("Preprocessing produced non-finite values.")
    return axis, dict(zip(names, matrix))


def recommended_reviews(tables, existing):
    """Explicit batch action. Preserve all existing user decisions; do not guess."""
    result = dict(existing)
    timestamp = datetime.now(timezone.utc).isoformat()
    for row in tables["File QC"].to_dict("records"):
        name = row["File Name"]
        recommendation = row["Recommended decision"]
        if name not in result and recommendation in {"Keep", "Rescan required"}:
            result[name] = {
                "decision": recommendation, "reason": row["Recommendation reason"],
                "timestamp": timestamp, "source": "Applied recommendation",
            }
    return result


def _check_weight_sources(batch, names):
    if file_inventory(batch.directory, batch.laboratory) != batch.inventory:
        raise ValueError("Spectra changed since QC; rerun before using scan weights.")
    expected = {name: batch.content_hashes[name] for name in names}
    if source_hashes(batch.directory, names, digest_file) != expected:
        raise ValueError("Source content changed since QC; rerun before using scan weights.")


def _native_groups(batch, mode):
    if mode not in batch.quick_groups:
        names = [s.filename for scans in batch.groups.values() for s in scans]
        weights = {}
        if mode == SAMPLE_AVERAGE:
            _check_weight_sources(batch, names)
            weights = read_scan_weights(batch.directory, names)
            _check_weight_sources(batch, names)
        results = {}
        for sample, scans in batch.groups.items():
            expected = batch.expected_for(sample)
            issues = group_issues(scans, expected)
            problems = [f"{k}: {v}" for k, v in issues.items() if v]
            if expected is not None and len(scans) != expected:
                problems.append(f"Found {len(scans)} scans; {expected} planned")
            if len(scans) < 2:
                problems.append("At least two distinct scans are required for repeatability")
            results[sample] = score_group(
                scans, batch.raw, mode, weights=weights, read_errors=batch.raw_errors,
                identity_error="; ".join(problems),
            )
        batch.quick_groups[mode] = results
    return batch.quick_groups[mode]


def _method_comparison(batch, sample, criteria, threshold, quick):
    scans = batch.groups[sample]
    expected = batch.expected_for(sample)
    row = compare_strategies(scans, batch.pair_data[sample][0], threshold, expected)
    row.update({"Reference mode": criteria.reference_mode,
                "USDA algorithm": criteria.usda_algorithm, "USDA reason": ""})
    if quick is not None:
        status, passed, required, minimum = quick_outcome(
            quick, (s.filename for s in scans), criteria.reference_mode, threshold, expected,
        )
        pearson = row["All-pairwise Pearson status"]
        agreement = "Not comparable" if "Incomplete" in (status, pearson) else (
            "Agree" if status == pearson else "Disagree"
        )
        reasons = [quick.reason, *(f"{name}: {message}" for name, message in quick.errors.items())]
        row.update({"Reference file": quick.reference, "USDA-style status": status,
                    "USDA-style pairs passed": passed, "USDA-style expected pairs": required,
                    "USDA-style min similarity (%)": minimum, "Method agreement": agreement,
                    "USDA reason": "; ".join(dict.fromkeys(r for r in reasons if r))})
    return row


def _advanced_metrics(batch, sample, quick, mode):
    if quick.reference_spectrum is None or sample not in batch.aligned:
        return {}
    if mode == REPLICATE_1:
        return {b.filename if a.filename == quick.reference else a.filename: m
                for a, b, m, _ in batch.pair_data[sample][0]
                if quick.reference in (a.filename, b.filename)}
    axis, aligned = batch.aligned[sample]
    values, native_axis = quick.reference_spectrum
    mask = (axis >= native_axis.min()) & (axis <= native_axis.max())
    if mask.sum() < 2:
        return {}
    axis = axis[mask]
    try:
        mean = resample_spectrum(values, native_axis, axis)
    except ValueError:
        return {}
    result = {}
    for name, scan in aligned.items():
        try:
            result[name] = pair_metrics(scan[mask], mean, axis, exclude_co2=batch.exclude_co2,
                                         regions=batch.regions)
        except ValueError:
            result[name] = None
    return result


def _native_scan_rows(batch, sample, quick, criteria):
    mode = criteria.reference_mode
    advanced = _advanced_metrics(batch, sample, quick, mode) if criteria.advanced else {}
    sources = [source for _, source in quick.weights.values()]
    if mode == REPLICATE_1 or not sources:
        weighting = "Not applicable"
    elif all(s.endswith("default 1") for s in sources):
        weighting = "Equal weights (default 1)"
    else:
        recorded = sorted({s for s in sources if not s.endswith("default 1")})
        weighting = " / ".join(recorded)
        if any(s.endswith("default 1") for s in sources):
            weighting += " with default 1"
    rows = {}
    for scan in batch.groups[sample]:
        name = scan.filename
        score = quick.scores.get(name)
        if score is not None and not np.isfinite(score):
            score = None
        self_score = mode == REPLICATE_1 and name == quick.reference
        reason = quick.errors.get(name) or quick.reason
        if score is None:
            status = "Incomplete"
        else:
            status = "Pass" if score >= criteria.similarity else "Fail"
        gate, reasons = "Not enabled", []
        diagnostic = advanced.get(name)
        if criteria.advanced:
            if self_score:
                gate = "Not required"
            else:
                gate, reasons = classify_advanced(diagnostic, criteria)
                if gate == "Invalid" and name in batch.errors:
                    reasons.append(batch.errors[name])
        weight, source = quick.weights.get(name, (None, ""))
        rows[name] = {
            "Sample ID": sample, "File Name": name,
            "Replicate ID": scan.replicate if scan.replicate > 0 else None,
            "Reference mode": mode, "Reference file": quick.reference,
            "USDA algorithm": criteria.usda_algorithm, "Self comparison": self_score,
            "Required comparison": not self_score, "USDA score (%)": score, "Score status": status,
            "Threshold (%)": criteria.similarity,
            "Points": quick.points if score is not None else 0,
            "Used minimum": quick.lower if score is not None else None,
            "Used maximum": quick.upper if score is not None else None, "Weight": weight,
            "Weight source": source, "Weighting": weighting, "Advanced status": gate,
            "Advanced NRMSE (%)": diagnostic["nrmse"] if diagnostic else None,
            "Advanced regional RMSE (AU)": "; ".join(
                f"{low:g}–{high:g}: {value:.10g}"
                for (low, high), value in (diagnostic or {}).get("regional", {}).items()
                if (low, high) in criteria.regional_limits and value is not None),
            "Advanced reason": "; ".join(reasons), "Reason": reason or "",
        }
    return rows


def _quick_policy(dual, rows):
    pure = dual["USDA-style status"]
    passed = dual["USDA-style pairs passed"]
    required = dual["USDA-style expected pairs"]
    gates = {r["Advanced status"] for r in rows.values() if r["Required comparison"]}
    gate = next((s for s in ("Invalid", "Fail", "Review", "Pass") if s in gates), "Not enabled")
    if pure == "Incomplete" or gate == "Invalid":
        status, decision = "Incomplete", "Pending review"
        reason = dual["USDA reason"] or "Required score or advanced diagnostic unavailable"
    elif pure == "Not pass" or gate in ("Fail", "Review"):
        status, decision = "Fail", "Rescan required"
        failing = [name for name, row in rows.items() if row["Score status"] == "Fail"
                   or row["Advanced status"] in ("Fail", "Review")]
        reason = "Rescan entire sample; failed comparison: " + ", ".join(failing)
    else:
        status, decision, reason = "Pass", "Keep", "All required comparisons pass"
    return (status, passed, required, dict.fromkeys(rows, decision), reason), gate


def evaluate_batch(batch, criteria, decisions=None):
    """Reclassify cached pair metrics and include the full set of report tables."""
    review = evaluate_review(batch, criteria, decisions)
    return complete_batch_tables(review, batch_comparison_tables(batch, criteria, review))


def evaluate_review(batch, criteria, decisions=None):
    """Evaluate scan and sample decisions from the prepared batch evidence."""
    decisions = decisions or {}
    samples, pairs, regional, files, rescans, comparison = [], [], [], [], [], []
    quick_rows = []
    native = criteria.usda_algorithm == QUICK_COMPARE_VERSION
    quick_groups = _native_groups(batch, criteria.reference_mode) if native else {}
    active_quick = native and criteria.comparison_method == "USDA-style"
    for sample, scans in batch.groups.items():
        entries, group_error = batch.pair_data[sample]
        expected = batch.expected_for(sample)
        edges, pair_rows = [], []
        for a, b, m, error in entries:
            status, reasons = classify_pair(m, criteria)
            if error:
                reasons = reasons + [error]
            edges.append((a.filename, b.filename, status))
            row = {
                "Sample ID": sample, "Batch": batch.batch_label,
                "Replicate A": a.replicate if a.replicate > 0 else None,
                "Replicate B": b.replicate if b.replicate > 0 else None,
                "File A": a.filename, "File B": b.filename,
                "Similarity (%)": m["r"] * 100 if m else None,
                "Pearson r (%)": m["r"] * 100 if m else None,
                "Reference comparison": a.replicate == 1 or b.replicate == 1,
                "RMSE (AU)": m["rmse"] if m else None,
                "NRMSE (%)": m["nrmse"] if m else None,
                "SAM (degrees)": m["sam"] if m else None,
                "Mean difference (AU)": m["mean_difference"] if m else None,
                "Points": m["points"] if m else None,
                "Pair QC": status, "Reason": "; ".join(reasons),
            }
            if sample in batch.aligned:
                axis, _ = batch.aligned[sample]
                row.update({
                    "Aligned minimum": float(axis.min()),
                    "Aligned maximum": float(axis.max()),
                    "Aligned spacing": float(np.median(np.diff(axis))),
                })
            pair_rows.append(row)
            for low, high in batch.regions:
                value = m["regional"].get((low, high)) if m else None
                limits = criteria.regional_limits.get((low, high))
                warning = ""
                if value is None:
                    warning = "Not evaluated"
                elif limits and value > limits[0]:
                    warning = "Above configured limit"
                regional.append({
                    "Sample ID": sample, "File A": a.filename, "File B": b.filename,
                    "Lower": low, "Upper": high, "RMSE (AU)": value,
                    "Actual minimum": m["regional_info"][(low, high)][0] if m else None,
                    "Actual maximum": m["regional_info"][(low, high)][1] if m else None,
                    "Points": m["regional_info"][(low, high)][2] if m else None,
                    "Pass limit (AU)": limits[0] if limits else None,
                    "Fail limit (AU)": limits[1] if limits else None,
                    "Warning": warning,
                })
        pairs.extend(pair_rows)
        d = diagnose(scans, edges, expected)
        quick = quick_groups.get(sample)
        dual = _method_comparison(batch, sample, criteria, criteria.similarity, quick)
        native_rows = _native_scan_rows(batch, sample, quick, criteria) if native else {}
        quick_rows.extend(native_rows.values())
        gate = "Not enabled"
        if native:
            quick_decision, gate = _quick_policy(dual, native_rows)
        if active_quick:
            active, passed, required, recommendations, policy_reason = quick_decision
        else:
            active, passed, required, recommendations, policy_reason = policy_decisions(
                scans, entries, edges, criteria, expected
            )
            if any(scan.filename in batch.errors for scan in scans):
                active = "Incomplete"
                recommendations = dict.fromkeys(recommendations, "Pending review")
                policy_reason = "Resolve invalid spectral input"
        comparison.append({"Sample ID": sample, **dual, "Active all-pair QC": d["status"]})
        metrics = [m for _, _, m, _ in entries]
        if active_quick:
            reasons = [r for r in [dual["USDA reason"], policy_reason] if r]
        else:
            reasons = [row["Reason"] for row in pair_rows if row["Reason"]]
            if group_error:
                reasons.append(group_error)
        issues = group_issues(scans, expected)
        reasons += [f"{key}: {value}" for key, value in issues.items() if value]
        if expected is not None and len(scans) != expected:
            reasons.append(f"Found {len(scans)} scans; {expected} planned")
        if len(scans) < 2:
            reasons.append("At least two distinct scans are required to evaluate repeatability")
        counts = Counter(s.replicate for s in scans)
        unresolved = set(issues.get("unknown replicate ID", ()))
        identified = {s.filename for s in scans if
                      (s.replicate > 0 and counts[s.replicate] == 1)
                      or (s.replicate == 0 and s.filename not in unresolved)}
        comparable = {
            scan.filename for a, b, metrics, _ in entries
            if metrics is not None and a.filename in identified and b.filename in identified
            for scan in (a, b)
        }
        scored = {name for name, row in native_rows.items() if row["USDA score (%)"] is not None}
        samples.append({
            "Sample ID": sample, "Batch": batch.batch_label,
            "Replicates": len(scans),
            "Comparable scans": len(comparable | scored),
            "All-pairwise comparable scans": len(comparable), "USDA scored scans": len(scored),
            "Expected replicates": expected,
            "Plan completeness": plan_completeness(scans, expected),
            "Min similarity (%)": _extreme(metrics, "r", min, 100),
            "Max NRMSE (%)": _extreme(metrics, "nrmse", max),
            "Max RMSE (AU)": _extreme(metrics, "rmse", max),
            "Max SAM (degrees)": _extreme(metrics, "sam", max),
            "Pairs passed": passed, "Expected pairs": required,
            "Sample QC": active, "All-pair diagnostic": d["status"],
            "Acceptance": {"Pass": "Consistent", "Fail": "Inconsistent",
                           "Review": "Review", "Incomplete": "Incomplete"}[active],
            "Active comparison method": criteria.comparison_method,
            "Decision strategy": criteria.decision_strategy,
            "USDA-style status": dual["USDA-style status"],
            "Reference mode": criteria.reference_mode, "Reference file": dual["Reference file"],
            "USDA min score (%)": dual["USDA-style min similarity (%)"],
            "Weighting": next((r["Weighting"] for r in native_rows.values()), "Not applicable"),
            "Advanced status": gate,
            "All-pairwise Pearson status": dual["All-pairwise Pearson status"],
            "Method agreement": dual["Method agreement"],
            "Suspected Replicate": d["suspected_replicate"],
            "Suspected File": d["suspected_file"] or "",
            "Review Candidate Files": "; ".join(d["review_candidates"]),
            "Diagnosis Reason": "; ".join(dict.fromkeys(reasons)),
            "Recommended Action": policy_reason,
        })
        for scan in scans:
            name = scan.filename
            related = [row for row in pair_rows if name in (row["File A"], row["File B"])]
            detail = "Invalid" if name in batch.errors else d["files"][name]
            diag = {
                "Consistent": "Consistent", "Mutually consistent": "Consistent",
                "Suspected": "Suspected", "Invalid": "Invalid",
            }.get(detail, "Needs review")
            recommendation = {
                "Consistent": "Keep", "Suspected": "Rescan required",
            }.get(diag, "Pending review")
            explanation = {
                "Consistent": "All pairs pass" if d["status"] == "Pass"
                else "Member of the unique passing pair",
                "Suspected": "Outside the unique passing pair; rescan recommended, not proven bad",
                "Invalid": "Input invalid; investigate before deciding",
                "Needs review": "No unambiguous retention decision",
            }[diag]
            recommendation = recommendations[name]
            score_row = native_rows.get(name, {})
            if active_quick:
                status = score_row["Score status"]
                detail = score_row["Reason"] or f"Quick Compare: {status}"
                if name in batch.raw_errors or (status == "Incomplete" and name in quick.errors):
                    diag = "Invalid"
                elif status == "Pass" and score_row["Advanced status"] in (
                    "Pass", "Not required", "Not enabled",
                ):
                    diag = "Consistent"
                else:
                    diag = "Needs review"
            if criteria.decision_strategy != "Conservative screening":
                explanation = policy_reason
            elif recommendation == "Pending review":
                explanation = policy_reason
            manual = decisions.get(name, {})
            action = manual.get("decision", "Pending review")
            identity_issue = ""
            rep_id = scan.replicate if scan.replicate > 0 else None
            if scan.replicate == 0:
                identity_issue = "Unknown replicate ID"
                if name not in unresolved:
                    identity_issue += " (scan identified by well)"
            elif scan.replicate < 0:
                identity_issue = "Invalid replicate ID"
            elif counts[scan.replicate] > 1:
                identity_issue = f"Duplicate replicate ID {scan.replicate}"
            elif expected is not None and scan.replicate > expected:
                identity_issue = f"Replicate ID exceeds the planned count of {expected}"
            file_row = {
                "Sample ID": sample, "Batch": batch.batch_label,
                "Replicate ID": rep_id, "Well": scan.well, "File Name": name,
                "Identity issue": identity_issue,
                "Reference mode": criteria.reference_mode, "Reference file": dual["Reference file"],
                "USDA score (%)": score_row.get("USDA score (%)"),
                "Score status": score_row.get("Score status", ""),
                "USDA reason": score_row.get("Reason", ""),
                "Threshold (%)": criteria.similarity, "USDA algorithm": criteria.usda_algorithm,
                "Advanced status": score_row.get("Advanced status", "Not enabled"),
                "File Diagnosis": diag, "Diagnosis detail": detail,
                "Recommended decision": recommendation, "Recommendation reason": explanation,
                "Read Error": (batch.read_errors or {}).get(name, ""),
                "Diagnostic error": batch.errors.get(name, ""),
                "Input validation error": (batch.raw_errors if active_quick else batch.errors)
                .get(name, "")
                if name not in (batch.read_errors or {}) else "",
                "Pass pairs": sum(row["Pair QC"] == "Pass" for row in related),
                "Review pairs": sum(row["Pair QC"] == "Review" for row in related),
                "Fail pairs": sum(row["Pair QC"] == "Fail" for row in related),
                "Invalid pairs": sum(row["Pair QC"] == "Invalid" for row in related),
                "Min similarity (%)": min(
                    (row["Similarity (%)"] for row in related
                     if row["Similarity (%)"] is not None), default=None,
                ),
                "Max NRMSE (%)": max(
                    (row["NRMSE (%)"] for row in related
                     if row["NRMSE (%)"] is not None), default=None,
                ),
                "Related non-passing files": "; ".join(
                    row["File B"] if row["File A"] == name else row["File A"]
                    for row in related if row["Pair QC"] != "Pass"
                ),
                "Reason": "; ".join(row["Reason"] for row in related if row["Reason"]),
                "Manual decision": action, "Manual reason": manual.get("reason", ""),
                "Review timestamp": manual.get("timestamp", ""),
                "Decision source": decision_source(manual),
                "Recommended Action": recommendation,
            }
            if name in batch.raw:
                values, axis = batch.raw[name]
                file_row.update({
                    "Native points": len(values), "Native minimum": float(axis.min()),
                    "Native maximum": float(axis.max()),
                })
            files.append(file_row)
            if action == "Rescan required":
                rescans.append({
                    "Sample ID": sample, "File Name": name, "Replicate ID": rep_id,
                    "Type": "Confirmed rescan", "Reason": manual.get("reason", ""),
                })
            if recommendation == "Rescan required" or diag == "Invalid":
                rescans.append({
                    "Sample ID": sample, "File Name": name, "Replicate ID": rep_id,
                    "Type": "Suggested inspection or rescan", "Reason": explanation,
                })
        if active == "Fail" or (active == "Review" and not passed):
            rescans.append({
                "Sample ID": sample, "File Name": "", "Replicate ID": None,
                "Type": "Whole sample review or rescan", "Reason": policy_reason,
            })
        if (criteria.decision_strategy == "Conservative screening"
                and expected == 3 and d["status"] == "Review" and d["passed"] == 2):
            rescans.append({
                "Sample ID": sample, "File Name": "; ".join(d["review_candidates"]),
                "Replicate ID": None, "Type": "Inspect file pair", "Reason": d["action"],
            })
        for missing in d["missing"]:
            rescans.append({
                "Sample ID": sample, "File Name": "", "Replicate ID": missing,
                "Type": "Missing replicate", "Reason": "Expected ID not found",
            })
    for name in batch.unmatched:
        manual = decisions.get(name, {})
        files.append({
            "Sample ID": "", "Batch": batch.batch_label, "File Name": name,
            "File Diagnosis": "Unmatched", "Diagnosis detail": "Filename not matched",
            "Recommended decision": "Pending review",
            "Recommendation reason": "Correct filename grouping",
            "Read Error": (batch.read_errors or {}).get(name, ""),
            "Input validation error": batch.errors.get(name, "")
            if name not in (batch.read_errors or {}) else "",
            "Recommended Action": "Correct filename grouping",
            "Manual decision": manual.get("decision", "Pending review"),
            "Manual reason": manual.get("reason", ""),
            "Review timestamp": manual.get("timestamp", ""),
            "Decision source": decision_source(manual),
        })
    sample_frame = pd.DataFrame(samples)
    if not sample_frame.empty:
        sample_frame["Expected replicates"] = sample_frame["Expected replicates"].astype("Int64")
    comparison_frame = pd.DataFrame(comparison, columns=[
        "Sample ID", "Reference mode", "Reference file", "USDA algorithm", "USDA reason",
        "USDA-style status", "USDA-style pairs passed",
        "USDA-style expected pairs", "USDA-style min similarity (%)",
        "All-pairwise Pearson status", "All-pairwise Pearson pairs passed",
        "All-pairwise expected pairs", "All-pairwise Pearson min similarity (%)",
        "Method agreement", "Replicate 1 suspected (Pearson)", "Active all-pair QC",
    ])
    pair_frame = pd.DataFrame(pairs)
    file_frame = pd.DataFrame(files)
    agreed_columns = [
        "Sample ID", "Replicate ID", "Well", "File Name", "Diagnosis detail",
        "Recommended decision", "Recommendation reason", "Manual decision", "Decision source",
    ]
    agreed = file_frame.loc[file_frame["Recommended decision"] == "Keep"].reindex(
        columns=agreed_columns
    )
    review = file_frame.reindex(columns=[
        "Sample ID", "Replicate ID", "File Name", "File Diagnosis", "Recommended decision",
        "Reference mode", "Reference file", "USDA score (%)", "Score status", "Threshold (%)",
        "Manual decision", "Decision source", "Manual reason", "Review timestamp",
    ])
    rescan_frame = pd.DataFrame(
        rescans, columns=["Sample ID", "File Name", "Replicate ID", "Type", "Reason"]
    )
    rescan_frame["Similarity threshold (%)"] = criteria.similarity
    rescan_frame["QC mode"] = "Advanced" if criteria.advanced else "Similarity only"
    rescan_frame["Active comparison method"] = criteria.comparison_method
    rescan_frame["USDA algorithm"] = criteria.usda_algorithm
    rescan_frame["Reference mode"] = criteria.reference_mode
    reference_files = {r["Sample ID"]: r["Reference file"] for r in comparison}
    rescan_frame["Reference file"] = rescan_frame["Sample ID"].map(reference_files)
    scores_by_file = {r["File Name"]: r["USDA score (%)"] for r in quick_rows}
    rescan_frame["USDA score (%)"] = rescan_frame["File Name"].map(scores_by_file)
    rescan_frame["Batch"] = batch.batch_label
    sample_rescans = []
    for sample, scans in batch.groups.items():
        rows = file_frame.loc[file_frame["Sample ID"] == sample]
        suggested = rows["Recommended decision"].eq("Rescan required")
        confirmed = rows["Manual decision"].eq("Rescan required")
        if suggested.any() or confirmed.any():
            sample_rescans.append({
                "Sample ID": sample, "Replicates": len(scans),
                "Suggested rescans": int(suggested.sum()),
                "Confirmed rescans": int(confirmed.sum()),
                "Suggested scope": "Entire sample" if suggested.all() else "Selected files"
                if suggested.any() else "None",
                "Confirmed scope": "Entire sample" if confirmed.all() else "Selected files"
                if confirmed.any() else "None",
                "Decision strategy": criteria.decision_strategy,
                "Active comparison method": criteria.comparison_method,
            })
    sample_rescan_frame = pd.DataFrame(sample_rescans, columns=[
        "Sample ID", "Replicates", "Suggested rescans", "Confirmed rescans",
        "Suggested scope", "Confirmed scope", "Decision strategy", "Active comparison method",
    ])
    statuses = sample_frame.get("Sample QC", pd.Series(dtype=str)).value_counts()
    evaluated = int(sum(statuses.get(key, 0) for key in ("Pass", "Review", "Fail")))
    overview = {
        "Total scans": len(batch.inventory), "Identified samples": len(samples),
        "Unmatched files": len(batch.unmatched),
        "Read errors": len(batch.read_errors or {}),
        "Input validation errors": len(
            set(batch.raw_errors if active_quick else batch.errors) - set(batch.read_errors or {})
        ),
        "Diagnostic input errors": len(set(batch.errors) - set(batch.read_errors or {})),
        "Native input validation errors": len(set(batch.raw_errors) - set(batch.read_errors or {})),
        "Evaluable samples": evaluated,
        "Samples with unknown plan": sum(row["Expected replicates"] is None for row in samples),
        "Consistent": int(statuses.get("Pass", 0)),
        "Inconsistent": int(statuses.get("Fail", 0)),
        "Pending files": int(file_frame["Manual decision"].eq("Pending review").sum()),
        "Effective minimum (cm⁻¹)": batch.effective_lower,
        "Effective maximum (cm⁻¹)": batch.effective_upper,
        **{status: int(statuses.get(status, 0))
           for status in ("Pass", "Review", "Fail", "Incomplete")},
        "Sample pass rate (%)": 100 * statuses.get("Pass", 0) / len(samples)
        if samples and evaluated else None,
        "Evaluable sample pass rate (%)": 100 * statuses.get("Pass", 0) / evaluated
        if evaluated else None,
    }
    setting_targets = batch.instrument_expected or {}
    settings = {
        "Directory": batch.directory, "Batch": batch.batch_label, "Pattern": batch.pattern,
        "Expected replicates": batch.expected, "Lower": batch.lower, "Upper": batch.upper,
        **{f"Expected replicates — {setting}": setting_targets[setting]
           for setting in sorted(setting_targets, key=setting_sort_key)},
        "Sample plans": "Unknown plans use observed scans for pair counts; "
                        "planned completeness stays unknown.",
        "Pass rate denominator": "All identified samples; evaluable rate excludes Incomplete",
        "QC range mode": batch.range_mode,
        "Distinct native ranges": batch.native_range_count,
        "Native envelope minimum (cm⁻¹)": batch.native_envelope_lower,
        "Native envelope maximum (cm⁻¹)": batch.native_envelope_upper,
        "Effective minimum (cm⁻¹)": batch.effective_lower,
        "Effective maximum (cm⁻¹)": batch.effective_upper,
        "Exclude CO2 globally": batch.exclude_co2, "OPUS mode": "native_npt",
        "Regions": str(batch.regions), "Criteria": str(asdict(criteria)),
        "Pearson threshold (%)": criteria.similarity, "Pearson comparison": "strict >",
        "USDA algorithm": criteria.usda_algorithm, "USDA threshold (%)": criteria.similarity,
        "USDA comparison": ">=" if native else "strict >",
        "Reference mode": criteria.reference_mode,
        "Review strategy": criteria.decision_strategy,
        "Active comparison method": criteria.comparison_method,
        "Advanced gates": "NRMSE and regional RMSE; method comparison uses pure scores",
        "NRMSE denominator": "RMS of mean pair spectrum",
        "Threshold provenance": "User settings; NRMSE limits exploratory",
        "Absorbance block": "AB only",
        "Timestamp UTC": datetime.now(timezone.utc).isoformat(),
    }
    tables = {
        "Overview": pd.DataFrame(list(overview.items()), columns=["Metric", "Value"]),
        "Sample QC": sample_frame, "Pairwise QC": pair_frame,
        "Regional QC": pd.DataFrame(regional), "File QC": file_frame,
        "Replicate Diagnosis": file_frame.copy(), "Rescan List": rescan_frame,
        "Agreed Spectra": agreed, "Review decisions": review,
        "Sample Rescan List": sample_rescan_frame,
        "Method Comparison": comparison_frame,
        "USDA Scan Scores": pd.DataFrame(quick_rows, columns=[
            "Sample ID", "File Name", "Replicate ID", "Reference mode", "Reference file",
            "USDA algorithm", "Self comparison", "Required comparison", "USDA score (%)",
            "Score status", "Threshold (%)", "Points", "Used minimum", "Used maximum",
            "Weight", "Weight source", "Weighting", "Advanced status", "Advanced reason", "Reason",
            "Advanced NRMSE (%)", "Advanced regional RMSE (AU)",
        ]),
        "Settings": pd.DataFrame(list(settings.items()), columns=["Field", "Value"]),
    }
    warnings = _metadata_warnings(batch)
    if warnings:
        tables["Spectrum metadata warnings"] = pd.DataFrame(
            warnings, columns=["File Name", "Sample ID", "Warning", "Detail"])
    return tables


DEFAULT_CUTOFFS = (99.3, 99.4, 99.5, 99.6)
MAX_EXTRA_CUTOFFS = 20
SOURCE_COLUMN = "Source"


def parse_cutoffs(text):
    """Read extra similarity cutoffs typed as "98.9, 99.1"; return values and problems."""
    values, problems = [], []
    for item in re.split(r"[,;\s]+", str(text or "").strip()):
        if not item:
            continue
        try:
            value = float(item)
        except ValueError:
            problems.append(f"{item} is not a number")
            continue
        if not 0 < value <= 100:
            problems.append(f"{item} is outside 0–100%")
        elif value not in values:
            values.append(value)
    if len(values) > MAX_EXTRA_CUTOFFS:
        problems.append(f"Only the first {MAX_EXTRA_CUTOFFS} cutoffs are compared")
        values = values[:MAX_EXTRA_CUTOFFS]
    return values, problems


def threshold_sensitivity(batch, criteria, thresholds, quick_groups=None, source=None):
    """Recount sample decisions at trial cutoffs without changing any decision."""
    if quick_groups is None:
        quick_groups = (_native_groups(batch, criteria.reference_mode)
                        if criteria.usda_algorithm == QUICK_COMPARE_VERSION else {})
    sensitivity = []
    for threshold in thresholds:
        rows = [_method_comparison(batch, sample, criteria, threshold, quick_groups.get(sample))
                for sample in batch.groups]
        counts = Counter((r["USDA-style status"], r["All-pairwise Pearson status"]) for r in rows)
        usda_n = sum(c for (u, _), c in counts.items() if u != "Incomplete")
        pearson_n = sum(c for (_, p), c in counts.items() if p != "Incomplete")
        u = sum(c for (u, _), c in counts.items() if u == "Pass")
        a = sum(c for (_, p), c in counts.items() if p == "Pass")
        n = sum(c for statuses, c in counts.items() if "Incomplete" not in statuses)
        agree = counts["Pass", "Pass"] + counts["Not pass", "Not pass"]
        sensitivity.append({
            "Threshold (%)": threshold,
            SOURCE_COLUMN: source or ("Setup cutoff" if threshold == criteria.similarity
                                      else "Default"),
            "Comparable samples": n,
            "Not comparable": len(rows) - n, "USDA evaluable": usda_n,
            "All-pairwise evaluable": pearson_n,
            "USDA-style pass": u, "All-pairwise Pearson pass": a,
            "USDA-style pass rate (%)": 100 * u / usda_n if usda_n else None,
            "All-pairwise pass rate (%)": 100 * a / pearson_n if pearson_n else None,
            "Agreement (%)": 100 * agree / n if n else None,
            "USDA pass / all-pair not pass": counts["Pass", "Not pass"],
            "All-pair pass / USDA not pass": counts["Not pass", "Pass"],
            "Replicate 1 suspected (triplets)": sum(r["Replicate 1 suspected (Pearson)"]
                                                    for r in rows),
        })
    return pd.DataFrame(sensitivity)


def with_extra_cutoffs(batch, criteria, sensitivity, extras):
    """Add trial rows for cutoffs the user typed; existing rows stay unchanged."""
    present = set(sensitivity["Threshold (%)"])
    added = [value for value in extras if value not in present]
    if not added:
        return sensitivity
    rows = threshold_sensitivity(batch, criteria, added, source="Added")
    combined = pd.concat([sensitivity, rows], ignore_index=True)
    return combined.sort_values("Threshold (%)", kind="stable").reset_index(drop=True)


def batch_comparison_tables(batch, criteria, review):
    """Calculate the batch-wide diagnostics independent of manual review decisions."""
    quick_groups = (_native_groups(batch, criteria.reference_mode)
                    if criteria.usda_algorithm == QUICK_COMPARE_VERSION else {})
    sample_frame = review["Sample QC"]
    thresholds = sorted({*DEFAULT_CUTOFFS, criteria.similarity})
    sensitivity = threshold_sensitivity(batch, criteria, thresholds, quick_groups)
    valid = sample_frame.loc[
        sample_frame["Sample QC"] != "Incomplete"
    ] if not sample_frame.empty else sample_frame
    diagnostics = []
    for column in ("Max NRMSE (%)", "Min similarity (%)"):
        values = valid.get(column, pd.Series(dtype=float)).dropna().to_numpy()
        if column == "Min similarity (%)":
            values = 1 - values / 100
        diagnostics.append({
            "Metric": column if column.startswith("Max") else "1 - Min Pearson r",
            "Valid sample groups": len(values),
            "Exploratory MAD threshold": mad_threshold(values),
            "Note": "Diagnostic only; not an acceptance limit",
        })
    tables = {
        "Threshold Sensitivity": sensitivity,
        "Threshold diagnostics": pd.DataFrame(diagnostics),
    }
    # Added only when the batch has the data, so other batches keep the same report.
    if batch.cross_setting:
        tables.update(cross_setting_tables(batch))
        tables["Setting list"] = setting_list(batch)
    return tables


def complete_batch_tables(review, comparison):
    """Restore the original report table order when adding batch diagnostics."""
    tables = dict(review)
    settings = tables.pop("Settings")
    warnings = tables.pop("Spectrum metadata warnings", None)
    tables["Threshold Sensitivity"] = comparison["Threshold Sensitivity"]
    tables["Settings"] = settings
    tables.update(comparison)
    if warnings is not None:
        tables["Spectrum metadata warnings"] = warnings
    return tables


def report_bytes(tables, criteria=None):
    """Excel QC report; with criteria it also explains the metrics in "How to read"."""
    buffer = BytesIO()
    if criteria is not None:
        tables = {**tables, "How to read": guide_table(
            criteria, cross="Cross-setting summary" in tables,
        )}
    with excel_writer(buffer) as writer:
        for name, frame in tables.items():
            if len(frame) > 1_048_575:
                raise ValueError(f"{name} exceeds Excel row capacity; reduce batch size.")
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            sheet.auto_filter.ref = sheet.dimensions
            # Treat filenames/review notes as literal text, never spreadsheet formulas.
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
            if BAND_COLUMN in frame:
                _fill_bands(sheet, frame)
    return buffer.getvalue()


def _fill_bands(sheet, frame):
    from openpyxl.styles import PatternFill

    columns = [frame.columns.get_loc(c) + 1 for c in (RATIO_COLUMN, BAND_COLUMN)]
    for offset, band in enumerate(frame[BAND_COLUMN], start=2):
        if band in BAND_EXCEL_FILLS:
            fill = PatternFill("solid", fgColor=BAND_EXCEL_FILLS[band])
            for column in columns:
                sheet.cell(row=offset, column=column).fill = fill
