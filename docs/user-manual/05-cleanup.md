# 5. Cleanup

Cleanup helps you find spectra and reference values that do not fit the rest, one property at a time,
before you build a model. It works in a review window (the Cleanup workbench) inside the page, with
four stages for each property: **PCA**, **Half A**, **Half B** and **Export**.

Exclusions in Cleanup apply to one property only. Your original workbook and spectra are not changed;
Cleanup writes a new, cleaned workbook.

## 5.1 Create, Open and Save a Session

![Creating a new Cleanup session](images/cleanup-new-session.png)

A session holds your review of one reference workbook and its spectra.

1. Click **New session…**.
2. Enter or browse to the **Reference Excel**, the **Spectra folder or CSV/.dpt file**, and the folder
   to **Save new session in**. With a project open, **Use current project paths** fills in the paths
   already used in Modeling.
3. Click **Check inputs**. The table lists each property sheet with its number of samples and spectra,
   the transformation, units and whether the CO₂ band is excluded (from the
   [Property Metadata sheet](03-prepare-your-data.md#34-the-reference-workbook)).
4. Tick the properties to review and click **Create session**.

To continue earlier work, use **Session → Open desktop session…** and choose the session's
`session.json` file or its folder. Keep the saved spectra files in the same folder.

The header shows **Unsaved edits** when you have changed something since the last save.
**Save copy…** saves the current review as a new, independent session folder; the original session and
earlier copies are kept.

## 5.2 PCA Review

![PCA review of the SOC property](images/cleanup-pca.png)

Choose a property in the **Properties** list on the left. The PCA plot shows each spectrum as a point
on two principal components. Spectra far from the others are worth a look.

- **View settings**: choose the **X PC** and **Y PC**, the **Scale**, the **Colour** (status, group or
  reference value) and which spectra to **Show**.
- **Plot**, **Data sheet** and **Full dataset** show the same spectra as a plot or a table. The full
  dataset is read-only.
- Select spectra by clicking points, or with **Rectangle selection** or **Lasso selection**. In the
  tables, Shift-click selects or clears every row between two clicks. The **Selection** panel on the
  right lists what you selected.
- **Plot tools**: **Save plot PNG**, **Save offline PCA HTML** (an interactive plot you can open
  without the app) and **Reset plot view**.

To exclude spectra:

1. Select them.
2. In **Selection**, choose the **Exclusion unit**: **spectrum** (only the selected scans) or
   **sample** (every scan of those soils).
3. Choose a **Reason** (Redundancy, Spectral quality, Range or Concentration) and add a comment if you
   like.
4. Click **Review exclusion…** and confirm.

**Restore selected…** brings excluded spectra back. **Undo decision** reverses the last decision.
After changing exclusions, click **Refit PCA** to recalculate the plot without them. When the PCA
review is done, click **Finish PCA review / split**.

Finishing PCA splits the remaining soils into two halves, **Half A** and **Half B**, so that each half
covers the range of spectra. Both scans of a soil always stay in the same half.

## 5.3 Half A and Half B

The two halves check the reference values against the spectra:

- **Half A**: the app fits PLSR models on Half A with each preprocessing method and rank, and picks
  the combination that best predicts Half B (lowest **Opposite-half RMSEP**). It then lists Half A
  spectra whose reference value does not fit the model. A spectrum is a **candidate** when its
  studentised residual is larger than 2.5 (in either direction).
- **Half B** uses Half A's preprocessing and rank, fitted on Half B and tested on Half A, and lists
  the Half B candidates in the same way.

Review the candidates like PCA points: select them, choose a reason and **Review exclusion…**. A
candidate is only a suggestion; keep a value if you know it is right. Finish Half A before Half B.

Changing an earlier decision later is allowed. The app tells you which stages then need review again;
for example, a new PCA exclusion means Half A and Half B must be reviewed again.

## 5.4 Start a Property Over or Run Auto Cleanup

- **Session → Start this property over…** clears the PCA exclusions and the Half A and Half B
  decisions of one property and returns it to the first PCA fit. **Undo decision** brings the
  previous state back. Save a copy to keep the change.
- **Auto Cleanup…** runs the review automatically for the properties you choose, in a **new copy** of
  the session: it fits PCA without excluding anything, then excludes every Half A and Half B candidate
  as a whole sample. Your open session is not changed. A property where you already made decisions
  starts over in the copy. Choose where to save the copy, click **Run Auto Cleanup**, and use
  **Stop after current property** to stop early. Check the automatic exclusions before you use the
  result.

## 5.5 Export and Use in PLSR

When every selected property is reviewed, open the **Export** stage.

- **Export review Excel…** saves a workbook with your decisions and diagnostics.
- **Export cleaned dataset…** writes a new, dated folder with the cleaned reference workbook. If the
  app asks for it, use **Locate original workbook…** so it can verify that the original workbook has
  not changed.
- **Use in PLSR** loads the cleaned workbook and the original spectra folder into **Modeling → Data**.
  Click **Check data** there to apply them, select the properties and continue.

In Modeling you can also choose a cleaned export directly with **Choose a Cleanup export**.
