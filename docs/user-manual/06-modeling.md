# 6. Modeling

Modeling builds PLSR (partial least squares regression) models that predict soil properties from MIR
spectra, tests them on soils the model has not seen, and saves a final model for prediction. It has
five steps: **Data**, **Properties**, **Validation**, **Train** and **Results**.

Two numbers answer two different questions:

- **Validation metrics** (R², RMSE and so on) tell you how well the method predicts soils it has not
  seen. They come from *outer* validation: the soils are split, a model is built without the held-out
  soils, and the held-out soils are predicted.
- The **final model** is built afterwards on all eligible soils, with its settings chosen again on
  that full set. It is the model you use in Predict. Its own fit is not a validation score.

If you removed soils in [Cleanup](05-cleanup.md) using their reference values, the validation metrics
describe the soils you kept. To estimate performance on new soils, also test the model on independent
soils that were not part of Cleanup or model building (see [Predict](07-predict.md)).

## 6.1 Data

![The Data step with the example paths filled in](images/modeling-data.png)

1. Enter or browse to the **Spectra folder or CSV/.dpt file**, the **Reference workbook** and the
   **Results directory** (where runs are saved). With a project open, the results directory is filled
   in for you; enter the spectra and workbook if their fields are empty.
2. Optional inputs:
   - **Optional frozen QC manifest (JSON path)**: train only on the scans you kept in
     [Spectral QC](04-spectral-qc.md#48-calibration-freeze-a-reviewed-selection). **Use current frozen
     selection** picks the one you just froze. Leave it blank to train on every scan that has a
     reference value, including scans that failed QC: running QC alone excludes nothing.
   - **Choose a Cleanup export** opens [Cleanup](05-cleanup.md), where **Use in PLSR** sends a cleaned
     workbook back here.
   - **Use last-used paths** restores the three paths you checked last time on this computer.
3. Click **Check data**. The app reads the workbook, finds the spectra and moves to **Properties**.

If you edit a path afterwards, the app asks you to **Check data** again before training.

**More options → Full local data acceptance** reads every referenced spectrum and checks wavenumber
coverage and file alignment across properties. It is optional and slower; use it before a large run.

## 6.2 Properties

![The Properties step with both properties selected](images/modeling-properties.png)

Each worksheet of the reference workbook is a property. The table has two columns of ticks:

- **View** shows the data quality of that sheet under **Sheet details**: missing values, duplicates,
  files that were not found, and the range of reference values.
- **Train** includes the property in the run.

**Select all** and **Unselect all** under each column act on all properties.

## 6.3 Validation

Choose one or more **Validation methods**. None is selected at first, so you always decide.

| Method | What it does | Use it when |
| --- | --- | --- |
| **K-fold Cross-Validation** | Splits the soils into folds and tests on each fold once. | A good default for most datasets. |
| **Monte Carlo Repeated Holdout** | Sets aside a new random set of soils for each repeat. | You want a spread of results across many splits. |
| **Leave-One-Sample-Out (LOSO)** | Holds out one soil at a time. | Small datasets. |
| **Leave-One-Group-Out (LOGO)** | Holds out one group at a time. Needs a `Group` value for every soil and at least three groups. | You need to know how the model does at a new site: use the site as Group. (With treatments as Group, it tests new treatments.) |
| **Kennard–Stone Holdout** | Picks a calibration set spread across the spectral differences between soils; the remaining soils form one holdout. | You want a fixed calibration set that covers the spectral diversity. The holdout does not test soils more extreme than the calibration set. |

Replicate scans of one soil always stay together, so a soil is never in training and test at the same
time.

**Validation settings** depend on the methods chosen: **Internal CV folds** (used inside each
training set to choose the rank), **Random seed**, **Outer K-fold folds**, **Monte Carlo repeats** and
**Holdout fraction**. Under **More options**, **Use Group for stratification when available** tries to
balance groups across K-fold and Monte Carlo splits. When the groups are too small for that, the app
splits by soil instead; Results shows whether Group stratification was used. Kennard–Stone has its own
sampling options.

## 6.4 Train: Settings

The line at the top of **Train** summarises the settings, for example
*1st Derivative, 1st Deriv + SLS, 1st Deriv + SNV, 1st Deriv + MSC · 600–4000 cm⁻¹ · ranks 1–15*.
Open **Change settings** to adjust them:

- **Training spectral range (cm⁻¹)** sets the bounds for alignment, smoothing, derivatives
  and region selection (default 600–4000). You can enter decimal limits. The original scans
  stay intact.
- **Exclude CO₂ region (2300–2400 cm⁻¹)**: the setting in a property's
  [metadata](03-prepare-your-data.md#34-the-reference-workbook) takes priority.
- **Preprocessing methods to compare**: the four first-derivative methods are selected by default.
  Other methods (such as MSC or 2nd Derivative) can be added; methods marked *App extension* go
  beyond the OPUS QUANT2 procedure. **Preprocessing support in this version** lists them.
- **Savitzky–Golay window** (default 17 points) and **Additional smoothing windows to compare**
  (5, 9, 13, 17, 21 or 25 points). Extra windows add run time for the smoothing and derivative
  methods. Results records the requested and the window actually used.
- **Maximum PLS rank** (default 15, up to 50).
- **Performance settings**: **Outer parallel workers** (default 4) runs validation splits at the same
  time. Keep **Inner numerical threads per worker** at 1.
- **Reference-value filters (optional)**: a minimum and maximum for each property. Leave blank for no
  limit.

**How the working grid is chosen.** For new calibrations, v0.8.5 first keeps the measured
points inside the requested bounds. For mixed Bruker and PerkinElmer files, it uses the
Bruker spacing. Within one instrument, it uses the coarsest grid. Only reference points
covered by every scan are retained. For example, a request for 600–4000 cm⁻¹ may give
600.28–3996.61 cm⁻¹. The app does not invent endpoints or use readings below 600 in this case.

**When to review a range.** Preflight checks both ends of each original scan. A shortfall
of up to two sampling intervals at either end is accepted without a range warning. Each
scan uses its own spacing, even in a mixed library. For example, at 1.426 cm⁻¹ per point,
the allowance is 2.852 cm⁻¹. A scan ending at 3998.022 meets a request for 4000 within
that allowance. A scan ending at 3997 does trigger a warning.

The final working grid can be narrower after alignment. You can still inspect it in
**Check details**. This allowance only affects the training prompt. It does not add points,
change the fit or relax the channel requirements of a saved model in **Predict**.

The app aligns the scans to that grid, then computes smoothing or derivatives before selecting
regions. All validation folds and the final fit use the same working grid. When comparing
separate runs, check the endpoints, spacing and point count in each run. Earlier models keep
their saved preprocessing rules. A fresh fit can give different results near the boundaries.

**What the optimization does.** For each candidate preprocessing, the app follows the OPUS QUANT2
*General A* procedure. It starts with ten spectral intervals, chooses the rank from each candidate's
PRESS curve, and removes intervals while the validation error keeps improving. This happens inside
every training set of the outer validation, and once more on all soils for the final model.

## 6.5 Train: Profiles

A profile saves your Validation and Train settings under a name, so you can reuse them.

- Click **Profiles** at the top right of **Train**. Type a **Profile name** and click
  **Save as profile**.
- To reuse settings, choose a profile and click **Load profile**. **Delete profile** removes only the
  profile, not any run or model.
- Profiles are stored in the results directory (in a hidden folder `.soil_mir_profiles`), so the list
  depends on the results directory you checked in **Data**. Check data first to use profiles.

## 6.6 Train: Check, Start, Monitor and Cancel

![Check only result on the Train step](images/modeling-train-check.png)

- **Check only** runs the preflight checks and stops: are there enough soils and groups for each
  method, do the spectra cover the range, are any samples excluded? **Check details** lists the
  result for each property and method. Scroll across the table to compare the requested
  range with the working minimum and maximum. Check `Working points` and `Working step (cm⁻¹)`.
  Use `Lower limit file` and `Upper limit file` to locate the scans restricting coverage. If the range is narrower
  than expected, review those files before continuing.
- **Check and train** runs the same checks and starts training when they pass cleanly.
  - If a check fails, training is blocked. Read **Check details**, correct the data or settings and
    check again.
  - If all checks pass but there are warnings or excluded samples, it stops and asks you. Read the
    details, then choose **Continue training** or **Go back**.

While training runs, **Active validation** shows the progress and **Recent run messages** lists each
completed split. Training continues if you visit other pages. **Cancel validation** stops it at a safe
point; you can resume an incomplete run later from
[Run History → Management](08-run-history.md#84-management).

## 6.7 Results: Overview

![Validation metrics in Results › Overview](images/modeling-results.png)

Choose a **Soil property** and **Validation method**. The Overview shows:

- the number of held-out samples and the seven validation metrics: **R²**, **RMSE**, **RPIQ**,
  **Bias**, **RPD**, **MAE** and Lin's **CCC** (see the
  [glossary](09-troubleshooting.md#95-glossary-of-metrics-and-decisions)). Replicate predictions are
  averaged for each held-out soil, on the property's original scale; RMSE, MAE and Bias are in the
  property's units. K-fold, LOSO and LOGO score all held-out soils together; Kennard–Stone scores its
  one holdout; Monte Carlo scores each repeat and shows the mean over the repeats;
- **Validation comparison**: the metrics of every method side by side;
- the final model's preprocessing, spectral regions and rank, and whether Group stratification was
  used;
- **Final calibration details**: the optimization steps, the smoothing window comparison, the rank
  curves and the list of calibration samples;
- **Refit and save a final model** (see [6.9](#69-results-refit-and-save-a-final-model)).

## 6.8 Results: Diagnostics and Detailed Results

**Diagnostics** has three views:

- **Fit**: measured against predicted values for the held-out soils, with the 1:1 line.
- **Residuals**: residuals and their distribution.
- **Rank & splits**: how the final model's error changes with rank, and the RMSE of each outer split
  where one can be calculated (not for LOSO, where each split is a single soil).

![Choosing the rank in Diagnostics › Rank & splits](images/modeling-rank.png)

**Choosing the rank** compares the final model's fit to its calibration spectra (**RMSEE**) with its
own internal cross-validation (**RMSECV**) at every rank. The dashed line marks the rank recommended
by the OPUS PRESS F-test, which can be lower than the rank with the lowest error. A rank where RMSEE
keeps falling but RMSECV does not is likely overfitting. The table lists calibration and CV R² (as a
percentage), RMSE and RPD for each rank; it is also the **Rank Selection** sheet of the results
workbook. These are internal numbers for choosing the rank. Report the outer validation metrics in
**Overview** as the model's performance.

The measured-versus-predicted, residual and rank charts have **Download figure (PNG)**, which saves a
300 dpi image suitable for a manuscript.

**Detailed Results** has the tables behind the charts: **Validation predictions**, **Outer split
details** and **Final calibration search**.

## 6.9 Results: Refit and Save a Final Model

You can save a final model with a different rank, preprocessing, regions or calibration scans, for
example a lower rank that you judge more robust.

1. In **Diagnostics → Rank & splits**, select a row of the rank table. This fills **Rank to save** in
   **Overview → Refit and save a final model**. (0 means the recommended rank.)
2. Optionally change **Final preprocessing**, **Final regions** (one *high low* pair per line) or
   **Calibration scans to exclude** (one ID per line).
3. Write an **Adjustment note** and click **Fit and save final model**.
4. Click **Use this refit in Predict** to predict with it.

A refit is not validated again. The validation metrics shown with it belong to the original run. A
model saved at a rank other than the recommended one is labelled *Rank chosen manually; outer
validation reflects the automatic choice* in Results and Predict. The original model stays
available.

## 6.10 Results: Export and Use a Model

**Export** offers **Open results folder**, **Download validation comparison workbook**, and for the
selected property and method **Download results workbook**, **Download final model**, **Download
validation plots PDF** and **Download model metadata**. **Use original final model in Predict** opens
Predict with this model.

Each run is saved in its own dated folder inside the results directory, for example
`Results/20261211_230850_632015/`. See the [output file index](09-troubleshooting.md#96-output-file-index).

## Fixed Model Comparison

Go directly to **Modeling → Train** and switch on **Fixed Model Comparison**. This separate
workflow compares instruments using the same physical soils. It ignores the ordinary Train
settings, project QC decisions and optimization results. Prepare eligible rows before running.

![Fixed comparison with two synthetic instruments](images/modeling-fixed.png)

1. Choose the parent folder under **Paired modeling folder**. Give each instrument its own
   subfolder with one reference workbook and a **Spectra** folder. Use distinct folder names.
   Each Sample ID must represent one independent soil. Keep all replicates under that ID.
2. Select matching property sheets. For each property the ID sets, measured values, units,
   transform and effective CO₂ setting must match. Metadata overrides the CO₂ checkbox.
3. Choose one preprocessing method and an odd quadratic SG window. Leave regions blank for
   shared coverage or enter high and low bounds separated by a space, one band per line.
   For example, enter 3700 2800 on one line and 1800 900 on the next. Each usable segment
   must fit the window. Set both ranks equal for one rank or use 1 through 15 for a curve.
4. Click **Run fixed LOSO**. Inspect the actual channels and rank limits under **Settings and
   grid**. Use **Download comparison workbook** before leaving. This analysis saves no final
   predictor or Run History entry.

Each property uses the coarsest native grid clipped to shared measured support inside the
bounds. Scans are aligned without extrapolation and averaged by soil before processing.
The quadratic first derivative and straight-line subtraction operate separately on each
retained segment. SNV uses the combined derivative channels. Absorbance skips smoothing.
Each fold withholds one soil and fits centered PLS separately per instrument at every
feasible rank. Transform parameters are learned within the training fold when required.
The app applies the inverse transform before scoring. There is no automatic band or rank search.

The workbook includes **Rank metrics**, **LOSO predictions**, **Settings**, **Grid** and
**Scans**. RMSECV here measures soil-level leave-one-out error in original units. Bias and
residuals use measured minus predicted. Compare only ranks present in every group. Selecting
a rank after inspecting these curves requires separate validation for a performance claim.
