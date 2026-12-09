"""Data and Plotly figures for the Spectral QC Samples and Compare sections."""
from collections.abc import Iterable, Mapping
from itertools import combinations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from soil_mir.qc import pair_metrics
from soil_mir.services.metric_guide import REGION_NOTES

WAVENUMBER_TITLE = "Wavenumber (cm⁻¹)"
ZOOM_CAPTION = (
    "Drag a box to zoom in, scroll or use the + and − buttons to zoom, "
    "drag with the pan tool to move, and double-click to reset."
)
PLOTLY_CONFIG = {
    "displayModeBar": True, "scrollZoom": True, "doubleClick": "reset+autosize",
    "displaylogo": False, "modeBarButtonsToRemove": ["select2d", "lasso2d"],
}
TABLEAU_10 = (
    "#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD",
    "#8C564B", "#E377C2", "#7F7F7F", "#BCBD22", "#17BECF",
)
REPLICATE_DASHES = ("solid", "dash", "dot", "dashdot")
SAMPLE_AVERAGE = "USDA-style sample average"
RANGE_STATS_MIN_POINTS = 10

WavenumberRange = tuple[float, float]


def spectra_frame(spectra: Mapping[str, tuple[np.ndarray, np.ndarray]]) -> pd.DataFrame:
    """Stack one (wavenumber axis, values) pair per file, including native grids."""
    frames = [pd.DataFrame({"File": name, "Wavenumber": axis, "Value": values})
              for name, (axis, values) in spectra.items()]
    if not frames:
        return pd.DataFrame(columns=["File", "Wavenumber", "Value"])
    return pd.concat(frames, ignore_index=True)


def clip_spectra(frame: pd.DataFrame, bounds: WavenumberRange) -> pd.DataFrame:
    """Keep only measured points inside the inclusive display range."""
    return frame.loc[frame["Wavenumber"].between(*bounds)]


def range_pair_stats(
    axis: np.ndarray, spectra: Mapping[str, np.ndarray], bounds: WavenumberRange, *,
    exclude_co2: bool, unit: str,
) -> tuple[pd.DataFrame | None, str | None]:
    """Compare displayed spectra after clipping their shared grid to the selected range."""
    low, high = bounds
    mask = (axis >= low) & (axis <= high)
    grid = axis[mask]
    point_count = np.count_nonzero((grid < 2300) | (grid > 2400)) if exclude_co2 else len(grid)
    if point_count < RANGE_STATS_MIN_POINTS:
        return None, (
            f"Choose a range with at least {RANGE_STATS_MIN_POINTS} spectral points "
            "to compute statistics."
        )

    columns = ["Pearson r (%)", "NRMSE (%)", "SAM (degrees)", f"Mean difference ({unit})"]
    clipped = {name: values[mask] for name, values in spectra.items()}
    rows = []
    for a, b in combinations(clipped, 2):
        row = {"File A": a, "File B": b}
        try:
            metrics = pair_metrics(
                clipped[a], clipped[b], grid, exclude_co2=exclude_co2, regions=(),
            )
        except ValueError as exc:
            row["Reason"] = str(exc)
        else:
            row.update(zip(columns, (
                100 * metrics["r"], metrics["nrmse"], metrics["sam"], metrics["mean_difference"],
            )))
        rows.append(row)
    headers = ["File A", "File B", *columns]
    if any("Reason" in row for row in rows):
        headers.append("Reason")
    return pd.DataFrame(rows, columns=headers), None


def range_cross_summary(
    axis: np.ndarray, spectra: Mapping[str, np.ndarray], settings: Mapping[str, str],
    bounds: WavenumberRange, *, exclude_co2: bool, unit: str,
) -> tuple[pd.DataFrame | None, float | None, str | None]:
    """Summarize cross and replicate pairs of two settings in one sample.

    Settings come in the order of their first file in `settings`; cross pairs put the
    first setting's file as File A.
    """
    first, second = list(dict.fromkeys(settings.values()))
    ordered = {name: spectra[name] for kind in (first, second)
               for name in sorted(n for n in spectra if settings[n] == kind)}
    pairs, message = range_pair_stats(axis, ordered, bounds, exclude_co2=exclude_co2, unit=unit)
    if pairs is None:
        return None, None, message

    left = pairs["File A"].map(settings)
    right = pairs["File B"].map(settings)
    replicate = left == right
    nrmse = "NRMSE (%)"
    columns = {
        "Pearson r (%)": "Median Pearson r (%)",
        nrmse: "Median NRMSE (%)",
        "SAM (degrees)": "Median SAM (degrees)",
        f"Mean difference ({unit})": f"Median mean difference ({unit})",
    }
    rows = []
    for kind, mask in (
        ("Cross-setting", ~replicate),
        (f"{first} replicate", replicate & left.eq(first)),
        (f"{second} replicate", replicate & left.eq(second)),
    ):
        group = pairs.loc[mask]
        medians = group[list(columns)].median().rename(index=columns)
        row = {"Comparison": kind, "Pairs": int(group[nrmse].count())}
        row.update(medians.to_dict())
        if "Reason" in group:
            row["Reason"] = "\n".join(
                f"{a} − {b}: {reason}" for a, b, reason in
                group[["File A", "File B", "Reason"]].dropna(subset=["Reason"]).itertuples(
                    index=False, name=None,
                )
            )
        rows.append(row)
    summary = pd.DataFrame(rows)
    cross_nrmse = summary.iloc[0][columns[nrmse]]
    replicate_nrmse = pairs.loc[replicate, nrmse].median()
    ratio = (
        float(cross_nrmse / replicate_nrmse)
        if pd.notna(cross_nrmse) and pd.notna(replicate_nrmse) and replicate_nrmse > 0 else None
    )
    return summary, ratio, None


def region_ranges(
    regions: Iterable[WavenumberRange], bounds: WavenumberRange,
) -> dict[WavenumberRange, tuple[WavenumberRange, str]]:
    """Keep overlapping batch regions and describe the part that can be displayed."""
    options = {}
    for low, high in regions:
        start, stop = max(low, bounds[0]), min(high, bounds[1])
        if start > stop:
            continue
        note = next(
            (note for (a, b), note in REGION_NOTES.items() if a <= low and high <= b),
            "Batch QC region",
        )
        options[low, high] = ((start, stop), f"{start:g}–{stop:g} cm⁻¹ — {note}")
    return options


def _style_plot(fig: go.Figure, *, dark: bool) -> go.Figure:
    background, text, muted, grid = (
        ("#17211D", "#E4ECE8", "#A9BDB1", "#33473D") if dark
        else ("#FFFFFF", "#20312B", "#52645B", "#D6E2DA")
    )
    fig.update_layout(paper_bgcolor=background, plot_bgcolor=background, font_color=text)
    axes = dict(gridcolor=grid, linecolor=grid, zerolinecolor=grid,
                tickfont_color=muted, tickcolor=muted)
    fig.update_xaxes(**axes)
    fig.update_yaxes(**axes)
    return fig


def _spectra_figure(
    overlay_title: str, difference_title: str, difference: pd.DataFrame | None,
    unit: str, legend_title: str, *, dark: bool,
) -> go.Figure:
    paired = difference is not None and not difference.empty
    rows = 2 if paired else 1
    fig = make_subplots(
        rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.14,
        row_heights=[0.55, 0.45] if paired else [1],
        subplot_titles=(overlay_title, difference_title) if paired else (overlay_title,),
    )
    fig.update_layout(
        height=720 if paired else 420, dragmode="zoom", hovermode="x unified",
        legend=dict(title_text=legend_title, orientation="h", x=0, y=-0.15, yanchor="top"),
    )
    fig.update_xaxes(showticklabels=True, hoverformat=".5g")
    fig.update_xaxes(title_text=WAVENUMBER_TITLE, row=rows, col=1)
    fig.update_yaxes(title_text=unit, row=1, col=1)
    if paired:
        fig.update_yaxes(title_text=f"Difference: {unit}", row=2, col=1)
        fig.add_hline(y=0, line_dash="dash", line_color="#808080", row=2, col=1,
                      exclude_empty_subplots=False)
    return _style_plot(fig, dark=dark)


def _spectrum(
    points: pd.DataFrame, filename: str, color: str, *, dash: str = "solid",
    width: float = 1.5, **legend,
) -> go.Scatter:
    return go.Scatter(
        x=points["Wavenumber"].tolist(), y=points["Value"].tolist(),
        mode="lines+markers" if len(points) == 1 else "lines",
        line=dict(color=color, dash=dash, width=width), meta=filename,
        hovertemplate="%{meta}: %{y:.5g}<extra></extra>", **legend,
    )


def _reverse_wavenumbers(fig: go.Figure, *frames: pd.DataFrame | None) -> go.Figure:
    """Fix the x range high → low on every row.

    A fixed range, not autorange="reversed": Plotly's double-click reset does not restore
    reversed autorange on shared x-axes, so the reset would leave the plot zoomed.
    """
    values = pd.concat([frame["Wavenumber"] for frame in frames
                        if frame is not None and not frame.empty])
    fig.update_xaxes(range=[float(values.max()), float(values.min())], autorange=False)
    return fig


def setting_colors(settings: Iterable[str]) -> dict[str, str]:
    """One colour per setting in batch order; Bruker and PerkinElmer keep blue and orange."""
    return {setting: TABLEAU_10[index % len(TABLEAU_10)]
            for index, setting in enumerate(settings)}


def cross_setting_figure(
    overlay: pd.DataFrame, difference: pd.DataFrame | None, sample: str, method: str,
    unit: str, settings: Mapping[str, str], colors: Mapping[str, str],
    pair: tuple[str, str], *, dark: bool,
) -> go.Figure:
    shown = list(dict.fromkeys(settings.values()))
    names = " and ".join(shown) if len(shown) <= 2 else ", ".join(shown)
    fig = _spectra_figure(
        f"{sample} — {names} scans ({method})",
        f"{sample} — {pair[0]} mean minus {pair[1]} mean ({method})",
        difference, unit, "Setting", dark=dark,
    )
    files = overlay.groupby("File", sort=False)
    for setting in shown:
        show_legend = True
        members = (name for name in settings if settings[name] == setting)
        for index, name in enumerate(members):
            if name in files.groups:
                trace = _spectrum(
                    files.get_group(name), name, colors[setting],
                    dash=REPLICATE_DASHES[index % len(REPLICATE_DASHES)], name=setting,
                    legend="legend", legendgroup=setting, showlegend=show_legend,
                )
                fig.add_trace(trace, row=1, col=1)
                show_legend = False
    if difference is not None and not difference.empty:
        name = difference["File"].iloc[0]
        fig.add_trace(_spectrum(difference, name, "#E4ECE8" if dark else "#263238",
                                name=name, showlegend=False), row=2, col=1)
    return _reverse_wavenumbers(fig, overlay, difference)


def sample_figure(
    overlay: pd.DataFrame, difference: pd.DataFrame | None, method: str, unit: str,
    filenames: list[str], selected: str | None, *, dark: bool, reference: str | None = None,
) -> go.Figure:
    fig = _spectra_figure(f"Spectral overlay — {method}", f"Pairwise difference — {method}",
                          difference, unit, "File", dark=dark)
    colors = {name: TABLEAU_10[i % len(TABLEAU_10)] for i, name in enumerate(filenames)}
    colors[SAMPLE_AVERAGE] = "#E4ECE8" if dark else "#263238"
    roles = {
        (True, True): ("selected / reference", 3, "dash", 1),
        (True, False): ("selected", 3, "solid", 1),
        (False, True): ("reference", 2, "dash", 1),
        (False, False): ("other", 1, "solid", 0.5),
    }
    for name, points in overlay.groupby("File", sort=False):
        role, width, dash, opacity = roles[name == selected, name == reference]
        fig.add_trace(_spectrum(
            points, name, colors[name], dash=dash, width=width, opacity=opacity,
            name=f"{name} ({role})", legend="legend", showlegend=True,
        ), row=1, col=1)
    if difference is not None and not difference.empty:
        fig.update_layout(legend2=dict(title_text="Difference", orientation="h",
                                       x=0, y=-0.30, yanchor="top"))
        for index, (name, points) in enumerate(difference.groupby("File", sort=False)):
            fig.add_trace(_spectrum(points, name, TABLEAU_10[index % len(TABLEAU_10)],
                                    name=name, legend="legend2", showlegend=True), row=2, col=1)
    return _reverse_wavenumbers(fig, overlay, difference)


def histogram_chart(values: pd.Series, metric: str, *, dark: bool = False) -> go.Figure:
    counts, edges = np.histogram(values, bins=min(20, len(values)))
    fig = go.Figure(go.Bar(
        x=((edges[:-1] + edges[1:]) / 2).tolist(), width=np.diff(edges).tolist(),
        y=counts.tolist(), customdata=list(zip(edges[:-1], edges[1:])),
        hovertemplate="%{customdata[0]:.5g}–%{customdata[1]:.5g}: %{y} samples<extra></extra>",
    ))
    fig.update_layout(dragmode="zoom", hovermode="x unified", xaxis_title=metric,
                      yaxis=dict(title_text="Samples", dtick=1 if counts.max() < 10 else None))
    return _style_plot(fig, dark=dark)


def method_samples_figure(
    samples: pd.DataFrame, metric: str, highlight: str | None, replicate_r: str, *,
    dark: bool = False,
) -> go.Figure:
    """One point per sample for each preprocessing method; the chosen sample as a line."""
    shown = samples.dropna(subset=[metric])
    methods = list(dict.fromkeys(samples["Preprocessing"]))
    fig = go.Figure(go.Box(
        x=shown["Preprocessing"], y=shown[metric], boxpoints="all", jitter=.4, pointpos=0,
        name="All samples", marker=dict(size=5, opacity=.6, color="rgba(140, 140, 140, 0.9)"),
        line=dict(width=1, color="rgba(140, 140, 140, 0.9)"), fillcolor="rgba(140, 140, 140, 0.15)",
        customdata=list(zip(shown["Sample ID"], shown[replicate_r])),
        hovertemplate="%{customdata[0]}<br>%{x}: %{y:.4g}"
                      "<br>Replicate r: %{customdata[1]:.1f}%<extra></extra>",
    ))
    if highlight is not None:
        own = samples.loc[samples["Sample ID"] == highlight]
        fig.add_trace(go.Scatter(
            x=own["Preprocessing"], y=own[metric], mode="lines+markers", name=highlight,
            line=dict(width=2.5), marker=dict(size=9),
            customdata=own[replicate_r],
            hovertemplate=f"{highlight}<br>%{{x}}: %{{y:.4g}}"
                          "<br>Replicate r: %{customdata:.1f}%<extra></extra>",
        ))
    fig.update_layout(dragmode="zoom", yaxis_title=metric, showlegend=highlight is not None,
                      xaxis=dict(categoryorder="array", categoryarray=methods),
                      legend=dict(orientation="h", y=1.02, yanchor="bottom"),
                      margin=dict(t=40))
    return _style_plot(fig, dark=dark)
