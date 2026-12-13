# macOS Release Candidate Checklist

Run these checks on the macOS package for the candidate being evaluated.

## User Manual maintenance during development

- [ ] Update the affected chapters with every change and review their screenshots.
- [ ] Check the version and download names in Start Here. Rebuild the offline HTML.
- [ ] Verify the affected Help destinations and compare the standalone HTML with both bundles.

## Automated release gate

- [ ] The versions in `pyproject.toml` and `src/soil_mir/__init__.py` match the release version.
- [ ] GitLab `ci_config_check` passes.
- [ ] All 11 preprocessing methods appear in Configuration; all four legacy
      methods remain selected by default.
- [ ] New RPD, MAE and CCC columns/summary metrics appear in Results and Predict.
- [ ] At least one second-derivative model can be saved and reused for prediction.
- [ ] GitLab `lint` passes.
- [ ] GitLab `pytest` passes, including scientific regression tests.
- [ ] GitLab `streamlit_smoke` passes.
- [ ] GitLab `mac_rc_bundle` produces one `dist/*-mac.tar.gz` artifact.
- [ ] The tar.gz archive excludes tests, Git metadata, CI configuration, local environments, and research data.
- [ ] `run_app.command` is stored as executable inside the tar.gz archive.

## Representative-Mac manual gate

Run these checks from the generated tar.gz artifact, not from the development checkout.

- [ ] Extract the tar.gz archive into a folder whose path contains spaces.
- [ ] With Python 3.11+ installed, double-click `run_app.command`.
- [ ] Confirm the launcher creates or reuses `.venv` and opens Soil MIR Studio in the default browser.
- [ ] Select spectra, reference workbook, and results folders with Finder.
- [ ] Run preflight on a representative dataset with a complete `Group` column.
- [ ] With **Use Group for stratification when available** enabled, confirm K-fold and Monte Carlo can use Group when feasible.
- [ ] Disable **Use Group for stratification when available** and confirm K-fold and Monte Carlo use sample-level splitting while LOGO still requires Group.
- [ ] Run preflight on a representative dataset without a `Group` column; confirm K-fold,
      Monte Carlo, LOSO, and Kennard–Stone can pass while LOGO reports a clear Group requirement.
- [ ] Complete one small validation run and open its saved result folder.
- [ ] Confirm Run History can reopen a saved run and send a final model to Predict.
- [ ] Confirm Run History deletion requires a second confirmation, removes a finished run, and does not offer deletion for a running run.
- [ ] Run prediction-only mode once.
- [ ] Run external-validation mode once and verify the six-sheet workbook.
- [ ] Quit and relaunch; confirm saved runs remain discoverable.
- [ ] The User Manual's 'Software v…' line names this release, and the screenshots were retaken
      with `scripts/capture_manual_screenshots.py` or checked to be unchanged.
- [ ] With the network off, double-click `User_Manual.html` in the extracted folder; confirm it opens
      with its pictures. In the app, click **Help** in the sidebar on two pages and confirm it opens
      the matching chapter in a new tab, in both Safari and Chrome.

## Release decision

A blocker is any issue that prevents installation/startup, changes scientific results unexpectedly,
loses/corrupts saved work, or breaks the core Data -> Configuration -> Run -> Results -> Predict
workflow.

The macOS distribution remains local-first and Python-based. It requires Python 3.11+ and
first-launch internet access.
