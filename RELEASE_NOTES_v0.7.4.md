# Soil MIR Studio v0.7.4

Spectral QC can export the selected spectra as CSV tables that open directly in Excel, R or Python.

## Export spectra as CSV

- In Spectral QC → Export → **Export spectra by review decision**, choose **File format**: **Original files** copies the original OPUS, PerkinElmer `.sp` or CSV files as before; **CSV table** writes the spectra of the selected scans into CSV files.
- Each setting (for example Bruker, PerkinElmer, or PerkinElmer · noCO2) gets its own file, such as `Spectra_PerkinElmer.csv`. The values are the raw absorbance from high to low wavenumber, over the full measured range, with no preprocessing or cropping.
- Choose the **Orientation**: **One row per scan** (Sample ID, File Name, Replicate ID, Setting and Decision, then one column per wavenumber) or **One row per wavenumber** (those five fields as the top rows, then one row per wavenumber and one column per scan). Both hold the same values.
- All scans of one setting share one file. Its columns are the wavenumbers most of those scans were measured at. A scan measured at slightly different wavenumbers is linearly interpolated onto them; a wavenumber just outside that scan's measured range is left empty. `Exported_Spectra.csv` lists which file each scan is in, its own wavenumber range and number of points, and whether it was interpolated.
- The decision filter, export folder and timestamped subfolder work as before, and the original spectra files are never changed.

## Verification

The full automated suite passed 625 tests; one optional test that needs local PerkinElmer spectra was skipped. New tests check that every exported value and wavenumber equals the spectrum read during QC, that both orientations hold the same values, that the decision filter and file list match, that a scan on a shifted Bruker grid is interpolated into the same file, and that the source files are unchanged. On the Costa Rica test folder (244 files), the export gives one PerkinElmer file (97 scans, 3551 wavenumbers) and one Bruker file (147 scans, 2525 wavenumbers). 21 of the Bruker scans were recorded on a grid shifted by 0.011 cm⁻¹ and were interpolated; their values changed by at most 0.00015 absorbance units (typical absorbance about 1), and each has one empty cell at the highest wavenumber (3998.03 cm⁻¹), just outside its measured range.

## Downloads

Download the Windows ZIP or macOS TAR.GZ and extract it into a writable folder. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. The distributions require Python 3.11 or newer and internet access on first launch to install dependencies. `SHA256SUMS.txt` contains the archive checksums.
