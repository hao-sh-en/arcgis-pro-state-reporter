---
name: release
description: >-
  Use this skill when preparing, cutting, or verifying a new Semantic Versioning
  release of arcgis-pro-state-reporter (bumping __version__, updating CHANGELOG.md,
  syncing docs/sample output, running validation, and tagging vX.Y.Z).
---

# Release Checklist for ArcGIS Pro State Reporter

Follow these steps in order when preparing a new release `X.Y.Z`.

## 1. Pre-Flight Check

1. Check branch and working tree status with `git status -sb` and `git log -n 5 --oneline`.
2. Confirm the target SemVer version (`MAJOR.MINOR.PATCH`) and ensure all intended work is committed or staged.

## 2. Bump Version & Update Metadata

1. Update `__version__ = "X.Y.Z"` in `arcgis_pro_state_reporter.py`.
   * Do **not** rename `arcgis_pro_state_reporter.py`.
   * `pyproject.toml` reads `__version__` dynamically, and `REPORT_FILENAME` derives from it automatically.
2. Update `CHANGELOG.md`:
   * Move items from `## [Unreleased]` into a new `## [X.Y.Z] - YYYY-MM-DD` section grouped under `Added`, `Changed`, `Fixed`, etc.
   * Leave an empty `## [Unreleased]` heading at the top.
3. Check `README.md` for versioned example filenames (e.g., `arcgis_pro_state_report_vX.Y.Z.txt`) and update them to match `X.Y.Z`.
4. If the report format changed, update `examples/sample_report.txt` (including its header version) so it reflects the new output.

## 3. Automated Validation

Run byte-compilation and the full unit test suite with a Python 3.9+ interpreter (e.g., ArcGIS Pro's Python 3.13 on Windows):

```powershell
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" -m compileall -q arcgis_pro_state_reporter.py modules
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" -m unittest discover -s tests -v
```

Verify that:
* Both commands exit with code `0` and zero skipped/failed tests.
* `pyproject.toml` dynamic version resolves cleanly to `X.Y.Z`.

## 4. Live ArcGIS Pro Smoke Test (Manual Gate)

Because unit tests mock `arcpy`, stop and ask the user to confirm a live test in the ArcGIS Pro Python Window on a real `.aprx`:

```python
import runpy; runpy.run_path(r"C:\path\to\arcgis-pro-state-reporter\arcgis_pro_state_reporter.py", run_name="__main__").clear()
```

Confirm that:
* Only the 5-step progress summary prints to the Python Window.
* `arcgis_pro_state_report_vX.Y.Z.txt` is written cleanly beside the `.aprx` with no unexpected warnings or tracebacks.

## 5. Commit, Merge & Tag

1. Commit release metadata changes (e.g., `chore: release vX.Y.Z`).
2. Push the branch and open/merge a PR into `main`, confirming GitHub Actions CI (`ci.yml`) passes on both Python 3.11 and 3.13.
3. On `main` (after pulling the merged commit), create and push an annotated tag only after user confirmation:
   ```powershell
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin vX.Y.Z
   ```
4. If `gh` CLI is installed, offer to draft the GitHub Release from the `CHANGELOG.md` notes for `vX.Y.Z`.
