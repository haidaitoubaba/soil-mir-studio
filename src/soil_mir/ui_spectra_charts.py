"""Data and Altair charts for the Spectral QC Diagnostics display."""
from collections.abc import Iterable, Mapping
from itertools import combinations

import altair as alt
import numpy as np
import pandas as pd

from soil_mir.qc import pair_metrics
from soil_mir.services.metric_guide import REGION_NOTES

WAVENUMBER_TITLE = "Wavenumber (cm⁻¹)"
ZOOM_CAPTION = "Scroll to zoom, drag to pan, and double-click to reset."
INSTRUMENT_COLORS = {"Bruker": "#1F77B4", "PerkinElmer": "#FF7F0E"}
TABLEAU_10 = (
    "#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD",
    "#8C564B", "#E377C2", "#7F7F7F", "#BCBD22", "#17BECF",
)
REPLICATE_DASHES = ([1, 0], [6, 3], [1, 3], [6, 3, 1, 3])
SAMPLE_AVERAGE = "Quick Compare sample average"
RANGE_STATS_MIN_POINTS = 10
Y_AXIS_MIN_EXTENT = 64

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
    axis: np.ndarray, spectra: Mapping[str, np.ndarray], instruments: Mapping[str, str],
    bounds: WavenumberRange, *, exclude_co2: bool, unit: str,
) -> tuple[pd.DataFrame | None, float | None, str | None]:
    """Summarize cross and replicate pairs in one sample, with Bruker first for cross pairs."""
    bruker = sorted(name for name in spectra if instruments[name] == "Bruker")
    perkinelmer = sorted(name for name in spectra if instruments[name] == "PerkinElmer")
    ordered = {name: spectra[name] for name in (*bruker, *perkinelmer)}
    pairs, message = range_pair_stats(axis, ordered, bounds, exclude_co2=exclude_co2, unit=unit)
    if pairs is None:
        return None, None, message

    first = pairs["File A"].map(instruments)
    second = pairs["File B"].map(instruments)
    replicate = first == second
    nrmse = "NRMSE (%)"
    columns = {
        "Pearson r (%)": "Median Pearson r (%)",
        nrmse: "Median NRMSE (%)",
        "SAM (degrees)": "Median SAM (degrees)",
        f"Mean difference ({unit})": f"Median mean difference ({unit})",
    }
    rows = []
    for kind, mask in (
        ("Cross-instrument", ~replicate),
        ("Bruker replicate", replicate & first.eq("Bruker")),
        ("PerkinElmer replicate", replicate & first.eq("PerkinElmer")),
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


# Legends sit below the plot so paired charts keep the same plot width and long
# file names are not cut off.
def _bottom_legend() -> alt.Legend:
    return alt.Legend(orient="bottom", direction="vertical", columns=2, labelLimit=0)


def _zoom() -> alt.Parameter:
    return alt.selection_interval(name="zoom", bind="scales", clear="dblclick")


def _spectra_chart(
    frame: pd.DataFrame,
    title: str,
    unit: str,
    *,
    color: alt.Color | alt.ColorValue,
    dash: alt.StrokeDash | dict[str, object] | None = None,
    suspect: str | None = None,
    zero: bool = False,
    theme_text: bool = False,
) -> alt.LayerChart:
    base = alt.Chart(frame).encode(
        x=alt.X("Wavenumber:Q", title=WAVENUMBER_TITLE,
                scale=alt.Scale(reverse=True, zero=False, nice=False)),
        # A fixed minimum width for the value axis keeps stacked plots aligned.
        y=alt.Y("Value:Q", title=unit, scale=alt.Scale(zero=False),
                axis=alt.Axis(minExtent=Y_AXIS_MIN_EXTENT)),
    )
    lines = base.mark_line(clip=True, strokeWidth=1.5).encode(
        detail="File:N",
        color=color,
    )
    if dash is not None:
        lines = lines.encode(strokeDash=dash)
    if suspect:
        lines = lines.encode(strokeWidth=alt.condition(
            alt.datum.File == suspect, alt.value(3), alt.value(1.5),
        ))
    # A line path represents a whole file. Point marks give each reading its own tooltip.
    tooltips = base.mark_point(clip=True, opacity=0, size=40).encode(tooltip=[
        alt.Tooltip("File:N"),
        alt.Tooltip("Wavenumber:Q", title=WAVENUMBER_TITLE, format=".5g"),
        alt.Tooltip("Value:Q", title=unit, format=".5g"),
    ])
    single_points = frame.loc[~frame["File"].duplicated(keep=False), "File"].tolist()
    if single_points:
        tooltips = tooltips.encode(
            color=color,
            opacity=alt.condition(
                alt.FieldOneOfPredicate(field="File", oneOf=single_points),
                alt.value(1), alt.value(0),
            ),
        )
    layers = [lines.add_params(_zoom()), tooltips]
    if zero:
        rule = alt.Chart().mark_rule(color="#808080", strokeDash=[5, 3], clip=True)
        layers.insert(0, rule.encode(y=alt.datum(0)))
    chart = alt.layer(*layers).properties(title=title)
    if theme_text:
        # SVG inherits the app's currentColor. Vega's Canvas renderer does not.
        chart = chart.properties(usermeta={"embedOptions": {"renderer": "svg"}})
    return chart


def cross_overlay_chart(
    frame: pd.DataFrame, title: str, unit: str, instruments: Mapping[str, str],
) -> alt.LayerChart:
    replicates = {
        name: REPLICATE_DASHES[index % len(REPLICATE_DASHES)]
        for instrument in INSTRUMENT_COLORS
        for index, name in enumerate(n for n in instruments if instruments[n] == instrument)
    }
    return _spectra_chart(
        frame.assign(Instrument=frame["File"].map(instruments)), title, unit,
        color=alt.Color("Instrument:N", legend=_bottom_legend(), scale=alt.Scale(
            domain=list(INSTRUMENT_COLORS), range=list(INSTRUMENT_COLORS.values()),
        )),
        dash=alt.StrokeDash("File:N", legend=None, scale=alt.Scale(
            domain=list(replicates), range=list(replicates.values()),
        )),
    )


def sample_overlay_chart(
    frame: pd.DataFrame, title: str, unit: str, filenames: list[str], suspect: str | None,
) -> alt.LayerChart:
    colors = {name: TABLEAU_10[i % len(TABLEAU_10)] for i, name in enumerate(filenames)}
    colors[SAMPLE_AVERAGE] = "currentColor"
    shown = {name: colors[name] for name in frame["File"].unique()}
    return _spectra_chart(
        frame, title, unit, suspect=suspect, theme_text=SAMPLE_AVERAGE in shown,
        color=alt.Color("File:N", legend=_bottom_legend(),
                        scale=alt.Scale(domain=list(shown), range=list(shown.values()))),
        dash=alt.condition(alt.datum.File == SAMPLE_AVERAGE, alt.value([6, 3]), alt.value([1, 0])),
    )


def difference_chart(
    frame: pd.DataFrame, title: str, unit: str, *, by_file: bool = False,
) -> alt.LayerChart:
    color = (
        alt.Color("File:N", legend=_bottom_legend(), scale=alt.Scale(range=list(TABLEAU_10)))
        if by_file else alt.ColorValue("currentColor")
    )
    return _spectra_chart(
        frame, title, f"Difference: {unit}", color=color, zero=True, theme_text=not by_file,
    )


def histogram_chart(values: pd.Series, metric: str) -> alt.Chart:
    counts, edges = np.histogram(values, bins=min(20, len(values)))
    frame = pd.DataFrame({"Lower": edges[:-1], "Upper": edges[1:], "Samples": counts})
    return alt.Chart(frame).mark_bar(clip=True).encode(
        x=alt.X("Lower:Q", title=metric, bin="binned", scale=alt.Scale(zero=False)),
        x2="Upper:Q",
        y=alt.Y("Samples:Q", axis=alt.Axis(tickMinStep=1)),
        tooltip=[
            alt.Tooltip("Lower:Q", title=f"{metric} from", format=".5g"),
            alt.Tooltip("Upper:Q", title="To", format=".5g"),
            alt.Tooltip("Samples:Q"),
        ],
    ).add_params(_zoom())
