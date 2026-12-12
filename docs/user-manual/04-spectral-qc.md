# 4. Spectral QC

Spectral QC checks that the repeat scans (replicates) of each soil look alike, before you use them for
modelling. It does not need reference values. It works through five steps: **Setup**, **Samples**,
**Compare**, **Export** and **Calibration**.

Three kinds of decision appear in Spectral QC. Keep them apart:

- **Recommendation**: what the QC rules suggest for a scan (for example Keep or Rescan required).
- **Saved decision**: what you, or the batch action, recorded for a scan: **Keep**, **Exclude** or
  **Rescan required**. Until then the scan is **Pending review**.
- **Frozen selection**: the final list of scans for calibration, saved in the **Calibration** step
  and used in Modeling only if you select it there.

## 4.1 Setup: Choose and Group the Scans

![Spectral QC Setup with the example spectra folder](images/qc-setup.png)

1. **Choose the source.** Select **Independent** and enter or browse to a spectra folder or a CSV/`.dpt`
   file. **Use current project spectra** (or **Use Modeling spectra** when a project is open) reuses the
   spectra already checked in Modeling. The line under the path summarises what was found, for example
   *30 samples · 1 instrument setting · 59 scans*.
2. **QC output directory.** Reports, snapshots and frozen selections are saved here. Without a project
   the app suggests a `Spectral_QC` folder next to your spectra; **Use suggested folder** restores that
   suggestion.
3. **Lab / instrument / batch label** (optional) is written into the reports.
4. **Check the grouping.** Open **Grouping preview** to see the filename rule the app recognised (for
   example *Sample_Replicate*) and **Scan identities and matched rules** to see how each file was
   split into sample, replicate and well. **Groups that need a check** lists samples with an unusual
   number of scans; **Unmatched files** lists files no rule could read.

If the grouping is wrong, open **File grouping**:

- **Filename pattern**: **Auto** handles common styles. **Custom** accepts a template such as
  `{sample}-{well}-{rep}`, `{sample}XS{rep}` or `{sample}-{setting}_{rep}`, or a regular expression
  with `sample` and `replicate` groups (and optional `well` and `setting`).
- **Setting tags**: when file names contain tags such as `noCO2`, Setup lists them with their file
  counts. Untick a tag to treat it as part of the sample name instead of a measurement setting. A
  tag found automatically is treated as a setting only when the same sample also has untagged
  files; a `{setting}` part in a custom pattern needs no such match. Check the result in
  **Grouping preview**.
- **Identity mapping table**: upload a CSV or Excel file with the columns `File Name` and `Sample`,
  and if possible `Replicate` (a positive number; the Replicate 1 reference needs it), plus optional
  `Well` and `Expected replicates`. It overrides the file-name rule. This
  table is separate from your spectra and from the reference workbook.
- If a long table contains several laboratories, choose the one to check.

## 4.2 Setup: Replicate Plan and Scoring Rules

**Replicate plan.** **Expected replicates per sample** is filled in from the most common number of scans
in the folder (separately for each setting). Change it if your plan was different. Use **Expected
replicates by sample** for exceptions, then **Apply sample targets**. For older scans where you do
not know how many replicates were planned, choose **Planned count unknown**. **Replicate plan details**
shows how the counts compare with the plan.

**Scoring rules.** The defaults suit routine work; open **Scoring rules** to change them.

- **Decision strategy**
  - **Routine QC** (default): every required comparison must pass for the sample to pass. Choose
    the **Active comparison method**:
    - **USDA-style** compares each scan with a reference spectrum over 600–4000 cm⁻¹, leaving out
      about 660–680 and 2275–2400 cm⁻¹. The reference is **Replicate 1** or the **Sample average**
      (which includes the scan being scored). The score is the correlation × 100; a negative
      correlation scores 0.
    - **All-pairwise** compares every pair of scans with Pearson correlation × 100.
  - **Conservative screening** and **Best passing pair** use all-pairwise comparisons. Both keep all
    scans when every pair passes. In a planned triplicate where exactly one pair passes,
    Conservative screening keeps that pair and marks the third scan for rescan; other mixed patterns
    are left for your review. Best passing pair keeps, in a partly passing triplicate, the pair with
    the highest correlation (then the lowest NRMSE).

  A score of 100 means the scans have the same shape. It can still hide a baseline or intensity
  difference, which NRMSE (Advanced criteria) and the spectra overlay show.
- **Similarity threshold (%)**, default 99.6. USDA-style passes **at or above** the threshold;
  all-pairwise Pearson passes only **above** it. Scores are not rounded before the comparison.
- **Acceptance criteria**: **Similarity only** uses the threshold alone. **Advanced** adds NRMSE limits
  (pass ≤ 2 %, fail > 5 % by default) and optional limits per spectral region.
- **Pearson and diagnostic spectral range** and **Diagnostic regions** control where the all-pairwise
  Pearson and the other diagnostics are calculated, so they can change all-pairwise results. They do
  not change the USDA-style score. **Reset acceptance defaults**
  restores the defaults.

Click **Run QC**. The app moves to **Samples** when the scores are ready.

If you change the folder, the files or the rules later, the app tells you that the results are out of
date. Run QC again in Setup.

## 4.3 Samples: Review One Sample

![The Samples step showing the sample that failed QC](images/qc-samples.png)

The top line summarises the batch, for example *28 of 30 physical samples passed*. The four counters
**Pass**, **Review**, **Fail** and **Incomplete** also work as filters: click **Fail** to list only the
failed samples. With several settings, the counters count each sample once per setting.

- **Pass** means the required comparisons passed.
- **Fail**: under Routine QC, any required comparison that does not pass (including one in the
  Advanced criteria's review band) fails the whole sample and suggests rescanning it.
- **Review** means a mixed or unresolved result under a screening strategy, which needs your
  judgement.
- **Incomplete** means the sample cannot be judged, for example because it has only one scan
  (one scan cannot show repeatability), or the Replicate 1 reference is used and replicate 1 is
  missing.

In the **Sample queue**, pick a **Sample ID**. The right-hand side shows:

- the scans of that sample with their **File Diagnosis** (Consistent, Suspected, Needs review,
  Invalid);
- the **Recommended action** and the result of each comparison method;
- **Spectra**: an overlay of the scans and their difference. Selecting a scan in the table highlights
  its curve. **Display preprocessing** previews the spectra after a modelling preprocessing (for
  example a derivative); this is for viewing only and does not change the QC scores;
- **USDA-style scan scores and reference**, **All-pairwise Pearson and diagnostic metrics** and
  **Regional QC**, with the numbers behind the decision.

To record a decision: select one or more scans in **Scan decision**, choose **Keep**, **Exclude** or
**Rescan required**, add a **Reason** if you like, and click **Save review decision**.
**Apply recommendations for this group** saves the recommendations for this sample in one click.
**Undo last review change** reverts the last change. **Next sample** moves along the queue.

## 4.4 Samples: Batch Review and Exceptions

**Batch review decisions** works on the whole batch:

- **Apply recommended decisions to unreviewed files** saves the recommendation for every scan that is
  still pending. Scans without a recommendation (for example in Incomplete samples) stay pending, and
  decisions you already saved are not changed.
- **Reset or undo review decisions**: tick the confirmation and click **Clear all decisions** to start
  the review again, or **Undo last decision change**.
- **All files and unresolved inputs** lists every file with filters, and lets you edit decisions in a
  table (**Save table decisions**).
- **Resolve unmatched files for optional calibration**: files that could not be grouped must be
  excluded explicitly before a calibration selection can be frozen.
- **PerkinElmer file checks** appears for `.sp` files. It warns, without changing any result, when
  the sample name stored inside a file does not match its file name, or when atmospheric correction
  or wavenumber spacing differs between scans of the same setting.

## 4.5 Compare: Repeat-scan QC

**Repeat-scan QC** compares the two scoring methods on your batch: the pass rate of each method,
how often they agree, and which samples only one method passed (**Disagreements**).

- **Metric definitions and thresholds** explains every metric and the wavenumber regions.
- **What if the similarity cutoff changes?** shows, at cutoffs of 99.3, 99.4, 99.5 and 99.6 % and at
  your Setup cutoff, how many samples each method would pass and how often the methods disagree. Type extra values under **Extra cutoffs to
  compare (%)** to add rows. This is a trial only: your QC results and decisions do not change.
- **Score distributions and exploratory limits** plots the lowest similarity and highest NRMSE per
  sample. The MAD limit shown there is a batch-based reference and never changes pass/fail.

## 4.6 Compare: Cross-setting

**Cross-setting** is available when some samples were measured with more than one setting (for
example on a Bruker and a PerkinElmer instrument, or with and without a `noCO2` tag). It is
diagnostic only: it never changes pass/fail or the scans you keep.

- Every pair of settings is compared on its own. For each sample it reports Pearson r, NRMSE, SAM
  and regional RMSE between the settings, next to each setting's own replicate differences.
- The **ratio** divides the sample's median NRMSE between settings by its median NRMSE between repeat
  scans: **Consistent** (≤ 1.5), **Systematic offset** (1.5–3) and **Large difference** (> 3). These
  bands are the app's rules of thumb. **Replicate basis** shows when the batch median replaced the
  sample's own repeat scans. Look at the mean difference before calling an offset a baseline shift.
- **By sample** plots the scans of one sample, one colour per setting, and the mean difference between
  two settings.
- **Preprocessing methods** compares all modelling preprocessing methods across samples, with a chart
  for the chosen **Metric** and **Export sample metrics by method**. Below the chart, **Method
  summary** gives one row per preprocessing method (median ratio, replicate r, number of samples) and
  **Per-sample values** shows each sample under each method.
- **How to read these metrics** and the column tooltips explain each value.

## 4.7 Export

**Export** has three tabs.

**Reports**: choose an **Export view** and download it:

- **Agreed spectra**: scans that QC suggests keeping (**Export Agreed Spectra**). These are
  recommendations, not your saved decisions.
- **Review decisions**: all scans with their decision states. **Export Reviewed Keep List** downloads
  the saved Keeps. **Edit saved decisions** lets you change them here.
- **Rescan list** (**Export Rescan List**): choose **Confirmed only** for scans you marked Rescan
  required, or **Suggestions only** for scans QC proposes to rescan. **All** mixes both.
- **USDA-style scan scores** and **Comparison tables**.
- **Save Excel QC report** writes a full workbook to the QC output directory.

**Review snapshots**: **Save review snapshot** saves the current decisions so you can return to them.
**Inspect a QC manifest from this spectral source** opens a saved snapshot or frozen selection; use
**Restore saved review** to bring its decisions back. Restoring needs the same input files and scoring
rules as when the snapshot was saved.

**Spectral files**: copy the spectra you decided to keep (or another decision) to a separate folder.

- **Decisions to export** uses **saved** decisions only. Apply the recommendations first if you want
  the recommended Keep scans included.
- **File format**: **Original files** copies single-scan files unchanged, in a subfolder for each
  decision; scans taken from a multi-scan table are written as one CSV each. **CSV table** writes one
  table per setting with the raw absorbance of the selected scans, from high to low wavenumber, with
  Sample ID, File Name, Replicate ID, Setting and Decision. A scan measured at slightly different
  wavenumbers is interpolated onto the common grid. `Exported_Spectra.csv` lists every exported scan
  and marks interpolated ones.
- Choose an **Export folder** (or **Use QC output directory**) and click **Export selected spectra**.
  Your original files stay where they are.

## 4.8 Calibration: Freeze a Reviewed Selection

Freezing saves the reviewed list of scans to use for model calibration. This is optional: Modeling
uses all scans unless you select a frozen selection there.

1. If the folder has more than one setting, choose the **Setting for calibration** first. Scans from
   other settings, and unmatched files, are left out of this selection.
2. Resolve the scans in that setting. The step shows *Cannot freeze yet · N unresolved scans* until
   every scan has a saved decision or a passing recommendation. Under Routine QC only whole passing
   samples are kept; to approve part of a sample, use a screening strategy.
3. **Minimum retained scans per sample** (default 2) and **Allow explicitly reviewed single-scan
   exceptions** decide what happens to samples left with one scan. A single-scan exception needs a
   saved Keep for that scan.
4. Tick **Confirm suggested Keep for passing groups and all recorded manual decisions** and click
   **Freeze reviewed spectra for calibration**.
5. In **Modeling → Data**, select the saved manifest under **Optional frozen QC manifest (JSON path)**,
   or click **Use current frozen selection**.

**Calibration details** shows how many scans will be retained and excluded.
