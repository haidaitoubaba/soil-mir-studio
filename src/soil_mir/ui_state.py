"""Shared UI navigation and durable widget values for the Streamlit pages."""
from copy import deepcopy

import streamlit as st

from soil_mir.services import local_paths
from soil_mir.ui_navigation import ICONS, MODELING_PAGE, section_key, tile_button


SECTIONS = {
    "modeling": ("Data", "Properties", "Validation", "Train", "Results"),
    "qc": ("Setup", "Samples", "Compare", "Export", "Calibration"),
    "qc_compare": ("Repeat-scan QC", "Cross-setting"),
    "qc_cross": ("By sample", "Preprocessing methods"),
    "qc_method_values": ("Method summary", "Per-sample values"),
    "qc_export": ("Reports", "Review snapshots", "Spectral files"),
    "modeling_results": ("Overview", "Diagnostics", "Detailed Results", "Export"),
    "modeling_diagnostics": ("Fit", "Residuals", "Rank & splits"),
    "modeling_detailed_results": (
        "Validation predictions", "Outer split details", "Final calibration search",
    ),
    "predict": ("Model", "Input and run", "Results"),
    "predict_results": ("Predictions", "Validation", "Model & coverage"),
    "history": ("Run Library", "Run Details", "Saved Models", "Management"),
}


def valid_choice(value, options, default=None):
    """Resolve a stale selection without relying on the presentation label."""
    if value in options:
        return value
    if default in options:
        return default
    return options[0] if options else None


def request_section(page, section):
    """Request a navigation change before the next widget construction."""
    if section not in SECTIONS[page]:
        raise ValueError(f"Unknown section {page}: {section}")
    st.session_state[f"rc6_requested_section_{page}"] = section


def open_modeling(section):
    request_section("modeling", section)
    if section == "Results":
        request_section("modeling_results", "Overview")
    st.switch_page(MODELING_PAGE)


def section_navigation(page, *, disabled=(), compact=False):
    """Only callers' selected section should be rendered; preserve on return."""
    options = SECTIONS[page]
    saved = f"rc6_section_{page}"
    requested = st.session_state.pop(f"rc6_requested_section_{page}", None)
    previous = requested if requested is not None else st.session_state.get(saved)
    if page == "qc":
        previous = {"Overview": "Samples", "Review": "Samples", "Diagnostics": "Compare"}.get(
            previous, previous,
        )
    if page == "predict" and previous in ("Input Data", "Compatibility", "Prediction"):
        previous = "Input and run"
    current = valid_choice(previous, options)
    st.session_state[saved] = current
    available = [option for option in options if option not in disabled]
    current = valid_choice(current, available)
    if compact:
        row = st.container(horizontal=True, gap="small")
        for value in available:
            row.button(value, key=section_key(page, value),
                       type="primary" if value == current else "secondary",
                       on_click=request_section, args=(page, value))
    else:
        for col, value in zip(st.columns(len(options)), options):
            tile_button(col, value, ICONS[value], key=section_key(page, value),
                        selected=value == current, disabled=value in disabled,
                        on_click=request_section, args=(page, value))
        st.divider()
    return current


NEXT_STEP_PAGES = ("qc", "modeling", "predict")


def next_step(page, current):
    """Show a bottom-of-step button that only switches to the following step."""
    if page not in NEXT_STEP_PAGES:
        raise ValueError(f"{page} is not a step-by-step page")
    steps = SECTIONS[page]
    position = steps.index(current)
    if position + 1 == len(steps):
        return
    following = steps[position + 1]
    st.divider()
    st.button(f"Next: {following}", key=f"rc7_next_{page}_{current}",
              on_click=request_section, args=(page, following))


def browse_button(container, *, key, kind, prompt):
    if container.button("Browse…", key=key, use_container_width=True, wrap=True):
        try:
            return local_paths.choose_local_path(kind, prompt=prompt)
        except (OSError, RuntimeError) as exc:
            st.warning(str(exc))
    return None


def show_effective_windows(methods, requested_windows):
    from soil_mir.general_a_settings import SMOOTHING_WINDOWS, effective_window_groups

    for requested in dict.fromkeys(requested_windows):
        if requested not in SMOOTHING_WINDOWS:
            continue
        for actual, names in effective_window_groups(methods, requested).items():
            if actual != requested:
                st.caption(f"Global setting {requested} points · {actual}-point derivative "
                           f"window for {', '.join(names)}.")


def remember_widget(container, kind, label, *, key, on_change=None, **kwargs):
    """Preserve an ordinary input when its widget is absent on a later rerun.

    Business values have independent keys. Call only for user-editable values,
    not buttons, uploaders, editor deltas, or one-time safety confirmations.
    Pass the remembered value as the default too so the browser restores it on reappearance.
    """
    saved = f"rc6_value_{key}"
    widget = f"_rc6_value_{key}"
    state = st.session_state
    options = kwargs.get("options")
    if saved in state:
        value = deepcopy(state[saved])
        if options is not None:
            if kind == "multiselect":
                value = [item for item in value if item in options]
            elif kwargs.get("index", 0) is None:
                value = value if value in options else None
            else:
                value = valid_choice(value, options)
        if widget not in state or state[widget] != value:
            state[widget] = value
        if kind in {
            "number_input", "text_input", "text_area", "slider", "checkbox", "toggle",
            "date_input", "time_input", "color_picker",
        }:
            kwargs["value"] = value
        elif kind in {"selectbox", "radio"} and options is not None:
            if len(options) and (value is not None or kwargs.get("index", 0) is not None):
                kwargs["index"] = list(options).index(value)
        elif kind == "multiselect":
            kwargs["default"] = value

    def commit_value():
        state[saved] = deepcopy(state[widget])
        if on_change is not None:
            on_change()

    result = getattr(container, kind)(label, key=widget, on_change=commit_value, **kwargs)
    state[saved] = deepcopy(result)
    return result


def reset_remembered(key, value):
    """Reset the persistent and transient value before rendering the widget."""
    st.session_state[f"rc6_value_{key}"] = deepcopy(value)
    st.session_state.pop(f"_rc6_value_{key}", None)


def bulk_selection_buttons(key, checkbox_keys=(), *, options=(), disabled=False):
    """Update only the adjacent selection, before its widgets render again."""
    def select_all(selected):
        if checkbox_keys:
            for item in checkbox_keys:
                reset_remembered(item, selected)
        else:
            reset_remembered(key, list(options) if selected else [])

    with st.container(horizontal=True, gap="small"):
        st.button("Select all", key=f"{key}_select_all", on_click=select_all, args=(True,),
                  wrap=True, disabled=disabled)
        st.button("Unselect all", key=f"{key}_unselect_all", on_click=select_all, args=(False,),
                  wrap=True, disabled=disabled)


def qc_multiselect(label, *, key, options, **kwargs):
    with st.container(key=f"{key}_choices"):
        selected = remember_widget(st, "multiselect", label, key=key, options=options, **kwargs)
        bulk_selection_buttons(key, options=options)
    return selected


def clear_run_preflight(state):
    state.pop("modeling_continue_signature", None)
    for key in ("table", "datasets", "passed", "signature", "review", "notices"):
        state.pop(f"soil_mir_preflight_{key}", None)
