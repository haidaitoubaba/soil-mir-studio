from __future__ import annotations

from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import hashlib
import json

import pandas as pd
import streamlit as st
from soil_mir.ui_tables import edit_table, show_table

from soil_mir.ui_projects import (
    apply_project_default, keep_project_path, known_spectra_folders, project_folder,
    show_output_directory,
)
from soil_mir.ui_qc_compare import UNRELIABLE_RATIO_HELP, ratio_band_styles
from soil_mir.ui_qc_setup import qc_output_default, render_setup
from soil_mir.ui_qc_source import (
    canonical_directory, effective_directory, guard_source, invalidate_source, source_mode,
)
from soil_mir.ui_spectra_charts import (
    PLOTLY_CONFIG, SAMPLE_AVERAGE, ZOOM_CAPTION, WavenumberRange, clip_spectra,
    cross_setting_figure, histogram_chart, method_samples_figure, range_cross_summary,
    range_pair_stats, region_ranges, sample_figure, setting_colors, spectra_frame,
)
from soil_mir.ui_state import (
    browse_button, next_step, qc_multiselect, remember_widget, request_section, reset_remembered,
    section_navigation, valid_choice,
)

from soil_mir.setting_tags import setting_sort_key
from soil_mir.preprocessing import NO_SG_METHODS
from soil_mir.services.local_paths import open_local_folder
from soil_mir.services.spectral_qc import (
    DISPLAY_METHODS, PAIR_COLUMN, REPLICATE_R_SHORT, SAMPLE_METHOD_METRICS,
    batch_comparison_tables, complete_batch_tables, cross_method_comparison, cross_method_samples,
    parse_cutoffs, with_extra_cutoffs,
    cross_setting_pairs, cross_setting_spectra, cross_setting_tables, cross_unit, evaluate_review,
    file_inventory, prepare_cross_setting, preview_spectra, recommended_reviews, report_bytes,
    sample_method_matrix, setting_list,
    setting_mean_difference,
)

from soil_mir.services.metric_guide import (
    BAND_COLUMN, MEDIAN_RATIO_COLUMN, RATIO_COLUMN, REPLICATE_R_COLUMN, column_help,
    guide_markdown,
)
from soil_mir.services.qc_manifest import (
    CSV_TABLE, DECISION_ORDER, ORIGINAL_FILES, SCANS_AS_ROWS, WAVENUMBERS_AS_ROWS,
    apply_review_edits, batch_settings, build_manifest, resolved_group_setting,
    decision_export_rows, export_decision_spectra, review_history_push, review_history_undo,
    review_matches_criteria, review_matches_inputs, review_selection, save_manifest,
    saved_score_method, validate_manifest,
)

CROSS_TABLES = ("Cross-setting summary", "Cross-setting QC", "Cross-setting mean diff")
SCORE_COLUMNS = (
    "USDA score (%)", "USDA min score (%)", "USDA-style min similarity (%)",
)


def score_format(frame):
    config = {
        name: st.column_config.NumberColumn(name.replace("USDA ", "USDA-style "), format="%.2f")
        for name in SCORE_COLUMNS if name in frame
    }
    if "Min similarity (%)" in frame:
        config["Min similarity (%)"] = st.column_config.NumberColumn("Min all-pairwise Pearson (%)")
    return config


def display_scores(frame, *, columns=None, config=None):
    show_table(frame, hide_index=True, column_order=columns,
               column_config={**score_format(frame), **(config or {})})


def sample_scores(tables, sample):
    rows = tables["USDA Scan Scores"]
    rows = rows.loc[rows["Sample ID"] == sample]
    if rows.empty:
        return
    reference = rows.iloc[0]
    st.write("**Reference**", reference["Reference file"] or "Unavailable")
    usable = rows.dropna(subset=["Used minimum", "Used maximum"])
    if not usable.empty:
        span = usable.iloc[0]
        st.caption(f"{span['Points']} retained reference points · "
                   f"{span['Used minimum']:.4f}–{span['Used maximum']:.4f} cm⁻¹")
    columns = ["File Name", "Replicate ID", "USDA score (%)", "Score status", "Self comparison",
               "Required comparison", "Advanced status", "Reason", "Advanced reason"]
    if reference["Reference mode"] == "Sample average":
        st.caption(f"Weighting · {reference['Weighting']}")
        columns[4:4] = ["Weight", "Weight source"]
    if not rows["Advanced status"].eq("Not enabled").all():
        columns.extend(["Advanced NRMSE (%)", "Advanced regional RMSE (AU)"])
    display_scores(rows[columns])


def set_review_state(updated, notice, *, history=None):
    """Commit a shared review transaction and invalidate stale frozen selections."""
    state = st.session_state
    if updated == state.qc_reviews:
        return False
    if history is None:
        history = review_history_push(
            state.qc_reviews, updated, state.get("qc_review_history", [])
        )
    state.qc_review_history = history
    state.qc_reviews = updated
    if state.pop("qc_frozen", None):
        frozen_notice = "Previous frozen selection is no longer current; freeze again if needed."
        notice = f"{notice} {frozen_notice}".lstrip()
    state.qc_review_revision = state.get("qc_review_revision", 0) + 1
    state.qc_review_notice = notice
    return True


def save_review_edits(edits, file_table, *, scan_feedback=None):
    try:
        updated = apply_review_edits(file_table, st.session_state.qc_reviews, edits)
    except ValueError as exc:
        st.error(str(exc))
        return
    notice = "" if scan_feedback else "Review decisions saved and synchronized."
    if set_review_state(updated, notice):
        if scan_feedback:
            st.session_state.qc_scan_feedback = scan_feedback
        st.rerun()
    else:
        st.info("No review changes to save.")


def review_editor(frame, key, file_table, *, columns=None):
    """All tables edit the same saved decisions; submit before switching views."""
    if frame.empty:
        show_table(frame, hide_index=True, column_order=columns)
        return
    frame = frame.copy().reset_index(drop=True)
    if "Manual reason" not in frame:
        reasons = file_table.set_index("File Name")["Manual reason"]
        frame["Manual reason"] = frame["File Name"].map(reasons).fillna("")
    revision = st.session_state.get("qc_review_revision", 0)
    identity = hashlib.sha256(
        json.dumps(frame["File Name"].tolist(), ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]
    with st.form(f"qc_editor_{key}_{revision}_{identity}"):
        edited = edit_table(
            frame, hide_index=True, num_rows="fixed",
            disabled=[c for c in frame.columns if c not in ("Manual decision", "Manual reason")],
            column_order=columns,
            column_config={
                **score_format(frame),
                "Recommended decision": st.column_config.TextColumn("Suggested decision"),
                "Manual decision": st.column_config.SelectboxColumn(
                    "Saved decision", options=list(DECISION_ORDER), required=True
                ),
                "Manual reason": st.column_config.TextColumn("Reason (optional)"),
            },
            key=f"qc_table_{key}_{revision}_{identity}",
        )
        if st.form_submit_button("Save table decisions"):
            save_review_edits(edited.to_dict("records"), file_table)


def metric_guide(criteria, cross=False):
    with st.expander("Metric definitions and thresholds"):
        guide = guide_markdown(criteria, cross=cross)
        if cross:
            guide += (
                f"\n- {UNRELIABLE_RATIO_HELP}\n"
                "- A high ratio alone cannot identify a baseline shift. Read it alongside "
                "absolute NRMSE and repeat-scan agreement.\n\n"
                "Statistics use the shared wavenumber range for each setting pair. "
                "The viewer uses its own preprocessing and range. MSC uses the mean of "
                "all aligned scans in the pair or plot. "
                f"{ZOOM_CAPTION}"
            )
        st.markdown(guide.replace("USDA Quick Compare", "USDA-style"))


def ratio_help(column):
    return f"{column_help(column)} {UNRELIABLE_RATIO_HELP}"


def metric_table(
    frame, colour=False, height="auto", *, columns=None, display=None,
    ratio=RATIO_COLUMN, replicate_r=None, **kwargs,
):
    """Metric tables with header help; optional ratio-band colouring."""
    config = {column: st.column_config.Column(help=text) for column in frame.columns
              if (text := column_help(column))}
    shown = frame
    if colour and ratio in frame:
        styles = ratio_band_styles(frame[ratio], replicate_r, bands=frame.get(BAND_COLUMN))
        styled = [column for column in (ratio, BAND_COLUMN) if column in frame]
        shown = frame.style.apply(lambda _: styles, subset=styled)
    show_table(shown, hide_index=True, width="stretch", height=height, column_order=columns,
               column_config={**config, **(display or {})}, **kwargs)


def display_controls(
    container, prefix: str, disabled: bool = False, *, label: str = "Display preprocessing",
) -> tuple[str, int, int]:
    method = remember_widget(
        container, "selectbox", label, key=f"{prefix}_method",
        options=DISPLAY_METHODS, disabled=disabled,
    )
    window, poly = 11, 2
    if method not in NO_SG_METHODS:
        window_column, poly_column = st.columns(2)
        window = remember_widget(window_column, "number_input", "SG window (points)",
                                 key=f"{prefix}_window", min_value=3, value=11, step=2)
        poly = remember_widget(poly_column, "number_input", "SG polynomial order",
                               key=f"{prefix}_poly", min_value=1, value=2)
    return method, window, poly


def statistics_settings() -> tuple[str, int, int]:
    state = st.session_state
    method = state.get("rc6_value_qc_cross_stats_method", "Raw Spectra")
    if method in NO_SG_METHODS:
        return method, 11, 2
    return (method, state.get("rc6_value_qc_cross_stats_window", 11),
            state.get("rc6_value_qc_cross_stats_poly", 2))


def statistics_tables(data, tables, method, window, poly):
    if method == "Raw Spectra":
        return {name: tables[name] for name in CROSS_TABLES}
    cache = st.session_state.setdefault("qc_cross_statistics_cache", {})
    key = (id(data), method, window, poly)
    if key not in cache:
        cache[key] = cross_setting_tables(data, method, window, poly)
    return cache[key]


def method_tables(data, window, poly, *, compute):
    """(per-sample table, method medians) for every preprocessing method, or (None, None)."""
    cache = st.session_state.setdefault("qc_cross_comparison_cache", {})
    key = (id(data), window, poly)
    if compute and key not in cache:
        samples = cross_method_samples(data, window, poly)
        cache[key] = samples, cross_method_comparison(samples)
    return cache.get(key, (None, None))


def show_method_matrix(by_pair, metric, show_replicate_r):
    matrices = []
    for (a, b), frame in by_pair:
        matrix = sample_method_matrix(frame, metric)
        if show_replicate_r and metric != RATIO_COLUMN:
            replicate = sample_method_matrix(frame, REPLICATE_R_COLUMN).set_index("Sample ID")
            matrix = matrix.join(replicate.add_suffix(f" {REPLICATE_R_SHORT}"), on="Sample ID")
        if by_pair.ngroups > 1:
            matrix = matrix.assign(**{"Setting A": a, "Setting B": b})
        matrices.append(matrix)
    matrix = pd.concat(matrices, ignore_index=True)
    methods = [column for column in DISPLAY_METHODS if column in matrix]
    columns = ["Sample ID"]
    if by_pair.ngroups > 1:
        columns.extend(("Setting A", "Setting B"))
    config = {}
    for method in methods:
        columns.append(method)
        help_text = ratio_help(metric) if metric == RATIO_COLUMN else column_help(metric)
        config[method] = st.column_config.NumberColumn(help=help_text, format="%.3g")
        if show_replicate_r:
            replicate = f"{method} {REPLICATE_R_SHORT}"
            columns.append(replicate)
            config[replicate] = st.column_config.NumberColumn(
                help=column_help(REPLICATE_R_COLUMN), format="%.3g",
            )
    shown = matrix
    if metric == RATIO_COLUMN:
        shown = matrix.style.apply(
            lambda ratios: ratio_band_styles(ratios, matrix[f"{ratios.name} {REPLICATE_R_SHORT}"]),
            subset=methods,
        )
        # Hidden columns remain available to the styler, but stay out of the display.
        config.update({column: None for column in matrix.columns if column not in columns})
    show_table(shown, hide_index=True, width="stretch", column_order=columns, column_config=config,
               height=min(36 * (len(matrix) + 1) + 3, 600))


def method_settings() -> tuple[int, int]:
    """SG settings of the preprocessing method comparison; they start from the statistics ones."""
    _, default_window, default_poly = statistics_settings()
    state = st.session_state
    return (state.get("rc6_value_qc_method_window", default_window),
            state.get("rc6_value_qc_method_poly", default_poly))


def show_method_comparison(data, chosen, pairs):
    compute = st.button("Compare all preprocessing methods")
    _, default_window, default_poly = statistics_settings()
    state = st.session_state
    window, poly = method_settings()
    by_sample, methods = method_tables(data, window, poly, compute=compute)
    cache = state.qc_cross_comparison_cache
    available = by_sample if by_sample is not None else next(
        (samples for key, (samples, _) in cache.items() if key[0] == id(data)), None,
    )
    if available is None:
        return

    samples = list(dict.fromkeys(filter_pairs(available, chosen, pairs)["Sample ID"]))
    metric_col, sample_col, window_col, poly_col = st.columns([3, 2, 1.4, 1.4])
    metric = remember_widget(metric_col, "selectbox", "Metric", key="qc_method_samples_metric",
                             options=SAMPLE_METHOD_METRICS)
    highlight = remember_widget(sample_col, "selectbox", "Sample to highlight on chart",
                                key="qc_method_samples_sample", options=samples)
    remember_widget(window_col, "number_input", "SG window (points)",
                    key="qc_method_window", min_value=3, value=default_window, step=2)
    remember_widget(poly_col, "number_input", "SG polynomial order",
                    key="qc_method_poly", min_value=1, value=default_poly)
    if methods is None or not samples:
        return

    by_pair = filter_pairs(by_sample, chosen, pairs).groupby(["Setting A", "Setting B"],
                                                            sort=False)
    st.caption("Read the ratio together with replicate Pearson r.")
    for (a, b), frame in by_pair:
        if by_pair.ngroups > 1:
            st.markdown(f"*{pair_label((a, b))}*")
        figure = method_samples_figure(
            frame, metric, highlight, REPLICATE_R_COLUMN, dark=st.context.theme.type == "dark",
        )
        st.plotly_chart(figure, theme="streamlit", config=PLOTLY_CONFIG, width="stretch",
                        key=f"qc_method_samples_{a}_{b}")

    view = section_navigation("qc_method_values", compact=True)
    if view == "Method summary":
        frame = filter_pairs(methods, chosen, pairs)
        first = ("Setting A", "Setting B", "Preprocessing", MEDIAN_RATIO_COLUMN,
                 REPLICATE_R_COLUMN, "Samples")
        display = {
            column: st.column_config.NumberColumn(
                format="%d" if pd.api.types.is_integer_dtype(frame[column]) else "%.2f",
                help=ratio_help(column) if column == MEDIAN_RATIO_COLUMN else column_help(column),
            )
            for column in frame.columns if column not in (*first[:3], "Status")
        }
        metric_table(frame, colour=True, ratio=MEDIAN_RATIO_COLUMN,
                     replicate_r=frame[REPLICATE_R_COLUMN],
                     columns=(*first, *(column for column in frame if column not in first)),
                     display=display, height=min(36 * (len(frame) + 1) + 3, 600))
    else:
        show_replicate_r = metric != REPLICATE_R_COLUMN and remember_widget(
            st, "toggle", "Show replicate r", key="qc_method_show_replicate_r", value=False,
        )
        show_method_matrix(by_pair, metric, show_replicate_r)


def comparison_data(data, criteria, tables):
    state = st.session_state
    key = (id(data), criteria)
    cached = state.get("qc_batch_comparison")
    if cached is None or cached[0] != key:
        cross_batch = prepare_cross_setting(data)
        comparison = batch_comparison_tables(cross_batch, criteria, tables)
        cached = state.qc_batch_comparison = (key, cross_batch, comparison)
    _, cross_batch, comparison = cached
    full = complete_batch_tables(tables, comparison)
    extras, _ = parse_cutoffs(state.get("rc6_value_qc_extra_cutoffs", ""))
    if extras:
        extra_key = (key, tuple(extras))
        stored = state.get("qc_extra_cutoff_rows")
        if stored is None or stored[0] != extra_key:
            stored = state.qc_extra_cutoff_rows = (extra_key, with_extra_cutoffs(
                cross_batch, criteria, comparison["Threshold Sensitivity"], extras))
        full["Threshold Sensitivity"] = stored[1]
        full["Settings"] = pd.concat([full["Settings"], pd.DataFrame([{
            "Field": "Extra similarity cutoffs compared (%)",
            "Value": ", ".join(f"{value:g}" for value in extras),
        }])], ignore_index=True)
    return cross_batch, full


def report_tables(data, tables):
    if not data.cross_setting:
        return tables
    method, window, poly = statistics_settings()
    setting = method
    if method not in NO_SG_METHODS:
        setting += f" (SG window {window}, polynomial order {poly})"
    settings = pd.DataFrame([{
        "Field": "Cross-setting statistics preprocessing", "Value": setting,
    }])
    method_window, method_poly = method_settings()
    if (method_window, method_poly) != (window, poly):
        settings = pd.concat([settings, pd.DataFrame([{
            "Field": "Preprocessing method comparison SG",
            "Value": f"SG window {method_window}, polynomial order {method_poly}",
        }])], ignore_index=True)
    by_sample, methods = method_tables(data, method_window, method_poly, compute=True)
    return {
        **tables,
        **statistics_tables(data, tables, method, window, poly),
        "Cross-setting methods": methods,
        "Cross-setting methods by sample": by_sample,
        "Settings": pd.concat([tables["Settings"], settings], ignore_index=True),
    }


def display_unit(method: str) -> str:
    if "SNV" in method:
        return "Normalized signal"
    if "Deriv" in method:
        return "Second derivative (per point²)" if "2nd" in method else "Derivative (per point)"
    return "Absorbance (AU)"


def wavenumber_range(
    regions: tuple[WavenumberRange, ...], bounds: WavenumberRange, key: str,
) -> WavenumberRange:
    ranges = region_ranges(regions, bounds)
    choice = remember_widget(
        st, "selectbox", "Wavenumber range", key=key,
        options=["Full range", *ranges, "Custom"],
        format_func=lambda option: ranges[option][1] if option in ranges else option,
    )
    if choice == "Full range":
        return bounds
    if choice != "Custom":
        return ranges[choice][0]
    low, high = bounds
    if low == high:
        return bounds
    slider_key = f"{key}_custom"
    saved = st.session_state.get(f"rc6_value_{slider_key}", bounds)
    adjusted = tuple(min(max(point, low), high) for point in saved)
    if adjusted != saved:
        reset_remembered(slider_key, adjusted)
    return remember_widget(
        st, "slider", "Custom range (cm⁻¹)", key=slider_key,
        min_value=low, max_value=high, value=bounds, step=1.0, format="%.2f",
    )


def show_range_stats(
    frame: pd.DataFrame | None, message: str | None, bounds: WavenumberRange, method: str,
) -> None:
    if frame is None:
        st.info(message)
        return
    low, high = bounds
    st.caption(
        f"Statistics for {low:g}–{high:g} cm⁻¹ of the spectra shown above ({method}); "
        "the main tables use the full range."
    )
    metric_table(frame)


def pair_label(pair) -> str:
    return f"{pair[0]} vs {pair[1]}"


def show_cross_setting_plots(data):
    """Overlay the chosen settings' scans of one sample and the mean difference of two."""
    order = batch_settings(data)
    colors = setting_colors(order)
    available = {}
    for sample, first, second in data.cross_setting:
        available.setdefault(sample, set()).update((first, second))
    left, right = st.columns(2)
    sample = remember_widget(left, "selectbox", "Sample with more than one setting",
                             key="qc_cross_sample", options=sorted(available))
    method, window, poly = display_controls(right, "qc_cross")
    settings = [setting for setting in order if setting in available[sample]]
    shown = settings
    if len(settings) > 2:
        saved = st.session_state.get("rc6_value_qc_cross_shown")
        if saved and not any(setting in settings for setting in saved):
            reset_remembered("qc_cross_shown", settings)
        shown = qc_multiselect("Settings in the overlay",
                                key="qc_cross_shown", options=settings, default=settings)
        if not shown:
            st.info("Choose at least one setting for the overlay.")
            return
    first_column, second_column = st.columns(2)
    first = remember_widget(first_column, "selectbox", "Difference: Setting A",
                            key="qc_cross_a", options=settings, index=0)
    second = remember_widget(second_column, "selectbox", "minus Setting B",
                             key="qc_cross_b", options=settings, index=1)
    try:
        axis, spectra, by_file = cross_setting_spectra(data, sample, shown, method, window, poly)
    except ValueError as exc:
        st.warning(f"Cannot plot {sample}: {exc}")
        return
    pair_axis = pair_spectra = pair_settings = difference = None
    if first == second:
        st.info("Choose two different settings for the difference plot.")
    else:
        try:
            pair_axis, pair_spectra, pair_settings = cross_setting_spectra(
                data, sample, [first, second], method, window, poly)
            difference = setting_mean_difference(pair_spectra, pair_settings, first, second)
        except ValueError as exc:
            st.warning(f"Cannot compare {first} with {second} for {sample}: {exc}")
    unit = display_unit(method)
    full = float(axis.min()), float(axis.max())
    bounds = wavenumber_range(data.regions, full, "qc_cross_range")
    overlay = clip_spectra(spectra_frame({
        name: (axis, values) for name, values in spectra.items()
    }), bounds)
    if overlay.empty:
        st.info("No measured points in this wavenumber range.")
    else:
        mean = None
        if difference is not None:
            mean = clip_spectra(spectra_frame(
                {f"{first} mean − {second} mean": (pair_axis, difference)}), bounds)
        fig = cross_setting_figure(overlay, mean, sample, method, unit, by_file, colors,
                                   (first, second), dark=st.context.theme.type == "dark")
        st.plotly_chart(fig, theme="streamlit", config=PLOTLY_CONFIG, key="qc_cross_spectra")
        if mean is not None and mean.empty:
            st.info("No difference points in this wavenumber range.")
        shared = (f" Difference range: {pair_axis.min():.0f}–{pair_axis.max():.0f} cm⁻¹ "
                  f"(shared by {first} and {second})." if pair_axis is not None else "")
        st.caption(
            f"Overlay range: {axis.min():.0f}–{axis.max():.0f} cm⁻¹ (shared by the settings "
            f"shown).{shared}"
        )
    if pair_spectra is None:
        return
    ordered = {name: setting for name, setting in pair_settings.items() if setting == first}
    ordered.update({name: setting for name, setting in pair_settings.items()
                    if setting == second})
    stats, ratio, message = range_cross_summary(
        pair_axis, pair_spectra, ordered, bounds, exclude_co2=data.exclude_co2,
        unit=cross_unit(method),
    )
    show_range_stats(stats, message, bounds, method)
    if stats is not None:
        displayed_ratio = f"{ratio:.2f}" if ratio is not None else "—"
        st.write(f"Cross ÷ replicate NRMSE for {first} vs {second} in this range: "
                 f"{displayed_ratio}")


def show_sample_plots(data, sample, filenames, visible, selected, reference_mode):
    method, window, poly = display_controls(
        st, "qc_preview", disabled=sample not in data.aligned
    )
    plot_axis, processed = None, {}
    if sample in data.aligned:
        try:
            plot_axis, processed = preview_spectra(data, sample, method, window, poly)
        except ValueError as exc:
            st.warning(f"Cannot preview {method}: {exc}")
    spectra = {}
    for name in filenames:
        if name in processed:
            spectra[name] = plot_axis, processed[name]
        elif method == "Raw Spectra" and name in data.raw:
            values, axis = data.raw[name]
            spectra[name] = axis, values
    reference = None
    group = data.quick_groups.get(reference_mode, {}).get(sample)
    if group is not None and group.reference_spectrum is not None:
        if reference_mode != "Sample average":
            reference = group.reference
        elif method == "Raw Spectra":
            values, axis = group.reference_spectrum
            spectra[SAMPLE_AVERAGE] = axis, values
            reference = SAMPLE_AVERAGE
    frame = spectra_frame(spectra)
    if frame.empty:
        st.info("No spectra are available to plot for this sample.")
        return
    full = float(frame["Wavenumber"].min()), float(frame["Wavenumber"].max())
    bounds = wavenumber_range(data.regions, full, "qc_preview_range")
    unit = display_unit(method)
    overlay = clip_spectra(frame.loc[frame["File"].isin([*visible, SAMPLE_AVERAGE])], bounds)
    difference = None
    if processed:
        shown = {name: processed[name] for name in filenames
                 if name in visible and name in processed}
        difference = clip_spectra(spectra_frame({
            f"{a} - {b}": (plot_axis, shown[a] - shown[b])
            for a, b in combinations(shown, 2)
        }), bounds)
    if overlay.empty:
        st.info("No points from the selected spectra in this wavenumber range.")
    else:
        fig = sample_figure(overlay, difference, method, unit, filenames, selected,
                            reference=reference, dark=st.context.theme.type == "dark")
        st.plotly_chart(fig, theme="streamlit", config=PLOTLY_CONFIG, key="qc_sample_spectra")
        if difference is None or difference.empty:
            st.info("Pairwise difference needs two selected spectra with points in this range.")
    st.caption(ZOOM_CAPTION)
    if processed:
        stats, message = range_pair_stats(
            plot_axis, shown, bounds, exclude_co2=data.exclude_co2, unit=cross_unit(method),
        )
        show_range_stats(stats, message, bounds, method)


SAMPLE_STATUS_COLORS = {"Pass": "green", "Review": "orange", "Fail": "red", "Incomplete": "gray"}
SAMPLE_STATUSES = list(SAMPLE_STATUS_COLORS)


def filter_pairs(frame, chosen, all_pairs):
    if frame.empty or chosen == all_pairs:
        return frame
    if PAIR_COLUMN in frame:
        return frame.loc[frame[PAIR_COLUMN].isin([pair_label(pair) for pair in chosen])]
    keys = pd.Series(list(zip(frame["Setting A"], frame["Setting B"])), index=frame.index)
    return frame.loc[keys.isin(chosen)]


def show_repeat_scan_comparison(data, criteria, tables):
    sensitivity = tables["Threshold Sensitivity"]
    selected = sensitivity["Threshold (%)"].eq(criteria.similarity)
    current = sensitivity.loc[selected].iloc[0]
    unit = "sample × setting groups" if batch_settings(data) else "samples"
    for col, (label, rate, count) in zip(st.columns(3), [
        ("USDA-style pass rate", "USDA-style pass rate (%)", "USDA evaluable"),
        ("Pearson pass rate", "All-pairwise pass rate (%)", "All-pairwise evaluable"),
        ("Method agreement", "Agreement (%)", "Comparable samples"),
    ]):
        count_value = int(current[count])
        col.metric(label, f"{current[rate]:.2f}%" if count_value else "N/A")
        scope = " by both methods" if count == "Comparable samples" else ""
        col.caption(f"{count_value} {unit} evaluable{scope}")

    labels = {
        "Both": "All groups",
        "Disagreements": "Disagreements",
        "Only USDA passed": (
            f"Only USDA-style passed · {int(current['USDA pass / all-pair not pass'])}"
        ),
        "Only all-pairwise passed": (
            f"Only all-pairwise passed · {int(current['All-pair pass / USDA not pass'])}"
        ),
        "Not comparable": f"Not comparable · {int(current['Not comparable'])}",
    }
    view = remember_widget(st, "radio", "Comparison view", options=list(labels),
                           format_func=labels.__getitem__, horizontal=True,
                           key="qc_comparison_view")
    displayed = tables["Method Comparison"]
    if view == "Disagreements":
        displayed = displayed.loc[displayed["Method agreement"] == "Disagree"]
    elif view in ("Only USDA passed", "Only all-pairwise passed"):
        method = ("USDA-style status" if view == "Only USDA passed"
                  else "All-pairwise Pearson status")
        displayed = displayed.loc[(displayed["Method agreement"] == "Disagree")
                                  & (displayed[method] == "Pass")]
    elif view == "Not comparable":
        displayed = displayed.loc[displayed["Method agreement"] == "Not comparable"]
    display_scores(
        displayed,
        columns=("Sample ID", "USDA-style status", "All-pairwise Pearson status",
                 "Method agreement", "USDA-style min similarity (%)",
                 "All-pairwise Pearson min similarity (%)"),
        config={
            "USDA-style status": "USDA-style",
            "All-pairwise Pearson status": "Pearson",
            "Method agreement": "Agreement",
            "USDA-style min similarity (%)": st.column_config.NumberColumn(
                "USDA min (%)", format="%.2f"),
            "All-pairwise Pearson min similarity (%)": st.column_config.NumberColumn(
                "Pearson min (%)", format="%.2f"),
        },
    )
    with st.expander("What if the similarity cutoff changes?"):
        text = remember_widget(st, "text_input", "Extra cutoffs to compare (%)",
                               key="qc_extra_cutoffs", placeholder="e.g. 98.9, 99.1, 99.2",
                               help="Separate values with commas. Trial only: pass/fail "
                                    "decisions and the Setup cutoff do not change.")
        _, problems = parse_cutoffs(text)
        if problems:
            st.warning("Not compared: " + "; ".join(problems) + ".")
        selected = sensitivity["Threshold (%)"].eq(criteria.similarity)
        highlight = selected.map({True: "background-color: rgba(128, 128, 128, 0.24)", False: ""})
        show_table(
            sensitivity.style.apply(lambda _: highlight).format({"Threshold (%)": "{:g}"}),
            hide_index=True, width="stretch",
            column_order=(
                "Threshold (%)", "Source", "Comparable samples", "Not comparable",
                "USDA-style pass rate (%)", "All-pairwise pass rate (%)", "Agreement (%)",
            ),
            column_config={
                "Comparable samples": "Comparable",
                "USDA-style pass rate (%)": st.column_config.NumberColumn(
                    "USDA pass (%)", format="%.2f"),
                "All-pairwise pass rate (%)": st.column_config.NumberColumn(
                    "Pearson pass (%)", format="%.2f"),
                "Agreement (%)": st.column_config.NumberColumn(format="%.2f"),
            },
        )

    with st.expander("Score distributions and exploratory limits"):
        summary = tables["Sample QC"]
        usda = criteria.comparison_method == "USDA-style"
        similarity = "USDA min score (%)" if usda else "Min similarity (%)"
        similarity_label = "USDA-style" if usda else "All-pairwise Pearson"
        for col, (metric, title, label) in zip(st.columns(2), [
            (similarity, "Lowest similarity by QC group", f"{similarity_label} similarity (%)"),
            ("Max NRMSE (%)", "Highest repeat-scan NRMSE by QC group", "NRMSE (%)"),
        ]):
            values = summary[metric].dropna()
            if values.empty:
                continue
            figure = histogram_chart(values, label, dark=st.context.theme.type == "dark")
            figure.update_layout(title_text=title, yaxis_title="QC groups (count)")
            figure.update_traces(hovertemplate=(
                "%{customdata[0]:.5g}–%{customdata[1]:.5g}%: %{y} groups<extra></extra>"
            ))
            if metric == similarity:
                figure.add_vline(x=criteria.similarity, line_dash="dash",
                                 annotation_text=f"Cutoff {criteria.similarity:g}%")
            col.plotly_chart(figure, theme="streamlit", config=PLOTLY_CONFIG,
                             key=f"qc_histogram_{metric}")
        st.caption("MAD is a batch-derived exploratory reference and never changes pass/fail.")
        show_table(tables["Threshold diagnostics"], hide_index=True, width="stretch")


def show_cross_setting_comparison(data, tables, pairs):
    method, window, poly = display_controls(st, "qc_cross_stats", label="Statistics preprocessing")
    cross_tables = statistics_tables(data, tables, method, window, poly)
    chosen = pairs
    if len(pairs) > 1:
        labels = [pair_label(pair) for pair in pairs]
        picked = qc_multiselect("Pairs of settings to show",
                                key="qc_cross_pairs", options=labels, default=labels)
        chosen = [pair for pair in pairs if pair_label(pair) in picked]
        if not chosen:
            st.info("Choose at least one pair of settings to show in the tables.")

    colour = remember_widget(st, "toggle", "Colour ratio bands", key="qc_cross_colour", value=True)
    st.caption("A ratio near 1 means the difference between settings is similar to repeat-scan "
               "variation.")
    frame = filter_pairs(cross_tables["Cross-setting summary"], chosen, pairs)
    pair_rows = filter_pairs(cross_tables["Cross-setting QC"], chosen, pairs)
    repeat = pair_rows.loc[pair_rows["Comparison"].ne("Cross-setting")].dropna(
        subset=["Pearson r (%)"],
    )
    # The underlying repeat-scan scores already use the selected preprocessing and pair grid.
    by_sample = repeat.groupby(["Sample ID", PAIR_COLUMN])["Pearson r (%)"].median()
    names = frame["Setting A"] + " vs " + frame["Setting B"]
    row_keys = pd.MultiIndex.from_arrays([frame["Sample ID"], names])
    replicate_r = by_sample.reindex(row_keys).set_axis(frame.index)
    row_samples = tuple(frame["Sample ID"])
    identity = hashlib.sha256(json.dumps(row_keys.tolist()).encode()).hexdigest()[:16]
    table_key = f"qc_cross_picker_{id(data)}_{identity}"
    state = st.session_state

    def select_row():
        indices = state[table_key]["selection"]["rows"]
        if len(indices) == 1 and 0 <= indices[0] < len(row_samples):
            reset_remembered("qc_cross_sample", row_samples[indices[0]])

    available = sorted({sample for sample, _, _ in data.cross_setting})
    sample = valid_choice(state.get("rc6_value_qc_cross_sample"), available)
    indices = state.get(table_key, {}).get("selection", {}).get("rows", [])
    if not any(0 <= index < len(row_samples) and row_samples[index] == sample for index in indices):
        indices = [row_samples.index(sample)] if sample in row_samples else []
    selection = {"selection": {"rows": indices, "columns": [], "cells": []}}
    if table_key in state and state[table_key]["selection"]["rows"] != indices:
        state[table_key] = selection

    shape = "Median cross-setting Pearson r (%)"
    nrmse = "Median cross-setting NRMSE (%)"
    st.caption("Select a row to show its spectra below.")
    metric_table(
        frame, colour, height=min(36 * (len(frame) + 1) + 3, 36 * 9 + 3), replicate_r=replicate_r,
        columns=("Sample ID", "Setting A", "Setting B", shape, nrmse, RATIO_COLUMN,
                 BAND_COLUMN, "Replicate basis"),
        display={
            shape: st.column_config.NumberColumn(
                "Shape match r (%)", format="%.2f", help=column_help(shape)),
            nrmse: st.column_config.NumberColumn(
                "NRMSE (%)", format="%.2f", help=column_help(nrmse)),
            RATIO_COLUMN: st.column_config.NumberColumn(
                "Cross ÷ repeat", format="%.2f", help=ratio_help(RATIO_COLUMN)),
        },
        key=table_key, on_select=select_row, selection_mode="single-row",
        selection_default=selection,
    )
    shown = valid_choice(state.get("rc6_value_qc_cross_sample"), available)
    st.subheader(f"Cross-setting spectra · {shown}" if shown else "Cross-setting spectra")
    st.caption("Scope: physical sample.")
    show_cross_setting_plots(data)
    with st.expander("Settings and scan counts"):
        show_table(setting_list(data), hide_index=True, width="stretch")
    with st.expander("Cross-setting mean differences"):
        metric_table(filter_pairs(cross_tables["Cross-setting mean diff"], chosen, pairs))
    with st.expander("Cross-setting and replicate pairs"):
        metric_table(pair_rows, colour)


def comparison_downloads(data, criteria, tables):
    cross_batch, full_tables = comparison_data(data, criteria, tables)
    for label, table, filename in (
        ("Export Method Comparison", "Method Comparison", "Method_Comparison.csv"),
        ("Export Threshold Sensitivity", "Threshold Sensitivity", "Threshold_Sensitivity.csv"),
    ):
        st.download_button(label, full_tables[table].to_csv(index=False).encode("utf-8-sig"),
                           file_name=filename, mime="text/csv")
    if cross_batch.cross_setting:
        pairs = cross_setting_pairs(cross_batch)
        picked = st.session_state.get("rc6_value_qc_cross_pairs", [pair_label(p) for p in pairs])
        chosen = [pair for pair in pairs if len(pairs) == 1 or pair_label(pair) in picked]
        _, window, poly = statistics_settings()
        by_sample, _ = method_tables(cross_batch, window, poly, compute=True)
        st.download_button(
            "Export sample metrics by method",
            filter_pairs(by_sample, chosen, pairs).to_csv(index=False).encode("utf-8-sig"),
            file_name="Cross_Setting_Methods_By_Sample.csv", mime="text/csv",
        )


def check_sample_source(data):
    """Keep stale data out of local reruns, which skip the page's source check."""
    state = st.session_state
    if guard_source(state, effective_directory(state)):
        st.rerun()
    try:
        current = file_inventory(data.directory, data.laboratory)
    except (ValueError, OSError) as exc:
        invalidate_source(state, str(exc))
        st.rerun()
    if current != data.inventory:
        invalidate_source(state, "Input files have changed.")
        st.rerun()


def apply_recommendations(tables):
    updated = recommended_reviews(tables, st.session_state.qc_reviews)
    count = len(updated) - len(st.session_state.qc_reviews)
    if set_review_state(updated, f"Applied {count} recommended decisions."):
        st.rerun()
    st.info("No additional unreviewed scans have a recommendation.")


def undo_review():
    state = st.session_state
    updated, history = review_history_undo(state.qc_reviews, state.qc_review_history)
    if set_review_state(updated, "Restored previous review state.", history=history):
        st.rerun()


def sample_evidence(data, criteria, tables, sample, sample_row, filenames, selected):
    suspect = sample_row["Suspected File"]
    action = sample_row["Recommended Action"]
    st.write("**Pairwise diagnostic suspect**", suspect or "None uniquely identified")
    st.write("**Recommended action:**", action)
    if not suspect and ("failed comparison:" in action
                        or sample_row["All-pairwise Pearson status"] == "Not pass"):
        st.caption("A failed comparison shows a disagreement between spectra without identifying "
                   "which scan caused it.")
    st.write("**USDA-style:**", sample_row["USDA-style status"],
             "| **All-pairwise Pearson:**", sample_row["All-pairwise Pearson status"])
    comparison = tables["Method Comparison"]
    display_scores(
        comparison.loc[comparison["Sample ID"] == sample],
        columns=("Reference mode", "Reference file", "USDA-style min similarity (%)",
                 "All-pairwise Pearson min similarity (%)"),
        config={
            "Reference mode": st.column_config.TextColumn("Reference", width=98),
            "Reference file": st.column_config.TextColumn("Reference scan", width=151),
            "USDA-style min similarity (%)": st.column_config.NumberColumn(
                "USDA min (%)", width=92, format="%.2f"),
            "All-pairwise Pearson min similarity (%)": st.column_config.NumberColumn(
                "Pearson min (%)", width=104, format="%.2f"),
        },
    )
    cached = st.session_state.get("qc_batch_comparison")
    if cached is not None and cached[0] == (id(data), criteria):
        _, window, poly = statistics_settings()
        rendered = st.session_state.get("qc_cross_comparison_cache", {})
        results = rendered.get((id(cached[1]), window, poly))
        if results is not None:
            by_sample, _ = results
            # Inspector groups are per setting; cross-setting rows use the physical sample.
            scans = data.groups[sample]
            setting = resolved_group_setting(sample, scans)
            rows = by_sample.loc[
                (by_sample["Sample ID"] == (scans[0].sample if scans else sample))
                & ((setting is None) | by_sample["Setting A"].eq(setting)
                   | by_sample["Setting B"].eq(setting))
            ]
            if not rows.empty:
                st.markdown("**Cross-setting metrics across preprocessing methods**")
                metric_table(rows, colour=True, height=36 * (len(rows) + 1) + 3)
    st.markdown("**Spectra**")
    visible = qc_multiselect("Show spectra", options=filenames,
                             default=filenames, key=f"qc_plot_{sample}")
    show_sample_plots(
        data, sample, filenames, visible, selected, criteria.reference_mode,
    )

    with st.expander("USDA-style scan scores and reference"):
        sample_scores(tables, sample)
    pair_frame = tables["Pairwise QC"]
    if not pair_frame.empty:
        with st.expander("All-pairwise Pearson and diagnostic metrics"):
            shown_pairs = pair_frame.loc[pair_frame["Sample ID"] == sample].rename(
                columns={"Reference comparison": "Pair includes replicate 1",
                         "Similarity (%)": "All-pairwise Pearson (%)"}
            )
            metric_table(shown_pairs)
    regional_frame = tables["Regional QC"]
    if not regional_frame.empty:
        with st.expander("Regional QC"):
            show_table(regional_frame.loc[regional_frame["Sample ID"] == sample],
                         hide_index=True)


def sample_scan_picker(data, sample, file_rows, filenames):
    state = st.session_state
    file_key = f"qc_file_{sample}"
    plot_key = f"qc_plot_{sample}"
    selected = valid_choice(state.get(f"rc6_value_{file_key}"), filenames)
    rows = file_rows[["File Name", "Replicate ID", "File Diagnosis"]]
    row_files = tuple(rows["File Name"])
    identity = hashlib.sha256(json.dumps([sample, row_files]).encode()).hexdigest()[:16]
    table_key = f"qc_scan_picker_{id(data)}_{identity}"

    def select_row():
        indices = state[table_key]["selection"]["rows"]
        # Streamlit reports positions in the original frame even after browser sorting.
        if len(indices) == 1 and 0 <= indices[0] < len(row_files):
            name = row_files[indices[0]]
            reset_remembered(file_key, name)
            visible = state.get(f"rc6_value_{plot_key}", filenames)
            if name not in visible:
                reset_remembered(plot_key, [*visible, name])

    indices = [row_files.index(selected)] if selected in row_files else []
    selection = {"selection": {"rows": indices, "columns": [], "cells": []}}
    if table_key in state and state[table_key]["selection"]["rows"] != indices:
        state[table_key] = selection
    st.markdown("**Scans**")
    show_table(rows, hide_index=True, key=table_key, on_select=select_row,
               selection_mode="single-row", selection_default=selection)
    return selected


def sample_review(criteria, file_rows):
    st.markdown("**Review decisions**")
    comparison_method = criteria.comparison_method
    concise = ["Replicate ID", "File Name", "File Diagnosis"]
    if comparison_method == "USDA-style":
        concise += ["Reference mode", "Reference file", "USDA score (%)", "Score status",
                    "Advanced status"]
    else:
        concise += ["Min similarity (%)"]
    concise += ["Recommended decision", "Manual decision", "Decision source",
                "Recommendation reason"]
    review_editor(file_rows.reindex(columns=concise), "sample", file_rows)


def sample_decision_form(criteria, sample, file_rows, filenames, feedback):
    st.markdown("**Scan decision**")
    st.caption("Scope: scan. Save a decision and reason for each selected scan.")
    name = remember_widget(st, "selectbox", "Exact file / scan ID", options=filenames,
                           key=f"qc_file_{sample}")
    previous = st.session_state.qc_reviews.get(name, {})
    choices = list(DECISION_ORDER)
    revision = st.session_state.get("qc_review_revision", 0)
    with st.form(f"qc_review_{name}_{criteria}_{revision}"):
        decision = st.radio("Decision", choices,
                            index=choices.index(previous.get("decision", choices[0])))
        reason = st.text_area("Reason (optional)", value=previous.get("reason", ""))
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            save = st.form_submit_button("Save review decision")
            if feedback:
                st.success(feedback)
            if save:
                save_review_edits([{
                    "File Name": name, "Manual decision": decision, "Manual reason": reason,
                }], file_rows, scan_feedback=f"Saved {decision} for {name}.")


def advance_sample(sample):
    reset_remembered("qc_sample", sample)


def clear_sample_filters():
    reset_remembered("qc_status_filter", SAMPLE_STATUSES)
    reset_remembered("qc_plan_filter", [])
    reset_remembered("qc_queue_review", "All samples")


def go_to_setup():
    st.button("Go to Setup", on_click=request_section, args=("qc", "Setup"))


@st.fragment
def sample_workbench(data, criteria, tables, queue_rows, counts):
    check_sample_source(data)
    summary = tables["Sample QC"]
    file_table = tables["File QC"]
    active = st.session_state.get("rc6_value_qc_status_filter", SAMPLE_STATUSES)
    for col, (status, color) in zip(st.columns(4), SAMPLE_STATUS_COLORS.items()):
        col.button(f":{color}[{status} · {counts.get(status, 0)}]", key=f"qc_count_{status}",
                   icon=":material/check:" if active == [status] else None,
                   help=f"Show only {status} groups", width="stretch",
                   on_click=reset_remembered, args=("qc_status_filter", [status]))
    feedback = st.session_state.pop("qc_scan_feedback", None)
    queue, detail = st.columns([1, 1.9], gap="medium")
    with queue:
        st.subheader("Sample queue")
        picker = st.container()
        statuses = qc_multiselect(
            "Show sample statuses", key="qc_status_filter",
            options=SAMPLE_STATUSES, default=SAMPLE_STATUSES,
        )
        plan = qc_multiselect(
            "Filter by plan completeness", key="qc_plan_filter",
            options=sorted(summary["Plan completeness"].unique()), default=[],
            help="Leave empty to include all plan statuses.",
        )
        review_status = remember_widget(
            st, "selectbox", "Review status", key="qc_queue_review",
            options=["All samples", "Pending review", "Reviewed"],
        )
        queued = queue_rows.loc[queue_rows["Sample QC"].isin(statuses)]
        if plan:
            queued = queued.loc[queued["Plan completeness"].isin(plan)]
        if review_status == "Pending review":
            queued = queued.loc[queued["Pending scans"] > 0]
        elif review_status == "Reviewed":
            queued = queued.loc[queued["Pending scans"] == 0]
        options = queued["Sample ID"].tolist()
        if not options:
            if queue_rows.empty:
                reason = "QC found no sample groups."
            elif not statuses:
                reason = "No sample QC statuses are selected."
            else:
                reason = "No sample groups match these filters."
            st.info(reason)
            st.button("Clear filters", on_click=clear_sample_filters)
            if feedback:
                st.success(feedback)
            return
        sample = remember_widget(picker, "selectbox", "Sample ID", key="qc_sample", options=options)
        theme = "dark" if st.context.theme.type == "dark" else "light"
        status_styles = {
            status: f"color: {value}" for status, color in SAMPLE_STATUS_COLORS.items()
            if (value := st.get_option(f"theme.{theme}.{color}TextColor"))
        }
        show_table(
            queued.style.map(status_styles.get, subset=["Sample QC"]),
            hide_index=True, height=min(36 * (len(queued) + 1) + 3, 400),
            column_order=("Sample ID", "Sample QC"),
            column_config={
                "Sample ID": st.column_config.TextColumn(width=215),
                "Sample QC": st.column_config.TextColumn("QC", width=72),
            },
        )
        scans = data.groups[sample]
        filenames = [scan.filename for scan in scans]
        file_rows = file_table.loc[file_table["Sample ID"] == sample]
        sample_decision_form(criteria, sample, file_rows, filenames, feedback)
    with detail:
        physical = scans[0].sample
        setting = resolved_group_setting(sample, scans) if sample != physical else None
        st.subheader(f"{sample} · {len(scans)} {'scan' if len(scans) == 1 else 'scans'}")
        st.caption(f"Physical sample: {physical}")
        st.caption(f"Scope: sample × setting · {setting}" if setting else "Scope: physical sample")
        sample_row = summary.loc[summary["Sample ID"] == sample].iloc[0]
        actionable = (
            file_rows["Recommended decision"].isin(["Keep", "Rescan required"])
            & file_rows["Decision source"].eq("Not reviewed")
        ).any()
        index = options.index(sample)
        next_sample = options[min(index + 1, len(options) - 1)]
        with st.container(horizontal=True, gap="small"):
            if st.button("Apply recommendations for this group", disabled=not actionable,
                         wrap=True):
                apply_recommendations({"File QC": file_rows})
            if st.button("Undo last review change", wrap=True,
                         disabled=not st.session_state.get("qc_review_history")):
                undo_review()
            st.button("Next sample", disabled=sample == next_sample,
                      on_click=advance_sample, args=(next_sample,), wrap=True)
        selected = sample_scan_picker(data, sample, file_rows, filenames)
        sample_evidence(data, criteria, tables, sample, sample_row, filenames, selected)
    sample_review(criteria, file_rows)


def batch_review(data, criteria, tables):
    file_table = tables["File QC"]
    strategy = criteria.decision_strategy
    comparison_method = criteria.comparison_method
    st.caption("Scope: scans in this batch.")
    cols = st.columns(4)
    for col, choice in zip(cols, DECISION_ORDER):
        label = "Scans pending review" if choice == "Pending review" else f"Saved: {choice}"
        col.metric(label, int((file_table["Manual decision"] == choice).sum()))
    suggestions = file_table["Recommended decision"].value_counts()
    show_table(suggestions.rename_axis("Suggested decision").rename("Scans"))
    if strategy == "Routine QC":
        display_scores(tables["Sample QC"])
    st.caption("Apply recommendations to unreviewed scans across the batch. "
               "Scans without a recommendation stay pending.")
    pending_files = file_table.loc[file_table["Manual decision"] == "Pending review"].copy()
    if not pending_files.empty:
        pending_files["Pending cause"] = pending_files.apply(
            lambda row: "Explicitly saved Pending" if row["Decision source"] != "Not reviewed"
            else "Awaiting batch application" if row["Recommended decision"] != "Pending review"
            else row["Recommendation reason"], axis=1,
        )
        show_table(pending_files["Pending cause"].value_counts().rename("Scans"),
                     hide_index=False)
    if strategy == "Routine QC":
        conflicts = tables["File QC"].loc[
            (tables["File QC"]["Manual decision"] != "Pending review")
            & (tables["File QC"]["Manual decision"] != tables["File QC"]["Recommended decision"])
        ]
        if not conflicts.empty:
            st.warning(
                f"{len(conflicts)} saved decisions differ from Routine QC recommendations. "
                "Resolve overrides before freezing a whole-sample calibration selection."
            )
    if st.button("Apply recommended decisions to unreviewed files"):
        apply_recommendations(tables)
    st.caption(
        "Decision source: Not reviewed = no saved decision. Manual = explicitly saved "
        "by you. Applied recommendation = saved by the batch action."
    )
    history = st.session_state.get("qc_review_history", [])
    revision = st.session_state.get("qc_review_revision", 0)
    with st.expander("Reset or undo review decisions"):
        st.caption("Clear removes saved decisions and reasons for this batch. "
                   "Undo restores the previous review state.")
        confirmed_clear = st.checkbox(
            "Confirm clearing all manual and applied decisions",
            key=f"qc_confirm_clear_{revision}",
            disabled=not st.session_state.qc_reviews,
        )
        clear_col, undo_col = st.columns(2)
        if clear_col.button(
            "Clear all decisions", disabled=not confirmed_clear or not st.session_state.qc_reviews
        ):
            count = len(st.session_state.qc_reviews)
            if set_review_state({}, f"Cleared {count} decisions. Use Undo to restore them."):
                st.rerun()
        if undo_col.button("Undo last decision change", disabled=not history):
            undo_review()
    with st.expander("All files and unresolved inputs"):
        selected = qc_multiselect(
            "Filter file diagnosis", key="qc_file_filter",
            options=["Consistent", "Suspected", "Needs review", "Invalid", "Unmatched"],
            default=["Consistent", "Suspected", "Needs review", "Invalid", "Unmatched"],
        )
        show_pending = remember_widget(st, "checkbox", "Pending decisions only", key="qc_pending")
        decisions_filter = qc_multiselect(
            "Filter saved decisions", key="qc_decision_filter",
            options=list(DECISION_ORDER), default=list(DECISION_ORDER),
        )
        sample_options = sorted(file_table["Sample ID"].dropna().astype(str).unique().tolist())
        chosen_samples = qc_multiselect(
            "Filter sample IDs (empty = all)", key="qc_sample_filter",
            options=sample_options,
        )
        display = file_table.loc[file_table["File Diagnosis"].isin(selected)
                                 & file_table["Manual decision"].isin(decisions_filter)]
        if chosen_samples:
            display = display.loc[display["Sample ID"].isin(chosen_samples)]
        if show_pending:
            display = display.loc[display["Manual decision"] == "Pending review"]
        detailed = remember_widget(st, "checkbox", "Show detailed metrics and error messages",
                                   key="qc_detailed")
        columns = ["Sample ID", "Replicate ID", "File Name", "File Diagnosis"]
        if comparison_method == "USDA-style":
            columns += ["Reference mode", "Reference file", "USDA score (%)", "Score status",
                        "Advanced status"]
        columns += ["Recommended decision", "Manual decision", "Decision source",
                    "Recommendation reason"]
        review_editor(display if detailed else display.reindex(columns=columns),
                      "all_files", file_table)

    if data.unmatched:
        with st.expander("Resolve unmatched files for optional calibration"):
            unmatched_name = st.selectbox("Unmatched filename", data.unmatched)
            unmatched_reason = st.text_input("Reason for excluding unmatched file (optional)")
            if st.button("Confirm exclusion of unmatched file"):
                save_review_edits([{
                    "File Name": unmatched_name, "Manual decision": "Exclude",
                    "Manual reason": unmatched_reason,
                }], tables["File QC"])



def show_export_reports(data, criteria, tables, output, output_ready, timestamp):
    export_view = remember_widget(st, "radio", "Export view", key="qc_export_view",
                                  options=["Agreed spectra", "Review decisions", "Rescan list",
                                           "USDA scan scores", "Comparison tables"],
                                  format_func=lambda choice: (
                                      "USDA-style scan scores" if choice == "USDA scan scores"
                                      else choice
                                  ),
                                  horizontal=True)
    if export_view == "Comparison tables":
        comparison_downloads(data, criteria, tables)
    elif export_view == "USDA scan scores":
        scores = tables["USDA Scan Scores"]
        display_scores(
            scores,
            columns=("Sample ID", "File Name", "USDA score (%)", "Score status", "Advanced status"),
        )
        st.download_button(
            "Export USDA-style scan scores", scores.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"USDA_Scan_Scores_{timestamp}.csv", mime="text/csv",
            help="Includes the unrounded scores, reference, coverage, weights and threshold.",
        )
    elif export_view == "Agreed spectra":
        agreed = tables["Agreed Spectra"]
        groups = agreed["Sample ID"].nunique()
        st.write(f"Suggested Keep: {len(agreed)} scans across {groups} QC groups.")
        saved = agreed["Manual decision"].where(agreed["Decision source"].ne("Not reviewed"),
                                                "Not saved")
        show_table(
            agreed.assign(**{"Manual decision": saved}), hide_index=True,
            column_order=("Sample ID", "File Name", "Recommended decision", "Manual decision"),
            column_config={
                "Recommended decision": st.column_config.TextColumn("Suggested", width=104),
                "Manual decision": st.column_config.TextColumn("Saved decision", width=137),
            },
        )
        with st.expander("Edit saved decisions"):
            review_editor(agreed, "agreed", tables["File QC"],
                          columns=("Sample ID", "File Name", "Manual decision", "Manual reason"))
        st.download_button(
            "Export Agreed Spectra", agreed.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"Agreed_Spectra_{timestamp}.csv", mime="text/csv",
            help="Exports scans QC suggests keeping. Use Edit saved decisions to log your review.",
        )
    elif export_view == "Review decisions":
        review = tables["Review decisions"]
        st.caption("Recorded manual or applied-recommendation decisions. Pending is not approval.")
        review_editor(review, "export_review", tables["File QC"],
                      columns=("Sample ID", "File Name", "Manual decision", "Manual reason",
                               "Decision source"))
        kept = review.loc[review["Manual decision"] == "Keep"]
        st.download_button("Export Reviewed Keep List",
                           kept.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"Reviewed_Keep_{timestamp}.csv", mime="text/csv")
    else:
        sample_rescans = tables["Sample Rescan List"]
        st.markdown("**Sample-level rescan list**")
        show_table(sample_rescans, hide_index=True)
        st.download_button(
            "Export Sample Rescan List", sample_rescans.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"Sample_Rescan_List_{timestamp}.csv", mime="text/csv",
        )
        st.markdown("**Replicate-level rescan list**")
        rescan = tables["Rescan List"]
        rescan_mode = remember_widget(
            st, "radio", "Rescan export", options=["All", "Confirmed only", "Suggestions only"],
            horizontal=True, key="qc_rescan_mode",
            help="Only existing files can be edited directly in the decision table.",
        )
        if rescan_mode == "Confirmed only":
            rescan = rescan.loc[rescan["Type"] == "Confirmed rescan"]
        elif rescan_mode == "Suggestions only":
            rescan = rescan.loc[rescan["Type"] != "Confirmed rescan"]
        show_table(rescan, hide_index=True,
                   column_order=("Sample ID", "File Name", "Type", "Reason"))
        file_table = tables["File QC"]
        affected_samples = set(rescan["Sample ID"].dropna()) - {""}
        affected_files = set(rescan["File Name"].dropna()) - {""}
        related = file_table.loc[
            file_table["Sample ID"].isin(affected_samples)
            | file_table["File Name"].isin(affected_files)
        ]
        review_editor(related.reindex(columns=[
            "Sample ID", "File Name", "File Diagnosis", "Recommended decision",
            "Manual decision", "Manual reason",
        ]), "rescan", file_table)
        st.download_button("Export Rescan List", rescan.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"Rescan_List_{timestamp}.csv", mime="text/csv")
    if not output:
        st.info("Choose a QC output directory in Setup to save reports.")
    if st.button("Save Excel QC report", disabled=not output_ready):
        try:
            folder = Path(output).expanduser()
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"Spectral_QC_Report_{timestamp}.xlsx"
            with path.open("xb") as stream:
                cross_batch, full_tables = comparison_data(data, criteria, tables)
                stream.write(report_bytes(report_tables(cross_batch, full_tables), criteria))
            st.success(f"Saved {path}")
            st.session_state.qc_saved_folder = str(folder)
        except (OSError, ValueError) as exc:
            st.error(str(exc))


def show_review_snapshots(data, criteria, tables, output, output_ready, timestamp):
    state = st.session_state
    directory, inventory = data.directory, data.inventory
    restore = st.file_uploader("Inspect a QC manifest from this spectral source", type=["json"])
    if restore is not None:
        try:
            signature = (hashlib.sha256(restore.getbuffer()).hexdigest(), directory, inventory)
            if state.get("qc_snapshot_signature") != signature:
                payload = json.loads(restore.getvalue())
                validate_manifest(payload, directory)
                state.qc_snapshot_payload = payload
                state.qc_snapshot_signature = signature
            payload = state.qc_snapshot_payload
            st.markdown(f"**Saved method** · {saved_score_method(payload)}")
            frozen = payload["selection"]["frozen"]
            kind = "Frozen selection" if frozen else "Review snapshot"
            st.caption(f"{payload['created_utc']} · {kind}")
            with st.expander("Saved results and decisions"):
                results = payload["automatic_results"]
                table = st.selectbox("Saved result table", options=list(results),
                                     key=f"qc_snapshot_table_{payload['manifest_id']}")
                display_scores(pd.DataFrame(results[table]))
                saved_decisions = pd.DataFrame.from_dict(payload["decisions"], orient="index")
                if len(saved_decisions):
                    show_table(saved_decisions.rename_axis("File Name").reset_index(),
                                 hide_index=True)
                else:
                    st.caption("No manual or applied decisions were recorded.")
                if frozen:
                    choice = payload["selection"]
                    st.caption(f"Frozen spectra · {len(choice['retained'])} retained · "
                               f"{len(choice['excluded'])} excluded.")
            if review_matches_inputs(payload, data) and review_matches_criteria(payload, criteria):
                if st.button("Restore saved review"):
                    validate_manifest(payload, directory)
                    if set_review_state(payload["decisions"], "Restored saved review."):
                        st.rerun()
                    st.info("Saved review already matches the current decisions.")
            else:
                st.info("This snapshot is read-only under the current input and scoring settings. "
                        "Its original results and recorded decisions are shown above.")
        except (ValueError, OSError, TypeError, KeyError) as exc:
            st.error(f"Cannot open this snapshot: {exc}")
    else:
        state.pop("qc_snapshot_signature", None)
        state.pop("qc_snapshot_payload", None)

    if not output:
        st.info("Choose a QC output directory in Setup to save snapshots.")
    if st.button("Save review snapshot", disabled=not output_ready):
        try:
            folder = Path(output).expanduser() / f"QC_{timestamp}"
            folder.mkdir(parents=True, exist_ok=False)
            cross_batch, full_tables = comparison_data(data, criteria, tables)
            payload = build_manifest(data, criteria, full_tables, st.session_state.qc_reviews)
            save_manifest(folder / "QC_Manifest.json", payload)
            (folder / "Spectral_QC_Report.xlsx").write_bytes(
                report_bytes(report_tables(cross_batch, full_tables), criteria)
            )
            st.session_state.qc_saved_folder = str(folder)
            st.success(f"Review saved in {folder}")
        except Exception as exc:
            st.error(str(exc))


def show_spectral_file_export(data, criteria, tables, output, timestamp):
    state = st.session_state
    export_choices = qc_multiselect(
        "Decisions to export", key="qc_export_choices",
        options=["Keep", "Exclude", "Rescan required", "Pending review"],
        default=["Keep"],
        help="Uses saved decisions. Apply recommendations first to include recommended Keep "
             "files. Pending files still require review before calibration.",
    )
    file_format = remember_widget(
        st, "radio", "File format", key="qc_export_format",
        options=[ORIGINAL_FILES, CSV_TABLE], horizontal=True,
        help="Copy original files or export raw absorbance as CSV. Freeze calibration from "
             "the Calibration section.",
    )
    orientation = SCANS_AS_ROWS
    if file_format == CSV_TABLE:
        orientation = remember_widget(
            st, "radio", "Orientation", key="qc_export_orientation",
            options=[SCANS_AS_ROWS, WAVENUMBERS_AS_ROWS], horizontal=True,
            help="One CSV per setting, ordered from high to low wavenumber. Off-grid scans "
                 "are linearly interpolated onto the common grid and flagged in "
                 "Exported_Spectra.csv. Scan metadata occupies the first five columns or rows.",
        )
    destination_col, browse_col, reset_col = st.columns([4.5, 1, 2], vertical_alignment="bottom")
    selected = browse_button(browse_col, key="qc_browse_export", kind="directory",
                             prompt="Choose a parent folder for this export")
    if selected is not None:
        reset_remembered("qc_export_parent", str(selected))
        keep_project_path("qc_export_parent")
    if reset_col.button("Use QC output directory", key="qc_default_export", disabled=not output,
                        wrap=True):
        reset_remembered("qc_export_parent", output)
        keep_project_path("qc_export_parent")
    apply_project_default("qc_export_parent", "qc", suggested=output)
    export_parent = remember_widget(
        destination_col, "text_input", "Export folder", key="qc_export_parent",
        on_change=lambda: keep_project_path("qc_export_parent"),
    ).strip()
    export_ready = show_output_directory(export_parent, "Spectra export", data.directory,
                                         *known_spectra_folders())
    try:
        export_rows = decision_export_rows(
            tables["File QC"], st.session_state.qc_reviews, export_choices
        ) if export_choices else []
        count = len(export_rows)
        st.write(f"{count} {'spectrum' if count == 1 else 'spectra'} selected for "
                 f"{'copying' if file_format == ORIGINAL_FILES else 'the CSV tables'}.")
        if st.button("Export selected spectra", disabled=not export_rows or not export_ready):
            try:
                target, count = export_decision_spectra(
                    data, tables, st.session_state.qc_reviews, export_choices,
                    Path(export_parent).expanduser() / f"QC_Spectra_{timestamp}", criteria,
                    file_format, orientation,
                )
                st.session_state.qc_export_folder = str(target)
                reset_remembered("qc_export_parent", "")
                state.pop("project_default_qc_export_parent", None)
                state.qc_export_notice = f"Exported {count} spectra to {target}"
                st.rerun()
            except (OSError, ValueError) as exc:
                st.error(f"Export failed: {exc}")
    except ValueError as exc:
        st.error(str(exc))
    if "qc_export_notice" in state:
        st.success(state.pop("qc_export_notice"))
    if st.session_state.get("qc_export_folder"):
        st.code(st.session_state.qc_export_folder)
        if st.button("Open exported spectra folder"):
            try:
                open_local_folder(st.session_state.qc_export_folder)
            except (OSError, RuntimeError) as exc:
                st.warning(str(exc))


st.title("Spectral QC")
section = section_navigation("qc")
if section == "Setup":
    state = st.session_state
    config, criteria, output = render_setup()
    directory, inventory, _, batch_label, *_ = config

else:
    state = st.session_state
    current_directory = effective_directory(state)
    stale = guard_source(state, current_directory)
    if source_mode(state) == "linked" and (
            not current_directory or not Path(current_directory).is_dir()):
        invalidate_source(state, "The linked Modeling spectra folder is unavailable.")
        stale = "The linked Modeling spectra folder is unavailable."
    if stale:
        st.warning(f"{stale} Previous QC results are not current. Run QC again in Setup.")
        previous = state.get("qc_config")
        if previous:
            st.caption(f"Previous source: {previous[0]}")
        st.caption(f"Current source: {current_directory or 'Not selected'}")
        go_to_setup()
        st.stop()
    context = st.session_state.get("rc6_qc_setup")
    if context is None:
        show_output_directory(state.get("rc6_value_qc_output"), "QC reports and snapshots",
                              validate=False)
        st.info("Complete Setup and run QC first.")
        go_to_setup()
        st.stop()
    config, criteria, output = context
    directory, inventory, _, batch_label, *_ = config
    if project_folder("qc") or state.get("project_default_qc_output"):
        qc_output_default(state, directory)
        output = state.get("rc6_value_qc_output", output).strip()
        state.rc6_qc_setup = (config, criteria, output)
    try:
        if canonical_directory(directory) != canonical_directory(current_directory):
            invalidate_source(state, "The spectral source changed.")
            st.warning("The spectral source changed. Return to Setup and run QC again.")
            st.stop()
        if file_inventory(directory, config[12] if len(config) > 12 else None) != inventory:
            invalidate_source(state, "Input files have changed.")
            st.warning("Input files have changed. Return to Setup and run QC again.")
            st.stop()
    except (OSError, ValueError) as exc:
        invalidate_source(state, "The spectral source is unavailable.")
        st.error(str(exc))
        st.stop()
if len(config) < 14 or config[13] != criteria.usda_algorithm:
    st.session_state.pop("qc_frozen", None)
    st.warning("This session contains scores from the earlier Pearson method. Open Setup and "
               "run QC to score the original spectra with USDA-style.")
    if section != "Setup":
        go_to_setup()
    st.stop()
strategy = criteria.decision_strategy
comparison_method = criteria.comparison_method
if "qc_data" not in st.session_state:
    if section != "Setup":
        show_output_directory(output, "QC reports and snapshots", validate=False)
        st.info("Run QC in Setup to populate this section.")
        go_to_setup()
    st.stop()
if st.session_state.get("rc7_qc_stale_reason") or st.session_state.get("qc_config") != config:
    st.session_state.pop("qc_frozen", None)
    st.warning("Inputs or files have changed. Run QC again to refresh metrics.")
    if section != "Setup":
        go_to_setup()
    st.stop()
data = st.session_state.qc_data
if st.session_state.get("qc_review_criteria") != criteria:
    # Archive review decisions rather than silently applying them under a new rule.
    archive = st.session_state.setdefault("qc_review_archive", [])
    if st.session_state.qc_reviews:
        archive.append((st.session_state.qc_review_criteria, st.session_state.qc_reviews.copy()))
    st.session_state.qc_reviews = {}
    st.session_state.qc_review_history = []
    st.session_state.qc_review_revision = st.session_state.get("qc_review_revision", 0) + 1
    st.session_state.pop("qc_frozen", None)
    st.session_state.qc_review_criteria = criteria
    st.session_state.qc_review_notice = (
        "The scoring method, reference spectrum or acceptance criteria changed. "
        "Review the new results before applying decisions again."
    )
    st.info(st.session_state.qc_review_notice)

cache_key = (st.session_state.get("qc_review_revision", 0),
             criteria.usda_algorithm, criteria.reference_mode)
if st.session_state.get("rc6_qc_table_revision") != cache_key or (
    "rc6_qc_tables" not in st.session_state
):
    try:
        refreshed = evaluate_review(data, criteria, st.session_state.qc_reviews)
    except (ValueError, OSError) as exc:
        invalidate_source(st.session_state, str(exc))
        st.session_state.pop("rc6_qc_tables", None)
        st.session_state.pop("rc6_qc_table_revision", None)
        st.error(f"QC could not evaluate the current inputs. {exc} Run QC again in Setup.")
        if section != "Setup":
            go_to_setup()
        st.stop()
    st.session_state.rc6_qc_tables = refreshed
    st.session_state.rc6_qc_table_revision = cache_key
tables = st.session_state.rc6_qc_tables

if section == "Setup":
    st.success("QC results are current. Open Samples to review them.")
    next_step("qc", section)
    st.stop()
output_ready = show_output_directory(
    output, "QC reports and snapshots", directory, *known_spectra_folders(),
    validate=section in ("Export", "Calibration"),
)
if not output and section == "Calibration":
    st.warning("Choose a QC output directory in Setup.")
    st.stop()
if data.instrument_expected:
    plan_label = "Targets " + "; ".join(
        f"{setting} {count}" for setting, count in sorted(
            data.instrument_expected.items(), key=lambda item: setting_sort_key(item[0]))
    )
else:
    plan_label = (f"Batch target {data.expected}" if data.expected is not None
                  else "Planned count unknown")
if data.expected_overrides:
    plan_label += f" · {len(data.expected_overrides)} sample-specific targets"
source_name = batch_label or data.laboratory or Path(directory).name
active_method = (f"USDA-style · {criteria.reference_mode}"
                 if comparison_method == "USDA-style" else "All-pairwise Pearson")
operator = "≥" if comparison_method == "USDA-style" else ">"
batch_summary = (f"{source_name} · {strategy} · {active_method} · "
                 f"{operator} {criteria.similarity:g}% · {plan_label}")
if section != "Calibration":
    st.caption(batch_summary)
if st.session_state.get("qc_review_notice"):
    st.success(st.session_state.pop("qc_review_notice"))
summary = tables["Sample QC"]
timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")

if section == "Samples":
    counts = summary["Sample QC"].value_counts()
    total = len(summary)
    passed = int(counts.get("Pass", 0))
    unit = "sample × setting groups" if batch_settings(data) else "physical samples"
    if passed == total:
        st.write(f"All {total} {unit} passed the active QC rules.")
    else:
        st.write(f"{passed} of {total} {unit} passed. Check the remaining groups in the queue.")
    file_table = tables["File QC"]
    pending = file_table.loc[file_table["Manual decision"].eq("Pending review"), "Sample ID"]
    queue_rows = summary[["Sample ID", "Sample QC", "Plan completeness"]].copy()
    queue_rows["Pending scans"] = queue_rows["Sample ID"].map(pending.value_counts()).fillna(0)
    queue_rows["Pending scans"] = queue_rows["Pending scans"].astype(int)
    queue_rows = queue_rows.sort_values(
        "Pending scans", key=lambda counts: counts.gt(0), ascending=False, kind="stable",
    )
    sample_workbench(data, criteria, tables, queue_rows, counts)
    metadata_warnings = tables.get("Spectrum metadata warnings")
    if metadata_warnings is not None:
        flagged = metadata_warnings["File Name"].nunique()
        scan_label = "scan" if flagged == 1 else "scans"
        with st.expander(f"PerkinElmer file checks · {flagged} {scan_label} flagged"):
            st.warning("Check the sample name, atmospheric correction, or wavenumber spacing. "
                       "These checks leave QC results as reported.")
            show_table(metadata_warnings, hide_index=True)
    with st.expander("Batch review decisions"):
        batch_review(data, criteria, tables)

elif section == "Compare":
    cross_batch, comparison_tables = comparison_data(data, criteria, tables)
    has_cross = bool(cross_batch.cross_setting)
    part = section_navigation("qc_compare", disabled=() if has_cross else ("Cross-setting",))
    if not has_cross:
        reason = ("the batch has only one setting." if len(batch_settings(cross_batch)) < 2
                  else "no sample was measured in more than one setting.")
        st.caption(f"Cross-setting is unavailable because {reason}")
    if part == "Repeat-scan QC":
        st.caption(f"Reference: {criteria.reference_mode} · Similarity cutoff: "
                   f"{criteria.similarity:g}% · USDA-style ≥ cutoff · Pearson > cutoff")
    else:
        st.caption("Diagnostic only, no pass/fail. A setting is an instrument or a file-name "
                   "tag such as noCO2.")
    metric_guide(criteria, cross=has_cross)

    if part == "Repeat-scan QC":
        show_repeat_scan_comparison(data, criteria, comparison_tables)
    else:
        view = section_navigation("qc_cross", compact=True)
        pairs = cross_setting_pairs(cross_batch)
        if view == "By sample":
            show_cross_setting_comparison(cross_batch, comparison_tables, pairs)
        else:
            labels = state.get("rc6_value_qc_cross_pairs", [pair_label(p) for p in pairs])
            chosen = [pair for pair in pairs if len(pairs) == 1 or pair_label(pair) in labels]
            show_method_comparison(cross_batch, chosen, pairs)

elif section == "Export":
    view = section_navigation("qc_export", compact=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    if view == "Reports":
        show_export_reports(data, criteria, tables, output, output_ready, timestamp)
    elif view == "Review snapshots":
        show_review_snapshots(data, criteria, tables, output, output_ready, timestamp)
    else:
        show_spectral_file_export(data, criteria, tables, output, timestamp)

    if (view != "Spectral files" and state.get("qc_saved_folder")
            and st.button("Open QC results folder")):
        try:
            open_local_folder(st.session_state.qc_saved_folder)
        except (OSError, RuntimeError) as exc:
            st.warning(str(exc))

elif section == "Calibration":
    readiness = st.empty()
    settings = batch_settings(data)
    setting = None
    if settings:
        setting = remember_widget(
            st, "radio", "Setting for calibration", key="qc_calibration_setting",
            options=settings, index=None, horizontal=True,
        )
        st.caption("This folder has scans measured with more than one setting. Pick the one "
                   "setting to use for calibration; scans of the other settings are not "
                   "included.")
    min_retained = remember_widget(st, "number_input", "Minimum retained scans per sample",
                                   key="qc_min_retained", min_value=2, value=2)
    allow_single = remember_widget(
        st, "checkbox", "Allow explicitly reviewed single-scan exceptions", key="qc_allow_single"
    )
    frozen_options = (min_retained, allow_single)
    if settings:
        frozen_options += (setting,)
    if (st.session_state.get("qc_frozen") and
            st.session_state.get("rc6_qc_frozen_options") != frozen_options):
        st.session_state.pop("qc_frozen", None)
        changed = "Calibration options" if settings else "Calibration retention options"
        st.info(f"{changed} changed; freeze the selection again.")
    selection_preview = None
    can_freeze = False
    try:
        _, selection_preview = review_selection(
            data, tables, st.session_state.qc_reviews, min_retained=min_retained,
            setting=setting,
        )
        pending = len(selection_preview["pending"])
        unresolved = f"{pending:,} unresolved {'scan' if pending == 1 else 'scans'}"
        if settings and setting is None:
            readiness.warning(f"Cannot freeze yet · {unresolved} across all settings. "
                              "Choose the setting for calibration.")
        elif pending:
            readiness.warning(f"Cannot freeze yet · {unresolved}. Review or exclude them first.")
        else:
            review_selection(
                data, tables, st.session_state.qc_reviews, freeze=True,
                min_retained=min_retained, allow_single=allow_single, setting=setting,
            )
            can_freeze = output_ready
            if st.session_state.get("qc_frozen"):
                readiness.success(f"Selection frozen · {unresolved}.")
            elif can_freeze:
                readiness.success(f"Ready to freeze · {unresolved}.")
            else:
                readiness.warning(f"Cannot freeze yet · {unresolved}. Check the QC output folder.")
    except ValueError as exc:
        unresolved = " · 0 unresolved scans" if selection_preview is not None else ""
        readiness.warning(f"Cannot freeze yet{unresolved}. {exc}")
    confirmed = st.checkbox(
        "Confirm suggested Keep for passing groups and all recorded manual decisions",
        key=f"qc_freeze_confirm_{st.session_state.get('qc_review_revision', 0)}"
            f"_{min_retained}_{allow_single}" + (f"_{setting}" if settings else ""),
    )
    if st.button("Freeze reviewed spectra for calibration",
                 disabled=not can_freeze or not confirmed):
        try:
            cross_batch, full_tables = comparison_data(data, criteria, tables)
            payload = build_manifest(
                data, criteria, full_tables, st.session_state.qc_reviews, freeze=True,
                min_retained=min_retained, allow_single=allow_single, setting=setting,
            )
            folder = Path(output).expanduser() / f"QC_Frozen_{timestamp}"
            folder.mkdir(parents=True, exist_ok=False)
            path = save_manifest(folder / "QC_Manifest.json", payload)
            (folder / "Spectral_QC_Report.xlsx").write_bytes(
                report_bytes(report_tables(cross_batch, full_tables), criteria)
            )
            selection = payload["selection"]
            pd.DataFrame([
                {"File Name": name, "Sample": payload["groups"][name]["sample"]}
                for name in selection["retained"]
            ]).to_csv(folder / "Reviewed_Spectra.csv", index=False, encoding="utf-8-sig")
            st.session_state.qc_frozen = str(path)
            st.session_state.rc6_qc_frozen_options = frozen_options
            st.session_state.qc_saved_folder = str(folder)
            readiness.success("Selection frozen · 0 unresolved scans.")
        except Exception as exc:
            st.error(str(exc))
    if st.session_state.get("qc_frozen"):
        st.code(st.session_state.qc_frozen)
        st.caption("Select this manifest explicitly in Modeling → Data.")
    else:
        st.caption("Freeze here, then select the manifest in Modeling → Data.")
    with st.expander("Calibration details"):
        st.caption(batch_summary)
        st.caption("The manifest records the rule and review decisions.")
        if selection_preview is not None:
            omitted = len(selection_preview.get("not_included", []))
            omitted_count = f" · Scans outside selected setting: {omitted}" if omitted else ""
            st.write(f"Scans to retain: {len(selection_preview['retained'])} · "
                     f"Scans to exclude: {len(selection_preview['excluded'])}{omitted_count}")
            st.caption("The preview includes saved Keep decisions and suggested Keep from passing "
                       "groups awaiting confirmation.")
            show_table(pd.DataFrame(list(selection_preview["retained_counts"].items()),
                                    columns=["Sample ID", "Retained scans"]), hide_index=True)

next_step("qc", section)
