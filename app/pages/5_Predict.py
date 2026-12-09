from __future__ import annotations

from datetime import datetime
import hashlib
import json
import logging
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd
import streamlit as st
from soil_mir.ui_tables import show_table

from soil_mir.io.opus import OPUS_LEGACY, OPUS_NATIVE
from soil_mir.io.scan_sources import reference_keys
from soil_mir.io.spectra import list_spectrum_names, source_path
from soil_mir.methods import validation_method_label
from soil_mir.services.model_catalog import NOT_RECORDED, list_model_catalog, model_file_identity
from soil_mir.services.projects import protect_spectra
from soil_mir.ui_models import render_model_preview
from soil_mir.ui_projects import (
    current_results_button, keep_project_path, known_spectra_folders, project_folder,
    show_output_directory,
)
from soil_mir.general_a_settings import is_general_a_version
from soil_mir.ui_state import remember_widget, request_section, reset_remembered, section_navigation

from soil_mir.plotting import (
    measured_vs_predicted_figure,
    residual_distribution_figure,
    residual_figure,
)
from soil_mir.services.local_paths import (
    choose_local_path,
    open_local_folder,
)
from soil_mir.services.prediction import (
    PredictionCompatibilityError,
    predict_opus_directory,
    save_prediction_results,
)

st.title("Predict")
st.caption(
    "Apply a saved final model to external OPUS, CSV or PerkinElmer .sp spectra."
)
logger = logging.getLogger(__name__)


def _safe_name(value: str) -> str:
    cleaned = "".join(
        char
        if char.isalnum() or char in ("-", "_")
        else "_"
        for char in value.strip()
    )
    return cleaned.strip("_") or "prediction"


state = st.session_state
section = section_navigation("predict")
for key, value in {
    "soil_mir_predict_model_input": "",
    "soil_mir_predict_spectra_input": "",
    "soil_mir_predict_reference_input": "",
    "soil_mir_predict_output_input": "",
}.items():
    state.setdefault(key, value)


def invalidate_compatibility():
    state.pop("soil_mir_prediction_compatibility", None)
    state.pop("rc6_predict_confirmation", None)
    state.rc6_predict_confirmation_epoch = state.get("rc6_predict_confirmation_epoch", 0) + 1


def clear_model():
    if state.get("soil_mir_predict_model_input") or state.get("rc6_predict_model_identity"):
        invalidate_compatibility()
    state.soil_mir_predict_model_input = ""
    state.pop("soil_mir_predict_selected_history_model", None)
    state.pop("rc6_predict_model_identity", None)
    state.pop("rc6_predict_saved_axis", None)
    state.pop("predict_saved_rank", None)


def apply_model(path, preview, entry=None):
    signature = state.rc6_predict_preview[0][0]
    try:
        unchanged = model_file_identity(path) == signature
    except (OSError, ValueError):
        unchanged = False
    if not unchanged:
        clear_model()
        state.pop("rc6_predict_preview", None)
        st.warning("The model file changed or is missing. Preview and select it again.")
        return False
    active = (signature, entry.get("id") if entry else None)
    if state.get("rc6_predict_model_identity") != active:
        invalidate_compatibility()
    state.rc6_predict_model_identity = active
    state.soil_mir_predict_model_input = signature[0]
    state.predict_saved_rank = preview["fields"]["PLS rank"]
    state.rc6_predict_saved_axis = (
        preview.get("opus_axis_mode") if is_general_a_version(preview.get("algorithm_version"))
        else None
    )
    if entry:
        state.soil_mir_predict_selected_history_model = dict(entry)
    else:
        state.pop("soil_mir_predict_selected_history_model", None)
    return True


def catalog_label(entry):
    final = entry["final_model"]
    r2 = entry["source_metrics"].get("R2")
    score = NOT_RECORDED
    if isinstance(r2, (float, int)) and pd.notna(r2):
        score = f"{r2:.4g}"
    elif isinstance(r2, str) and r2.strip():
        score = r2
    validation = " (source validation)" if entry["model_role"] == "final_only_refit" else ""
    return " · ".join((
        entry["run_label"], entry["property"], validation_method_label(entry["method"]),
        str(final.get("preprocessing") or NOT_RECORDED),
        f"rank {final.get('rank') or NOT_RECORDED}", f"R² {score}{validation}", entry["variant"],
    ))


def path_widget(label, key, *, kind, prompt, placeholder, project_area=None):
    if project_area:
        current_results_button(key, project_area, button_key=f"project_results_{key}", plain=True)
    text_col, browse_col = st.columns([5, 1], vertical_alignment="bottom")
    if browse_col.button("Browse…", key=f"browse_{key}", use_container_width=True):
        try:
            path = choose_local_path(kind, prompt=prompt)
            if path is not None:
                state[key] = str(path)
                if project_area:
                    keep_project_path(key)
        except Exception as exc:
            st.error(str(exc))
    widget = f"_rc6_predict_path_{key}"
    if widget not in state or state[widget] != state.get(key, ""):
        state[widget] = state.get(key, "")

    def store():
        state[key] = state[widget]
        if project_area:
            keep_project_path(key)

    result = text_col.text_input(label, key=widget, placeholder=placeholder, on_change=store)
    state[key] = result
    return result


def fingerprint(path):
    resolved = Path(path).expanduser().resolve()
    stat = resolved.stat()
    if not resolved.is_file():
        raise ValueError(f"File not found: {resolved}")
    return str(resolved), stat.st_size, stat.st_mtime_ns


def active_model_available():
    path = state.get("soil_mir_predict_model_input")
    active = state.get("rc6_predict_model_identity")
    if not path or not active:
        return False
    try:
        return model_file_identity(path) == active[0]
    except (OSError, ValueError):
        return False


if section == "Model":
    incoming = state.pop("rc6_predict_incoming", False)
    old_record = state.get("soil_mir_predict_selected_history_model")
    old_path = state.get("soil_mir_predict_model_input", "")
    if incoming or (old_record and old_path and not state.get("rc6_predict_model_identity")):
        clear_model()
        reset_remembered("predict_source", "Run History")
        if state.get("rc6_predict_root"):
            state.rc6_predict_root_input = state.rc6_predict_root
        incoming = True
    if state.pop("rc6_predict_selection_removed", False):
        st.warning("The selected saved model was removed. Select another model explicitly.")
    if not incoming and state.get("rc6_predict_model_identity") and not active_model_available():
        clear_model()
        state.pop("rc6_predict_preview", None)
        st.warning("The model file changed or is missing. Preview and select it again.")
    source = remember_widget(
        st, "radio", "Model source", key="predict_source",
        options=["Run History", "Browse model file"], horizontal=True,
    )
    if source == "Run History":
        root_text = path_widget(
            "Model library / Results directory", "rc6_predict_root_input",
            kind="directory", prompt="Choose model library", placeholder="/path/to/results",
            project_area="results",
        )
        try:
            root = str(Path(root_text).expanduser().resolve()) if root_text.strip() else ""
            entries = list_model_catalog(root)
        except (OSError, RuntimeError, ValueError):
            clear_model()
            st.error("Could not read the model library. Choose an accessible Results directory.")
            st.stop()
        state.rc6_predict_root = root
        preferred = None
        if incoming and old_record and old_path:
            target = str(Path(old_path).expanduser().resolve())
            matches = [item for item in entries if item["path"] == target
                       and item["run_id"] == old_record.get("run_id")
                       and item["property"] == old_record.get("property")
                       and item["method"] == old_record.get("method")
                       and (not old_record.get("model_role")
                            or item["model_role"] == old_record["model_role"])]
            if old_record.get("id"):
                matches = [item for item in matches if item["id"] == old_record["id"]]
            if len(matches) == 1:
                expected = old_record.get("handoff_sha256")
                try:
                    if expected and model_file_identity(target)[-1] != expected:
                        raise ValueError("The model file changed during handoff.")
                    preferred = matches[0]
                except (OSError, ValueError) as exc:
                    clear_model()
                    st.error(str(exc))
            else:
                clear_model()
                st.warning("The exact model from the other page is unavailable in this library.")
        key = "predict_catalog_" + hashlib.sha256(root.encode()).hexdigest()[:16]
        if preferred is not None:
            reset_remembered(key, preferred["id"])
        by_id = {item["id"]: item for item in entries}
        if by_id:
            selected = remember_widget(
                st, "selectbox", "Saved model", key=key, options=list(by_id), index=None,
                placeholder="Search saved models",
                format_func=lambda value: catalog_label(by_id[value]),
            )
        else:
            selected = None
            if root:
                st.info("No available models in this Results directory.")
        candidate = by_id.get(selected)
        active = state.get("rc6_predict_model_identity")
        if candidate is None or (active and active[1] != candidate["id"]):
            clear_model()
        if candidate is not None:
            if candidate.get("alias_error"):
                st.warning(f"Run name unavailable: {candidate['alias_error']}")
            st.caption(f"Selected artifact: {candidate['path']}")
            already_applied = bool(active_model_available() and state.get(
                "rc6_predict_model_identity", (None, None))[1] == candidate["id"])
            preview = render_model_preview(
                candidate["path"], candidate, "rc6_predict_preview",
                automatic=already_applied,
            )
            if preview is not None and preferred is not None:
                apply_model(candidate["path"], preview, candidate)
            elif preview is not None and st.button("Use selected saved model"):
                if apply_model(candidate["path"], preview, candidate):
                    request_section("predict", "Input and run")
                    st.rerun()
            elif already_applied:
                # Alias updates are display-only and do not change the selected artifact.
                state.soil_mir_predict_selected_history_model = dict(candidate)
    else:
        state.setdefault("rc6_predict_manual_path", old_path if not old_record else "")
        path = path_widget(
            "Model bundle (.joblib)", "rc6_predict_manual_path", kind="file",
            prompt="Choose a trusted saved model", placeholder="/path/to/Final_Model.joblib",
        )
        active = state.get("rc6_predict_model_identity")
        try:
            expected_path = str(Path(path).expanduser().resolve()) if path.strip() else ""
        except (OSError, RuntimeError, ValueError):
            clear_model()
            st.error("Could not open the model path. Choose an accessible .joblib file.")
            st.stop()
        if active and (active[1] is not None or active[0][0] != expected_path):
            clear_model()
        if not path.strip():
            clear_model()
        else:
            already_applied = active_model_available() and state.get(
                "rc6_predict_model_identity", (None, None))[1] is None
            preview = render_model_preview(path, None, "rc6_predict_preview",
                                           automatic=already_applied)
            if preview is not None and st.button("Use selected model file"):
                if apply_model(path, preview):
                    request_section("predict", "Input and run")
                    st.rerun()
    if active_model_available():
        st.success(f"Active model · rank {state.get('predict_saved_rank', '—')} · "
                   f"{state.soil_mir_predict_model_input}")
    else:
        st.info("Preview and confirm an available model before prediction.")
    st.stop()

if not active_model_available() and section != "Results":
    clear_model()
    state.pop("rc6_predict_preview", None)
    st.warning("Select and confirm an available model in Model first.")
    st.stop()

model_path = state.get("soil_mir_predict_model_input", "")
history_model = state.get("soil_mir_predict_selected_history_model") or {}
if model_path:
    st.caption(f"Model: {model_path} · rank {state.get('predict_saved_rank', '—')} · "
               f"{history_model.get('property', '')} {history_model.get('variant', '')}")

if section == "Input and run":
    spectra_dir = path_widget(
        "External spectra source folder (OPUS / CSV / PerkinElmer .sp)",
        "soil_mir_predict_spectra_input",
        kind="directory", prompt="Choose external spectra folder",
        placeholder="/path/to/external/spectra",
    )
    mode = remember_widget(
        st, "radio", "Prediction mode", key="predict_mode",
        options=["External validation", "Prediction only"], horizontal=True,
        help="External validation uses exact File Name → Sample mapping and measured values. "
             "Prediction only treats each scan as its own sample.",
    )
    reference_excel, reference_sheet = "", ""
    if mode == "External validation":
        reference_excel = path_widget(
            "Reference workbook", "soil_mir_predict_reference_input",
            kind="file", prompt="Choose external reference workbook",
            placeholder="/path/to/reference.xlsx",
        )
        sheet_options = []
        if reference_excel:
            try:
                with pd.ExcelFile(Path(reference_excel).expanduser()) as book:
                    sheet_options = [name for name in book.sheet_names
                                     if name != "Property Metadata"]
            except Exception:
                st.warning("Could not read the reference workbook. Choose a readable Excel file.")
        if sheet_options:
            reference_sheet = remember_widget(
                st, "selectbox", "Reference sheet", key="predict_reference_sheet",
                options=[""] + sheet_options,
                format_func=lambda name: name or "Choose reference sheet",
            )
        else:
            reference_sheet = remember_widget(
                st, "text_input", "Reference sheet", key="predict_reference_sheet",
                placeholder="e.g. TC",
            )
    with st.expander("Change settings"):
        axis_mode = remember_widget(
            st, "selectbox", "OPUS wavenumber axis", key="predict_axis_mode",
            options=(None,) if state.get("rc6_predict_saved_axis")
            else (None, OPUS_NATIVE, OPUS_LEGACY),
            disabled=bool(state.get("rc6_predict_saved_axis")),
            format_func={None: "Match saved model", OPUS_NATIVE: "Declared valid points (NPT)",
                         OPUS_LEGACY: "Legacy array length"}.get,
            help="Models saved before native-axis support use the legacy reader in automatic mode.",
        )
        crop_enabled = remember_widget(st, "checkbox", "Crop input spectra", key="predict_crop")
        crop_min = crop_max = None
        if crop_enabled:
            st.caption("Leave either bound blank to keep that end. Between measured points, "
                       "the crop boundary is projected from the two nearest retained points.")
            lower_col, upper_col = st.columns(2)
            crop_min = remember_widget(
                lower_col, "number_input", "Crop minimum (cm⁻¹)", key="predict_crop_min",
                min_value=0.0, value=None, step=0.01, format="%.4f",
            )
            crop_max = remember_widget(
                upper_col, "number_input", "Crop maximum (cm⁻¹)", key="predict_crop_max",
                min_value=0.0, value=None, step=0.01, format="%.4f",
            )
        if state.get("rc6_predict_saved_axis"):
            extrapolation_mode, max_extrapolation, automatic_limit = "Manual", 0.0, 0.0
            axis_mode = None
            st.caption(f"General A uses the saved {state.rc6_predict_saved_axis} OPUS reader "
                       "and requires measured coverage of the model grid.")
        else:
            extrapolation_mode = remember_widget(
                st, "radio", "Endpoint extrapolation mode", key="predict_extrapolation_mode",
                options=["Automatic", "Manual"], horizontal=True,
            )
            max_extrapolation, automatic_limit = 0.25, 10.0
            if extrapolation_mode == "Automatic":
                automatic_limit = remember_widget(
                    st, "number_input", "Automatic extrapolation safety limit (cm⁻¹)",
                    key="predict_automatic_limit", min_value=0.0, value=10.0, step=0.25,
                    format="%.2f",
                    help="Software guardrail, not a scientifically validated safe limit.",
                )
            else:
                max_extrapolation = remember_widget(
                    st, "number_input", "Maximum endpoint extrapolation (cm⁻¹)",
                    key="predict_manual_limit", min_value=0.0, value=0.25, step=0.05, format="%.2f",
                )
    inputs = (spectra_dir, mode, reference_excel, reference_sheet, axis_mode, crop_min, crop_max)
    limits = (extrapolation_mode, max_extrapolation, automatic_limit)
    if state.get("rc6_predict_inputs") != inputs or state.get("rc6_predict_limits") != limits:
        invalidate_compatibility()
        state.rc6_predict_inputs = inputs
        state.rc6_predict_limits = limits
    output_dir = path_widget(
        "Prediction results directory", "soil_mir_predict_output_input",
        kind="directory", prompt="Choose prediction results folder",
        placeholder="/path/to/results",
        project_area="predictions",
    )
else:
    (
        spectra_dir, mode, reference_excel, reference_sheet, axis_mode, crop_min, crop_max
    ) = state.get("rc6_predict_inputs", ("", "External validation", "", "", None, None, None))
    limits = state.get("rc6_predict_limits", ("Automatic", 0.25, 10.0))
    output_dir = state.get("soil_mir_predict_output_input", "")

project_predictions = project_folder("predictions")
output_ready = bool(output_dir.strip())
output_root = prediction_folder = cache_root = None
output_path_error = None
if section == "Input and run":
    if output_ready:
        try:
            output_root = Path(output_dir).expanduser()
            use_project_leaf = bool(project_predictions) and (
                output_root.resolve() == Path(project_predictions).resolve()
            )
        except (OSError, ValueError, RuntimeError) as exc:
            st.warning("Choose a valid prediction results folder.")
            if project_predictions:
                output_ready = False
            else:
                output_path_error = exc
        else:
            prediction_folder = output_root if use_project_leaf else output_root / "predictions"
            cache_parent = output_root.parent if use_project_leaf else output_root
            proposed_cache = cache_parent / ".soil_mir_cache"
            sources = known_spectra_folders()
            output_ready = show_output_directory(prediction_folder, "Prediction workbooks", *sources)
            if output_ready and show_output_directory(proposed_cache, "Prediction cache", *sources):
                cache_root = proposed_cache
    if cache_root is None:
        cache_root = Path.home() / ".soil_mir_app" / "prediction_cache"
        show_output_directory(cache_root, "Prediction cache", validate=False)


def input_identity():
    if not active_model_available() or not spectra_dir.strip():
        raise ValueError("Select a model and external spectra directory.")
    directory = Path(spectra_dir).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError(f"External spectra folder not found: {directory}")
    reference = None
    reference_id = None
    if mode == "External validation":
        if not reference_excel or not reference_sheet:
            raise ValueError("External validation requires a reference workbook and sheet.")
        try:
            reference_id = (fingerprint(reference_excel), reference_sheet)
            cached = state.get("rc6_predict_reference_frame")
            if not cached or cached[0] != reference_id:
                frame = pd.read_excel(
                    Path(reference_excel).expanduser(), sheet_name=reference_sheet,
                    dtype={"Sample": object, "File Name": object},
                )
                state.rc6_predict_reference_frame = (reference_id, frame)
        except (OSError, ValueError, BadZipFile) as exc:
            raise ValueError(
                "Could not read the reference sheet. Check the workbook and sheet name."
            ) from exc
        reference = state.rc6_predict_reference_frame[1]
        if "File Name" not in reference.columns:
            raise ValueError("Reference sheet is missing the File Name column.")
        names = list(dict.fromkeys(str(value).strip() for value in reference["File Name"]
                                  if str(value).strip()))
        resolved = reference_keys(directory, names)
        paths = [source_path(directory, key) for key in resolved.values()]
    else:
        paths = [source_path(directory, name) for name in list_spectrum_names(directory)]
        if not paths:
            paths = sorted(p for p in directory.iterdir()
                           if p.is_file() and not p.name.startswith("."))
    if not paths:
        raise ValueError("No external spectra files were found.")
    inventory = tuple(fingerprint(path) for path in dict.fromkeys(paths))
    identity = (state.rc6_predict_model_identity, str(directory), inventory, mode,
                reference_id, axis_mode, crop_min, crop_max, limits)
    digest = hashlib.sha256(json.dumps(identity, default=str).encode()).hexdigest()
    return digest, reference


config_id, reference = None, None
try:
    config_id, reference = input_identity()
except (OSError, ValueError, KeyError) as exc:
    if section == "Input and run" and spectra_dir.strip():
        st.warning(str(exc))
    invalidate_compatibility()
except Exception:
    logger.exception("Prediction input inspection failed")
    if section == "Input and run":
        st.error("Could not read the prediction inputs. Check the spectra and reference workbook.")
    invalidate_compatibility()

saved_check = state.get("soil_mir_prediction_compatibility")
if saved_check and saved_check.get("config_id") != config_id:
    invalidate_compatibility()
    saved_check = None
report = saved_check["report"] if saved_check else None
confirmed_signature = None
if report and state.get("rc6_predict_confirmation") == (config_id, report["signature"]):
    confirmed_signature = report["signature"]

check = run = False
if section == "Input and run":
    if report:
        st.subheader("Spectral compatibility")
        if report["compatible"]:
            st.success(report["reason"])
            if report["requires_confirmation"]:
                st.warning("Extrapolation exceeds 0.25 cm⁻¹. Validate the impact on predictions.")
                epoch = state.get("rc6_predict_confirmation_epoch", 0)
                confirm_key = f"predict_confirm_{epoch}_{config_id}_{report['signature']}"
                if confirm_key not in state:
                    state[confirm_key] = confirmed_signature is not None

                def store_confirmation():
                    if state[confirm_key]:
                        state.rc6_predict_confirmation = (config_id, report["signature"])
                    else:
                        state.pop("rc6_predict_confirmation", None)

                confirmed = st.checkbox(
                    "Confirm calculated endpoint extrapolation", key=confirm_key,
                    on_change=store_confirmation,
                )
                confirmed_signature = report["signature"] if confirmed else None
                if confirmed:
                    state.rc6_predict_confirmation = (config_id, report["signature"])
                else:
                    state.pop("rc6_predict_confirmation", None)
        else:
            st.error(report["reason"] + " Review ranges or retrain on shared coverage.")
        with st.expander("Spectral coverage details"):
            show_table(pd.DataFrame(
                [(key, str(value)) for key, value in report["metadata"].items()],
                columns=["Check", "Value"],
            ), hide_index=True)
            show_table(pd.DataFrame(report["files"]), hide_index=True)
    blocked = bool(report and (
        not report["compatible"] or (report["requires_confirmation"] and not confirmed_signature)
    ))
    run_col, check_col = st.columns(2)
    run = run_col.button("Run prediction", type="primary",
                         disabled=not config_id or not output_ready or blocked)
    check = check_col.button("Check only", disabled=not config_id)

if check or run:
    # Recheck source identities immediately before execution.
    try:
        fresh_id, reference = input_identity()
        if fresh_id != config_id:
            invalidate_compatibility()
            raise ValueError("Input files changed. Repeat compatibility check.")
        if check:
            invalidate_compatibility()
            confirmed_signature = None
        if output_path_error is not None:
            raise output_path_error
        if project_predictions:
            protect_spectra(cache_root, *known_spectra_folders())
        if run:
            try:
                output_root.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise ValueError("Choose a prediction results folder you can write to.") from exc
        with st.status("Checking coverage" if check else "Running external prediction",
                       expanded=True) as status:
            result = predict_opus_directory(
                Path(model_path).expanduser(), Path(spectra_dir).expanduser(),
                reference=reference, max_extrapolation_cm1=float(max_extrapolation),
                cache_root=cache_root, opus_axis_mode=axis_mode,
                crop_min_cm1=crop_min, crop_max_cm1=crop_max,
                extrapolation_mode=extrapolation_mode, automatic_limit_cm1=automatic_limit,
                inspect_only=check, require_confirmation=True,
                confirmed_signature=confirmed_signature,
            )
            if input_identity()[0] != config_id:
                raise ValueError(
                    "Input files changed during processing. Repeat compatibility check."
                )
            state.soil_mir_prediction_compatibility = {
                "config_id": config_id, "report": result["compatibility"],
            }
            if check:
                st.rerun()
            bundle = result["bundle"]
            property_name = str(bundle.get("property_name", "prediction"))
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            workbook_path = prediction_folder / (
                f"{timestamp}_{_safe_name(property_name)}_predictions.xlsx"
            )
            try:
                save_prediction_results(
                    result["file_predictions"], result["sample_predictions"], result["metrics"],
                    bundle, workbook_path, model_path,
                    reference_sheet if mode == "External validation" else "",
                    input_metadata=result["input_metadata"], compatibility=result["compatibility"],
                )
            except OSError as exc:
                raise ValueError(
                    "Could not save the workbook. Choose a results folder you can write to."
                ) from exc
            result.update({
                "workbook_path": workbook_path, "mode": mode, "reference_sheet": reference_sheet,
                "max_extrapolation_cm1": result["compatibility"]["tolerance"],
                "rc6_config_id": config_id, "rc6_model_path": model_path,
                "rc6_spectra_dir": spectra_dir, "rc6_reference_excel": reference_excel,
                "rc6_output_dir": output_dir, "rc6_model_label": history_model.get("run_label", ""),
                "rc6_created": timestamp,
            })
            state.soil_mir_prediction_result = result
            state.pop("rc6_predict_failed", None)
            status.update(label="Prediction complete", state="complete", expanded=False)
            request_section("predict", "Results")
            st.rerun()
    except PredictionCompatibilityError as exc:
        invalidate_compatibility()
        state.soil_mir_prediction_compatibility = {"config_id": config_id, "report": exc.report}
        state.rc6_predict_failed = config_id
        st.rerun()
    except (OSError, ValueError, KeyError) as exc:
        invalidate_compatibility()
        state.rc6_predict_failed = config_id
        message = str(exc.args[0]) if isinstance(exc, KeyError) else str(exc)
        if message.startswith("could not convert string to float"):
            message = "Check that absorbance and Reference Value columns contain numbers."
        st.error(message)
    except Exception:
        invalidate_compatibility()
        state.rc6_predict_failed = config_id
        logger.exception("Prediction processing failed")
        st.error("Prediction failed. Check the selected model, spectra and reference workbook.")

if section == "Results":
    result = st.session_state.get(
        "soil_mir_prediction_result"
    )
    if result:
        bundle = result["bundle"]
        current = (config_id is not None and result.get("rc6_config_id") == config_id
                   and result.get("rc6_output_dir") == output_dir
                   and state.get("rc6_predict_failed") != config_id)
        if current:
            st.success("Prediction complete.")
        else:
            st.warning("Historical result — not a prediction for the current input settings.")
        st.caption(f"Source model: {result.get('rc6_model_path', 'Not recorded')} | "
                   f"External spectra: {result.get('rc6_spectra_dir', 'Not recorded')} | "
                   f"Reference sheet: {result.get('reference_sheet') or 'Not used'}")
        st.caption(f"Prediction run: {result.get('rc6_created', 'Not recorded')}")

        workbook_path = Path(
            result.get(
                "workbook_path",
                "",
            )
        ).expanduser()
        if (
            workbook_path
            and workbook_path.parent.is_dir()
        ):
            if st.button(
                "Open results folder",
                key="open_prediction_results_folder",
                type="secondary",
            ):
                try:
                    open_local_folder(
                        workbook_path.parent
                    )
                except Exception as exc:
                    st.error(
                        f"Could not open results folder: {exc}"
                    )

        st.subheader("Model")
        model_a, model_b, model_c, model_d = st.columns(4)
        model_a.metric(
            "Property",
            bundle.get("property_name", ""),
        )
        model_b.metric(
            "PLS rank",
            bundle.get("selected_rank", ""),
        )
        model_c.metric(
            "Preprocessing",
            bundle.get(
                "selected_preprocessing",
                "",
            ),
        )
        model_d.metric(
            "Transform",
            bundle.get(
                "response_transform",
                "",
            ),
        )
        st.caption(
            "Maximum endpoint extrapolation: "
            f"{result.get('max_extrapolation_cm1', 0.25):.2f} cm⁻¹"
        )

        input_metadata = result.get("input_metadata", {})
        if input_metadata:
            st.caption(
                f"OPUS axis: {input_metadata['Prediction OPUS axis mode']} · "
                f"Aligned range: {input_metadata['Aligned minimum (cm⁻¹)']:.4f}–"
                f"{input_metadata['Aligned maximum (cm⁻¹)']:.4f} cm⁻¹"
            )
            if (input_metadata.get("Prediction OPUS axis mode")
                    != input_metadata.get("Model OPUS axis mode")):
                st.info("Prediction used a different OPUS axis method from model calibration.")
        compatibility = result.get("compatibility")
        if compatibility:
            with st.expander("Saved compatibility and extrapolation details"):
                show_table(pd.DataFrame(
                    [(key, str(value)) for key, value in compatibility["metadata"].items()],
                    columns=["Check", "Value"],
                ), hide_index=True)
        metrics = result.get("metrics", {})
        sample_predictions = result[
            "sample_predictions"
        ]
        file_predictions = result[
            "file_predictions"
        ]

        if (
            result.get("mode")
            == "External validation"
            and "Measured" in sample_predictions.columns
        ):
            st.subheader("External validation")
            metric_rows = (
                ("R2", "RMSE", "RPIQ", "Bias"),
                ("RPD", "MAE", "CCC", "Samples", "Spectra"),
            )
            for metric_row in metric_rows:
                for column, key in zip(
                    st.columns(len(metric_row)),
                    metric_row,
                ):
                    value = metrics.get(key, "")
                    label = "R²" if key == "R2" else key
                    if isinstance(value, float):
                        column.metric(
                            label,
                            f"{value:.4g}",
                        )
                    else:
                        column.metric(label, value)

            chart_frame = sample_predictions[
                ["Measured", "Predicted"]
            ].copy()
            st.subheader(
                "Measured vs predicted"
            )
            prediction_plot = (
                measured_vs_predicted_figure(
                    chart_frame["Measured"],
                    chart_frame["Predicted"],
                    title=(
                        f"{bundle.get('property_name', '')} "
                        "— external validation"
                    ),
                    predicted_label="Predicted",
                )
            )
            st.pyplot(
                prediction_plot,
                clear_figure=True,
                use_container_width=False,
            )


            external_residual = (
                chart_frame["Measured"]
                - chart_frame["Predicted"]
            )
            st.subheader(
                "Residuals"
            )
            external_residual_plot = residual_figure(
                chart_frame["Predicted"],
                external_residual,
                title=(
                    f"{bundle.get('property_name', '')} "
                    "— external validation residuals"
                ),
                predicted_label="Predicted",
            )
            st.pyplot(
                external_residual_plot,
                clear_figure=True,
                use_container_width=False,
            )

            st.subheader(
                "Residual distribution"
            )
            external_residual_histogram = (
                residual_distribution_figure(
                    external_residual,
                    title=(
                        f"{bundle.get('property_name', '')} "
                        "— external validation residual distribution"
                    ),
                )
            )
            st.pyplot(
                external_residual_histogram,
                clear_figure=True,
                use_container_width=False,
            )

        st.subheader("Sample predictions")
        show_table(
            sample_predictions,
            use_container_width=True,
            hide_index=True,
        )

        with st.expander(
            "Individual spectrum predictions"
        ):
            show_table(
                file_predictions,
                use_container_width=True,
                hide_index=True,
            )

        workbook_path = result.get(
            "workbook_path"
        )
        if workbook_path:
            workbook_path = Path(workbook_path)
            if workbook_path.is_file():
                st.write(
                    "Saved workbook: "
                    f"{workbook_path}"
                )
                st.download_button(
                    "Download prediction results Excel",
                    data=workbook_path.read_bytes(),
                    file_name=workbook_path.name,
                    mime=(
                        "application/vnd.openxmlformats-"
                        "officedocument.spreadsheetml.sheet"
                    ),
                )

        st.download_button(
            "Download sample predictions CSV",
            data=sample_predictions.to_csv(
                index=False
            ).encode("utf-8"),
            file_name="sample_predictions.csv",
            mime="text/csv",
        )
    else:
        st.info("No completed prediction is available in this session.")
