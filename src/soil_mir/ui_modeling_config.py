"""Persistent configuration drafts, settings, and profiles for Modeling."""
from __future__ import annotations

import math
from copy import deepcopy

import streamlit as st
from soil_mir.ui_modeling_errors import show_modeling_error
from soil_mir.ui_projects import known_spectra_folders, project_folder
from soil_mir.ui_tables import show_table

from soil_mir.ui_state import clear_run_preflight, show_effective_windows

from soil_mir.general_a_settings import (
    GENERAL_A_METHODS,
    SMOOTHING_WINDOWS,
    method_option_label,
    method_support_table,
    uses_window,
    validate_training_options,
)
from soil_mir.config import (
    SpectralConfig,
    ValidationConfig,
)
from soil_mir.preprocessing import (
    LEGACY_PREPROCESSING_NAMES,
)
from soil_mir.methods import (
    VALIDATION_METHOD_LABELS,
    validation_method_label,
)
from soil_mir.services.profiles import (
    PROFILE_WIDGET_KEYS,
    delete_profile,
    list_profiles,
    load_profile,
    profile_directory,
    profile_widget_updates,
    save_profile,
)
from soil_mir.services.projects import check_output_directory, protect_spectra

DEFAULTS = {
    "soil_mir_selected_properties": [],
    "soil_mir_exclude_co2": False,
    "soil_mir_max_rank": 15,
    "soil_mir_validation_methods": [],
    "soil_mir_use_group_stratification": True,
    "soil_mir_region_windows": 10,
    "soil_mir_tolerance": 0.0,
    "soil_mir_sg_window": 17,
    "soil_mir_preprocessing_methods": list(LEGACY_PREPROCESSING_NAMES),
    "soil_mir_sg_polyorder": 2,
    "soil_mir_random_seed": 42,
    "soil_mir_internal_cv_folds": 10,
    "soil_mir_outer_cv_folds": 5,
    "soil_mir_n_repeats": 30,
    "soil_mir_validation_fraction": 0.2,
    "soil_mir_ks_representation": 'raw',
    "soil_mir_ks_pca_variance": 0.99,
    "soil_mir_outer_n_jobs": 4,
    "soil_mir_inner_thread_limit": 1,
    "soil_mir_sg_windows": [],
    "soil_mir_ks_sg_window": 11,
    "soil_mir_ks_axis_mode": 'native_npt',
    "soil_mir_ks_sg_polyorder": 2,
}

DEFAULT_RANGE = (600.0, 4000.0)
PROFILE_SESSION_KEYS = set(PROFILE_WIDGET_KEYS) | {"soil_mir_reference_ranges"}
WIDGET_LIMITS = {
    "cfg_wn_min": (400.0, 4000.0),
    "cfg_wn_max": (400.0, 4000.0),
    "cfg_internal_cv_folds": (2, 20),
    "cfg_outer_cv_folds": (2, 20),
    "cfg_n_repeats": (1, 500),
    "cfg_validation_fraction": (0.05, 0.95),
    "cfg_ks_sg_window": (3, None),
    "cfg_ks_sg_polyorder": (0, None),
    "cfg_ks_pca_variance": (0.50, 0.999),
    "cfg_random_seed": (0, None),
    "cfg_max_rank": (1, 50),
    "cfg_outer_n_jobs": (1, 32),
    "cfg_inner_thread_limit": (1, 8),
}
KS_REPRESENTATIONS = ("raw", "derivative_snv", "pca")
KS_AXIS_LABELS = {"native_npt": "Declared valid points (NPT)",
                  "legacy_array_length": "Historical array length"}
VALIDATION_DESCRIPTIONS = {
    "kfold": "Split soils into folds and test on each fold once.",
    "monte_carlo": "Randomly set aside a new set of soils for each repeat.",
    "loso": "Hold out one soil at a time.",
    "logo": "Hold out one group or treatment at a time. Requires a complete Group column.",
    "kennard_stone": "Use spectral differences to choose a fixed holdout set.",
}
VALIDATION_MORE_OPTIONS = (
    "soil_mir_use_group_stratification", "soil_mir_ks_representation",
    "soil_mir_ks_pca_variance", "soil_mir_ks_sg_window", "soil_mir_ks_axis_mode",
    "soil_mir_ks_sg_polyorder", "soil_mir_random_seed",
)
TRAIN_OPTIONS = (
    "soil_mir_exclude_co2", "soil_mir_max_rank", "soil_mir_preprocessing_methods",
    "soil_mir_sg_window", "soil_mir_sg_windows", "soil_mir_sg_polyorder",
    "soil_mir_outer_n_jobs", "soil_mir_inner_thread_limit",
)


def initialize_configuration():
    state = st.session_state
    for key, default in DEFAULTS.items():
        draft_key = PROFILE_WIDGET_KEYS[key]
        if draft_key not in state:
            state[draft_key] = deepcopy(state.get(key, default))

    pending_range = state.pop(PROFILE_WIDGET_KEYS["soil_mir_wn_range"], None)
    initial_range = pending_range if pending_range is not None else state.get(
        "soil_mir_wn_range", DEFAULT_RANGE
    )
    for key, bound in zip(("cfg_wn_min", "cfg_wn_max"), initial_range):
        if pending_range is not None or key not in state:
            state[key] = float(bound)

    properties = state.get("soil_mir_properties", state.get("soil_mir_selected_properties", []))
    state.cfg_selected_properties = [name for name in state.cfg_selected_properties
                                     if name in properties]


# Existing cfg_* and ref_* keys remain durable drafts, not widget keys.
# Saved profiles and history can still populate them via the existing service.
def cfg_widget(container, kind, label, *args, key, **kwargs):
    widget_key = f"_rc6_cfg_{key}"
    state = st.session_state
    if widget_key not in state or state[widget_key] != state[key]:
        state[widget_key] = deepcopy(state[key])

    def store():
        state[key] = deepcopy(state[widget_key])
        configuration_edited()

    if kind == "number_input" and key in WIDGET_LIMITS:
        kwargs["min_value"], kwargs["max_value"] = WIDGET_LIMITS[key]
    result = getattr(container, kind)(label, *args, key=widget_key, on_change=store, **kwargs)
    state[key] = deepcopy(result)
    return result


def draft(config_key):
    return st.session_state[PROFILE_WIDGET_KEYS[config_key]]


def selected_methods_use_window():
    return any(uses_window(name) for name in draft("soil_mir_preprocessing_methods")
               if name in GENERAL_A_METHODS)


def changed_title(title, count):
    return f"{title} ({count} changed)" if count else title


def validation_changes():
    return sum(draft(key) != DEFAULTS[key] for key in VALIDATION_MORE_OPTIONS)


def training_changes():
    return (
        sum(draft(key) != DEFAULTS[key] for key in TRAIN_OPTIONS)
        + sum(st.session_state[key] != default
              for key, default in zip(("cfg_wn_min", "cfg_wn_max"), DEFAULT_RANGE))
        + sum(bool(str(value).strip()) for bounds in reference_range_inputs().values()
              for value in bounds.values())
    )


def config_bulk_buttons(key, options, *, disabled=False):
    def select_all(selected):
        value = list(options) if selected else []
        if st.session_state[key] != value:
            st.session_state[key] = value
            configuration_edited()

    with st.container(horizontal=True, gap="small"):
        for label, all_selected in (("Select all", True), ("Unselect all", False)):
            st.button(label, key=f"{key}_{all_selected}", on_click=select_all,
                      args=(all_selected,), disabled=disabled)


def config_multiselect(label, options, *, key, bulk_options=None, **kwargs):
    with st.container(key=f"{key}_choices"):
        selected = cfg_widget(st, "multiselect", label, options, key=key, **kwargs)
        config_bulk_buttons(key, options if bulk_options is None else bulk_options,
                            disabled=kwargs.get("disabled", False))
    return selected


def render_validation():
    validation_methods = config_multiselect(
        "Validation methods",
        list(
            VALIDATION_METHOD_LABELS
        ),
        key=PROFILE_WIDGET_KEYS[
            "soil_mir_validation_methods"
        ],
        format_func=validation_method_label,
        help=(
            "Choose one or more outer-validation designs. "
            "The full names shown here are display labels; "
            "saved method keys remain unchanged for compatibility."
        ),
    )
    for method, description in VALIDATION_DESCRIPTIONS.items():
        st.caption(f"**{validation_method_label(method)}** · {description}")
    st.subheader("Validation settings")
    validation_left, validation_right = st.columns(2)

    with validation_left:
        cfg_widget(st, "number_input",
            "Internal CV folds",
            step=1,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_internal_cv_folds"
            ],
        )
        cfg_widget(st, "number_input",
            "Outer K-fold folds",
            step=1,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_outer_cv_folds"
            ],
            disabled=(
                "kfold"
                not in validation_methods
            ),
        )
        cfg_widget(st, "number_input",
            "Monte Carlo repeats",
            step=1,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_n_repeats"
            ],
            disabled=(
                "monte_carlo"
                not in validation_methods
            ),
        )

    with validation_right:
        cfg_widget(st, "number_input",
            "Holdout fraction",
            step=0.05,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_validation_fraction"
            ],
            disabled=(
                not any(
                    method in validation_methods
                    for method in (
                        "monte_carlo",
                        "kennard_stone",
                    )
                )
            ),
        )
    with st.expander(changed_title("More options", validation_changes()),
                     key="modeling_validation_options"):
        cfg_widget(st, "checkbox",
            "Use Group for stratification when available",
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_use_group_stratification"
            ],
            help=(
                "When enabled, K-fold and Monte Carlo use complete Group metadata "
                "for stratification when feasible. When disabled, they ignore Group "
                "and split at the sample level. LOSO and Kennard–Stone are unaffected; "
                "LOGO always requires and uses Group."
            ),
        )
        ks_representation = cfg_widget(st, "selectbox",
            "Kennard–Stone representation",
            KS_REPRESENTATIONS,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_ks_representation"
            ],
            disabled=(
                "kennard_stone"
                not in validation_methods
            ),
        )
        if "kennard_stone" in validation_methods:
            cfg_widget(st, "selectbox", "OPUS axis for Kennard–Stone sampling",
                       tuple(KS_AXIS_LABELS),
                       key=PROFILE_WIDGET_KEYS["soil_mir_ks_axis_mode"],
                       format_func=KS_AXIS_LABELS.get,
                       help="This grid is used only to select the Kennard–Stone soils.")
        if "kennard_stone" in validation_methods and ks_representation == "derivative_snv":
            cfg_widget(st, "number_input", "KS sampling derivative window", step=2,
                       key=PROFILE_WIDGET_KEYS["soil_mir_ks_sg_window"])
            cfg_widget(st, "number_input", "KS sampling polynomial order", step=1,
                       key=PROFILE_WIDGET_KEYS["soil_mir_ks_sg_polyorder"])
        cfg_widget(st, "number_input",
            "KS PCA retained variance",
            step=0.01,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_ks_pca_variance"
            ],
            disabled=(
                "kennard_stone"
                not in validation_methods
                or ks_representation != "pca"
            ),
        )


        cfg_widget(
            st,
            "number_input",
            "Random seed",
            step=1,
            key=PROFILE_WIDGET_KEYS["soil_mir_random_seed"],
        )



def render_settings():
    with st.expander(changed_title("Change settings", training_changes()),
                     key="modeling_train_options"):
        st.markdown("**Training spectral range (cm⁻¹)**")
        lower_col, upper_col = st.columns(2)
        cfg_widget(lower_col, "number_input",
            "Minimum (cm⁻¹)",
            step=0.0001,
            format="%.4f",
            key="cfg_wn_min",
        )
        cfg_widget(upper_col, "number_input",
            "Maximum (cm⁻¹)",
            step=0.0001,
            format="%.4f",
            key="cfg_wn_max",
        )
        st.caption("Only measured points within these bounds enter calibration.")
        cfg_widget(st, "checkbox",
            "Exclude CO₂ region (2300–2400 cm⁻¹)",
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_exclude_co2"
            ],
            help=(
                "Property Metadata takes precedence when "
                "a property-specific setting is available."
            ),
        )

        st.subheader("General A preprocessing")
        prior_methods = draft("soil_mir_preprocessing_methods")
        support = {row["Method"]: row for row in method_support_table()}
        options = list(dict.fromkeys([*GENERAL_A_METHODS, *prior_methods]))
        selected = config_multiselect(
            "Preprocessing methods to compare",
            options, bulk_options=list(GENERAL_A_METHODS),
            key=PROFILE_WIDGET_KEYS["soil_mir_preprocessing_methods"],
            format_func=method_option_label,
        )
        unavailable = [name for name in selected if name not in GENERAL_A_METHODS]
        if unavailable:
            st.warning("Remove or replace unavailable saved choices before training: "
                       + ", ".join(unavailable))
        if any(support.get(name, {}).get("Status") == "Verified App extension" for name in selected):
            st.caption("This candidate set includes App extensions in the General A search.")
        if "2nd Derivative" in selected:
            st.caption(
                "Standalone 2nd Derivative can differ from OPUS at higher ranks in grouped "
                "cross-validation. The 17- and 25-point stress tests first exceeded the "
                "per-spectrum tolerance at rank 11."
            )
        with st.popover("Preprocessing support in this version"):
            show_table(method_support_table(), hide_index=True)
        window_applicable = selected_methods_use_window()
        current_window = draft("soil_mir_sg_window")
        old_order = draft("soil_mir_sg_polyorder")
        if window_applicable and old_order != 2:
            cfg_widget(
                st,
                "selectbox",
                "Derivative polynomial order",
                [old_order, 2],
                key=PROFILE_WIDGET_KEYS["soil_mir_sg_polyorder"],
                format_func=lambda n: "2 (quadratic)" if n == 2 else f"{n} (legacy, replace)",
            )
        windows = sorted(set(SMOOTHING_WINDOWS) | {current_window})
        sg_window = cfg_widget(
            st,
            "selectbox",
            "Savitzky–Golay window",
            windows,
            key=PROFILE_WIDGET_KEYS["soil_mir_sg_window"],
            disabled=not window_applicable,
            format_func=lambda n: (
                f"{n} points" if n in SMOOTHING_WINDOWS else f"{n} points (legacy, replace)"
            ),
        )
        additional_windows = config_multiselect(
            "Additional smoothing windows to compare",
            sorted(set(windows) | set(draft("soil_mir_sg_windows"))),
            key=PROFILE_WIDGET_KEYS["soil_mir_sg_windows"],
            disabled=not window_applicable,
            help="Each window runs a complete General A search inside each training set.",
        )
        if window_applicable:
            st.caption("Smoothing and derivatives use the working grid before region selection. "
                       "Window lengths are in spectral points.")
            show_effective_windows([name for name in selected if name in GENERAL_A_METHODS],
                                   [sg_window, *additional_windows])
        elif selected and not unavailable:
            st.caption("Window length does not apply to the selected methods. Each is searched once.")

        cfg_widget(
            st,
            "number_input",
            "Maximum PLS rank",
            step=1,
            key=PROFILE_WIDGET_KEYS["soil_mir_max_rank"],
        )
        st.caption(
            "General A starts with ten intervals. Each candidate’s PRESS curve determines its rank."
        )
        st.markdown("**Performance settings**")
        st.caption(
            "Outer validation splits can run in parallel. "
            "Keep the inner numerical thread limit at 1 to avoid "
            "nested BLAS/OpenMP oversubscription."
        )
        cfg_widget(st, "number_input",
            "Outer parallel workers",
            step=1,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_outer_n_jobs"
            ],
            help=(
                "Legacy default is 4. A value of 1 runs outer splits "
                "sequentially."
            ),
        )
        cfg_widget(st, "number_input",
            "Inner numerical threads per worker",
            step=1,
            key=PROFILE_WIDGET_KEYS[
                "soil_mir_inner_thread_limit"
            ],
            help=(
                "Legacy default is 1. Increasing this while also using "
                "multiple outer workers can reduce performance."
            ),
        )
        reference_range_inputs(render=True)


def prepare_profile_settings(loaded, available_properties):
    allowed = {key: value for key, value in loaded.items() if key in PROFILE_SESSION_KEYS}
    allowed.setdefault("soil_mir_validation_methods", [])
    allowed.setdefault("soil_mir_selected_properties", [])
    allowed.setdefault("soil_mir_preprocessing_methods", list(LEGACY_PREPROCESSING_NAMES))

    for key, value in allowed.items():
        default = DEFAULTS.get(key)
        if isinstance(default, list):
            item_type = int if key == "soil_mir_sg_windows" else str
            valid = isinstance(value, list) and all(type(item) is item_type for item in value)
        elif type(default) is float:
            valid = type(value) in (int, float) and -math.inf < value < math.inf
        else:
            valid = default is None or type(value) is type(default)
        if not valid:
            raise ValueError(f"Invalid value for {key}.")

    choices = (
        ("soil_mir_validation_methods", VALIDATION_METHOD_LABELS, True),
        ("soil_mir_ks_representation", KS_REPRESENTATIONS, False),
        ("soil_mir_ks_axis_mode", KS_AXIS_LABELS, False),
    )
    for key, options, multiple in choices:
        values = allowed.get(key, DEFAULTS[key])
        if any(value not in options for value in (values if multiple else [values])):
            raise ValueError(f"Unsupported option for {key}.")

    if "soil_mir_wn_range" in allowed:
        bounds = allowed["soil_mir_wn_range"]
        if not isinstance(bounds, list) or len(bounds) != 2:
            raise ValueError("The saved spectral range needs two limits.")
        allowed["soil_mir_wn_range"] = tuple(bounds)
    ranges = allowed.get("soil_mir_reference_ranges", {})
    if not isinstance(ranges, dict) or any(not isinstance(bounds, dict) for bounds in ranges.values()):
        raise ValueError("Invalid reference-value limits.")

    allowed["soil_mir_selected_properties"] = [
        prop for prop in allowed["soil_mir_selected_properties"] if prop in available_properties
    ]
    updates = profile_widget_updates(allowed, available_properties)
    spectral_bounds = dict(zip(("cfg_wn_min", "cfg_wn_max"), updates.get("cfg_wn_range", ())))
    for key, (minimum, maximum) in WIDGET_LIMITS.items():
        if key not in updates and key not in spectral_bounds:
            continue
        value = spectral_bounds.get(key, updates.get(key))
        limit = 2**53 - 1 if maximum is None else maximum
        if type(value) not in (int, float) or not minimum <= value <= limit:
            raise ValueError(f"Out-of-range setting for {key}.")
    return allowed, updates


def render_profiles():
    output_dir = st.session_state.get("soil_mir_output_dir")
    if not output_dir:
        st.caption("Check your data and results folder to use saved profiles.")
        return
    available_properties = st.session_state.get("soil_mir_properties", [])
    with st.popover("Profiles"):
        try:
            profiles = list_profiles(output_dir)
        except Exception as exc:
            show_modeling_error(exc, "Saved profiles could not be listed. Check the results folder.",
                                source="profile")
            return
        if profiles:
            selected_profile = st.selectbox(
                "Profile",
                list(profiles),
                key="configuration_profile_selector",
            )
            load_col, delete_col = st.columns(
                [3, 2]
            )
            with load_col:
                if st.button(
                    "Load profile",
                    key="load_configuration_profile",
                    use_container_width=True,
                ):
                    try:
                        loaded = load_profile(profiles[selected_profile])
                        allowed, updates = prepare_profile_settings(loaded, available_properties)
                    except Exception as exc:
                        show_modeling_error(exc, "The profile could not be loaded. Try another saved profile.",
                                            source="profile")
                    else:
                        clear_run_preflight(st.session_state)
                        st.session_state.pop("soil_mir_resume_run_dir", None)
                        st.session_state.modeling_profile_source = selected_profile
                        st.session_state.loaded_profile_preprocessing = (
                            selected_profile, list(allowed["soil_mir_preprocessing_methods"])
                        )
                        st.session_state.update(allowed)
                        st.session_state.update(updates)
                        st.session_state.pop(
                            "soil_mir_profile_delete_pending",
                            None,
                        )
                        st.session_state.rc6_configuration_dirty = False
                        st.rerun()

            with delete_col:
                if st.button(
                    "Delete profile",
                    key="delete_configuration_profile",
                    use_container_width=True,
                ):
                    st.session_state[
                        "soil_mir_profile_delete_pending"
                    ] = (output_dir, selected_profile)

            pending_folder, pending_delete = st.session_state.get(
                "soil_mir_profile_delete_pending", ("", "")
            )
            if pending_folder != output_dir:
                pending_delete = ""
            if pending_delete:
                if pending_delete not in profiles:
                    st.session_state.pop(
                        "soil_mir_profile_delete_pending",
                        None,
                    )
                    st.rerun()

                st.warning(
                    "Delete configuration profile "
                    f"**{pending_delete}**? "
                    "This deletes only its saved profile JSON. "
                    "Run history, models, and result files are not affected."
                )
                confirm_col, cancel_col = st.columns(
                    2
                )
                with confirm_col:
                    if st.button(
                        "Confirm delete",
                        key="confirm_delete_configuration_profile",
                        type="primary",
                        use_container_width=True,
                    ):
                        try:
                            if project_folder("results"):
                                protect_spectra(profile_directory(output_dir),
                                                *known_spectra_folders())
                            delete_profile(
                                output_dir,
                                pending_delete,
                            )
                        except Exception as exc:
                            st.error(str(exc))
                        else:
                            st.session_state.pop(
                                "soil_mir_profile_delete_pending",
                                None,
                            )
                            st.session_state.pop(
                                "configuration_profile_selector",
                                None,
                            )
                            st.rerun()
                with cancel_col:
                    if st.button(
                        "Cancel",
                        key="cancel_delete_configuration_profile",
                        use_container_width=True,
                    ):
                        st.session_state.pop(
                            "soil_mir_profile_delete_pending",
                            None,
                        )
                        st.rerun()
        else:
            st.caption(
                "No saved profiles yet."
            )


        profile_name = st.text_input(
            "Profile name",
            value="",
            placeholder="e.g. STC-STN nested kfold",
        )
        if st.button(
            "Save as profile",
            disabled=not profile_name.strip(),
        ):
            try:
                values = validate_current_configuration()
                if project_folder("results"):
                    check_output_directory(profile_directory(output_dir),
                                           *known_spectra_folders(), allow_missing=True)
                path = save_profile(
                    output_dir,
                    profile_name,
                    values,
                )
            except Exception as exc:
                st.error(str(exc))
            else:
                apply_configuration(values)
                st.session_state.modeling_profile_source = path.stem
                st.session_state.modeling_profile_notice = f"Saved configuration profile: {path.name}"
                st.rerun()
    if notice := st.session_state.pop("modeling_profile_notice", None):
        st.success(notice)


def render_legacy_settings():
    legacy_windows, legacy_tolerance = draft("soil_mir_region_windows"), draft("soil_mir_tolerance")
    if legacy_windows != 10 or legacy_tolerance != 0:
        st.info(f"The loaded settings used {legacy_windows} initial intervals and "
                f"{legacy_tolerance:g}% RMSE tolerance. New fits start with ten intervals and "
                "choose rank from the PRESS curve. The saved model keeps its original recipe.")
    if selected_methods_use_window() and draft("soil_mir_sg_polyorder") != 2:
        st.warning("The loaded derivative polynomial order requires a replacement. "
                   "Select quadratic order in Change settings.")

    loaded_methods = st.session_state.get("loaded_profile_preprocessing")
    if loaded_methods:
        profile, names = loaded_methods
        with st.expander(f"Preprocessing from saved profile · {profile}"):
            show_table([
                {"Saved method": name, "New training": method_option_label(name),
                 "Action": "Available" if name in GENERAL_A_METHODS else "Replace before training"}
                for name in names
            ], hide_index=True)



def reference_range_inputs(*, render=False):
    saved_reference_ranges = st.session_state.get(
        "soil_mir_reference_ranges",
        {},
    )
    reference_range_inputs = {}
    if render:
        st.subheader("Reference-value filters (optional)")
        st.caption(
            "Leave a field blank for no limit. "
            "Limits are applied separately to each property before validation."
        )
    for property_name in draft("soil_mir_selected_properties"):
        saved = saved_reference_ranges.get(
            property_name,
            {},
        )
        min_key = f"ref_min_{property_name}"
        max_key = f"ref_max_{property_name}"
        if min_key not in st.session_state:
            st.session_state[min_key] = (
                ""
                if saved.get("min") is None
                else str(saved.get("min"))
            )
        if max_key not in st.session_state:
            st.session_state[max_key] = (
                ""
                if saved.get("max") is None
                else str(saved.get("max"))
            )
        if render:
            left_range, right_range = st.columns(2)
            ref_min_text = cfg_widget(left_range, "text_input", f"{property_name} minimum", key=min_key)
            ref_max_text = cfg_widget(
                right_range, "text_input", f"{property_name} maximum", key=max_key
            )
        else:
            ref_min_text = st.session_state[min_key]
            ref_max_text = st.session_state[max_key]
        reference_range_inputs[property_name] = {
            "min": ref_min_text,
            "max": ref_max_text,
        }

    return reference_range_inputs


def parsed_reference_ranges(reference_range_inputs) -> dict:
    parsed = {}
    for property_name, values in reference_range_inputs.items():
        bounds = {}
        for bound in ("min", "max"):
            text = str(values[bound]).strip()
            if not text:
                bounds[bound] = None
                continue
            try:
                value = float(text)
            except ValueError as exc:
                raise ValueError(
                    f"{property_name} {bound} must be numeric or blank."
                ) from exc
            if not math.isfinite(value):
                raise ValueError(
                    f"{property_name} {bound} must be finite or blank."
                )
            bounds[bound] = value

        if (
            bounds["min"] is not None
            and bounds["max"] is not None
            and bounds["min"] > bounds["max"]
        ):
            raise ValueError(
                f"{property_name} minimum must not exceed maximum."
            )
        parsed[property_name] = bounds
    return parsed


def validate_current_configuration() -> dict:
    selected_properties = draft("soil_mir_selected_properties")
    wn_range = (st.session_state["cfg_wn_min"], st.session_state["cfg_wn_max"])
    exclude_co2 = draft("soil_mir_exclude_co2")
    max_rank = draft("soil_mir_max_rank")
    validation_methods = draft("soil_mir_validation_methods")
    region_windows = 10
    tolerance = 0.0
    use_group_stratification = draft("soil_mir_use_group_stratification")
    internal_cv_folds = draft("soil_mir_internal_cv_folds")
    outer_cv_folds = draft("soil_mir_outer_cv_folds")
    n_repeats = draft("soil_mir_n_repeats")
    validation_fraction = draft("soil_mir_validation_fraction")
    ks_representation = draft("soil_mir_ks_representation")
    ks_pca_variance = draft("soil_mir_ks_pca_variance")
    preprocessing_methods = draft("soil_mir_preprocessing_methods")
    sg_window = draft("soil_mir_sg_window")
    sg_polyorder = draft("soil_mir_sg_polyorder")
    random_seed = draft("soil_mir_random_seed")
    outer_n_jobs = draft("soil_mir_outer_n_jobs")
    inner_thread_limit = draft("soil_mir_inner_thread_limit")

    sg_settings = ({"sg_window": int(sg_window), "sg_polyorder": int(sg_polyorder)}
                   if selected_methods_use_window() else {})
    spectral = SpectralConfig(
        wn_min=float(wn_range[0]),
        wn_max=float(wn_range[1]),
        exclude_co2=exclude_co2,
        **sg_settings,
    )
    validation = ValidationConfig(
        methods=tuple(validation_methods),
        max_rank=int(max_rank),
        region_search_n_windows=int(region_windows),
        rmsecv_tolerance_pct=float(tolerance),
        random_seed=int(random_seed),
    )
    spectral.validate()
    validate_training_options({
        "preprocessing_methods": list(preprocessing_methods), "sg_window": sg_window,
        "sg_windows": draft("soil_mir_sg_windows"), "sg_polyorder": sg_polyorder,
        "max_rank": max_rank,
    })
    if "kennard_stone" in validation_methods and ks_representation == "derivative_snv":
        SpectralConfig(sg_window=draft("soil_mir_ks_sg_window"),
                       sg_polyorder=draft("soil_mir_ks_sg_polyorder")).validate()
    validation.validate()

    if not selected_properties:
        raise ValueError("Select at least one property.")
    if not validation_methods:
        raise ValueError("Select at least one validation method.")
    if not 0 < float(validation_fraction) < 1:
        raise ValueError(
            "Holdout fraction must be between 0 and 1."
        )
    if int(outer_n_jobs) < 1:
        raise ValueError(
            "Outer parallel workers must be at least 1."
        )
    if int(inner_thread_limit) < 1:
        raise ValueError(
            "Inner numerical threads must be at least 1."
        )
    return {
        "soil_mir_selected_properties": selected_properties,
        "soil_mir_wn_range": tuple(wn_range),
        "soil_mir_exclude_co2": exclude_co2,
        "soil_mir_max_rank": int(max_rank),
        "soil_mir_validation_methods": validation_methods,
        "soil_mir_use_group_stratification": bool(use_group_stratification),
        "soil_mir_region_windows": int(region_windows),
        "soil_mir_tolerance": float(tolerance),
        "soil_mir_sg_window": int(sg_window),
        "soil_mir_sg_windows": list(draft("soil_mir_sg_windows")),
        "soil_mir_ks_sg_window": int(draft("soil_mir_ks_sg_window")),
        "soil_mir_ks_axis_mode": draft("soil_mir_ks_axis_mode"),
        "soil_mir_ks_sg_polyorder": int(draft("soil_mir_ks_sg_polyorder")),
        "soil_mir_sg_polyorder": int(sg_polyorder),
        "soil_mir_preprocessing_methods": list(preprocessing_methods),
        "soil_mir_random_seed": int(random_seed),
        "soil_mir_internal_cv_folds": int(internal_cv_folds),
        "soil_mir_outer_cv_folds": int(outer_cv_folds),
        "soil_mir_n_repeats": int(n_repeats),
        "soil_mir_validation_fraction": float(validation_fraction),
        "soil_mir_ks_representation": ks_representation,
        "soil_mir_ks_pca_variance": float(ks_pca_variance),
        "soil_mir_outer_n_jobs": int(outer_n_jobs),
        "soil_mir_inner_thread_limit": int(inner_thread_limit),
        "soil_mir_reference_ranges": parsed_reference_ranges(reference_range_inputs()),
    }


def track_configuration_edits():
    state = st.session_state
    if state.get("soil_mir_resume_run_dir") and not state.get("rc6_configuration_dirty"):
        # History already loaded the original configuration. Some older runs
        # omit defaults now required to render the Train controls.
        return
    fields = {key: draft(key) for key in DEFAULTS
              if key not in ("soil_mir_region_windows", "soil_mir_tolerance")}
    fields["soil_mir_wn_range"] = (state.cfg_wn_min, state.cfg_wn_max)
    try:
        parsed = parsed_reference_ranges(reference_range_inputs())
    except ValueError:
        dirty = True
    else:
        saved = state.get("soil_mir_reference_ranges", {})
        dirty = any(state.get(key) != value for key, value in fields.items())
        def nonempty_bounds(ranges):
            return {prop: {key: value for key, value in bounds.items() if value is not None}
                    for prop, bounds in ranges.items()
                    if any(value is not None for value in bounds.values())}

        dirty |= nonempty_bounds(parsed) != nonempty_bounds(saved)
    state.rc6_configuration_dirty = dirty
    if dirty:
        configuration_edited()


def configuration_edited():
    state = st.session_state
    clear_run_preflight(state)
    # A pending resume belongs to the original configuration.
    state.pop("soil_mir_resume_run_dir", None)


def apply_configuration(values):
    state = st.session_state
    if state.get("rc6_configuration_dirty"):
        clear_run_preflight(state)
        state.pop("soil_mir_resume_run_dir", None)
    state.update(values)
    state.rc6_configuration_dirty = False


def render_training_summary():
    state = st.session_state
    methods = ", ".join(draft("soil_mir_preprocessing_methods")) or "None selected"
    co2 = "exclude" if draft("soil_mir_exclude_co2") else "keep"
    profile = state.get("modeling_profile_source") or "None"
    changes = [
        changed_title("Change settings", training_changes()),
        changed_title("Validation options", validation_changes()),
        changed_title("Data options", int(bool(state.get("rc6_value_data_properties")))),
    ]
    changed = [name for name in changes if " changed)" in name]
    st.markdown(
        f"**{methods}** · {state.cfg_wn_min:g}–{state.cfg_wn_max:g} cm⁻¹ · "
        f"CO₂ {co2} by default · ranks 1–{draft('soil_mir_max_rank')} · Profile {profile}"
        + (f" · {', '.join(changed)}" if changed else "")
    )
