from __future__ import annotations

import numpy as np
import pandas as pd


RANK_CANDIDATE_FIELDS = ("Region", "Preprocessing", "Smoothing points", "Trial", "Phase")


def selected_candidate_rows(search, settings):
    """Match the saved candidate, including blank windows and trial IDs."""
    selected = pd.Series(True, index=search.index)
    for field in RANK_CANDIDATE_FIELDS:
        if field in search and field in settings:
            value = settings[field]
            selected &= search[field].isna() if pd.isna(value) else search[field].eq(value)
    return search.loc[selected]


def selected_rank_path(search, settings):
    """Return the successful ranks for the saved candidate, including window-free recipes."""
    candidate = selected_candidate_rows(search, settings)
    return candidate.loc[candidate["Status"].eq("Success"), ["Rank", "RMSECV"]].sort_values("Rank")


def measured_vs_predicted_figure(
    measured,
    predicted,
    *,
    title: str | None = None,
    predicted_label: str = "Predicted",
):
    """Create a measured-vs-predicted scatter plot with a true 1:1 reference line."""
    import matplotlib.pyplot as plt

    measured = np.asarray(
        measured,
        dtype=float,
    ).ravel()
    predicted = np.asarray(
        predicted,
        dtype=float,
    ).ravel()

    if measured.shape != predicted.shape:
        raise ValueError(
            "Measured and predicted values must have the same shape."
        )
    if measured.size == 0:
        raise ValueError(
            "Measured and predicted values must not be empty."
        )
    if (
        not np.isfinite(measured).all()
        or not np.isfinite(predicted).all()
    ):
        raise ValueError(
            "Measured and predicted values must be finite."
        )

    low = float(
        min(
            measured.min(),
            predicted.min(),
        )
    )
    high = float(
        max(
            measured.max(),
            predicted.max(),
        )
    )
    span = high - low
    pad = (
        span * 0.05
        if span > 0
        else max(
            abs(low) * 0.05,
            1e-6,
        )
    )
    axis_low = low - pad
    axis_high = high + pad

    fig, ax = plt.subplots(
        figsize=(7, 6),
        facecolor="white",
    )
    ax.scatter(
        measured,
        predicted,
        alpha=0.7,
    )
    ax.plot(
        [axis_low, axis_high],
        [axis_low, axis_high],
        linestyle="--",
        label="1:1 line",
    )
    ax.set_xlim(
        axis_low,
        axis_high,
    )
    ax.set_ylim(
        axis_low,
        axis_high,
    )
    ax.set_aspect(
        "equal",
        adjustable="box",
    )
    ax.set_xlabel("Measured")
    ax.set_ylabel(predicted_label)
    if title:
        ax.set_title(title)
    ax.grid(
        alpha=0.2,
    )
    ax.legend()
    fig.tight_layout()
    return fig



def residual_figure(
    predicted,
    residual,
    *,
    title: str | None = None,
    predicted_label: str = "Predicted",
):
    """Create residual-vs-predicted diagnostics with a zero reference line."""
    import matplotlib.pyplot as plt

    predicted = np.asarray(
        predicted,
        dtype=float,
    ).ravel()
    residual = np.asarray(
        residual,
        dtype=float,
    ).ravel()
    if predicted.shape != residual.shape:
        raise ValueError(
            "Predicted and residual values must have the same shape."
        )
    if predicted.size == 0:
        raise ValueError(
            "Predicted and residual values must not be empty."
        )
    if (
        not np.isfinite(predicted).all()
        or not np.isfinite(residual).all()
    ):
        raise ValueError(
            "Predicted and residual values must be finite."
        )

    fig, ax = plt.subplots(
        figsize=(7, 6),
        facecolor="white",
    )
    ax.scatter(
        predicted,
        residual,
        alpha=0.7,
    )
    ax.axhline(
        0,
        linestyle="--",
        label="Zero residual",
    )
    ax.set_xlabel(
        predicted_label
    )
    ax.set_ylabel(
        "Residual (measured - predicted)"
    )
    if title:
        ax.set_title(title)
    ax.grid(
        alpha=0.2,
    )
    ax.legend()
    fig.tight_layout()
    return fig


def residual_distribution_figure(
    residual,
    *,
    title: str | None = None,
):
    """Create a residual histogram using the same residual sign convention."""
    import matplotlib.pyplot as plt

    residual = np.asarray(
        residual,
        dtype=float,
    ).ravel()
    if residual.size == 0:
        raise ValueError(
            "Residual values must not be empty."
        )
    if not np.isfinite(
        residual
    ).all():
        raise ValueError(
            "Residual values must be finite."
        )

    fig, ax = plt.subplots(
        figsize=(7, 6),
        facecolor="white",
    )
    bins = min(
        12,
        max(
            int(residual.size),
            1,
        ),
    )
    ax.hist(
        residual,
        bins=bins,
    )
    ax.axvline(
        0,
        linestyle="--",
        label="Zero residual",
    )
    ax.set_xlabel(
        "Residual (measured - predicted)"
    )
    ax.set_ylabel("Count")
    if title:
        ax.set_title(title)
    ax.grid(
        alpha=0.2,
    )
    ax.legend()
    fig.tight_layout()
    return fig


def rank_selection_figure(table, *, title: str | None = None):
    """RMSEE and RMSECV against rank, with the recommended rank marked."""
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(figsize=(7, 4.2), constrained_layout=True)
    axes.plot(table["Rank"], table["RMSEE"], marker="o", color="#E8A33D", label="RMSEE")
    axes.plot(table["Rank"], table["RMSECV"], marker="o", color="#4C8BD6", label="RMSECV")
    for rank in table.loc[table["Recommended"].astype(bool), "Rank"]:
        axes.axvline(rank, color="#808080", linestyle="--", label="Recommended rank")
    axes.set_xlabel("Rank")
    axes.set_ylabel("RMSEE / RMSECV")
    axes.set_xticks(table["Rank"])
    axes.set_title(title or "")
    axes.legend()
    return figure
