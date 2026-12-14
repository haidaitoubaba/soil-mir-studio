# 9. Troubleshooting and Reference

## 9.1 The App Will Not Start

| What you see | What to do |
| --- | --- |
| *Python 3 was not found.* | Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/), then open `run_app.bat` or `run_app.command` again. On Windows, keep the `py` launcher selected in the installer. |
| *Python was found, but Soil MIR Studio requires Python 3.11 or newer.* | Install a newer Python. The old one can stay installed. |
| The window closes at once, or files are missing | You may be running the app from inside the ZIP. Extract it first (Windows: right-click → **Extract All…**). |
| *A setup command failed* during `[3/4] Installing…` | The first start needs the internet to download packages. Check your connection (a university network may block downloads; try another network), then start again. Copy the terminal text if you report the problem. |
| An error about writing files or permissions | Move the app folder to a place you can write to, such as `Documents`, and start it from there. |
| macOS says it cannot verify `run_app.command` | Allow it once in **System Settings → Privacy & Security → Open Anyway** (see [1.3](01-start-here.md#13-install-and-launch-on-macos)). |
| Windows says *Windows protected your PC* | Choose **More info → Run anyway**. |
| *Could not open the browser automatically.* | Open the address printed after **App URL** (for example `http://127.0.0.1:8501`) in your browser. |
| The browser page is blank or says it cannot connect | The terminal window was closed, so the app stopped. Start it again. |

## 9.2 Scans, Samples or Worksheets Are Missing

| What you see | What to do |
| --- | --- |
| The x-axis is not mid-infrared wavenumbers | The app reads MIR spectra in cm⁻¹ only (about 400–4000). NIR data or wavelengths in nm cannot be used. A MIR spectrum cropped so that its highest wavenumber is below 2500 is also refused. |
| A file is not read, or a two-column file is rejected | Make sure it has wavenumber and absorbance columns. Without a header naming cm⁻¹, it needs at least 50 consecutive wavenumbers. |
| *… is an identity or metadata table. Choose a spectra table.* | You selected a mapping or reference table as the spectra source. Choose the spectra instead. |
| *Ambiguous scan ID … Use its full source key* | The same scan ID is in two tables. In the reference workbook, use the full key the app shows, such as `scans.csv::25333XS01.0`. |
| *Duplicate scan names* | Two scans in a table have the same name. Give each scan a unique ID. |
| Files in subfolders are not found | Only files directly inside the chosen folder are read. Move them up, or choose the subfolder. |
| *The reference worksheet is missing columns …* | Each property sheet needs `Sample`, `File Name` and `Reference Value`, spelled exactly. See [3.4](03-prepare-your-data.md#34-the-reference-workbook). |
| *Nonempty reference values must be numeric* | Remove text such as `<0.1` or `n.d.` from **Reference Value**; leave the cell empty instead. |
| *No property sheets with the required columns were found* | No worksheet has the three required columns. Check the headers. |
| A sheet shows files that were not found | **Properties → View → Sheet details** lists them. `File Name` must match the file name exactly, including the extension. |
| Replicates are grouped wrongly in Spectral QC | Check **Grouping preview** and use a **Custom** filename pattern or an identity mapping. See [4.1](04-spectral-qc.md#41-setup-choose-and-group-the-scans). |
| A sample is split into two settings, or a tag is not recognised | Untick or tick the setting tag in **File grouping**. An automatically found tag is used only if the sample also has untagged scans in the folder; a `{setting}` part in a **Custom** pattern works without that. |

## 9.3 Cannot Freeze, Export, Train or Predict

| What you see | What to do |
| --- | --- |
| *Cannot freeze yet · N unresolved scans* | For a folder with several settings, choose the **Setting for calibration** first. Then save a decision for every pending scan of that setting in **Samples** (or apply the recommendations). |
| Freezing refuses part of a sample | Under Routine QC only whole passing samples can be kept. To keep part of a sample, use a screening strategy. See [4.8](04-spectral-qc.md#48-calibration-freeze-a-reviewed-selection). |
| *0 spectra selected* in **Export → Spectral files** | Export uses saved decisions. Apply the recommendations or save decisions first. |
| *The spectral source changed* or *Input files have changed* | Go back to **Setup** and click **Run QC** again. |
| *Paths edited. Check data to use these paths.* | Click **Check data** in **Modeling → Data**. |
| *Check data, select training properties and choose a validation method.* | Complete the Data, Properties and Validation steps. Validation starts with no method selected. |
| Preflight fails for LOGO | Leave-One-Group-Out needs a `Group` value for every soil, the same for all its scans, and at least three groups. |
| Cleanup: *Add the Property Metadata sheet to the reference workbook.* or *The sheet is empty or has missing required values.* | Cleanup needs a Property Metadata sheet and a value for `Sample`, `File Name`, `Reference Value` and `Group` in every row. See [5.1](05-cleanup.md#51-create-open-and-save-a-session). |
| Preflight fails for too few samples | The property has too few soils with values for the chosen method. Choose another method or add samples. |
| *Results could not be written to this folder* | Choose a results folder you can write to, outside your original spectra folder. |
| *Choose an output folder outside the original spectra folder.* | Outputs are never written inside the folder that holds your spectra (for a single CSV or `.dpt` file, the folder containing it). A folder beside it, such as `study/Spectral_QC/` next to `study/spectra/`, is fine. |
| *The QC selection could not be used* | Check that the frozen QC file was made from these spectra, that it was frozen, and that no scans were added, removed or changed since. Run QC and freeze again if they were. |
| Prediction reports incomplete coverage | Open **Spectral coverage details** and find the affected file. Remove cropping and click **Check only**. If necessary, rescan to cover the required intervals and derivative neighbors. See [7.3](07-predict.md#73-spectral-compatibility). |
| My scan is shorter but the app says *All required inputs covered* | The missing endpoints do not contribute to this optimized model. You can predict without retraining. Use independent soils to evaluate transfer accuracy. |
| Training reports a narrower working grid | At least one scan falls short by more than two of its own sampling intervals. Inspect the limit files in **Check details**. For mixed inputs, also check scans with finer spacing. Correct a wrong input or accept the shared range with **Continue training**. See [6.4](06-modeling.md#64-train-settings). |
| A new fit differs from an older fit with the same settings | New fits apply range limits before smoothing and derivatives. Compare working grids, selected regions and rank. Use the original model to reproduce its predictions. |
| *External validation requires a reference workbook and sheet.* | Choose the workbook and sheet, or switch to **Prediction only**. |
| *Preview and confirm an available model before prediction.* | In **Predict → Model**, click **Preview selected model** and then **Use selected saved model**. |

When something unexpected fails, the message has a **Technical details** section. Copy it when you
report the problem.

## 9.4 Cannot Find My Work, or Results Look Different

- **A run is missing in Run History or Predict.** Check that the **Results directory** is the one you
  used in Modeling. With a project open, use **Use current project results**.
- **Profiles are missing.** Profiles belong to a results directory. Check data with the same results
  directory.
- **Cleanup changes are missing.** Open the session folder you saved with **Save copy…**, not the
  original session.
- **A prediction differs from earlier.** Check which model was active (Predict shows the path and rank)
  and whether it was the original final model or a refit.
- **Results changed after updating to v0.8.0.** Straight Line Subtraction (SLS) now fits a
  least-squares line, as OPUS QUANT defines it, instead of the line through the first and last points.
  This changes *1st Deriv + SLS* values in Spectral QC cross-setting statistics and in Cleanup.
  Calibration runs already used least squares and are unchanged. Models saved before v0.8.0 keep their
  old rule when they predict, so their predictions do not change.
- **Help shows "Safari Can't Open the Page".** This happens in v0.8.1. Update to v0.8.2 or later, or
  double-click `User_Manual.html` in the app folder to read the manual.
- **Metrics show N/A.** With fewer than two soils, no metric can be calculated. RPD is N/A when the
  measured values do not vary, and CCC when measured and predicted values are the same constant.
  Older runs may also lack metrics that were added later; rerun validation to get them.

## 9.5 Glossary of Metrics and Decisions

**Spectral QC**

| Term | Meaning |
| --- | --- |
| Similarity (%) | Correlation × 100. USDA-style compares each scan with replicate 1 or the sample average (negative correlations score 0) and passes at or above the threshold; all-pairwise Pearson compares every pair of scans and passes only above it. 100 means the same shape, but a baseline or intensity difference can remain. |
| NRMSE (%) | 100 × the RMSE between two scans, divided by the root mean square of their mean spectrum. Lower is better. |
| SAM (degrees) | Spectral angle: compares the peak pattern regardless of overall intensity. 0 means the same pattern. |
| Regional RMSE (AU) | Absorbance difference within one wavenumber region, showing where scans differ. |
| Mean difference (AU) | Average absorbance of one scan minus another; shows a shift up or down. |
| Pass / Review / Fail / Incomplete | Result for a sample (and setting). See [4.3](04-spectral-qc.md#43-samples-review-one-sample). |
| Keep / Exclude / Rescan required / Pending review | Decision for a scan. Pending review means no decision is saved yet. |

**Model validation** (replicate predictions averaged per soil, on the property's original scale; see
[6.7](06-modeling.md#67-results-overview))

| Metric | Meaning | Better |
| --- | --- | --- |
| R² | 1 minus the sum of squared prediction errors divided by the sum of squared differences of the measured values from their mean. 1 is perfect, 0 is no better than predicting the mean, and it can be negative. | Closer to 1 |
| RMSE | Root mean squared error: the typical prediction error, in the property's units. | Lower |
| Bias | Mean of measured minus predicted. Positive means the model predicts too low on average. | Closer to 0 |
| MAE | Mean absolute error, in the property's units. | Lower |
| RPD | Standard deviation of the measured values divided by RMSE. | Higher |
| RPIQ | Interquartile range of the measured values divided by RMSE. | Higher |
| CCC | Lin's concordance correlation: agreement with the 1:1 line. | Closer to 1 |
| RMSEE | Error of the final model on its own calibration spectra, adjusted for the number of spectra and the rank. Used for choosing the rank, not for reporting. | Lower, but compare with RMSECV |
| RMSECV | Error of the final model in its own internal cross-validation. Used for choosing the rank, not for reporting. | Lower |

## 9.6 Output File Index

| File or folder | Made by | Used by |
| --- | --- | --- |
| Excel QC report | **Spectral QC → Export → Save Excel QC report** | You |
| Review snapshot (`.json`) | **Spectral QC → Export → Save review snapshot** | **Export → Inspect a QC manifest**, to restore decisions |
| Frozen calibration selection (`.json`) | **Spectral QC → Calibration** | **Modeling → Data → Optional frozen QC manifest** |
| Exported spectra and `Exported_Spectra.csv` | **Spectral QC → Export → Spectral files** | Any page, as a spectra source (choose the exported folder or table); `Exported_Spectra.csv` lists what was exported |
| Cleanup session folder (`session.json`) | **Cleanup → New session** or **Save copy…** | **Cleanup → Open desktop session…** |
| Cleanup review workbook and cleaned dataset | **Cleanup → Export** | **Modeling → Data** (cleaned dataset) |
| Run folder, for example `Results/20261211_230850_632015/` | **Modeling → Train** | **Run History**, **Predict** |
| `Run_Manifest.json`, `Run_Config.json` | One per run | **Run History** |
| `Validation_Comparison.xlsx` | One per run, once at least one property and method has finished | You |
| `<property>/<method>/…_Results.xlsx` | Each property and method | You (validation details, Rank Selection sheet) |
| `…_Final_Model.joblib`, `Model_Metadata.json` | Each property and method | **Predict** |
| `…_Plots.pdf` | Each property and method | You |
| `Resolved_Config.json`, `Split_Info.json`, `Validation_Splits/` | Each property and method | Resuming and checking runs |
| `.soil_mir_profiles/` | **Modeling → Train → Profiles** | **Profiles → Load profile** |
| `predictions/…_predictions.xlsx` | **Predict → Run prediction** | You |

## 9.7 Report a Problem

Report problems on the [project's issue page](https://github.com/haidaitoubaba/soil-mir-studio/issues)
or to the person who gave you the app. Include:

1. the app version (from the downloaded file name) and your operating system;
2. the page and step, and what you clicked;
3. the exact message, including **Technical details** if shown, or the text in the terminal window;
4. if you can, a small example that shows the problem. Do not send unpublished data you are not
   allowed to share.
