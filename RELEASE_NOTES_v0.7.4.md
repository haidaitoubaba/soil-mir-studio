# Soil MIR Studio v0.7.4

Spectral QC can export the selected spectra as CSV tables that open directly in Excel, R or Python.

## Export spectra as CSV

- In Spectral QC → Export → **Export spectra by review decision**, choose **File format**: **Original files** copies the original OPUS, PerkinElmer `.sp` or CSV files as before; **CSV table** writes the spectra of the selected scans into CSV files.
- Each setting (for example Bruker, PerkinElmer, or PerkinElmer · noCO2) gets its own file, such as `Spectra_PerkinElmer.csv`. The values are the raw absorbance at the instrument's own wavenumbers, from high to low, over the full measured range. Nothing is interpolated, cropped or preprocessed.
- Choose the **Orientation**: **One row per scan** (Sample ID, File Name, Replicate ID, Setting and Decision, then one column per wavenumber) or **One row per wavenumber** (those five fields as the top rows, then one row per wavenumber and one column per scan). Both hold exactly the same values.
- When scans of one setting were recorded at slightly different wavenumbers, they go into separate files (`Spectra_Bruker_1.csv`, `Spectra_Bruker_2.csv`) instead of being shifted onto one grid. `Exported_Spectra.csv` lists which file each scan is in, with its wavenumber range and number of points.
- The decision filter, export folder and timestamped subfolder work as before, and the original spectra files are never changed.

## Verification

The full automated suite passed 625 tests; one optional test that needs local PerkinElmer spectra was skipped. New tests check that every exported value and wavenumber equals the spectrum read during QC, that both orientations hold the same values, that the decision filter and file list match, that a drifted Bruker grid gets its own file, and that the source files are unchanged. On the Costa Rica test folder (244 files), the export gives one PerkinElmer file (97 scans, 3551 wavenumbers) and two Bruker files, because 21 Bruker scans were recorded on a grid shifted by 0.011 cm⁻¹ from the other 126.

## Downloads

Download the Windows ZIP or macOS TAR.GZ and extract it into a writable folder. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. The distributions require Python 3.11 or newer and internet access on first launch to install dependencies. `SHA256SUMS.txt` contains the archive checksums.
