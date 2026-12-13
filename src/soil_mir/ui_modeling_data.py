"""Training data selection, worksheet quality, and acceptance for Modeling."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import streamlit as st
from soil_mir.ui_tables import edit_table, show_table

from soil_mir.config import ColumnConfig
from soil_mir.io.scan_sources import scan_inventory
from soil_mir.io.spectra import inspect_spectra_directory, spectra_source_available
from soil_mir.ui_modeling_config import (
    cfg_widget, changed_title, config_bulk_buttons, configuration_edited,
)
from soil_mir.ui_modeling_errors import REFERENCE_LAYOUT, check_results_folder, show_modeling_error
from soil_mir.ui_qc_source import current_frozen_path, record_data_inspection
from soil_mir.ui_state import (
    browse_button, bulk_selection_buttons, clear_run_preflight, remember_widget,
    request_section, reset_remembered,
)
from soil_mir.io.reference import (
    ReferenceDataError,
    discover_property_sheets,
    load_property_metadata,
    match_reference_files,
    read_property_sheet,
    summarize_property,
)
from soil_mir.services.acceptance import (
    run_data_acceptance,
)
from soil_mir.services import local_paths
from soil_mir.services.projects import protect_spectra
from soil_mir.ui_projects import (
    apply_project_default, keep_project_path, known_spectra_folders, project_folder,
    show_output_directory,
)


def source_identity(spectra, reference, output):
    """File inventory only; never parse OPUS during navigation."""
    spectra = Path(spectra).expanduser().resolve()
    reference = Path(reference).expanduser().resolve()
    stat = reference.stat()
    files = scan_inventory(spectra)
    return (str(spectra), str(reference), str(Path(output).expanduser().resolve()),
            stat.st_size, stat.st_mtime_ns, tuple(files))


def render_data():
    pending = st.session_state.pop("cleanup_pending_handoff", None)
    if pending is not None:
        reset_remembered("soil_mir_spectra_input", str(pending.spectra))
        reset_remembered("soil_mir_reference_input", str(pending.workbook))
        st.session_state.cleanup_handoff = pending
    if st.button("Choose a Cleanup export", key="modeling_open_cleanup"):
        st.switch_page("pages/1_Cleanup.py")

    initial_paths = {
        "soil_mir_spectra_input": st.session_state.get("soil_mir_spectra_dir", ""),
        "soil_mir_reference_input": st.session_state.get("soil_mir_reference_excel", ""),
        "soil_mir_output_input": st.session_state.get("soil_mir_output_dir", ""),
    }
    for key, value in initial_paths.items():
        if f"rc6_value_{key}" not in st.session_state:
            reset_remembered(key, value)

    if st.button("Use last-used paths", key="restore_last_used_paths"):
        preferences = local_paths.load_path_preferences()
        if not preferences:
            st.info("No previously inspected paths are saved on this computer.")
        missing = []
        for saved_key, widget_key, label, available in (
            ("spectra_dir", "soil_mir_spectra_input", "Spectra source", spectra_source_available),
            ("reference_excel", "soil_mir_reference_input", "Reference workbook", Path.is_file),
            ("output_dir", "soil_mir_output_input", "Results directory", Path.is_dir),
        ):
            if value := preferences.get(saved_key):
                reset_remembered(widget_key, value)
                if saved_key == "output_dir":
                    keep_project_path(widget_key)
                if not available(Path(value).expanduser()):
                    missing.append(label)
        if missing:
            st.warning("Saved paths unavailable. Browse to update " + ", ".join(missing) + ".")

    detected_layout = local_paths.detect_local_data_layout()
    if detected_layout is not None:
        with st.expander(
            "Detected local dataset (optional)",
            expanded=False,
        ):
            st.write(
                "A possible Soil MIR Studio data layout was detected from "
                f"**{detected_layout.source}**. "
                "Nothing is selected automatically."
            )
            st.code(
                "\n".join(
                    [
                        f"Spectra: {detected_layout.spectra_dir}",
                        f"Reference: {detected_layout.reference_excel}",
                        f"Results: {detected_layout.output_dir}",
                    ]
                )
            )
            if st.button(
                "Use detected data layout",
                key="use_detected_layout",
            ):
                reset_remembered("soil_mir_spectra_input", str(detected_layout.spectra_dir))
                reset_remembered("soil_mir_reference_input", str(detected_layout.reference_excel))
                reset_remembered("soil_mir_output_input", str(detected_layout.output_dir))
                keep_project_path("soil_mir_output_input")
                st.rerun()

    st.caption(
        "Choose any local folders/files below. On macOS and Windows, the Browse "
        "buttons open the native system picker; paths can also be typed or pasted."
    )

    spectra_path_col, spectra_choose_col = st.columns([5, 1], vertical_alignment="bottom")
    if spectra_choose_col.button(
        "Browse…",
        key="browse_spectra",
        use_container_width=True,
    ):
        try:
            selected = local_paths.choose_local_path(
                "spectra",
                prompt="Choose a spectra folder or CSV/.dpt file",
            )
        except Exception as exc:
            st.error(str(exc))
        else:
            if selected is not None:
                reset_remembered("soil_mir_spectra_input", str(selected))
    with spectra_path_col:
        spectra_text = remember_widget(
            st, "text_input", "Spectra folder or CSV/.dpt file",
            key="soil_mir_spectra_input",
            help="Use CSV long tables, QC-style wide tables (one row or column per scan), "
                 "or two-column CSV or .dpt files with or without a header.",
            placeholder="/path/to/spectra or /path/to/spectra.csv",
        ).strip()

    reference_path_col, reference_choose_col = st.columns([5, 1], vertical_alignment="bottom")
    if reference_choose_col.button(
        "Browse…",
        key="browse_reference",
        use_container_width=True,
    ):
        try:
            selected = local_paths.choose_local_path(
                "file",
                prompt="Choose reference Excel workbook",
            )
        except Exception as exc:
            st.error(str(exc))
        else:
            if selected is not None:
                reset_remembered("soil_mir_reference_input", str(selected))
    with reference_path_col:
        reference_text = remember_widget(
            st, "text_input", "Reference workbook",
            key="soil_mir_reference_input",
            placeholder="/path/to/reference_value.xlsx",
        ).strip()

    output_path_col, output_choose_col = st.columns([5, 1], vertical_alignment="bottom")
    if output_choose_col.button(
        "Browse…",
        key="browse_output",
        use_container_width=True,
    ):
        try:
            selected = local_paths.choose_local_path(
                "directory",
                prompt="Choose results folder",
            )
        except Exception as exc:
            st.error(str(exc))
        else:
            if selected is not None:
                reset_remembered("soil_mir_output_input", str(selected))
                keep_project_path("soil_mir_output_input")
    apply_project_default("soil_mir_output_input", "results")
    with output_path_col:
        output_text = remember_widget(
            st, "text_input", "Results directory",
            key="soil_mir_output_input",
            on_change=lambda: keep_project_path("soil_mir_output_input"),
            placeholder="/path/to/soil_mir_results",
        ).strip()

    output_ready = show_output_directory(output_text, "Modeling results", *known_spectra_folders())
    transfer = st.session_state.get("cleanup_handoff")
    from_cleanup = (
        transfer is not None
        and (spectra_text, reference_text) == (str(transfer.spectra), str(transfer.workbook))
    )
    if from_cleanup:
        st.info("Cleanup export selected. Check data to use it for training.")
    paths = (spectra_text, reference_text, output_text)
    if st.session_state.get("rc6_data_draft") not in (None, paths):
        clear_run_preflight(st.session_state)
    st.session_state.rc6_data_draft = paths
    render_qc_source(spectra_text)
    if st.button(
        "Check data",
        type="primary",
        use_container_width=False,
        disabled=bool(output_text and not output_ready),
    ):
        if (
            not spectra_text
            or not reference_text
            or not output_text
        ):
            st.error(
                "Select spectra, reference workbook, "
                f"and results directory. {REFERENCE_LAYOUT}"
            )
            st.stop()

        source = "spectra"
        try:
            spectra_path = Path(spectra_text).expanduser()
            spectra = inspect_spectra_directory(spectra_path)
            if not spectra.file_count:
                raise ValueError("The folder contains no supported spectra. "
                                 "Choose a folder with spectra "
                                 "or a CSV/.dpt file with wavenumber and absorbance data.")
            source = "reference"
            reference_path = Path(reference_text).expanduser()
            if reference_path.is_dir():
                raise IsADirectoryError(reference_path)
            if from_cleanup:
                try:
                    transfer.verify_workbook()
                except ValueError as exc:
                    raise ReferenceDataError(str(exc)) from exc
            properties = discover_property_sheets(reference_path)
            metadata = load_property_metadata(reference_path)
            source = "results"
            output_path = Path(output_text).expanduser()
            if project_folder("results"):
                protect_spectra(output_path / ".soil_mir_cache", *known_spectra_folders())
            check_results_folder(output_path)
            source = "preflight"
            identity = source_identity(spectra_path, reference_path, output_path)
        except Exception as exc:
            clear_run_preflight(st.session_state)
            show_modeling_error(exc, "Data could not be checked. Review your paths and try again.",
                                source=source)
            return
        else:
            source_signature = (
                str(spectra_path.resolve()),
                str(reference_path.resolve()),
            )
            previous_signature = st.session_state.get(
                "soil_mir_data_source_signature"
            )
            if (
                previous_signature is not None
                and previous_signature
                != source_signature
            ):
                st.session_state["soil_mir_data_selected_properties"] = []
                reset_remembered("data_properties", [])
                st.session_state[
                    "soil_mir_selected_properties"
                ] = []
                st.session_state.pop(
                    "cfg_selected_properties",
                    None,
                )
                st.session_state.pop(
                    "soil_mir_reference_ranges",
                    None,
                )
                for key in list(
                    st.session_state.keys()
                ):
                    if (
                        key.startswith("ref_min_")
                        or key.startswith("ref_max_")
                    ):
                        st.session_state.pop(
                            key,
                            None,
                        )
            st.session_state[
                "soil_mir_data_source_signature"
            ] = source_signature

            st.session_state[
                "soil_mir_spectra_dir"
            ] = str(spectra_path)
            st.session_state[
                "soil_mir_reference_excel"
            ] = str(reference_path)
            st.session_state[
                "soil_mir_output_dir"
            ] = str(output_path)
            keep_project_path("soil_mir_output_input")
            st.session_state[
                "soil_mir_properties"
            ] = properties
            st.session_state[
                "soil_mir_metadata"
            ] = metadata
            st.session_state[
                "soil_mir_spectra_summary"
            ] = {
                "file_count": spectra.file_count,
                "total_bytes": spectra.total_bytes,
                "filenames": spectra.filenames,
            }
            try:
                local_paths.save_path_preferences(
                    spectra_path,
                    reference_path,
                    output_path,
                )
            except OSError as exc:
                st.warning(
                    "Data inspection succeeded, but the last-used paths "
                    f"could not be saved: {exc}"
                )
            record_data_inspection(st.session_state, identity[0])
            st.session_state.rc6_data_inspected_identity = identity
            st.session_state.rc6_data_applied_paths = (spectra_text, reference_text, output_text)
            clear_run_preflight(st.session_state)
            st.session_state.pop("soil_mir_resume_run_dir", None)
            request_section("modeling", "Properties")
            st.rerun()

    applied = st.session_state.get("rc6_data_applied_paths")
    if applied and paths != applied:
        st.warning("Paths edited. Check data to use these paths.")
    elif applied:
        st.success("Data checked.")
    identity = inspected_data()
    with st.expander(changed_title("More options", data_option_changes()),
                     key="modeling_data_options"):
        if identity:
            properties = st.session_state["soil_mir_properties"]
            with st.container(key="modeling_acceptance_worksheets"):
                selected = view_selection(properties)
                bulk_selection_buttons("data_properties", options=properties)
            render_acceptance(selected)
        else:
            st.info("Check data first to run a full acceptance check.")


def render_qc_source(spectra):
    state = st.session_state
    previous = state.get("soil_mir_qc_manifest_path", "")
    qc_path = previous
    current = current_frozen_path(state, spectra)
    if current and st.button("Use current frozen selection", key="use_current_qc_manifest",
                             help=str(current)):
        qc_path = str(current)
    text_col, browse_col = st.columns([5, 1], vertical_alignment="bottom")
    chosen = browse_button(browse_col, key="run_browse_qc_manifest", kind="file",
                           prompt="Choose the frozen QC manifest (.json)")
    if chosen is not None:
        qc_path = str(chosen)
    widget_key = "_rc6_run_qc_manifest"
    if state.get(widget_key) != qc_path:
        state[widget_key] = qc_path

    def store_qc_path():
        state.soil_mir_qc_manifest_path = state[widget_key]
        clear_run_preflight(state)

    state.soil_mir_qc_manifest_path = text_col.text_input(
        "Optional frozen QC manifest (JSON path)", key=widget_key, on_change=store_qc_path,
        help="Leave blank to train without filtering by a frozen QC selection.",
    )
    if previous != state.soil_mir_qc_manifest_path:
        clear_run_preflight(state)


def inspected_data(*, notify=False):
    identity = st.session_state.get("rc6_data_inspected_identity")
    applied = st.session_state.get("rc6_data_applied_paths")
    if identity is None or applied is None:
        if notify:
            st.info("Open Data and choose Check data first.")
        return None
    if st.session_state.get("rc6_data_draft") != applied:
        if notify:
            st.warning("Paths edited. Open Data and choose Check data.")
        return None
    try:
        current = source_identity(*applied)
    except (OSError, ValueError) as exc:
        if notify:
            st.error(f"Check data again: {exc}")
        return None
    if current != identity:
        if notify:
            st.warning("Data files changed. Check data again.")
        return None
    return identity


def view_selection(properties):
    selected = remember_widget(st, "multiselect", "Properties to inspect", key="data_properties",
                              options=properties, default=[
                                  name for name in st.session_state.get(
                                      "soil_mir_data_selected_properties", []
                                  ) if name in properties
                              ], placeholder="Choose worksheets to view")
    st.session_state.soil_mir_data_selected_properties = selected
    return selected


def data_option_changes():
    return int(bool(st.session_state.get("rc6_value_data_properties")))


def render_properties():
    if not inspected_data(notify=True):
        return
    applied = st.session_state.rc6_data_applied_paths
    transfer = st.session_state.get("cleanup_handoff")
    properties = st.session_state.get(
        "soil_mir_properties",
        [],
    )
    spectra_summary = st.session_state.get("soil_mir_spectra_summary")
    reference_path_text = st.session_state.get(
        "soil_mir_reference_excel"
    )

    if (
        properties
        and spectra_summary
        and reference_path_text
    ):
        editor = st.container()
        _, view, train = st.columns([2, 3, 3])
        with view, st.container(key="modeling_view_header"):
            with st.popover("View"):
                selected = view_selection(properties)
            bulk_selection_buttons("data_properties", options=properties)
        with train, st.container(key="modeling_train_header"):
            with st.popover("Train"):
                training = cfg_widget(st, "multiselect", "Properties", properties,
                                      key="cfg_selected_properties",
                                      placeholder="Choose one or more properties")
            config_bulk_buttons("cfg_selected_properties", properties)
        try:
            rows, details = property_quality(selected, spectra_summary, reference_path_text)
        except Exception as exc:
            show_modeling_error(exc, "Property quality could not be checked. "
                                "Review the reference workbook.",
                                source="reference")
            rows, details = [], {}
        by_property = {row["Property"]: row for row in rows}
        table = pd.DataFrame([
            {"Property": name, "View": name in selected, "Train": name in training,
             **by_property.get(name, {})}
            for name in properties
        ])
        with editor:
            render_property_editor(table, selected, training)
        if details:
            issue_count = sum(bool(zeros or missing) for zeros, missing in details.values())
            st.caption(
                f"{issue_count} {'sheet has' if issue_count == 1 else 'sheets have'} issues."
            )
            with st.expander("Sheet details"):
                for sheet, (zero_samples, missing_files) in details.items():
                    if zero_samples:
                        st.warning(
                            f"{sheet} has zero reference values for {', '.join(zero_samples)}. "
                            "Zeros stay in the data. Use a reference-value filter in Train "
                            "if they are placeholders or invalid measurements."
                        )
                    if missing_files:
                        st.markdown(f"**{sheet} · Missing spectra ({len(missing_files)})**")
                        st.code("\n".join(missing_files[:200]))
                    else:
                        st.success(f"{sheet} · Every referenced spectrum was found.")
        st.caption(f"{spectra_summary['file_count']:,} spectra · {len(properties)} property sheets"
                   f" · {spectra_summary['total_bytes'] / (1024**2):.1f} MB")

    if transfer is not None and applied[:2] == (str(transfer.spectra), str(transfer.workbook)):
        with st.expander("Properties reviewed in Cleanup"):
            show_table([
                {"Property": item.name, "Retained samples": item.samples,
                 "Retained spectra": item.spectra}
                for item in transfer.properties
            ], hide_index=True)


def render_property_editor(table, selected, training):
    properties = table["Property"].tolist()
    # When either selection changes, discard the old row deltas. Checked values
    # live in the same durable drafts as the worksheet and property selectors.
    revision = hashlib.sha256(repr((properties, selected, training)).encode()).hexdigest()[:16]
    key = f"modeling_property_table_{revision}"

    def update_selections():
        edits = st.session_state[key]["edited_rows"]
        for column, original in (("View", selected), ("Train", training)):
            changes = {properties[index]: cells[column] for index, cells in edits.items()
                       if column in cells}
            if not changes:
                continue
            updated = [name for name in original if changes.get(name, True)]
            updated.extend(name for name, checked in changes.items()
                           if checked and name not in original)
            if column == "View":
                reset_remembered("data_properties", updated)
            else:
                st.session_state.cfg_selected_properties = updated
                configuration_edited()

    edit_table(
        table, key=key, hide_index=True, num_rows="fixed", on_change=update_selections,
        disabled=[name for name in table.columns if name not in ("View", "Train")],
        column_config={"Property": st.column_config.TextColumn(pinned=True),
                       "View": st.column_config.CheckboxColumn(
                           pinned=True, help="Show data quality for this worksheet."),
                       "Train": st.column_config.CheckboxColumn(
                           pinned=True, help="Include this property in the run.")},
    )


def property_quality(selected, spectra_summary, reference_path_text):
    columns = ColumnConfig()
    metadata = st.session_state.get(
        "soil_mir_metadata",
        {},
    )
    available = set(
        spectra_summary["filenames"]
    )
    reference_path = Path(
        reference_path_text
    )
    rows = []
    details = {}

    for sheet in selected:
        summary = summarize_property(
            reference_path,
            sheet,
            columns,
            metadata,
        )
        frame = read_property_sheet(
            reference_path,
            sheet,
            columns,
        )
        match = match_reference_files(
            frame,
            available,
            columns,
        )
        numeric_reference = pd.to_numeric(
            frame[columns.reference_value],
            errors="coerce",
        )
        zero_samples = sorted(
            frame.loc[
                numeric_reference == 0,
                columns.sample_id,
            ]
            .dropna()
            .astype(str)
            .unique()
        )
        details[sheet] = (zero_samples, match["missing_files"])
        rows.append(
            {
                "Property": summary.sheet,
                "Rows": summary.rows,
                "Unique samples": (
                    summary.unique_samples
                ),
                "Groups": (
                    summary.groups
                    if summary.group_column_present
                    else "Not provided"
                ),
                "Missing groups": (
                    summary.missing_group_values
                    if summary.group_column_present
                    else "—"
                ),
                "Missing refs": (
                    summary.missing_reference_values
                ),
                "Zero refs": (
                    summary.zero_reference_values
                ),
                "Zero ref samples": "; ".join(
                    zero_samples
                ),
                "Negative refs": (
                    summary.negative_reference_values
                ),
                "Duplicate rows": (
                    summary.duplicate_rows
                ),
                "Reference min": (
                    summary.reference_min
                ),
                "Reference max": (
                    summary.reference_max
                ),
                "Units": summary.units,
                "Transform": summary.transform,
                "Matched spectra": (
                    match["matched_files"]
                ),
                "Missing spectra": len(
                    match["missing_files"]
                ),
                "Match rate": (
                    match["match_rate"]
                ),
            }
        )

    return rows, details


def render_acceptance(selected):
    if not selected:
        st.info("Choose worksheets to check across properties.")
        return
    identity = st.session_state.rc6_data_inspected_identity
    st.subheader("Full local data acceptance")
    st.caption(
        "This check actually parses every referenced spectrum "
        "for the selected properties, verifies the retained spectral "
        "grid, and writes a reusable acceptance report. "
        "The first run builds the local spectra cache; later properties "
        "and runs reuse unchanged spectra."
    )
    bounds = tuple(st.session_state.get("soil_mir_wn_range", (600., 4000.)))
    acceptance_key = (identity, tuple(selected), bounds)
    if st.button(
        "Run full data acceptance check",
        type="secondary",
    ):
        try:
            with st.status(
                "Checking measured spectra",
                expanded=True,
            ) as acceptance_status:
                acceptance = run_data_acceptance(
                    st.session_state[
                        "soil_mir_spectra_dir"
                    ],
                    st.session_state[
                        "soil_mir_reference_excel"
                    ],
                    st.session_state[
                        "soil_mir_output_dir"
                    ],
                    properties=list(selected), wn_min=bounds[0], wn_max=bounds[1],
                )
                acceptance_status.update(
                    label="Full data acceptance passed",
                    state="complete",
                    expanded=False,
                )
        except Exception as exc:
            st.session_state.pop("rc6_data_acceptance", None)
            show_modeling_error(
                exc, "Data acceptance could not be completed. Check your inputs and try again.",
                source="preflight",
            )
        else:
            st.session_state.rc6_data_acceptance = (acceptance_key, acceptance)
    saved = st.session_state.get("rc6_data_acceptance")
    if saved and saved[0] == acceptance_key:
        acceptance = saved[1]
        st.success(
            "All selected reference rows and spectra "
            "passed the full local data check."
        )
        show_table(
            acceptance["properties"],
            use_container_width=True,
            hide_index=True,
        )
        st.caption(
            "Raw coverage shows the full range present across the "
            "measured spectral axes. Shared coverage is the no-extrapolation "
            "intersection used for alignment. The working grid is fixed before smoothing "
            "or differentiation. Final coverage is the "
            "configured modelling range after optional CO₂ exclusion."
        )
        if not acceptance["alignment"].empty:
            st.subheader(
                "Cross-property file alignment"
            )
            show_table(
                acceptance["alignment"],
                use_container_width=True,
                hide_index=True,
            )
        st.write(
            "Acceptance report: "
            f"{acceptance['report_path']}"
        )
    elif saved:
        st.info("Previous acceptance is historical; run the check for the current selection.")
