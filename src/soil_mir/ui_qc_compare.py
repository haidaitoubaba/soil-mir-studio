"""Display-only formatting for the Spectral QC Compare page."""
from soil_mir.services.metric_guide import BAND_COLORS, ratio_band


REPLICATE_R_COLOUR_MIN = 90
UNRELIABLE_RATIO_FILL = "rgba(128, 128, 128, 0.30)"
UNRELIABLE_RATIO_HELP = (
    f"Grey: repeat scans disagree (replicate r < {REPLICATE_R_COLOUR_MIN}%), "
    "so the ratio is not reliable."
)


def ratio_band_styles(ratios, replicate_r=None, *, bands=None):
    if bands is None:
        bands = ratios.map(ratio_band, na_action="ignore")
    fills = bands.map(BAND_COLORS)
    if replicate_r is not None:
        unreliable = replicate_r.lt(REPLICATE_R_COLOUR_MIN).fillna(False)
        fills = fills.mask(fills.notna() & unreliable, UNRELIABLE_RATIO_FILL)
    return fills.map(lambda fill: f"background-color: {fill}", na_action="ignore").fillna("")
