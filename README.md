# Soil MIR Studio

A local-first Streamlit app for soil MIR data import, spectral QC, PLSR calibration and validation,
model export, and prediction.

**New to the app?** Read the [User Manual](docs/user-manual/README.md), also included as
`User_Manual.html` in each download and opened by **Help** in the app's sidebar. It covers installation, a
worked example with synthetic data, every page of the app, and what to do when something goes wrong.

Choose **System**, **Light**, or **Dark** under **⋮ → Settings → Theme**.
The app follows your system appearance by default, including the Cleanup workbench.

## Spectra sources and replicate QC

Select a local folder containing Bruker OPUS, PerkinElmer `.sp`, `.csv`, or `.dpt` spectra, or use a single `.csv` or `.dpt` file to load only its scans.
Spectral QC, Modeling, Predict, and new Cleanup sessions use the same reader. Use MIR
wavenumbers in cm⁻¹ and absorbance. Ascending and descending axes are accepted.

| Source | Example | Scan identity |
| --- | --- | --- |
| Bruker OPUS | `NSDA-1030_1_D4.0` | Filename |
| PerkinElmer `.sp` | `NSDA-1030_1.sp` | Filename |
| Two-column CSV or `.dpt` | Wavenumber and absorbance, with or without a header | Filename |
| CSV, multiple scans in one long table | `spectrum_id,wavenumber_cm_1,absorbance` | One scan per distinct `spectrum_id` |
| CSV, wide table | QC export with one row or one column per scan | Unique `File Name`, `spectrum_id`, `scan_id` or `Sample ID` |

Wide tables and two-column files without a cm⁻¹ header need at least 50 consecutive wavenumbers.
Wide tables can include `Sample ID`, `Replicate ID` and `Setting` for QC grouping. Empty spectral
cells are skipped for that scan.

PerkinElmer `.sp` files must hold absorbance in cm⁻¹, as exported by Spectrum Two. They do not
record the number of co-added scans, so Quick Compare's **Sample average** gives each `.sp` scan
weight 1. The OPUS axis mode does not apply to `.sp` files; saved models record their spectral
file format. Spectral QC warns, without changing results, when the sample name stored in an `.sp`
file does not match its file name, or when atmospheric correction or wavenumber spacing differs
between `.sp` scans of the same setting (see below). Name replicates with numbers, for example
`NSDA-1030_1.sp` and `NSDA-1030_2.sp`.

A long table can include `sample_id`, `source_replicate`, `measurement_position` and
`laboratory`. When multiple laboratories occur in the source, choose one in QC Setup.
Reference workbooks can use a unique in-table scan ID or the exact qualified key shown in the
preview (for example, `scans.csv::25333XS01.0`). An exclusion applies to that individual scan.

In **Spectral QC → Setup**, **Auto** recognizes mixed naming styles including `471-H1-1.0`,
`25333XS01.0`, and existing underscore conventions. Inspect sample IDs, replicate numbers and
wells before running QC. **Custom** accepts field templates such as `{sample}-{well}-{rep}`,
`{sample}XS{rep}` or `{sample}-{setting}_{rep}`, and advanced regular expressions with
`sample`, `replicate` and optional `well` and `setting` groups. An optional CSV/XLSX identity mapping
uses `File Name`, `Sample`, `Replicate` and optionally `Well`. This is a separate input
from the measured spectra.

Setup pre-fills editable replicate targets from the most common scan count in the folder,
separately for each setting in a folder with more than one setting, and suggests **Planned count unknown**
when scan counts vary substantially.
Use **Edit expected replicates by sample** for exceptions.
A mapping may also supply `Expected replicates` per sample. For historical scans, choose
**Planned count unknown**. Inspect **Plan completeness** separately from **Sample QC**.
A single scan cannot establish repeatability. Under **Routine QC → USDA-style**, choose
**Replicate 1** (the identified replicate, including its displayed self score) or **Sample average**.
The latter weights each scan by its measured scan count (ASS), using weight 1 where unavailable.
The reference is built on the first ordered scan's grid within the sample's common measured range.

Quick Compare scores raw absorbance on the reference grid from 600 to 4000 cm⁻¹, excluding
660–680 and 2275–2400 cm⁻¹, with each retained interval extended by one native point at either
end. The target scan must cover the retained reference points and each of the three bands must
be represented. A score at or above the threshold (default 99.6%) passes at full precision.
All-pairwise Pearson and regional diagnostics use the diagnostic range and CO₂ settings.
Review file scores and sample decisions, export the report, or freeze a reviewed selection.

Spectral QC compares scans of the same sample measured with different **settings**. A setting is
the instrument, read from the file format (Bruker OPUS, PerkinElmer `.sp`, CSV or `.dpt`), plus an
optional tag in the file name. `NSDA-1030-noCO2_1.sp`, `NSDA-1030_noCO2_1.sp`,
`NSDA-1030_well_1_D4.0` and `25333noCO2XS01.0` are scans of `NSDA-1030` (or `25333`) with the
tags `noCO2` and `well`. A tag is recognized only when the name without it is also a sample in the
same folder, so `NSDA-1030` is never split and a tagged scan without untagged scans of its sample
stays its own sample. Setup lists the tags found with their file counts; untick a tag to keep it
in the sample name. A Custom rule with `{setting}` decides tags itself. Information stored in the
files (atmospheric correction, wavenumber spacing) never creates a setting; QC only warns when it
differs within one setting, for example a `-noCO2` file that records atmospheric correction on.

Replicates are checked within each setting, so `NSDA-1030 [Bruker]`, `NSDA-1030 [PerkinElmer]`
and `NSDA-1030 [PerkinElmer · noCO2]` are reviewed separately. Samples measured with more than one
setting also get **Cross-setting comparison** tables in **Spectral QC → Compare** and in the report.
Every pair of settings is compared on its own (3 settings give 3 pairs per sample): Pearson r, NRMSE, SAM and
regional RMSE (edge regions cut to the shared range, as the column name shows) for every scan pair
across the two settings, next to each setting's replicate differences and their ratio. Each pair of
settings uses the wavenumber range its own scans share, so adding a setting does not change the
results of the other pairs. A list of settings shows how many samples and scans each has, and the
tables can be filtered by pair of settings. **Compare** also plots the scans of a chosen sample
with one colour per setting (choose which settings to show) and the mean of setting A minus the
mean of setting B for any two settings. Both charts offer the same **Display preprocessing** options
as the other spectra plots. For either the cross-setting or sample plots, choose a QC region or a
custom **Wavenumber range**. Scroll to zoom, drag to pan, and double-click to reset. The report adds
the mean difference by region for every sample and pair of settings, and a Setting list sheet.
**Compare all preprocessing methods** shows the sample medians of every preprocessing method and,
below them, each sample across all methods: a sample × method table for a chosen metric (the
ratio sits next to that sample's replicate Pearson r), a chart with one point per sample and the
chosen sample drawn as a line, and a CSV export (**Export sample metrics by method**). The Sample inspector shows the selected sample's
row for every method, and the report adds the sheet Cross-setting methods by sample.
The ratio is grouped into Consistent (≤ 1.5), Systematic offset (1.5–3)
and Large difference (> 3) bands, coloured in the tables; these bands are app rules of thumb.
A **How to read these metrics** panel in **Compare**, column tooltips and the report sheet
How to read explain every value and the thresholds in use.
These values are for comparison only; they never change pass/fail results or the scans a decision
strategy keeps. Folders with one setting show the same results as before, and a folder with only
Bruker and PerkinElmer scans gives the same values as v0.7.1.
For a folder with more than one setting, **Calibration** asks which setting to use and freezes
only that setting's reviewed scans for calibration.
Review exports
copy single-scan files and write selected table scans to individual CSV files with a source
key and checksums in the export index. The decision folder includes an identity mapping for
reopening extracted table scans in QC. Original input files stay in place.

## Cleanup before modelling

Open **Cleanup** to create a session or reopen an existing version 1 session. Choose the reference
workbook, spectra folder, and output folder. **Use current project paths** reuses paths already
inspected in **Modeling → Data**. With a project open, **Use paths from Modeling** imports those
inputs and keeps the Cleanup output you see. New sessions read the
measured spectral grid used for PLSR calibration. Existing sessions retain their saved spectra
and review decisions.

Complete the PCA and Half A/B reviews, then export the cleaned dataset from the Cleanup
workbench. **Session → Start this property over** clears one property's PCA exclusions and Half A/B
decisions and returns it to the first PCA fit; **Undo decision** brings the previous state back.
**Auto Cleanup** can run any property in a new session copy. A property with manual work starts
over in the copy, and the open session keeps your manual decisions. In the Data sheet, and in
the property lists, Shift-click selects or clears every row between two clicks. Click **Use in PLSR** to load the cleaned workbook and original spectra folder
into **Modeling → Data**. Click **Check data** to apply the inputs and see the reviewed
properties. Select the properties to train and choose a validation method. Exclusions apply per property and the original spectra files stay in place.

## Workspace

- **Home** opens recent projects and starts spectral QC, cleanup, modeling, or prediction.
- **Spectral QC** takes you through **Setup**, **Samples**, **Compare**, **Export**, and
  **Calibration**. In **Samples**, review scan scores and decisions. In **Calibration**,
  freeze a reviewed selection for optional use in Modeling.
- **Cleanup** runs independently for PCA, Half A, Half B, and Export.
- **Modeling** takes you through **Data**, **Properties**, **Validation**, **Train**, and **Results**.
- **Predict** uses **Model**, **Input and run**, and **Results**.
- **Run History** reopens saved runs and models. Use **Run Library** for the QUANT2 archive tool.

### Optional projects

Create or open a project on **Home**. New projects live in the system Documents folder under
`Soil MIR Studio/Projects/<project name>/`. The project supplies these output defaults:

| Task | Default project folder |
| --- | --- |
| Spectral QC | `Spectral_QC/` |
| Cleanup | `Cleanup/` |
| Modeling and Run History | `Results/` |
| Prediction workbooks | `Results/predictions/` |

Previously chosen paths and paths you enter or browse to take precedence. In Predict and Run
History, **Use current project results** fills the project's folder for the active task. Without
an open project, it reuses the current Modeling results directory once one is available. With a
project open, the app checks that output folders are writable and outside the original spectra
folder. In Predict, choose external spectra and any measured reference workbook separately.
Recent projects are stored locally in `~/.soil_mir_app/projects.json`, alongside the last-used path
settings. You can close a project on **Home** and work with individual paths.

### Modeling and prediction

1. **Modeling → Data** — choose spectra, a reference workbook, and a results path, then click
   **Check data**. **Use last-used paths** restores the three previously checked paths.
   You can explicitly select a Cleanup export or frozen QC manifest here.
2. **Properties** — use **View** to review worksheet quality and **Train** to select targets.
3. **Validation** — choose one or more methods. New sessions start with no method selected.
   **Next: Train** at the bottom of each step moves on without starting anything.
4. **Train** — review the settings or load a profile. **Check and train** checks feasibility and
   starts a background run. Review any warnings or exclusions before choosing **Continue training**.
   **Check only** stops after preflight. Cancel safely and resume incomplete runs from **Run History**.
5. **Results** — review outer validation, model selection, diagnostics, and exports.
   **Diagnostics → Rank & splits** compares, for the final model, its calibration fit (RMSEE,
   calibration R² and RPD) with its own internal cross-validation (RMSECV, CV R² and RPD) at every
   rank, and marks the rank recommended by the OPUS F-test. The same table is the **Rank Selection**
   sheet of the Results workbook. Selecting a row fills **Rank to save** in **Overview → Refit and
   save a final model**; a model saved at another rank is labelled "Rank chosen manually; outer
   validation reflects the automatic choice".
6. **Predict → Model** — select a saved model from the results library or browse to a compatible
   `.joblib`, then preview and confirm it. In **Input and run**, select external OPUS, CSV, `.dpt` or
   PerkinElmer `.sp` spectra and select prediction-only or external validation. External validation
   uses the reference worksheet's exact `File Name` → `Sample` mapping. **Results** shows the metrics
   and offers a six-sheet Excel workbook.

In every table in the app, the header row and the leading columns that name the row (such as
Sample ID, File Name, Setting or Preprocessing, at most three) stay in view while you scroll.
Excel files the app writes freeze the same header row and columns.

The full research dataset is intentionally **not** committed to Git. GitLab CI uses small
representative fixtures, while the local app reads the full spectra and reference files directly
from the user's computer.

## Scientific behavior

The refactored engine is protected by regression tests against frozen functions from the legacy
script. Covered behavior includes response transforms, derivative/SLS/SNV/MSC preprocessing,
group-aware splitting, PLS rank paths, PRESS rank selection, backward spectral-region
optimization, final model fitting, external prediction, and nested validation.

One deliberate difference from the legacy script: SLS (straight line subtraction) fits a
least-squares straight line to each spectrum and subtracts it, as OPUS QUANT defines it. The
legacy script subtracted the line through the first and last points, which after a derivative
is dominated by noise at the spectrum ends. Models saved before this change keep the old rule
when they predict, so their predictions do not change; retrain them to use the new SLS.

Validation metrics shown in Results are R², RMSE, RPIQ, Bias, RPD, MAE, and
Lin's CCC, calculated from sample-level outer predictions. RPD uses the sample
standard deviation (ddof=1) of measured values divided by RMSE, and MAE and CCC
are computed on the original response scale. The same seven metrics are reported
for external validation. Undefined RPD/CCC values are shown as N/A.
For older saved runs, new metrics are not backfilled until validation is rerun. The final exported model is
selected and refit separately using all eligible calibration samples.

## Local performance and persistence

Parsed OPUS and PerkinElmer .sp spectra are cached locally using file size and modification-time signatures. Unchanged
files can therefore be reused across STC/STN analyses without bypassing any property-specific
filtering, preprocessing, model selection, or validation.

Every new model runs the optimization in **Modeling → Train**. The optimization follows the
OPUS QUANT2 General A procedure. K-fold, Monte Carlo,
LOSO, LOGO and Kennard–Stone determine the outer soil split. Each outer training set runs
its own optimization, and the deployment model runs it again on the eligible calibration set.
The optimization starts with ten intervals, compares each candidate at its PRESS-recommended rank,
and stops deleting intervals when the validation error stops improving. The starting smoothing
window is 17 points. The available settings are 5, 9, 13, 17, 21 and 25 points. The maximum
rank defaults to 15 and accepts 1–50. Additional windows are compared inside each training set.
For a global request of 5 points, the second derivative uses 9 points, as observed
in OPUS 8.7.10 Optimize. Results records both the request and the window actually used.
Identical method and window combinations are evaluated once.
The independent Kennard–Stone derivative representation
defaults to the existing 11-point, quadratic settings. An old run can reuse its legacy
array-length grid for KS sampling while the new calibration uses native declared points.

Fresh calibrations first retain measured points inside the requested bounds (default
600–4000 cm⁻¹). The shared descending working grid uses the Bruker reference for mixed
OPUS and .sp inputs. The coarsest reference wins within an instrument. Review the effective
endpoints, spacing and limiting scans in the data check or training preflight. The same
grid is used across validation folds. A narrower range can change model selection.
Derivatives and zero-order SG smoothing are computed on this bounded grid before the
candidate regions are selected. SNV operates on the joined channels.
Straight-line subtraction and MSC use individual contiguous regions. The model records its grid,
MSC reference, fitted coefficients, response transform, rank and calibration membership. Normal
fixed-reference selection uses method-scale residuals per spectrum. Box–Cox and Yeo–Johnson
automatic lambda estimation is an App extension. Each inner fold fits lambda on its training
references, inverts each held-out scan and scores physical soils equally in original units.
An already transformed reference column is used directly for native method comparisons.

**Modeling → Train → Change settings** lists the support and window settings for each method.
App extension candidates are labelled wherever methods can be selected. The default search
uses the four first-derivative recipes. Standalone **MSC** and **2nd Derivative** are
manual choices. MSC uses the validated bidiagonal response calculation. Standalone second
derivative uses the existing fit, with known differences from OPUS at higher ranks in grouped
cross-validation. If every selected recipe uses unfiltered intensities, each recipe is
searched once regardless of the saved smoothing windows.

Results includes the candidate table, rank curves, calibration roster and saved versus
recommended rank. Modeling → Data also accepts paired OPUS .q2/.q2v files and an optional
historical .q2o for controlled replay.

### Using a saved Bruker model with PerkinElmer scans

In **Predict → Model**, select the original joblib model. Under **Input and run**, choose the
folder of native .sp files. Leave crop bounds blank initially. Choose **Check only** and
review **Spectral coverage details** before **Run prediction**. No training data is needed.
An external validation workbook is optional and must match the input filenames.

For optimized models, the check includes each selected region and its smoothing or derivative
neighbors. Different sampling intervals can require quadratic interpolation. Missing unused
endpoints no longer block prediction. Missing required points, internal grid irregularities
or incompatible inputs stop the batch. Check the file details and remove a restrictive crop
or supply a scan with sufficient coverage. Optimized prediction does not extrapolate.
The exported workbook includes file-level decisions in **Spectral Coverage**.

Existing optimized models preserve their original preprocessing order. Earlier conventional
PLS models retain their original grid checks and extrapolation controls. New bounded models
store the grid policy and must be opened in a build that supports it. Start a fresh run
instead of combining earlier optimization checkpoints with bounded-grid results. Compatibility
indicates that the calculation can run. Evaluate transfer accuracy on independent soils.

After saving a manual refit in **Modeling → Results → Overview**, select the saved rank and use
**Use this refit in Predict**. Predict verifies the model file and displays the active path and
saved rank. The original model remains available in Results. Outer-validation metrics shown
with a refit refer to the original validation run.

Without a project, **Spectral QC → Setup** suggests a `Spectral_QC` folder alongside the selected
spectra folder. **Use suggested folder** restores the active project's QC folder or this
source-based suggestion. Under **Export spectra by review decision** in **Spectral QC → Export**,
enter or browse for a separate export folder, or click
**Use QC output directory**. **File format** copies the original files, or writes **CSV table**
files: one per setting with the raw absorbance of the selected scans from high to low
wavenumber, either one row per scan or one row per wavenumber, with Sample ID, File Name,
Replicate ID, Setting and Decision. The columns are the wavenumbers most scans of that setting
were measured at; a scan measured at slightly different wavenumbers is linearly interpolated onto
them (empty where it was not measured) and marked in `Exported_Spectra.csv`. After a successful export to a timestamped
folder, the export field returns to its default. Apply a frozen QC selection in **Modeling → Data**.

Outer validation splits can run in parallel using the legacy-compatible default of four shared-memory
workers while numerical libraries inside each worker are limited to one thread. This avoids nested
BLAS/OpenMP oversubscription while preserving deterministic split seeds and result ordering.

Each run creates a timestamped local directory containing `Run_Manifest.json`, `Run_Config.json`,
`Validation_Comparison.xlsx` and, for each property/method combination (for example `SOC/kfold/`):

- `PLSR_<method>_<property>_Results.xlsx`
- `PLSR_<method>_<property>_Plots.pdf`
- `PLSR_<method>_<property>_Final_Model.joblib`
- `Model_Metadata.json`
- `Resolved_Config.json`
- `Split_Info.json`

Run History reads those manifests, so completed analyses remain discoverable after Streamlit is
closed.

## Cross-platform launchers

The environment/bootstrap logic now lives in `scripts/launch_app.py` and is shared across platforms.
It verifies Python 3.11+, creates or repairs a project-local `.venv`, reports first-run dependency
installation progress, installs/updates dependencies when `pyproject.toml` changes, and starts
Streamlit.

On macOS, double-click `run_app.command`. On Windows, double-click `run_app.bat`; an optional
`run_app.ps1` launcher is also provided. Repeated launches reuse the same environment. Platform
wrappers contain only Python discovery and user-facing terminal behavior, so the setup logic is not
duplicated between macOS and Windows.

Developers can still launch with:

```bash
python -m streamlit run app/Home.py
```

All repository builds, dependency installation for development, linting, scientific tests, and
startup smoke tests are automated in GitLab CI.


## v0.2.3 cross-platform release

Version `0.2.3` adds three complementary model performance metrics and seven additional
PLSR preprocessing candidates while preserving existing validation designs and saved
model compatibility.

- **Metrics**: RPD, MAE and Lin's Concordance Correlation Coefficient (CCC) join
  R², RMSE, RPIQ and Bias in Results, Monte Carlo summaries, and external validation.
  Older result files are still readable; missing new metrics show as N/A until rerun.
- **Preprocessing**: Raw Spectra, SNV, MSC, SG Smoothing, 2nd Derivative,
  2nd Deriv + SNV, and 2nd Deriv + MSC supplement the four original
  first-derivative options, for 11 supported methods in total.
- **Configuration**: users may select a subset of preprocessing candidates to
  evaluate within grouped nested CV. The four original methods remain selected
  by default, preventing unexpected growth in search time. Selection is saved
  in profiles, run history, and final-only refits.
- **Scientific safeguards**: SG processing respects disjoint spectral intervals;
  MSC references use training spectra only. Legacy model bundles and historical
  runs are supported.
- **Automated checks**: 187 tests passed on the previously merged feature commit;
  release-preparation changes undergo their own CI checks before tagging.

## Current downloads

The [latest GitHub release](https://github.com/haidaitoubaba/soil-mir-studio/releases/latest) carries the two archives built by the official GitLab tag pipeline and their SHA-256 checksums.

- macOS: extract the `-mac.tar.gz` archive and open `run_app.command`.
- Windows: extract the `-windows.zip` archive and open `run_app.bat`.

Both remain local-first Python distributions that require Python 3.11+ and
first-launch internet access. The macOS archive is not a signed/notarized `.app`;
the Windows archive is not a native installer. Representative Windows and macOS
manual acceptance checks are described in `WINDOWS_RELEASE_CHECKLIST.md` and
`RELEASE_CHECKLIST.md` and cannot be replaced by Linux-only CI.

## v0.2.4 OPUS axis and spectral range update

- Correct Bruker OPUS wavenumber axes for new calibration runs using the selected block's declared valid point count (NPT), scaling factor (CSF), and FXV/LXV endpoints. This avoids including trailing storage padding in the measured grid.
- Enter training spectral minimum and maximum directly to four decimal places. Default: 600–4000 cm⁻¹. Calibration retains measured grid points inside the bounds, with existing property-specific CO₂ exclusion.
- Optionally crop external spectra before alignment and interpolation to the saved model grid. Either bound may be blank; at least two measured points must remain. Off-grid crop endpoints are projected from the nearest two retained measurements. The existing endpoint extrapolation limit applies after alignment.
- Prediction workbooks record model and prediction OPUS modes, crop bounds, aligned range, and endpoint extrapolation limit. Prediction filenames include microseconds.

New models use the corrected `native_npt` reader; historical runs and models without a stored mode retain `legacy_array_length`. In Predict, **Match saved model** selects the compatible reader automatically. Use the manual mode override for diagnostics only; retrain and predict with the same corrected mode for scientific comparisons. Cache version 2 isolates the two modes. See [release notes](RELEASE_NOTES_v0.2.4.md) for compatibility and acceptance checks.

QC visualization can preview modeling preprocessing methods without changing acceptance metrics.
Batch review applies unambiguous recommendations only and preserves recorded decisions.
Agreed Spectra exports automatic recommendations separately from reviewed Keep and rescan lists.

Method Comparison reports Quick Compare and all-pairwise Pearson (strictly above the threshold)
separately. Threshold Sensitivity counts disagreements in both directions at cutoffs 99.3, 99.4,
99.5 and 99.6% plus the Setup cutoff; extra cutoffs typed under *What if the similarity cutoff
changes?* are added as trial rows and never change pass/fail. Each file's USDA
result is distinct from the whole-sample recommendation and the reviewer's decision. Earlier
QC snapshots retain their historical Pearson results and frozen selections. Re-evaluating
under the new scoring rules requires a new review.
