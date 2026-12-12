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

## 6.1 Data

![The Data step with the example paths filled in](images/modeling-data.png)

1. Enter or browse to the **Spectra folder or CSV/.dpt file**, the **Reference workbook** and the
   **Results directory** (where runs are saved). With a project open, these are filled in for you.
2. Optional inputs:
   - **Optional frozen QC manifest (JSON path)**: train only on the scans you kept in
     [Spectral QC](04-spectral-qc.md#48-calibration-freeze-a-reviewed-selection). **Use current frozen
     selection** picks the one you just froze. Leave it blank to use all scans.
   - **Choose a Cleanup export**: use a cleaned workbook from [Cleanup](05-cleanup.md).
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
| **Leave-One-Group-Out (LOGO)** | Holds out one group (site, field, treatment) at a time. Requires a complete `Group` column. | You need to know how the model does at a new site. |
| **Kennard–Stone Holdout** | Uses spectral differences to choose a fixed holdout set. | You want a holdout set that spans the spectral range. |

Replicate scans of one soil always stay together, so a soil is never in training and test at the same
time.

**Validation settings** depend on the methods chosen: **Internal CV folds** (used inside each
training set to choose the rank), **Random seed**, **Outer K-fold folds**, **Monte Carlo repeats** and
**Holdout fraction**. Under **More options**, **Use Group for stratification when available** balances
K-fold and Monte Carlo splits across groups; Kennard–Stone has its own sampling options.

## 6.4 Train: Settings

The line at the top of **Train** summarises the settings, for example
*1st Derivative, 1st Deriv + SLS, 1st Deriv + SNV, 1st Deriv + MSC · 600–4000 cm⁻¹ · ranks 1–15*.
Open **Change settings** to adjust them:

- **Training spectral range (cm⁻¹)**: only measured points inside these bounds are used (default
  600–4000).
- **Exclude CO₂ region (2300–2400 cm⁻¹)**: the setting in a property's
  [metadata](03-prepare-your-data.md#34-the-reference-workbook) takes priority.
- **Preprocessing methods to compare**: the four first-derivative methods are selected by default.
  Other methods (such as MSC or 2nd Derivative) can be added; methods marked *App extension* go
  beyond the OPUS QUANT2 procedure. **Preprocessing support in this version** lists them.
- **Savitzky–Golay window** (default 17 points) and **Additional smoothing windows to compare**
  (5, 9, 13, 17, 21 or 25 points). Each extra window runs a complete optimization, so it adds time.
- **Maximum PLS rank** (default 15, up to 50).
- **Performance settings**: **Outer parallel workers** (default 4) runs validation splits at the same
  time. Keep **Inner numerical threads per worker** at 1.
- **Reference-value filters (optional)**: a minimum and maximum for each property. Leave blank for no
  limit.

**What the optimization does.** For each candidate preprocessing, the app follows the OPUS QUANT2
*General A* procedure: it starts with ten spectral intervals, chooses the rank from each candidate's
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
  result for each property and method.
- **Check and train** runs the same checks and starts training only if they pass cleanly. If a check
  fails, or samples would be excluded, or there is a warning, it stops and asks you. Read the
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
  [glossary](09-troubleshooting.md#95-glossary-of-metrics-and-decisions)). They are calculated on
  sample means, in the original units of the property;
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
- **Rank & splits**: how the final model's error changes with rank, and the RMSE of each outer split.

![Choosing the rank in Diagnostics › Rank & splits](images/modeling-rank.png)

**Choosing the rank** compares the final model's fit to its calibration spectra (**RMSEE**) with its
own internal cross-validation (**RMSECV**) at every rank. The dashed line marks the rank recommended
by the OPUS F-test. A rank where RMSEE keeps falling but RMSECV does not is likely overfitting. The
table lists calibration and CV R², RMSE and RPD for each rank; it is also the **Rank Selection** sheet
of the results workbook.

The Diagnostics charts have **Download figure (PNG)**, which saves a 300 dpi image suitable for a manuscript.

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
