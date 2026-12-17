import streamlit as st

from soil_mir.services.fixed_comparison import METHODS, compare, discover, workbook
from soil_mir.ui_state import browse_button
from soil_mir.ui_tables import show_table


def render_fixed():
    st.subheader("Fixed Model Comparison")
    st.caption("Matched soils · Common measured grid · Leave one soil out · Original units")
    st.write(
        "Choose a parent folder. Each instrument folder needs a Spectra subfolder "
        "and one reference workbook. This workflow uses its own inputs and settings."
    )
    field, button = st.columns([5, 1], vertical_alignment="bottom")
    chosen = browse_button(
        button, key="fixed_browse", kind="directory", prompt="Choose the paired modeling folder"
    )
    if chosen:
        st.session_state.fixed_root = str(chosen)
    root = field.text_input("Paired modeling folder", key="fixed_root").strip()
    if not root:
        return
    try:
        groups, names = discover(root)
        st.caption("Groups  ·  " + "  ·  ".join(groups))
        props = st.multiselect(
            "Matched properties",
            names,
            default=[n for n in names if n in ("Total N (%)", "LECO TC (%)", "pH")] or names[:1],
        )
        a, b, c = st.columns(3)
        method = a.selectbox("Fixed preprocessing", METHODS)
        window = b.number_input(
            "Quadratic SG points", 3, 151, 17, 2, disabled=method == "Absorbance"
        )
        exclude = c.checkbox(
            "Exclude CO₂ (2300–2400 cm⁻¹)", help="Property Metadata overrides this fallback."
        )
        a, b, c, d = st.columns(4)
        lo = a.number_input("Lower bound (cm⁻¹)", value=600.0)
        hi = b.number_input("Upper bound (cm⁻¹)", value=4000.0)
        minimum = c.number_input("First rank", 1, 50, 1)
        maximum = d.number_input("Last rank", 1, 50, 15)
        text = st.text_area(
            "Fixed regions (optional, one high low pair per line)",
            placeholder="Leave blank for the full common range",
            height=70,
        )
        st.caption(
            "Replicates are averaged per soil before preprocessing. Set both ranks "
            "equal for a single rank. No automatic region search or final model fit."
        )
        signature = (
            root,
            tuple(props),
            method,
            window,
            exclude,
            lo,
            hi,
            minimum,
            maximum,
            text,
            tuple((str(p), p.stat().st_mtime_ns) for pair in groups.values() for p in pair),
        )
        if st.button("Run fixed LOSO", type="primary", disabled=not props):
            st.session_state.pop("fixed_output", None)
            bands = []
            for line in text.splitlines():
                if line.strip():
                    high, low = map(float, line.split())
                    bands.append((low, high))
            with st.spinner("Aligning scans and validating every rank…"):
                tables = compare(
                    groups, props, (lo, hi), bands, method, window, minimum, maximum, exclude
                )
                st.session_state.fixed_output = (signature, tables, workbook(tables))
        result = st.session_state.get("fixed_output")
        if result and result[0] == signature:
            _, tables, payload = result
            st.download_button(
                "Download comparison workbook",
                payload,
                "Fixed_LOSO.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            st.caption(
                "Bias = measured − predicted. Compare shared ranks only. "
                "The lowest point is exploratory, not an independent validation."
            )
            if (tables["Settings"]["Available"] < maximum).any():
                st.warning("Some ranks were unavailable. See Settings for the limits.")
            for name in props:
                df = tables["Rank metrics"]
                rows = df[df.Property == name]
                st.subheader(name)
                st.line_chart(rows, x="Rank", y="RMSECV", color="Group")
                show_table(rows, hide_index=True)
            with st.expander("Settings and grid"):
                show_table(tables["Settings"], hide_index=True)
                show_table(tables["Grid"], hide_index=True)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        st.error(str(exc))
