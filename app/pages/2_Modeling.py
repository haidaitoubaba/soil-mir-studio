import streamlit as st

from soil_mir.ui_modeling_config import (
    initialize_configuration, render_legacy_settings, render_profiles, render_settings,
    render_training_summary, render_validation, track_configuration_edits,
)
from soil_mir.ui_modeling_data import render_data, render_properties
from soil_mir.ui_modeling_results import render_results
from soil_mir.ui_modeling_train import render_active_validation, render_outcome, render_preflight
from soil_mir.ui_projects import known_spectra_folders, show_output_directory
from soil_mir.ui_state import next_step, section_navigation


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
elif section == "Train":
    if not active and st.toggle("Fixed Model Comparison", key="use_fixed_loso"):
        from soil_mir.ui_fixed_comparison import render_fixed
        render_fixed()
        st.stop()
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
        render_preflight()
        render_outcome()
else:
    if active:
        render_active_validation()
    render_results()

next_step("modeling", section)
