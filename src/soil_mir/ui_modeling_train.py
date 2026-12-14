"""Preflight and execution controls for the Modeling page."""
from __future__ import annotations

import json
import math
import warnings
from pathlib import Path

import pandas as pd
import streamlit as st

from soil_mir.config import ColumnConfig
from soil_mir.general_a_settings import ALGORITHM_VERSION, is_general_a_version
from soil_mir.io.opus import OPUS_LEGACY, OPUS_NATIVE
from soil_mir.io.reference import read_property_sheet
from soil_mir.io.scan_sources import scan_inventory
from soil_mir.methods import validation_method_label
from soil_mir.preprocessing import LEGACY_PREPROCESSING_NAMES
from soil_mir.reporting import read_run_manifest
from soil_mir.services.calibration import load_calibration_dataset, preflight_validation_methods
from soil_mir.services.history import load_run_config, pending_run_keys
from soil_mir.services.projects import protect_spectra
from soil_mir.services.qc_manifest import read_manifest
from soil_mir.services.run_control import start_validation_job
from soil_mir.ui_modeling_config import apply_configuration, validate_current_configuration
from soil_mir.ui_modeling_errors import check_results_folder, show_modeling_error
from soil_mir.ui_projects import known_spectra_folders, project_folder
from soil_mir.ui_state import clear_run_preflight, request_section
from soil_mir.ui_tables import show_table


@st.fragment(run_every=1.0)
def render_active_validation():
    job = st.session_state.get(
        "soil_mir_active_validation_job"
    )
    if job is None:
        return

    events = job.drain_events()
    if events:
        log = st.session_state.setdefault(
            "soil_mir_background_log",
            [],
        )
        for event in events:
            st.session_state[
                "soil_mir_background_progress"
            ] = event.get(
                "progress",
                0.0,
            )
            st.session_state[
                "soil_mir_background_message"
            ] = event.get(
                "message",
                "",
            )
            log.append(
                event.get(
                    "message",
                    "",
                )
            )
        if len(log) > 20:
            del log[:-20]

    st.markdown("### Active validation")
    st.progress(
        float(
            st.session_state.get(
                "soil_mir_background_progress",
                0.0,
            )
        )
    )
    st.write(
        st.session_state.get(
            "soil_mir_background_message",
            "Running...",
        )
    )

    if job.cancel_requested:
        st.warning(
            "Cancellation requested. The current safe unit of work "
            "will finish, then the run will stop and remain resumable."
        )
    else:
        if st.button(
            "Cancel validation",
            key="cancel_active_validation",
            type="secondary",
        ):
            job.request_cancel()
            st.session_state[
                "soil_mir_background_message"
            ] = (
                "Cancellation requested; waiting for a safe checkpoint."
            )
            st.rerun()

    with st.expander(
        "Recent run messages",
        expanded=False,
    ):
        for message in st.session_state.get(
            "soil_mir_background_log",
            [],
        ):
            st.write(message)

    if not job.future.done():
        return

    try:
        outcome = job.future.result()
    except Exception as exc:
        st.session_state[
            "soil_mir_last_run_outcome"
        ] = {
            "status": "failed",
            "message": str(exc),
            "run_dir": "",
            "pending": [],
        }
    else:
        results = outcome.get(
            "results",
            {},
        )
        if results:
            st.session_state[
                "soil_mir_results"
            ] = results
        run_dir = outcome.get(
            "run_dir",
            "",
        )
        comparison = outcome.get(
            "comparison_path",
            "",
        )
        if results:
            st.session_state["soil_mir_last_run_dir"] = run_dir
            st.session_state["soil_mir_last_comparison"] = comparison

        pending = outcome.get(
            "pending",
            [],
        )
        status = outcome.get(
            "status",
            "",
        )
        if (
            run_dir
            and (
                pending
                or status
                in (
                    "cancelled",
                    "completed_with_errors",
                )
            )
        ):
            st.session_state[
                "soil_mir_resume_run_dir"
            ] = run_dir
        elif status == "completed":
            st.session_state.pop(
                "soil_mir_resume_run_dir",
                None,
            )

        st.session_state[
            "soil_mir_last_run_outcome"
        ] = {
            "status": status,
            "message": outcome.get(
                "message",
                "",
            ),
            "run_dir": run_dir,
            "pending": list(
                pending
            ),
        }

    st.session_state.pop(
        "soil_mir_active_validation_job",
        None,
    )
    st.session_state.pop(
        "soil_mir_background_progress",
        None,
    )
    st.session_state.pop(
        "soil_mir_background_message",
        None,
    )
    if st.session_state.soil_mir_last_run_outcome["status"] == "completed":
        request_section("modeling", "Results")
        request_section("modeling_results", "Overview")
    st.rerun()


def render_outcome():
    last_outcome = st.session_state.get(
        "soil_mir_last_run_outcome"
    )
    if last_outcome:
        st.caption("Prior run outcome")
        status = last_outcome.get(
            "status",
            "",
        )
        message = last_outcome.get(
            "message",
            "",
        )
        run_dir = last_outcome.get(
            "run_dir",
            "",
        )
        pending = last_outcome.get(
            "pending",
            [],
        )

        if status == "completed":
            st.success(
                (
                    f"{message} Saved to {run_dir}."
                    if run_dir
                    else message
                )
            )
        elif status == "cancelled":
            st.warning(
                "Validation cancelled safely. "
                f"{len(pending)} analysis combination(s) remain pending. "
                "Resume this run from Run History."
            )
            if run_dir:
                st.write(
                    f"Saved run: {run_dir}"
                )
        elif status == "completed_with_errors":
            st.warning(
                (
                    f"{message} "
                    "Successful results were preserved and the run can be resumed."
                )
            )
        elif status == "failed":
            st.error(
                f"Validation failed: {message}"
            )

    if st.session_state.get("soil_mir_results"):
        current = last_outcome and last_outcome.get("run_dir") == st.session_state.get(
            "soil_mir_last_run_dir"
        )
        if st.button("Open Results" if current else "Open previously loaded Results"):
            request_section("modeling", "Results")
            request_section("modeling_results", "Overview")
            st.rerun()


def analysis_settings() -> dict:
    return {
        "max_rank": int(
            st.session_state["soil_mir_max_rank"]
        ),
        "sg_windows": list(st.session_state.get("soil_mir_sg_windows", [])),
        "ks_sg_window": int(st.session_state.get("soil_mir_ks_sg_window", 11)),
        "ks_sg_polyorder": int(st.session_state.get("soil_mir_ks_sg_polyorder", 2)),
        "sg_window": int(
            st.session_state["soil_mir_sg_window"]
        ),
        "sg_polyorder": int(
            st.session_state["soil_mir_sg_polyorder"]
        ),
        "preprocessing_methods": list(
            st.session_state.get(
                "soil_mir_preprocessing_methods",
                LEGACY_PREPROCESSING_NAMES,
            )
        ),
        "random_seed": int(
            st.session_state["soil_mir_random_seed"]
        ),
        "internal_cv_folds": int(
            st.session_state[
                "soil_mir_internal_cv_folds"
            ]
        ),
        "outer_cv_folds": int(
            st.session_state.get(
                "soil_mir_outer_cv_folds",
                5,
            )
        ),
        "n_repeats": int(
            st.session_state.get(
                "soil_mir_n_repeats",
                30,
            )
        ),
        "validation_fraction": float(
            st.session_state.get(
                "soil_mir_validation_fraction",
                0.20,
            )
        ),
        "ks_representation": str(
            st.session_state.get(
                "soil_mir_ks_representation",
                "raw",
            )
        ),
        "ks_pca_variance": float(
            st.session_state.get(
                "soil_mir_ks_pca_variance",
                0.99,
            )
        ),
        "use_group_stratification": bool(
            st.session_state.get(
                "soil_mir_use_group_stratification",
                True,
            )
        ),
        "wn_min": float(
            st.session_state[
                "soil_mir_wn_range"
            ][0]
        ),
        "wn_max": float(
            st.session_state[
                "soil_mir_wn_range"
            ][1]
        ),
        "outer_n_jobs": int(
            st.session_state.get(
                "soil_mir_outer_n_jobs",
                4,
            )
        ),
        "inner_thread_limit": int(
            st.session_state.get(
                "soil_mir_inner_thread_limit",
                1,
            )
        ),
    }



METHOD_WARNINGS = {
    "loso": "LOSO fits one nested model per soil and can take a long time.",
    "monte_carlo": "Monte Carlo takes longer as the number of repeats increases.",
}


def load_training_source(resume_dir):
    state = st.session_state
    opus_mode = OPUS_NATIVE
    ks_mode = state.get("soil_mir_ks_axis_mode", OPUS_NATIVE)
    if resume_dir:
        manifest = read_run_manifest(resume_dir)
        config = load_run_config(resume_dir)
        version = config.get("algorithm_version")
        if version != ALGORITHM_VERSION:
            if is_general_a_version(version):
                raise ValueError("Resume with the original app version or start a new run "
                                 "using the saved settings.")
            raise ValueError("Open this historical run in Results or use its settings "
                             "for a new run.")
        opus_mode = config.get("opus_axis_mode", OPUS_LEGACY)
        ks_mode = config.get("ks_axis_mode") or opus_mode
        qc = config.get("qc_manifest")
        st.info(f"Resuming {manifest.get('run_id', Path(resume_dir).name)}. "
                f"{len(manifest.get('results', []))} completed, "
                f"{len(pending_run_keys(manifest))} pending. Preflight will run again "
                "with the original QC selection. Completed analyses will be skipped.")
    else:
        qc_path = state.get("soil_mir_qc_manifest_path", "")
        qc = read_manifest(qc_path) if qc_path.strip() else None
    if qc:
        if opus_mode != OPUS_NATIVE:
            raise ValueError("QC requires native OPUS axis mode.")
        if not qc["selection"]["frozen"]:
            raise ValueError("QC manifest is not frozen.")
        if str(Path(state.soil_mir_spectra_dir).expanduser().resolve()) != qc["input"]["directory"]:
            raise ValueError("QC selection belongs to a different directory.")
        st.caption(f"QC selection {qc['manifest_id'][:12]} · "
                   f"{len(qc['selection']['retained'])} scans retained · "
                   f"{len(qc['selection']['excluded'])} scans marked for exclusion")
    return opus_mode, ks_mode, qc


def render_preflight():
    state = st.session_state
    action = None
    readiness = st.container()
    left, right = st.columns(2)
    train = left.button("Check and train", type="primary")
    check = right.button("Check only")
    if train:
        action = "train"
    elif check:
        action = "check"

    with readiness:
        checked = _check_preflight(action)
        if checked is None:
            return
        payload, qc, signature, resume_dir = checked
        if not state.soil_mir_preflight_passed:
            table = state.soil_mir_preflight_table
            failed = int((table["Status"] != "Pass").sum()) if "Status" in table else 0
            st.error(f"Preflight failed · {failed} of {len(table)} checks did not pass. "
                     "All selected properties and methods must pass; see Check details.")
        elif state.get("modeling_continue_signature") == signature:
            st.success("Preflight passed. Review the warnings before continuing.")
        else:
            st.success("Preflight passed. Choose Check and train when ready.")
        for detail in state.soil_mir_preflight_review:
            st.warning(detail)

        if state.get("modeling_continue_signature") == signature:
            left, right = st.columns(2)
            if left.button("Continue training", type="primary"):
                queue_training(payload, qc, resume_dir)
            if right.button("Go back"):
                state.pop("modeling_continue_signature", None)
                request_section("modeling", "Data")
                st.rerun()

    with st.expander("Check details", expanded=not state.soil_mir_preflight_passed):
        table = state.soil_mir_preflight_table.copy()
        table["Method"] = table["Method"].map(validation_method_label)
        show_table(table, hide_index=True)
        for notice in state.soil_mir_preflight_notices:
            st.caption(notice)


def _check_preflight(action):
    state = st.session_state
    resume_dir = state.get("soil_mir_resume_run_dir", "")
    if action:
        state.pop("modeling_continue_signature", None)
        if not resume_dir:
            try:
                apply_configuration(validate_current_configuration())
            except ValueError as exc:
                st.error(str(exc))
                return
            except Exception as exc:
                show_modeling_error(exc, "Training settings could not be checked. Try again.")
                return

    required = ("spectra_dir", "reference_excel", "output_dir",
                "selected_properties", "validation_methods", "internal_cv_folds")
    if not all(state.get(f"soil_mir_{key}") for key in required):
        if action:
            st.error("Check data, select training properties and choose a validation method.")
        return
    if not (action or state.get("soil_mir_preflight_signature") or resume_dir):
        return
    if (not resume_dir and state.get("rc6_data_applied_paths") is not None
            and state.get("rc6_data_draft") != state.rc6_data_applied_paths):
        st.warning("Paths edited. Open Data and choose Check data before training.")
        clear_run_preflight(state)
        return

    properties = list(state.soil_mir_selected_properties)
    methods = list(state.soil_mir_validation_methods)
    reference_ranges = state.get("soil_mir_reference_ranges", {})
    source = None
    try:
        settings = analysis_settings()
        source = "resume" if resume_dir else "qc"
        opus_mode, ks_mode, qc = load_training_source(resume_dir)
        source = "spectra"
        source_files = scan_inventory(Path(state.soil_mir_spectra_dir).expanduser())
        if not source_files:
            raise ValueError("The folder contains no supported spectra")
        source = "reference"
        reference_path = Path(state.soil_mir_reference_excel).expanduser()
        if reference_path.is_dir():
            raise IsADirectoryError(reference_path)
        reference = reference_path.stat()
        if action:
            source = "results"
            output = Path(state.soil_mir_output_dir).expanduser()
            if project_folder("results"):
                sources = known_spectra_folders()
                protect_spectra(output / ".soil_mir_cache", *sources)
                protect_spectra(output, *sources)
                if resume_dir:
                    protect_spectra(resume_dir, *sources)
            check_results_folder(output)
    except Exception as exc:
        show_modeling_error(exc, "Training inputs could not be checked. "
                                "Review your paths and try again.",
                            source=source)
        clear_run_preflight(state)
        if resume_dir:
            state.pop("soil_mir_resume_run_dir", None)
        return

    payload = {
        "source_inventory": (source_files, reference.st_size, reference.st_mtime_ns),
        "spectra_dir": state.soil_mir_spectra_dir,
        "reference_excel": state.soil_mir_reference_excel,
        "output_dir": state.soil_mir_output_dir,
        "properties": properties,
        "methods": methods,
        "settings": settings,
        "opus_axis_mode": opus_mode,
        "ks_axis_mode": ks_mode if "kennard_stone" in methods else opus_mode,
        "qc_manifest_id": qc["manifest_id"] if qc else "",
        "reference_ranges": reference_ranges,
        "fallback_exclude_co2": bool(state.get("soil_mir_exclude_co2", False)),
    }
    signature = json.dumps(payload, sort_keys=True, default=str)
    if state.get("soil_mir_preflight_signature") != signature:
        clear_run_preflight(state)

    if action:
        passed = run_preflight(payload, qc, signature)
        if action == "train" and passed:
            if not state.soil_mir_preflight_review:
                queue_training(payload, qc, resume_dir)
                return
            state.modeling_continue_signature = signature

    if state.get("soil_mir_preflight_signature") == signature:
        return payload, qc, signature, resume_dir


def needs_range_review(axis, lo, hi):
    """Allow two native sampling intervals at either end for this scan only."""
    low, high = float(axis.min()), float(axis.max())
    tolerance = 2 * (high - low) / (len(axis) - 1)
    gap = max(low - lo, hi - high)
    return gap > tolerance and not math.isclose(gap, tolerance, abs_tol=1e-12)


def run_preflight(payload, qc, signature):
    state = st.session_state
    settings = payload["settings"]
    methods = payload["methods"]
    review = [METHOD_WARNINGS[method] for method in methods if method in METHOD_WARNINGS]
    notices = []
    if qc and qc["selection"]["excluded"]:
        review.append(f"Frozen QC selection marks {len(qc['selection']['excluded'])} scans "
                      "for exclusion.")
    datasets = {}
    frames = []
    progress = st.empty()
    try:
        with progress.status("Running preflight"):
            with warnings.catch_warnings(record=True) as caught:
                for sheet in payload["properties"]:
                    bounds = payload["reference_ranges"].get(sheet, {})
                    mode = payload["opus_axis_mode"]
                    ks_mode = payload["ks_axis_mode"]
                    dataset = load_calibration_dataset(
                        payload["spectra_dir"], payload["reference_excel"], sheet,
                        wn_min=settings["wn_min"], wn_max=settings["wn_max"],
                        fallback_exclude_co2=payload["fallback_exclude_co2"],
                        cache_root=Path(payload["output_dir"]) / ".soil_mir_cache",
                        ref_min=bounds.get("min"), ref_max=bounds.get("max"),
                        **({"ks_axis_mode": ks_mode} if ks_mode != mode else {}),
                        **({"opus_axis_mode": mode} if mode != OPUS_NATIVE else {}),
                        **({"qc_manifest": qc} if qc else {}),
                    )
                    datasets[sheet] = dataset
                    if dataset.raw_spectra:
                        lo, hi = settings["wn_min"], settings["wn_max"]
                        low = max(a.min() for _, a in dataset.raw_spectra)
                        high = min(a.max() for _, a in dataset.raw_spectra)
                        if any(needs_range_review(a, lo, hi) for _, a in dataset.raw_spectra):
                            review.append(
                                f"{sheet}: Requested {lo:g}–{hi:g} cm⁻¹. Measured overlap "
                                f"{low:.4f}–{high:.4f} cm⁻¹. Review the narrower working "
                                "grid in Check details before continuing."
                            )
                    notices.append(
                        f"{sheet}: {dataset.rows:,} spectra, {dataset.unique_samples:,} soils, "
                        f"{len(dataset.wavenumbers):,} retained spectral points. "
                        f"Cache {dataset.cache_hits} reused / {dataset.cache_misses} parsed."
                    )
                    if dataset.endpoint_trimmed_points:
                        notices.append(f"{sheet}: Shared-grid alignment trimmed "
                                       f"{dataset.endpoint_trimmed_points} endpoint points.")
                    if dataset.excluded_reference_rows:
                        review.append(
                            f"{sheet}: Reference filter excluded {dataset.excluded_reference_rows} "
                            f"rows from {dataset.excluded_reference_samples} soils."
                        )
                    if dataset.qc_manifest_id:
                        entry = f"{sheet}: QC excluded {dataset.excluded_qc_rows} reference rows."
                        (review if dataset.excluded_qc_rows else notices).append(entry)
                    # The loader removes incomplete rows before applying explicit filters.
                    rows = len(read_property_sheet(
                        payload["reference_excel"], sheet, ColumnConfig()
                    ))
                    incomplete = (rows - dataset.rows - dataset.excluded_reference_rows
                                  - dataset.excluded_qc_rows)
                    if incomplete > 0:
                        review.append(f"{sheet}: {incomplete} incomplete reference rows excluded.")
                    frames.append(
                        preflight_validation_methods(dataset, methods=methods, **settings)
                    )

            review.extend(dict.fromkeys(str(item.message) for item in caught))
            table = pd.concat(frames, ignore_index=True)
            passed = table["Status"].eq("Pass").all()
            state.soil_mir_preflight_table = table
            state.soil_mir_preflight_datasets = datasets
            state.soil_mir_preflight_passed = bool(passed)
            state.soil_mir_preflight_signature = signature
            state.soil_mir_preflight_review = review
            state.soil_mir_preflight_notices = notices
    except Exception as exc:
        clear_run_preflight(state)
        show_modeling_error(exc, "Preflight could not be completed. "
                                "Check your inputs and try again.",
                            source="preflight")
        return False
    finally:
        progress.empty()
    return bool(passed)


def queue_training(payload, qc, resume_dir):
    state = st.session_state
    datasets = state.get("soil_mir_preflight_datasets", {})
    if set(datasets) != set(payload["properties"]):
        st.error("Preflight data are unavailable. Check again before training.")
        return
    try:
        if project_folder("results"):
            protect_spectra(resume_dir or payload["output_dir"], *known_spectra_folders())
        job = start_validation_job(
            datasets=datasets,
            properties=payload["properties"],
            methods=payload["methods"],
            settings=dict(payload["settings"]),
            spectra_dir=payload["spectra_dir"],
            reference_excel=payload["reference_excel"],
            output_dir=payload["output_dir"],
            reference_ranges=dict(payload["reference_ranges"]),
            fallback_exclude_co2=payload["fallback_exclude_co2"],
            **({"qc_manifest": qc} if qc else {}),
            resume_run_dir=resume_dir or None,
        )
    except Exception as exc:
        show_modeling_error(exc, "Training could not start. Check your inputs and try again.")
        return
    state.soil_mir_active_validation_job = job
    state.soil_mir_background_progress = 0.0
    state.soil_mir_background_message = "Validation queued."
    state.soil_mir_background_log = []
    state.pop("soil_mir_last_run_outcome", None)
    state.pop("modeling_continue_signature", None)
    st.rerun()
