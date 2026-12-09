"""Session project and path defaults shared by the workflow pages."""
from pathlib import Path

import streamlit as st

from soil_mir.services.projects import PROJECT_FOLDERS, check_output_directory
from soil_mir.ui_state import reset_remembered


def project_folder(area):
    root = st.session_state.get("soil_mir_project")
    return str(Path(root) / PROJECT_FOLDERS[area]) if root else ""


def known_spectra_folders():
    state = st.session_state
    desktop = state.get("cleanup_desktop")
    return (
        state.get("soil_mir_spectra_dir"),
        state.get("rc6_value_soil_mir_spectra_input"),
        state.get("rc6_value_qc_dir"),
        state.get("soil_mir_predict_spectra_input"),
        state.get("cleanup_path_drafts", {}).get("newSession", {}).get("spectra"),
        desktop.state.get("spectra_dir") if desktop is not None else None,
    )


def keep_project_path(key):
    """A typed or browsed value takes precedence over subsequent project defaults."""
    st.session_state[f"project_default_{key}"] = None


def apply_project_default(key, area, *, plain=False, chosen=False, suggested=None):
    """Refresh an implicit path when the active project changes or closes."""
    state = st.session_state
    saved = key if plain else f"rc6_value_{key}"
    marker = f"project_default_{key}"
    current = state.get(saved, "")
    previous = state.get(marker, "")
    follows_default = previous is not None and current == previous
    default = project_folder(area)
    if default and suggested is not None:
        default = suggested
    if (chosen or follows_default) and current != default:
        if plain:
            state[saved] = default
        else:
            reset_remembered(key, default)
        state[marker] = default
    elif chosen:
        state[marker] = default


def current_results_button(key, area, *, button_key, plain=False):
    """Use the project's results or the current Modeling results on request."""
    project_results = project_folder(area)
    results = project_results or st.session_state.get("soil_mir_output_dir", "")
    chosen = st.button("Use current project results", key=button_key, disabled=not results)
    if chosen and not project_results:
        if plain:
            st.session_state[key] = results
        else:
            reset_remembered(key, results)
        keep_project_path(key)
    else:
        apply_project_default(key, area, plain=plain, chosen=chosen)


def show_output_directory(path, label, *spectra_folders, allow_missing=True, validate=True):
    """Show the effective destination and apply the existing project checks when requested."""
    if not path:
        return False
    check = validate and bool(st.session_state.get("soil_mir_project"))
    try:
        st.caption(f"{label} · {Path(path).expanduser().resolve()}")
        if check:
            check_output_directory(path, *spectra_folders, allow_missing=allow_missing)
    except (OSError, ValueError, RuntimeError) as exc:
        st.warning(f"{label}: {exc}")
        return not check
    return True
