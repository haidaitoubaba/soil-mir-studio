import streamlit as st

from soil_mir.ui_modeling_config import (
    initialize_configuration, render_legacy_settings, render_profiles, render_settings,
    render_training_summary, render_validation, track_configuration_edits,
)
from soil_mir.ui_modeling_data import render_data, render_properties
from soil_mir.ui_modeling_results import render_results
from soil_mir.ui_modeling_train import render_active_validation, render_outcome, render_preflight
from soil_mir.ui_projects import known_spectra_folders, show_output_directory
from soil_mir.ui_state import request_section, section_navigation


st.title("Modeling")
section = section_navigation("modeling")
initialize_configuration()
state = st.session_state
active = state.get("soil_mir_active_validation_job")
if active and section not in ("Train", "Results"):
    st.info("Training uses the settings you started with. Open Train for progress or to cancel.")

if section == "Data":
    render_data()
elif section == "Properties":
    render_properties()
    track_configuration_edits()
elif section == "Validation":
    render_validation()
    track_configuration_edits()
    if not active and state.get("rc6_data_applied_paths"):
        render_training_summary()
        if st.button("Check and train", key="modeling_validation_train", type="primary"):
            state.modeling_train_requested = True
            request_section("modeling", "Train")
            st.rerun()
elif section == "Train":
    if output := state.get("soil_mir_output_dir"):
        show_output_directory(output, "Training results", *known_spectra_folders())
    if active:
        render_active_validation()
    else:
        summary, profiles = st.columns([5, 1], vertical_alignment="center")
        with summary:
            render_training_summary()
        with profiles:
            render_profiles()
        render_legacy_settings()
        render_settings()
        track_configuration_edits()
        render_outcome()
        left, right = st.columns(2)
        train = left.button("Check and train", type="primary")
        check = right.button("Check only")
        requested = state.pop("modeling_train_requested", False)
        action = "train" if train or requested else "check" if check else None
        render_preflight(action)
else:
    if active:
        render_active_validation()
    render_results()
