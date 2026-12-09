# Soil MIR Studio v0.7.3

Wide tables are easier to read, and Spectral QC saves its reports next to the spectra without an extra click.

## Tables keep their labels in view

- In every table in the app, the header row and the columns that say which row you are looking at (for example Sample ID, File Name, Setting A and Setting B, or Preprocessing, at most three) stay in place while you scroll right or down. A table without such a column keeps its first text column in place, such as Field or Metric.
- The Excel files the app writes freeze the same header row and columns: the Spectral QC report, the modelling and refit reports, validation comparison, prediction results and the Cleanup review workbook.
- Nothing in the tables or files changes except what stays in view.

## QC output directory follows the spectra folder

- In Spectral QC → Setup, choosing a spectra source folder now fills the QC output directory with the suggested `Spectral_QC` folder next to it. Choosing another spectra folder moves the suggestion with it, also when you link the Modeling Data spectra.
- If you browse for or type another output folder, it stays as you set it. Click **Use suggested folder** to follow the spectra folder again.

## Verification

The full automated suite passed 623 tests. One optional test that needs local PerkinElmer spectra was skipped. New tests cover which columns stay in place, that existing table settings (labels, formats, hidden columns) are kept, the frozen panes of each Excel sheet, and the QC output directory following the spectra folder until another folder is chosen. A new check fails when a table or Excel file is written without the shared helpers, so new tables keep the same behaviour.

## Downloads

Download the Windows ZIP or macOS TAR.GZ and extract it into a writable folder. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. The distributions require Python 3.11 or newer and internet access on first launch to install dependencies. `SHA256SUMS.txt` contains the archive checksums.
