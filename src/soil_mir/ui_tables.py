"""Every app table goes through here so its identity columns stay in view while scrolling."""
from __future__ import annotations

import pandas as pd
import streamlit as st
from pandas.io.formats.style import Styler

from soil_mir.table_layout import pinned_columns


def _frame(data):
    if isinstance(data, Styler):
        return data.data
    if isinstance(data, pd.Series):
        return data.to_frame()
    return data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)


def _pin(data, column_config):
    config = dict(column_config or {})
    for column in pinned_columns(_frame(data)):
        if column in config and config[column] is None:  # A hidden column stays hidden.
            continue
        entry = config.get(column)
        if isinstance(entry, str):
            entry = {"label": entry}
        config[column] = {**(entry or {}), "pinned": True}
    return config


def show_table(data, *, container=None, column_config=None, **kwargs):
    """st.dataframe with the leading identity columns pinned."""
    return (container or st).dataframe(data, column_config=_pin(data, column_config), **kwargs)


def edit_table(data, *, container=None, column_config=None, **kwargs):
    """st.data_editor with the leading identity columns pinned."""
    return (container or st).data_editor(data, column_config=_pin(data, column_config), **kwargs)
