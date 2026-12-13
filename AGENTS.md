# Soil MIR Studio development requirements

## Keep the User Manual current

For every change and every version, maintain the User Manual during implementation.
The change is incomplete until documentation and verification are complete.

- Update affected chapters in `docs/user-manual/` in the same change. Cover the workflow,
  labels, defaults, numerical behavior, saved models, outputs and troubleshooting that changed.
  For internal-only changes, record the manual review and its outcome in the change summary.
- Update the software version in the manual index, Start Here, package examples,
  `pyproject.toml` and `src/soil_mir/__init__.py` together. Increment the manual revision
  when updating a published version without changing its software version.
- Recapture changed screens with `scripts/capture_manual_screenshots.py` using synthetic data.
  Review screenshots for readability, current navigation and absence of private data.
- Run `python scripts/build_user_manual.py` and
  `python -m pytest tests/test_user_manual.py tests/test_release_packaging.py`.
  Check the affected Help destinations and open the generated HTML offline.
- For releases, compare the standalone manual byte for byte with the HTML inside both
  archives. Verify the public downloads and their checksums. Include the manual changes
  and verification results in the pull request and release summary.
