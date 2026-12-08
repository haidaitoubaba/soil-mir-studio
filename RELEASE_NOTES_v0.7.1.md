# Soil MIR Studio v0.7.1

The app is now called Soil MIR Studio, and download packages are named `soil-mir-studio-...`. Saved folders, settings, and models keep working without changes. The project page moved to https://github.com/haidaitoubaba/soil-mir-studio, and the old address forwards there.

## Icon-only menu

- The button at the top of the left menu switches it to icons only, which leaves more room for tables and plots. Hover over an icon to see the page name, and click it to open the page. The same button brings the page names back.
- The menu stays icons-only when you move between pages and after you refresh the browser.
- With page names shown, the menu looks the same as in v0.7.0.

## Appearance and Diagnostics

- Choose Light, Dark, or System in ⋮ → Settings → Theme. System follows your device's appearance.
- Zoom and pan the Diagnostics spectra plots, or choose a preset or custom wavenumber range to see statistics for that range.
- This version needs Python 3.11 or newer. If the app was installed with Python 3.10, install Python 3.11 or newer before opening it.

## Verification

The full automated suite passed 576 tests; one optional test that needs the local spectra was skipped. New tests check that every page link stays available in the icon-only menu, that the setting survives page changes and refreshes, that the narrow menu style still matches the Streamlit version the app ships with, that light and dark themes keep readable colours, and that range statistics match the standard pair statistics on the chosen points, and that stacked plots line up.

## Downloads

Download the Windows ZIP or macOS TAR.GZ and extract it into a writable folder. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. The distributions require Python 3.11 or newer and internet access on first launch to install dependencies. `SHA256SUMS.txt` contains the archive checksums.
