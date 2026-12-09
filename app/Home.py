from __future__ import annotations

from pathlib import Path

import streamlit as st

from soil_mir.services.projects import prepare_project, recent_projects, remember_project
from soil_mir.ui_navigation import PAGES, render_sidebar, tile_button
from soil_mir.ui_projects import known_spectra_folders
from soil_mir.ui_state import browse_button, request_section


st.set_page_config(
    page_title="Soil MIR Studio", page_icon=":material/eco:", layout="wide",
    initial_sidebar_state="expanded",
)


def select_project(value, *, create=False):
    try:
        root = prepare_project(value, create=create, spectra_folders=known_spectra_folders())
    except (OSError, ValueError, RuntimeError) as exc:
        st.error(str(exc))
        return
    st.session_state.soil_mir_project = str(root)
    try:
        remember_project(root)
    except OSError:
        st.session_state.project_notice = "Project opened. Could not save it to Recent projects."
    st.rerun()


def render_home():
    st.title("Soil MIR Studio")
    if notice := st.session_state.pop("project_notice", None):
        st.warning(notice)
    if active := st.session_state.get("soil_mir_project"):
        st.caption(f"Current project · {active}")
        if st.button("Close project"):
            del st.session_state.soil_mir_project
            st.rerun()

    if recents := recent_projects():
        st.subheader("Recent projects")
        for index, path in enumerate(recents):
            if st.button(Path(path).name, key=f"recent_project_{index}", help=path,
                         disabled=path == active):
                select_project(path)

    with st.expander("New or open a project"):
        name_col, create_col = st.columns([4, 1], vertical_alignment="bottom")
        name = name_col.text_input("Project name", key="new_project_name")
        if create_col.button("Create project", disabled=not name.strip(), width="stretch"):
            select_project(name, create=True)
        path_col, browse_col, open_col = st.columns([3, 1, 1], vertical_alignment="bottom")
        chosen = browse_button(browse_col, key="browse_project", kind="directory",
                               prompt="Choose a Soil MIR Studio project folder")
        if chosen is not None:
            st.session_state.open_project_path = str(chosen)
        path = path_col.text_input("Project folder", key="open_project_path")
        if open_col.button("Open project", disabled=not path.strip(), width="stretch"):
            select_project(path)

    tasks = {
        "qc": ("Check spectra (QC)", "Setup"),
        "cleanup": ("Clean up data", None),
        "modeling": ("Build a model", "Data"),
        "predict": ("Predict", "Model"),
    }
    pages = [(identifier, path, icon) for identifier, _, path, icon in PAGES if identifier in tasks]
    for col, (identifier, path, icon) in zip(st.columns(len(pages)), pages):
        label, section = tasks[identifier]
        if tile_button(col, label, icon, key=f"home_{identifier}", selected=False):
            if section is not None:
                request_section(identifier, section)
            st.switch_page(path)


render_sidebar(render_home).run()
