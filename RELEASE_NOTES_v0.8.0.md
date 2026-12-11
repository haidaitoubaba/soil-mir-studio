# Soil MIR Studio v0.8.0

The app is reorganized around six pages (Home, Spectral QC, Cleanup, Modeling, Predict and Run History), each laid out as a series of steps. It can now read CSV and `.dpt` spectra, compare PLSR ranks, and keep work in optional project folders.

## Changes that can affect results

- **Straight Line Subtraction (SLS)** now fits a least-squares straight line and subtracts it, as defined in OPUS QUANT. Before, it removed the line through the first and last points. After a derivative, those two points are mostly noise. This changes the 1st Deriv + SLS results in Spectral QC cross-setting statistics, in Cleanup and in the older model engine. On the Costa Rica batch, the median replicate correlation between Bruker and PerkinElmer for 1st Deriv + SLS rose from 11.7 % to 69.0 %. Calibration runs already used least squares and are unchanged. Models saved before v0.8.0 keep the old rule when they predict, so their predictions do not change.
- Nothing else changes a computed result. Fixed reference datasets lock QC verdicts, folds, candidates, final ranks, per-sample predictions and all metrics.

## Pages and workflow

- **Home** offers four task shortcuts and your recent projects. You can create a project under `Documents/Soil MIR Studio/Projects/<name>/`, with folders for Spectral QC, Cleanup, Results and predictions, so output paths fill themselves in. Without a project, everything works as before. Original spectra folders are never written to.
- **Modeling** joins the old Data, Configuration, Run and Results pages: Data → Properties → Validation → Train → Results. Validation methods start with none selected. **Check and train** runs the checks first and trains only if they pass. If samples would be excluded or a warning appears, it stops and asks you.
- Every step ends with a **Next** button. Training starts only on the Train page.
- **Predict** has a single searchable model list and puts the input, compatibility check and run on one page.
- **Run History** lets you pick a run by clicking its row. The Results directory can be the folder that holds all runs, or a single run's own folder. The OPUS QUANT2 method archive tool has moved here.
- Invalid inputs, such as a workbook without the required columns, now give a plain explanation instead of a program error.
- The app uses a new colour theme in light and dark mode, and every table keeps its header and identifying columns in view.

## Spectral QC

- The **Samples** page shows the sample queue, the scan decision form, linked spectra and the batch review together. Selecting a scan highlights its curve. The Pass / Review / Fail / Incomplete counts filter the queue.
- **Compare** is split into **Repeat-scan QC** and **Cross-setting** (diagnostic only). In Cross-setting, **By sample** shows the spectra of the sample you select. **Preprocessing methods** compares methods with a box plot and tables.
- **What if the similarity cutoff changes?** now compares 99.3, 99.4, 99.5 and 99.6 % as well as your Setup cutoff, and you can add more trial values. A Source column shows where each cutoff came from. The extra rows are included in the exports. Your QC decisions do not change.

## Reading spectra

- Spectra tables exported from Spectral QC, in either orientation, can be read back in QC, Cleanup, Modeling and Predict. Sample ID, Replicate ID and Setting keep their original grouping.
- Two-column spectrum files, with or without a header, and OPUS `.dpt` data point tables are read as well.
- A spectra source can also be a single `.csv` or `.dpt` file. On macOS, **Browse** asks whether to pick a folder or a file. On Windows, it opens a folder dialog, and a file path can be pasted instead.
- Files whose x-axis is clearly not mid-infrared wavenumbers (NIR, or wavelengths in nm) are stopped with a message.

## Cleanup

- Shift-click selects or clears a whole range of rows.
- **Session → Start this property over** returns one property to the start. Undo brings your work back.
- **Auto Cleanup** can run on any property. A property that already has manual work starts over only in the new copy, and your session is not changed.

## Modeling results

- **Diagnostics → Rank & splits** shows, for the final model, its calibration error (RMSEE) and its internal cross-validation error (RMSECV) at every rank. The rank the OPUS F-test recommends is marked. A table lists calibration and CV R², RMSE and RPD for each rank. The same table is the **Rank Selection** sheet of the Results workbook.
- Selecting a row in that table fills **Rank to save** in **Overview → Refit and save a final model**. A model saved at a rank other than the recommended one is labelled "Rank chosen manually; outer validation reflects the automatic choice" in Results and Predict. How the recommended rank is chosen has not changed.
- Measured vs predicted, residual and residual-distribution charts can be zoomed on screen. **Download figure (PNG)** saves a 300 dpi image for manuscripts.
- On screen, the app now says "optimization" for the OPUS QUANT2 General A procedure. In new runs, the folder is called `Validation_Splits` and the workbook sheet is called `Optimization Candidates`. Runs saved earlier still open and resume.

## Verification

The full automated suite passed 747 tests. One optional test, which needs local PerkinElmer spectra, was skipped. On the Costa Rica data:

- Spectra exported as CSV and read back matched the original `.0` and `.sp` files point by point. QC gave the same 147 sample groups and the same pass/fail counts.
- A single CSV file gave the same QC results as a folder containing that file.
- The 99.3, 99.5 and 99.6 % cutoff rows match those from v0.7.4.

## Downloads

Download the Windows ZIP or the macOS TAR.GZ and extract it into a folder you can write to. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. Both need Python 3.11 or newer and an internet connection the first time they start, to install what they need. `SHA256SUMS.txt` lists the archive checksums.
