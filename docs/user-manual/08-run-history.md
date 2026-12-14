# 8. Run History

Run History lists the model runs saved in a results directory, including runs that were interrupted.
It reads the files each run saved, so your runs are still there after you close the app. It has four
steps: **Run Library**, **Run Details**, **Saved Models** and **Management**.

## 8.1 Run Library

![The Run Library with one saved run](images/history-library.png)

1. Enter or browse to the **Results directory** used in Modeling. **Use current project results**
   fills in the project's folder. You can also choose a single run's own folder (the one holding
   `Run_Manifest.json`) to look at just that run; to delete it, choose its parent results directory.
2. The table lists every run with its ID, date, status, properties and validation methods. Use
   **Search run name, ID, property or method** and the **Filters** (status, property, method) to
   narrow it.
3. Click a row to select the run. The other steps then show that run, and the buttons
   **Open Run Details**, **Open Saved Models** and **Open Management** take you there.

**Custom run name** gives the selected run a readable name; click **Save run name**. The run ID does
not change. Leave the name blank to clear it.

## 8.2 Run Details

Run Details shows the selected run's paths, status, any errors and the recorded QC selection, a table
of results for each property and method (metrics, preprocessing, regions and rank), and the **Saved run
configuration**.

- **Open this run in Results** reopens the run in **Modeling → Results**, where you can also refit and
  save a model at another rank.
- **Open run folder** opens the run's folder on your computer.

## 8.3 Saved Models

Saved Models lists the final models of the selected run: the original final model for each property
and method, and any refits you saved. A refit shows that it was not validated again.

- **Use selected model in Predict** opens Predict with this model.
- **Download selected model** saves a copy of the `.joblib` file.
- **Open model folder** opens the folder that holds it.

## 8.4 Management

- **Resume incomplete run** continues a run that was cancelled or interrupted. It loads the run's
  settings into **Modeling → Train**, where you start it again. To finish an interrupted
  run from an earlier grid version, use the original app. For a new v0.8.4 calibration,
  start a fresh run. You can still open a saved model directly in **Predict**.
- **Failed analyses** lists property and method combinations that could not be completed, with the
  reason.
- **Delete this run** permanently removes the run's saved results, models, refits, plots, reports,
  display name and resume information. The app asks you to confirm with **Delete permanently**. Select
  the run from its parent results directory in Run Library first. A run that is still running cannot
  be deleted. Deleting a run never touches your spectra or reference
  workbook.

## 8.5 OPUS QUANT2 Method Archive

If you have an OPUS QUANT2 method, you can rebuild it in Soil MIR Studio and compare the results.

1. In **Run Library**, open **OPUS QUANT2 method archive**.
2. Enter the **Method file (.q2)**. It must contain its spectra (absorbance), and the matching
   validation file (`.q2v`) must be next to it; an optional `.q2o` optimization file can be used for a
   historical replay.
3. Choose the **Calibration operation**: **Reconstruct saved method** rebuilds the archived method
   as it is; **Run optimization** searches again within the limits you set (preprocessing, spectral
   range, smoothing and maximum rank). The **Original acquisition folder (optional)** can supply the
   original scans to recover points needed at the edges of the range; it cannot replace missing
   spectra in the method file.
4. If the method's reference values were transformed, choose the matching **Inverse transform for
   prediction**.
5. Click **Build from archive**.

**Reconstruct saved method** compares the archived validation with its own. **Run optimization**
gives a new search and its candidate table. Both offer a model you can use in Predict.
