"""Interactive validation charts with static downloads from the existing figures."""
from io import BytesIO

import matplotlib.pyplot as plt
import plotly.graph_objects as go
import streamlit as st

from soil_mir.plotting import (
    measured_vs_predicted_figure,
    rank_selection_figure,
    residual_distribution_figure,
    residual_figure,
)
from soil_mir.ui_spectra_charts import PLOTLY_CONFIG, style_plot


def _render(chart, figure, key):
    try:
        axes = figure.axes[0]
        chart.update_layout(title=axes.get_title(), xaxis_title=axes.get_xlabel(),
                            yaxis_title=axes.get_ylabel(), dragmode="zoom", showlegend=True)
        with BytesIO() as png:
            figure.savefig(png, format="png", dpi=300, facecolor="white")
            data = png.getvalue()
    finally:
        plt.close(figure)
    style_plot(chart, dark=st.context.theme.type == "dark")
    st.plotly_chart(chart, theme="streamlit", config=PLOTLY_CONFIG, key=key)
    st.download_button("Download figure (PNG)", data=data,
                       file_name=f"{key.replace('_', '-')}.png", mime="image/png",
                       key=f"{key}_png", on_click="ignore")


def show_measured_vs_predicted(measured, predicted, *, title, predicted_label, key):
    st.subheader("Measured vs predicted")
    figure = measured_vs_predicted_figure(measured, predicted, title=title,
                                          predicted_label=predicted_label)
    bounds = figure.axes[0].get_xlim()
    chart = go.Figure([
        go.Scatter(x=list(measured), y=list(predicted), mode="markers", opacity=0.7,
                   showlegend=False),
        go.Scatter(x=bounds, y=bounds, mode="lines", name="1:1 line", line_dash="dash"),
    ])
    chart.update_xaxes(range=bounds, constrain="domain")
    chart.update_yaxes(range=bounds, scaleanchor="x", scaleratio=1, constrain="domain")
    # The equal-axis square shrinks to the default height; give it room.
    chart.update_layout(height=620)
    _render(chart, figure, key)


def show_residuals(predicted, residual, *, title, predicted_label, key):
    st.subheader("Residuals")
    figure = residual_figure(predicted, residual, title=title, predicted_label=predicted_label)
    chart = go.Figure(go.Scatter(x=list(predicted), y=list(residual), mode="markers", opacity=0.7,
                                 showlegend=False))
    chart.add_hline(y=0, name="Zero residual", line_dash="dash", line_color="#808080",
                    showlegend=True)
    chart.update_yaxes(range=figure.axes[0].get_ylim())
    _render(chart, figure, key)


def show_residual_distribution(residual, *, title, key):
    st.subheader("Residual distribution")
    figure = residual_distribution_figure(residual, title=title)
    # Use the exact bins and counts in the static histogram.
    bins = figure.axes[0].patches
    chart = go.Figure(go.Bar(
        x=[bar.get_x() + bar.get_width() / 2 for bar in bins],
        width=[bar.get_width() for bar in bins],
        y=[bar.get_height() for bar in bins], showlegend=False,
    ))
    chart.add_vline(x=0, name="Zero residual", line_dash="dash", line_color="#808080",
                    showlegend=True)
    chart.update_xaxes(range=figure.axes[0].get_xlim())
    _render(chart, figure, key)


def show_rank_selection(table, *, title, key):
    figure = rank_selection_figure(table, title=title)
    chart = go.Figure([
        go.Scatter(x=list(table["Rank"]), y=list(table["RMSEE"]), mode="lines+markers",
                   name="RMSEE", line_color="#E8A33D"),
        go.Scatter(x=list(table["Rank"]), y=list(table["RMSECV"]), mode="lines+markers",
                   name="RMSECV", line_color="#4C8BD6"),
    ])
    for rank in table.loc[table["Recommended"].astype(bool), "Rank"]:
        chart.add_vline(x=float(rank), name="Recommended rank", line_dash="dash",
                        line_color="#808080", showlegend=True)
    chart.update_xaxes(dtick=1)
    _render(chart, figure, key)
