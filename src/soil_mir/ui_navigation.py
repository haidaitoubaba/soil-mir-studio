"""Native, local navigation definitions for RC7."""
from __future__ import annotations

import inspect
from urllib.parse import quote

import streamlit as st

from soil_mir.user_manual import open_manual


MODELING_PAGE = "pages/2_Modeling.py"
LEGACY_MODELING_PAGES = (
    "pages/1_Data.py",
    "pages/2_Configuration.py",
    "pages/3_Run.py",
    "pages/4_Results.py",
)


# Material Symbols are shipped by Streamlit, not fetched from an external CDN.
PAGES = (
    ("home", "Home", None, "home"),
    ("qc", "Spectral QC", "pages/1_Spectral_QC.py", "document_scanner"),
    ("cleanup", "Cleanup", "pages/1_Cleanup.py", "cleaning_services"),
    ("modeling", "Modeling", MODELING_PAGE, "database"),
    ("predict", "Predict", "pages/5_Predict.py", "my_location"),
    ("history", "Run History", "pages/6_Run_History.py", "history"),
)

ICONS = {
    "Data": "folder_open",
    "Properties": "table_chart",
    "Train": "play_arrow",
    "Setup": "settings",
    "Overview": "dashboard",
    "Diagnostics": "monitoring",
    "Samples": "fact_check",
    "Compare": "compare_arrows",
    "Repeat-scan QC": "fact_check",
    "Cross-setting": "compare_arrows",
    "Export": "download",
    "Calibration": "science",
    "Validation": "verified_user",
    "Detailed Results": "table_chart",
    "Model": "layers",
    "Input and run": "play_arrow",
    "Results": "bar_chart",
    "Run Library": "library_books",
    "Run Details": "description",
    "Saved Models": "layers",
    "Management": "settings",
}


def material(name):
    return f":material/{name}:"


def section_key(page, section):
    return f"rc7_nav_{page}_{section}"


def tile_label(label, icon, selected=False):
    """Use a Markdown hard break to place the label below the icon."""
    return f"{material(icon)}  \n" + (f"**{label}**" if selected else label)


def tile_button(container, label, icon, *, key, selected, on_click=None, args=(), disabled=False):
    kwargs = {
        "key": key, "help": label, "type": "primary" if selected else "secondary",
        "use_container_width": True, "on_click": on_click, "args": args, "disabled": disabled,
    }
    # Older supported Streamlit versions wrap labels by default.
    if "wrap" in inspect.signature(st.button).parameters:
        kwargs["wrap"] = True
    return container.button(tile_label(label, icon, selected), **kwargs)


COMPACT_KEY = "sidebar_compact"
COMPACT_PARAM = ("nav", "compact")
COMPACT_WIDTH = 72
# Selectors for the Streamlit elements styled in the compact sidebar.
SIDEBAR_SELECTORS = {
    "sidebar": '[data-testid="stSidebar"]',
    "sidebar_content": '[data-testid="stSidebarContent"]',
    "content": '[data-testid="stSidebarUserContent"]',
    "element": '[data-testid="stElementContainer"]',
    "link": '[data-testid="stPageLink-NavLink"]',
    "link_text": '[data-testid="stPageLink-NavLink"] [data-testid="stMarkdownContainer"]',
    "divider": "hr",
    "toggle": ".st-key-sidebar_compact_toggle button",
    "resize": '[data-testid="stSidebarResizeHandle"]',
}


RUNNING_ICON_SELECTORS = {
    "icon": '[data-testid="stStatusWidgetRunningIcon"]',
    "hidden": ('[data-testid="stStatusWidgetRunningManIcon"]',
               '[data-testid="stStatusWidgetNewYearsIcon"]'),
}
# Mid green readable on both the light (#FFFFFF) and dark (#121A17) backgrounds.
RUNNING_ICON_COLOR = "#3D8A62"
# One period of a small spectrum-like trace; it starts and ends at the same height so the
# repeated background scrolls without a jump.
RUNNING_ICON_PATH = (
    "M0 14 L3 13 L5 6 L7 12 L10 11 L12 3 L14 12 L17 13 L19 8 L21 13 L24 12 L26 9 L28 14"
)


def running_icon_css():
    """Show a moving spectrum trace instead of Streamlit's sports icons while the app works."""
    icon = RUNNING_ICON_SELECTORS["icon"]
    svg = quote(
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 28 20'>"
        f"<path d='{RUNNING_ICON_PATH}' fill='none' stroke='{RUNNING_ICON_COLOR}' "
        "stroke-width='1.6' stroke-linejoin='round' stroke-linecap='round'/></svg>"
    )
    # Percent-encoded so no "<" reaches the <style> block, which the HTML sanitizer would strip.
    return (
        "<style>"
        f'{", ".join(RUNNING_ICON_SELECTORS["hidden"])} {{display: none !important;}}'
        f"{icon} {{display: flex; align-items: center; justify-content: center;}}"
        f'{icon}::before {{content: ""; display: block; width: 28px; height: 20px; '
        f'background: url("data:image/svg+xml,{svg}") repeat-x 0 0 / 28px 20px; '
        "animation: soil-mir-spectrum 1.4s linear infinite;}"
        "@keyframes soil-mir-spectrum {from {background-position-x: 0;} "
        "to {background-position-x: -28px;}}"
        f"@media (prefers-reduced-motion: reduce) {{{icon}::before {{animation: none;}}}}"
        "</style>"
    )


def compact_css():
    """Narrow the icon-only sidebar and centre its links, toggle and dividers."""
    s = {key: f'{SIDEBAR_SELECTORS["sidebar"]} {value}' for key, value in
         SIDEBAR_SELECTORS.items() if key != "sidebar"}
    width = f"{COMPACT_WIDTH}px"
    return (
        "<style>"
        f'{SIDEBAR_SELECTORS["sidebar"]} {{width: {width} !important; '
        f"min-width: {width} !important; max-width: {width} !important;}}"
        f'{s["sidebar_content"]} {{padding-left: 0 !important; padding-right: 0 !important;}}'
        f'{s["content"]} {{padding-left: 0 !important; padding-right: 0 !important;}}'
        f'{s["content"]} {SIDEBAR_SELECTORS["element"]} {{display: flex !important; '
        "justify-content: center !important; width: 100% !important;}"
        f'{s["link_text"]} {{display: none !important;}}'
        f'{s["link"]} {{width: 40px !important; min-height: 32px; padding: 0 !important; '
        "justify-content: center !important; margin-left: auto !important; "
        "margin-right: auto !important; gap: 0 !important;}"
        f'{s["divider"]} {{width: 32px !important; margin-left: auto !important; '
        "margin-right: auto !important;}"
        f'{s["toggle"]} {{width: 40px !important; min-width: 40px !important; '
        "margin-left: auto !important; margin-right: auto !important; "
        "justify-content: center !important;}"
        f'{s["resize"]} {{display: none !important;}}'
        "</style>"
    )


def _sync_compact():
    """Session state holds the mode across pages; ?nav=compact keeps it after a refresh."""
    state, params = st.session_state, st.query_params
    if COMPACT_KEY not in state:
        state[COMPACT_KEY] = params.get(COMPACT_PARAM[0]) == COMPACT_PARAM[1]
    compact = state[COMPACT_KEY]
    if compact and params.get(COMPACT_PARAM[0]) != COMPACT_PARAM[1]:
        params[COMPACT_PARAM[0]] = COMPACT_PARAM[1]
    elif not compact and COMPACT_PARAM[0] in params:
        del params[COMPACT_PARAM[0]]
    return compact


def _toggle_compact():
    st.session_state[COMPACT_KEY] = not st.session_state.get(COMPACT_KEY, False)


def _open_help(page):
    try:
        open_manual(page)
    except Exception as exc:  # Shown in the sidebar; the manual is optional for the work.
        st.session_state["sidebar_help_error"] = str(exc)


def render_sidebar(home):
    """Register routes and show a single sidebar link for Modeling."""
    pages = [
        (identifier, title, st.Page(home if path is None else path, title=title,
                                    default=path is None), icon)
        for identifier, title, path, icon in PAGES
    ]
    legacy = [st.Page(path) for path in LEGACY_MODELING_PAGES]
    active = st.navigation([page for _, _, page, _ in pages] + legacy, position="hidden")
    compact = _sync_compact()
    st.html(running_icon_css())
    with st.sidebar:
        st.button("", key="sidebar_compact_toggle", type="tertiary", on_click=_toggle_compact,
                  icon=material("left_panel_open" if compact else "left_panel_close"),
                  help="Show page names" if compact else "Show icons only")
        if compact:
            st.markdown(compact_css(), unsafe_allow_html=True)
        else:
            st.markdown(f"### {material('eco')} Soil MIR Studio")
            st.caption("Workspace")
        for identifier, title, page, icon in pages:
            if identifier in ("cleanup", "predict"):
                st.divider()
            if identifier == "cleanup" and not compact:
                st.caption("Calibration")
            # Native page links handle active-page styling and routing.
            st.page_link(page, label=title, icon=material(icon),
                         help=title, use_container_width=True)
        st.divider()
        current = next((identifier for identifier, _, page, _ in pages
                        if page.url_path == active.url_path), "modeling")
        st.button("" if compact else "Help", key="sidebar_help", type="tertiary",
                  icon=material("help"), help="Open the User Manual",
                  on_click=_open_help, args=(current,))
        if error := st.session_state.pop("sidebar_help_error", None):
            st.error(error)
        if not compact:
            st.caption(f"{material('hard_drive')} Local workspace")
    return active
