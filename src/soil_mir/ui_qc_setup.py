"""Setup widgets and grouping preview for Spectral QC."""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from soil_mir.io.spectra import csv_identities, spectra_source_available
from soil_mir.qc import (
    COMPARISON_METHODS, DECISION_STRATEGIES, REGIONS, Criteria, group_issues,
    match_filename, pattern_has_setting, plan_completeness,
)
from soil_mir.services.local_paths import choose_local_path
from soil_mir.services.qc_manifest import (
    detect_expected, read_mapping, resolve_expected, resolve_groups, scan_setting,
    tag_candidates,
)
from soil_mir.services.spectral_qc import file_inventory, prepare_review_batch
from soil_mir.services.projects import protect_spectra
from soil_mir.setting_tags import setting_sort_key
from soil_mir.ui_navigation import tile_button
from soil_mir.ui_projects import (
    apply_project_default, keep_project_path, known_spectra_folders, project_folder,
    show_output_directory,
)
from soil_mir.ui_qc_source import (
    applied_directory, choose_source, completed_batch, default_qc_output,
    follow_suggested_output, guard_source, invalidate_source, source_mode,
)
from soil_mir.ui_state import (
    browse_button, bulk_selection_buttons, remember_widget, request_section, reset_remembered,
)
from soil_mir.ui_tables import edit_table, show_table

ACCEPTANCE_DEFAULTS = {
    "qc_mode": "USDA-inspired", "qc_similarity": 99.6,
    "qc_nrmse_pass": 2., "qc_nrmse_fail": 5.,
    "qc_strategy": "Routine QC", "qc_method": "USDA-style",
    "qc_reference_mode": "Replicate 1",
}
GROUPING_DEFAULTS = {
    "qc_pattern": "Auto", "qc_custom_syntax": "Field template",
    "qc_filename_template": "{sample}-{well}-{rep}",
    "qc_custom_pattern": r"(?P<sample>.+)_(?P<replicate>[0-9]+)\.[0-9]+",
}
SCORING_DEFAULTS = {
    **ACCEPTANCE_DEFAULTS, "qc_range_mode": "auto", "qc_lower": 600., "qc_upper": 4000.,
    "qc_exclude_co2": False, "qc_region_input": ", ".join(f"{a}-{b}" for a, b in REGIONS),
}


def reset_acceptance_defaults():
    for key, value in ACCEPTANCE_DEFAULTS.items():
        reset_remembered(key, value)
    for key in list(st.session_state):
        if key.startswith(("rc6_value_qc_reg_", "_rc6_value_qc_reg_")):
            del st.session_state[key]


def count_advanced_changes(state):
    grouping = GROUPING_DEFAULTS.copy()
    scoring = SCORING_DEFAULTS.copy()
    if state.get("rc6_qc_mapping") is not None and "qc_mapping_sheet_default" in state:
        grouping["qc_mapping_sheet"] = state.qc_mapping_sheet_default
    if "qc_source_lab_default" in state:
        grouping["qc_source_lab"] = state.qc_source_lab_default
    prefix = "rc6_value_"
    for key in state:
        for kind, default, rules in (
            ("qc_reg_on_", False, scoring), ("qc_reg_p_", .01, scoring),
            ("qc_reg_f_", .03, scoring), ("qc_setting_tag_", True, grouping),
        ):
            if key.startswith(prefix + kind):
                rules[key.removeprefix(prefix)] = default
                break
    grouping_changes = sum(state.get(prefix + key, value) != value
                           for key, value in grouping.items())
    grouping_changes += bool(state.get("rc6_qc_mapping")) + bool(state.get("qc_sample_overrides"))
    scoring_changes = sum(state.get(prefix + key, value) != value
                          for key, value in scoring.items())
    return grouping_changes, scoring_changes


def remember_mapping(key):
    upload = st.session_state.get(key)
    if upload is not None:
        st.session_state.rc6_qc_mapping = (upload.name, upload.getvalue())


def setting_tag_choices(tags: dict[str, int], pattern: str) -> tuple[str, ...]:
    """Show setting tags found in file names; return the tags the user unticked."""
    if not tags:
        return ()
    st.markdown("**Setting tags found in file names**")
    if pattern_has_setting(pattern):
        st.caption("Tags from the custom filename rule: " + "; ".join(
            f"{tag} ({count} {'file' if count == 1 else 'files'})"
            for tag, count in sorted(tags.items(), key=lambda item: item[0].casefold())))
        return ()
    st.caption("Keep a tag ticked if it marks a measurement setting (for example, noCO2 in "
               "NSDA-1030-noCO2_1.sp). Untick it if it belongs to the sample name.")
    disabled = []
    with st.container(key="qc_setting_tags"):
        bulk_selection_buttons("qc_setting_tags", [f"qc_setting_tag_{tag}" for tag in tags])
        columns = st.columns(min(len(tags), 4))
        ordered = sorted(tags.items(), key=lambda item: item[0].casefold())
        for index, (tag, count) in enumerate(ordered):
            ticked = remember_widget(
                columns[index % len(columns)], "checkbox",
                f"{tag} ({count} {'file' if count == 1 else 'files'})",
                key=f"qc_setting_tag_{tag}", value=True,
            )
            if not ticked:
                disabled.append(tag)
    return tuple(disabled)


def qc_output_default(state, directory, *, reset=False):
    project = project_folder("qc")
    suggested = project or default_qc_output(directory)
    if project and state.get("rc6_value_qc_output") == state.get("rc7_qc_output_suggested"):
        if "project_default_qc_output" not in state:
            reset_remembered("qc_output", "")
    apply_project_default("qc_output", "qc", chosen=reset and bool(project))
    if not project:
        if reset:
            reset_remembered("qc_output", "")
            state.pop("project_default_qc_output", None)
        follow_suggested_output(state, suggested)
    return suggested


def render_setup():
    # An invalid draft must not leave a previously valid setup masquerading as current.
    st.session_state.pop("rc6_qc_setup", None)

    state = st.session_state
    a, b = st.columns(2)
    mode = source_mode(state)
    project = project_folder("qc")
    linked_label = "Use Modeling spectra" if project else "Use current project spectra"
    tile_button(a, linked_label, "link", key="rc7_qc_linked",
                selected=mode == "linked", on_click=choose_source, args=(state, "linked"))
    tile_button(b, "Independent", "folder_open", key="rc7_qc_independent",
                selected=mode == "independent", on_click=choose_source, args=(state, "independent"))
    if mode == "linked":
        directory = applied_directory(state)
        st.text_input("Spectra source (linked)", value=directory, disabled=True)
        if not spectra_source_available(directory):
            invalidate_source(state, "The linked Modeling spectra source is unavailable.")
            st.warning(
                "Check the source again in Modeling → Data or choose an independent source."
            )
            st.stop()
    else:
        a, b = st.columns([5, 1], vertical_alignment="bottom")
        if b.button("Browse", key="qc_browse", wrap=True):
            try:
                chosen = choose_local_path("spectra", prompt="Choose a spectra folder or CSV/.dpt file")
                if chosen:
                    reset_remembered("qc_dir", str(chosen))
                    state.rc7_qc_source_mode = "independent"
            except RuntimeError as exc:
                st.warning(str(exc))
        directory = remember_widget(a, "text_input",
                                    "Spectra folder or CSV/.dpt file",
                                    key="qc_dir", help="Use CSV long tables, QC-style wide tables "
                                    "(one row or column per scan), or two-column CSV or .dpt "
                                    "files with or without a header.")
        if directory.strip():
            state.rc7_qc_source_mode = "independent"
    source_summary = st.empty()
    if directory.strip():
        st.code(directory.strip(), language=None, wrap_lines=True)
        chosen_path = Path(directory.strip()).expanduser()
        label = "Selected file" if chosen_path.is_file() else "Selected folder"
        source_label = f"{label} · {chosen_path.name or chosen_path.anchor}"
        source_summary.caption(source_label)
    stale = guard_source(state, directory)
    if stale:
        st.warning(f"{stale} Run QC again before reviewing, exporting or freezing.")
    text_col, browse_col, reset_col = st.columns([4.5, 1, 2], vertical_alignment="bottom")
    selected = browse_button(browse_col, key="qc_browse_output", kind="directory",
                             prompt="Choose the QC output directory")
    if selected is not None:
        reset_remembered("qc_output", str(selected))
        keep_project_path("qc_output")
    suggested = qc_output_default(state, directory.strip())
    if reset_col.button("Use suggested folder", key="qc_default_output",
                        disabled=not suggested, help=suggested or None, wrap=True):
        qc_output_default(state, directory.strip(), reset=True)
    help_text = (
        "QC reports and calibration manifests go to the project folder. "
        "You can choose another folder." if project else
        "Where QC reports and calibration manifests are saved. It follows the spectra "
        "source until you choose or type another folder."
    )
    output = remember_widget(
        text_col, "text_input", "QC output directory", key="qc_output",
        on_change=lambda: keep_project_path("qc_output"),
        help=help_text,
    ).strip()
    show_output_directory(output, "QC reports and snapshots", directory, *known_spectra_folders())
    batch_label = remember_widget(st, "text_input", "Lab / instrument / batch label (optional)",
                                  key="qc_batch_label")
    grouping = st.container()
    grouping_changes, scoring_changes = count_advanced_changes(state)
    grouping_label = "File grouping" + (f" ({grouping_changes} changed)" if grouping_changes else "")
    scoring_label = "Scoring rules" + (f" ({scoring_changes} changed)" if scoring_changes else "")
    file_grouping = st.expander(grouping_label, key="qc_file_grouping")
    scoring_rules = st.expander(scoring_label, key="qc_advanced_settings")
    if not directory.strip():
        grouping.info("Choose a spectra folder or CSV/.dpt file to preview sample grouping.")
    with file_grouping:
        mapping = None
        with st.container():
            st.markdown("**Identity mapping (CSV / Excel)**")
            epoch = st.session_state.get("qc_mapping_epoch", 0)
            upload_key = f"qc_mapping_upload_{epoch}"
            st.file_uploader("Identity mapping table", type=["csv", "xlsx"], key=upload_key,
                             on_change=remember_mapping, args=(upload_key,))
            saved_mapping = st.session_state.get("rc6_qc_mapping")
            if saved_mapping is not None:
                st.caption(f"Selected mapping: {saved_mapping[0]}")
                if st.button("Remove identity mapping"):
                    state.pop("rc6_qc_mapping", None)
                    state.qc_mapping_epoch = epoch + 1
                    st.rerun()
                try:
                    excel = saved_mapping[0].lower().endswith(".xlsx")
                    sheet = 0
                    if excel:
                        with pd.ExcelFile(io.BytesIO(saved_mapping[1])) as book:
                            sheet = remember_widget(
                                st, "selectbox", "Mapping worksheet",
                                key="qc_mapping_sheet", options=book.sheet_names,
                            )
                            state.qc_mapping_sheet_default = book.sheet_names[0]
                    mapping = read_mapping(
                        io.BytesIO(saved_mapping[1]), excel=excel, sheet_name=sheet,
                    )
                except Exception as exc:
                    st.error(f"Invalid mapping: {exc}")
                    st.stop()
        pattern = remember_widget(st, "selectbox", "Filename pattern", key="qc_pattern",
                                  options=["Auto", "Sample_Replicate", "Custom"])
        if pattern == "Custom":
            if ("rc6_value_qc_custom_pattern" in state
                    and "rc6_value_qc_custom_syntax" not in state):
                reset_remembered("qc_custom_syntax", "Advanced regular expression")
            syntax = remember_widget(st, "radio", "Custom rule", key="qc_custom_syntax",
                                     options=["Field template", "Advanced regular expression"])
            if syntax == "Field template":
                pattern = remember_widget(
                    st, "text_input", "Filename template", key="qc_filename_template",
                    value="{sample}-{well}-{rep}",
                    help="Examples: {sample}-{well}-{rep}, {sample}XS{rep} or "
                         "{sample}-{setting}_{rep}. {setting} is optional and marks a setting tag "
                         "such as noCO2; files without the tag still match. "
                         "Numeric OPUS, .csv, .dpt and .sp extensions are ignored.",
                )
            else:
                pattern = remember_widget(
                    st, "text_input", "Regular expression with sample and replicate named groups",
                    key="qc_custom_pattern", value=r"(?P<sample>.+)_(?P<replicate>[0-9]+)\.[0-9]+",
                    help="An optional group such as (?P<setting>[A-Za-z][A-Za-z0-9]*)? "
                         "identifies a setting tag such as noCO2.",
                )
    with scoring_rules:
        range_mode = remember_widget(
            st, "radio", "Pearson and diagnostic spectral range", key="qc_range_mode",
            options=["auto", "manual"],
            format_func=lambda mode: (
                "Automatic — use the common measured range"
                if mode == "auto" else "Manual — require complete measured coverage"
            ),
        )
        if range_mode == "manual":
            a, b = st.columns(2)
            lower = remember_widget(a, "number_input", "Diagnostic minimum (cm⁻¹)",
                                    key="qc_lower", value=600., format="%.4f")
            upper = remember_widget(b, "number_input", "Diagnostic maximum (cm⁻¹)",
                                    key="qc_upper", value=4000., format="%.4f")
        else:
            lower, upper = None, None
            st.caption("Pearson and regional diagnostics use the shared measured range.")
        exclude_co2 = remember_widget(st, "checkbox",
                                      "Exclude 2300–2400 cm⁻¹ from global pairwise diagnostics",
                                      key="qc_exclude_co2")
        st.caption("USDA-style uses fixed spectral bands and each sample’s "
                   "native reference grid.")
        with st.container():
            st.caption(
                "Regional RMSE identifies where spectra disagree. Set extra limits in Advanced."
            )
            region_input = remember_widget(
                st, "text_input", "Diagnostic regions (lower-upper, comma separated)",
                key="qc_region_input",
                value=", ".join(f"{a}-{b}" for a, b in REGIONS),
            )
        try:
            regions = tuple(tuple(map(float, token.strip().split("-")))
                            for token in region_input.split(",") if token.strip())
            if any(len(region) != 2 or region[0] >= region[1] for region in regions):
                raise ValueError("Use increasing lower-upper bounds.")
        except ValueError as exc:
            st.error(f"Invalid diagnostic regions: {exc}")
            st.stop()

        st.button("Reset acceptance defaults", on_click=reset_acceptance_defaults)
        strategy = remember_widget(st, "selectbox", "Decision strategy", key="qc_strategy",
                                   options=DECISION_STRATEGIES)
        if strategy == "Routine QC":
            comparison_method = remember_widget(
                st, "radio", "Active comparison method", options=COMPARISON_METHODS,
                key="qc_method", horizontal=True
            )
        else:
            comparison_method = "All-pairwise"
            st.caption("Spectral screening uses all-pairwise comparisons.")
        quick_active = comparison_method == "USDA-style"
        reference_mode = st.session_state.get("rc6_value_qc_reference_mode", "Replicate 1")
        if quick_active:
            reference_mode = remember_widget(
                st, "radio", "Reference spectrum", key="qc_reference_mode",
                options=["Replicate 1", "Sample average"], horizontal=True,
            )
            if reference_mode == "Replicate 1":
                st.caption("Each scan is scored against the unique replicate 1. Its self-score is "
                           "shown separately and excluded from the required comparisons.")
            else:
                st.caption("Each scan is scored against the sample average on the shared measured "
                           "range. The average uses measured scan counts (ASS), with weight 1 for "
                           "missing counts. Results list each member and its weight.")
            st.caption("USDA-style uses 600–4000 cm⁻¹ and excludes 660–680 and 2275–2400 cm⁻¹. "
                       "Each band includes one additional reference point at each end.")
        else:
            st.caption(f"USDA-style scores use {reference_mode} as reference.")
        mode = remember_widget(
            st, "radio", "Acceptance criteria", options=["USDA-inspired", "Advanced"],
            key="qc_mode",
            format_func=lambda value: "Similarity only" if value == "USDA-inspired" else value,
            horizontal=True,
        )
        similarity = remember_widget(
            st, "number_input", "Similarity threshold (%)",
            min_value=0., max_value=99.9999, value=99.6, step=.1, format="%.4f",
            key="qc_similarity",
        )
        st.caption(
            "USDA-style passes at or above the threshold (≥). All-pairwise Pearson passes "
            "strictly above it (>). Decisions use unrounded scores."
        )
        nrmse_pass, nrmse_fail = 2., 5.
        regional_limits = {}
        if mode == "Advanced":
            a, b = st.columns(2)
            nrmse_pass = remember_widget(a, "number_input", "NRMSE pass limit (%)",
                                         value=2., key="qc_nrmse_pass")
            nrmse_fail = remember_widget(b, "number_input", "NRMSE fail limit (%)",
                                         value=5., key="qc_nrmse_fail")
            st.caption("Advanced limits add a separate diagnostic decision. The pure similarity "
                       "result remains visible alongside the active decision.")
            with st.container(key="qc_region_limits"):
                st.markdown("**Regional RMSE thresholds**")
                bulk_selection_buttons(
                    "qc_regions", [f"qc_reg_on_{low}_{high}" for low, high in regions],
                )
                for low, high in regions:
                    region_key = f"{low}_{high}"
                    if remember_widget(st, "checkbox", f"Enforce {low:g}–{high:g} cm⁻¹",
                                       key=f"qc_reg_on_{region_key}"):
                        a, b = st.columns(2)
                        p = remember_widget(a, "number_input", "Pass limit (AU)", value=.01,
                                            key=f"qc_reg_p_{region_key}")
                        f = remember_widget(b, "number_input", "Fail limit (AU)", value=.03,
                                            key=f"qc_reg_f_{region_key}")
                        regional_limits[(low, high)] = (p, f)
        try:
            criteria = Criteria(
                similarity, mode == "Advanced", nrmse_pass, nrmse_fail, regional_limits,
                strategy, comparison_method, reference_mode=reference_mode,
            )
        except ValueError as exc:
            st.error(str(exc))
            st.stop()
    if not directory.strip():
        st.stop()
    try:
        directory = str(Path(directory).expanduser().resolve())
        inventory = file_inventory(directory)
        names = [row[0] for row in inventory]
        embedded = csv_identities(directory, names)
        labs = sorted({embedded.get(name, {}).get("laboratory", "") for name in names})
        laboratory = None
        if len(labs) > 1:
            laboratory = remember_widget(
                file_grouping, "selectbox", "Source laboratory", key="qc_source_lab",
                options=labs, format_func=lambda lab: lab or "Unlabelled scans",
                help="Each QC run compares scans from one laboratory.",
            )
            state.qc_source_lab_default = labs[0]
            inventory = file_inventory(directory, laboratory)
            names = [row[0] for row in inventory]
            embedded = {name: embedded[name] for name in names if name in embedded}
        tags = tag_candidates(names, pattern, mapping, embedded=embedded)
        with file_grouping:
            disabled_tags = setting_tag_choices(tags, pattern)
        groups, unmatched, detected = resolve_groups(names, pattern, mapping, embedded=embedded,
                                                     disabled_tags=disabled_tags)
        scope = hashlib.sha256(repr((directory, inventory, pattern, mapping,
                                     disabled_tags)).encode()).hexdigest()
        physical = {scans[0].sample for scans in groups.values()}
        settings = {
            scan_setting(scan)
            for scans in groups.values() for scan in scans
        }
        sample_label = "sample" if len(physical) == 1 else "samples"
        setting_label_text = "instrument setting" if len(settings) == 1 else "instrument settings"
        scan_label = "scan" if len(names) == 1 else "scans"
        source_summary.caption(
            f"{source_label} · {len(physical)} {sample_label} · "
            f"{len(settings)} {setting_label_text} · {len(names)} {scan_label}"
        )
        count_mode = remember_widget(
            grouping, "selectbox", "Replicate plan", key="qc_count_mode",
            options=["Batch default with sample exceptions", "Planned count unknown"],
        )
        expected, instrument_expected = None, None
        if count_mode != "Planned count unknown":
            guesses = detect_expected(groups)
            new_scope = state.get("qc_expected_scope") != scope
            chosen_targets = {}
            ordered = sorted(guesses.items(),
                             key=lambda item: setting_sort_key(item[0]) if item[0] else ())
            for setting, guess in ordered:
                key = (f"qc_expected_{re.sub('[^0-9a-z]+', '_', setting.lower()).strip('_')}"
                       if setting else "qc_expected")
                label = "Expected replicates per sample"
                if setting:
                    label += f" — {setting}"
                if new_scope:
                    reset_remembered(key, guess.count)
                target = remember_widget(
                    grouping, "number_input", label, key=key, min_value=2, step=1,
                )
                chosen_targets[setting] = target
            state.qc_expected_scope = scope
            if None in chosen_targets:
                expected = chosen_targets[None]
            elif chosen_targets:
                instrument_expected = chosen_targets
        if state.get("qc_override_scope") != scope:
            state.qc_override_scope = scope
            state.qc_sample_overrides = {}
        overrides = state.qc_sample_overrides
        defaults = resolve_expected(
            groups, expected, mapping, instrument_expected=instrument_expected,
        )
        with file_grouping:
            st.markdown("**Expected replicates by sample**")
            st.caption("Blank override uses the mapping or the applicable replicate target. "
                       "The identity table can also include an Expected replicates column.")
            if groups:
                rows = [{"Sample ID": sample, "Default": defaults[sample],
                         "Override": overrides.get(sample)} for sample in sorted(groups)]
                editor_key = f"qc_overrides_{scope}_{state.get('qc_override_revision', 0)}"
                with st.form("qc_sample_plans"):
                    edits = edit_table(pd.DataFrame(rows).astype({"Override": "Int64"}),
                                           key=editor_key, hide_index=True,
                                           disabled=["Sample ID", "Default"],
                                           column_config={"Override": st.column_config.NumberColumn(
                                               min_value=2, step=1, format="%d")})
                    if st.form_submit_button("Apply sample targets"):
                        updated = {row["Sample ID"]: int(row["Override"])
                                   for row in edits.to_dict("records") if pd.notna(row["Override"])}
                        resolve_expected(groups, expected, mapping, updated, instrument_expected)
                        state.qc_sample_overrides = updated
                        state.qc_override_revision = state.get("qc_override_revision", 0) + 1
                        st.rerun()
        targets = resolve_expected(groups, expected, mapping, overrides, instrument_expected)
        preview, details = [], []
        for sample, scans in groups.items():
            target = targets[sample]
            issues = group_issues(scans, target)
            preview.append({
                "Sample ID": sample, "Scans found": len(scans), "Expected": target,
                "Plan completeness": plan_completeness(scans, target),
                **{key: str(value) for key, value in issues.items()},
            })
            for scan in scans:
                details.append({"File / scan ID": scan.filename, "Sample ID": sample,
                                "Replicate": scan.replicate or None, "Well": scan.well,
                                "Rule": scan.rule or "Explicit mapping"})
    except (OSError, ValueError) as exc:
        invalidate_source(st.session_state, "The spectral source is unavailable.")
        st.error(str(exc))
        st.stop()
    except Exception as exc:
        st.error(f"Unable to preview naming pattern: {exc}")
        st.stop()
    mismatches = [row for row in preview
                  if row["Plan completeness"] not in {"Complete", "Unknown"}]
    group_label = "group" if len(groups) == 1 else "groups"
    check_label = "group" if len(mismatches) == 1 else "groups"
    file_label = "file" if len(unmatched) == 1 else "files"
    readiness = (f"{len(groups)} {group_label} found · "
                 f"{len(mismatches)} {check_label} needing a check · "
                 f"{len(unmatched)} unmatched {file_label}")
    if mismatches or unmatched:
        grouping.warning(readiness)
    else:
        grouping.caption(readiness)
    previous_config = st.session_state.get("qc_config")
    if previous_config and previous_config[1] != inventory:
        invalidate_source(st.session_state, "Input files have changed.")
    config = (directory, inventory, pattern, batch_label, expected, lower, upper,
              exclude_co2, regions, mapping, range_mode, overrides, laboratory,
              criteria.usda_algorithm, instrument_expected, disabled_tags)
    st.session_state.rc6_qc_setup = (config, criteria, output)
    if grouping.button("Run QC", type="primary", disabled=not groups):
        progress = grouping.progress(0., text="Reading spectra")
        try:
            cache_root = Path.home() / ".soil_mir_app" / "qc_cache"
            if project:
                protect_spectra(cache_root, directory, *known_spectra_folders())
            data = prepare_review_batch(
                directory, pattern=pattern, batch_label=batch_label, expected=expected,
                lower=lower, upper=upper, exclude_co2=exclude_co2, regions=regions,
                cache_root=cache_root,
                progress=lambda fraction, message: progress.progress(fraction, text=message),
                mapping=mapping, range_mode=range_mode, expected_overrides=overrides,
                laboratory=laboratory, instrument_expected=instrument_expected,
                disabled_tags=disabled_tags,
            )
            if data.inventory != inventory or file_inventory(directory, laboratory) != inventory:
                raise ValueError("Input files changed during QC. Run QC again.")
            completed_batch(st.session_state)
            st.session_state.pop("qc_batch_comparison", None)
            st.session_state.pop("qc_cross_statistics_cache", None)
            st.session_state.pop("qc_cross_comparison_cache", None)
            st.session_state.qc_data = data
            st.session_state.qc_config = config
            st.session_state.qc_reviews = {}
            st.session_state.qc_review_history = []
            st.session_state.qc_review_revision = st.session_state.get("qc_review_revision", 0) + 1
            st.session_state.pop("qc_frozen", None)
            reset_remembered("qc_calibration_setting", None)
            st.session_state.qc_review_criteria = criteria
            progress.progress(1., text="QC complete")
            request_section("qc", "Samples")
            st.rerun()
        except Exception as exc:
            invalidate_source(st.session_state, "QC did not complete successfully.")
            st.session_state.pop("qc_data", None)
            grouping.error(f"QC failed: {exc}")

    with grouping:
        with st.expander("Grouping preview"):
            st.caption(f"Filename rule: {detected}")
            show_table(pd.DataFrame(preview), hide_index=True)
        if details:
            with st.expander("Scan identities and matched rules"):
                show_table(pd.DataFrame(details), hide_index=True)
        if unmatched:
            with st.expander("Unmatched files"):
                reasons = (["Absent from mapping"] * len(unmatched) if mapping is not None
                           else [match_filename(n, pattern)[1] for n in unmatched])
                show_table(pd.DataFrame({"File / scan ID": unmatched, "Reason": reasons}),
                           hide_index=True)
        if mismatches:
            with st.expander("Groups that need a check"):
                show_table(pd.DataFrame(mismatches), hide_index=True)
        if count_mode != "Planned count unknown":
            with st.expander("Replicate plan details"):
                for setting, guess in ordered:
                    if guess.consistent:
                        prefix = f"For {setting}, most" if setting else "Most"
                        st.caption(f"{prefix} samples have {guess.count} scans.")
                        continue
                    counts = "; ".join(
                        f"{count} {'scan' if count == 1 else 'scans'}: "
                        f"{frequency} {'sample' if frequency == 1 else 'samples'}"
                        for count, frequency in sorted(guess.counts.items())
                    )
                    samples = f"With {setting}, samples" if setting else "Samples"
                    observations = ("have different numbers of scans" if len(guess.counts) > 1
                                    else "have fewer than two scans each")
                    st.info(
                        f"{samples} {observations} ({counts}). "
                        f"The target is set to {chosen_targets[setting]}. "
                        "If no target applies, set Replicate plan to Planned count unknown."
                    )

    return config, criteria, output
