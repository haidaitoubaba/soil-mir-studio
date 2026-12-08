# Soil MIR Studio v0.7.1

The app is now called Soil MIR Studio, and download packages are named `soil-mir-studio-...`. Saved folders, settings, and models keep working without changes. The project page moved to https://github.com/haidaitoubaba/soil-mir-studio, and the old address forwards there.

## Icon-only menu

- The button at the top of the left menu switches it to icons only, which leaves more room for tables and plots. Hover over an icon to see the page name, and click it to open the page. The same button brings the page names back.
- The menu stays icons-only when you move between pages and after you refresh the browser.
- With page names shown, the menu looks the same as in v0.7.0.

## Appearance and Diagnostics

- Choose Light, Dark, or System in ⋮ → Settings → Theme. System follows your device's appearance.
- In Diagnostics, drag a box, scroll, or use the + and − buttons to zoom. The spectra and difference plots share a wavenumber axis, so they zoom and pan together. Double-click to reset. Choose a preset or custom wavenumber range to see statistics for that range.
- While a page is working, a small moving spectrum line appears in the top-right corner, next to the Stop button.
- This version needs Python 3.11 or newer. If the app was installed with Python 3.10, install Python 3.11 or newer before opening it.

## Verification

The full automated suite passed 584 tests. One optional test that needs local PerkinElmer spectra was skipped. New tests cover icon-only navigation across page changes and refreshes, compatibility with the bundled Streamlit menu, and colour contrast in both themes. Diagnostics tests check that the spectra and difference plots share a reversed wavenumber axis and that statistics for the selected range match the standard pair statistics on those points.

## Downloads

Download the Windows ZIP or macOS TAR.GZ and extract it into a writable folder. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. The distributions require Python 3.11 or newer and internet access on first launch to install dependencies. `SHA256SUMS.txt` contains the archive checksums.
