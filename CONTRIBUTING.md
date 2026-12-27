# Contributing to ArcGIS Pro State Reporter

Thank you for your interest in contributing to **ArcGIS Pro State Reporter**!

## Core Principles

Every change must preserve these non-negotiable invariants:

1. **Strictly read-only:** Never modify `.aprx` projects, maps, layers, active selections, CIM definitions, layouts, or geodatabase datasets.
2. **Zero third-party runtime dependencies:** Use only `arcpy` (guarded as optional at import time) and the Python 3.9+ standard library.
3. **Remote service & enterprise geodatabase safety:** Never call `arcpy.management.GetCount` or `arcpy.da.SearchCursor` on remote web services, enterprise geodatabases (including local layers joined to enterprise tables), or unknown sources — only on `"local"` sources, and never open a `SearchCursor` when `GetCount` fails. Only metadata-only `arcpy.ListFields` is allowed on top-level `FeatureServer` layers.
4. **Defensive ArcPy & CIM access:** ArcGIS Pro versions, layer types, and CIM objects vary widely. Guard optional lookups with safe fallbacks so partial inspection issues degrade gracefully rather than aborting the report.
5. **Privacy & secret redaction:** Keep sensitive fields hidden by default in `stats`, `cats`, and small-table previews (leaving hidden columns out of `SearchCursor`), avoid printing enterprise connection strings/server/user/`.sde` names, and scrub home paths, URL query secrets, and DB credentials before writing. Never describe reports as anonymous or automatically safe to share.
6. **Dual entry-point compatibility:** Keep both execution modes working:
   - Direct zero-install execution in ArcGIS Pro Python Window:
     ```python
     import runpy; runpy.run_path(r"C:\path\to\arcgis-pro-state-reporter\arcgis_pro_state_reporter.py", run_name="__main__").clear()
     ```
   - Standard module import:
     ```python
     import arcgis_pro_state_reporter
     arcgis_pro_state_reporter.run()
     ```

## Repository Layout

- `arcgis_pro_state_reporter.py` — Entrypoint, `__version__` (single source of truth), and live global configuration constants. Never embed version numbers in the filename.
- `modules/` — Focused mixins (`helpers.py`, `cim.py`, `project.py`, `geodatabases.py`, `stats.py`, `layers.py`, `layouts.py`) that read global config dynamically via `self._cfg(...)` and `self._arcpy()`.
- `tests/test_state_reporter.py` — Mocked `arcpy`/CIM unit tests that run without ArcGIS Pro installed.
- `examples/sample_report.txt` — Reference report output (update when report formatting changes).

## Running Tests Locally

You do **not** need ArcGIS Pro installed to run the automated test suite — any Python 3.9+ interpreter works:

```bash
python -W error::SyntaxWarning -m compileall -q arcgis_pro_state_reporter.py modules
python -m unittest discover -s tests -v
```

### Live ArcGIS Pro Verification

Because unit tests mock `arcpy` and CIM V3 objects, changes touching ArcPy APIs, CIM parsing, Network Analyst, or layouts should also be smoke-tested inside the ArcGIS Pro Python Window on a real `.aprx`:

- Confirm only the 5-step progress summary prints to the Python Window (zero leaked globals dict).
- Confirm the generated `arcgis_pro_state_report_v*.txt` has no unexpected `== Notes while inspecting ==` errors.
- Never commit generated report files (`arcgis_pro_state_report*.txt`) or local GIS artifacts (`.aprx`, `.gdb/`, `.lock`, etc.).

## Pull Requests

1. Fork or create a short-lived feature/fix branch off `main`.
2. Add or update mocked unit tests in `tests/test_state_reporter.py`.
3. Add a brief entry under `## [Unreleased]` in `CHANGELOG.md` following [Keep a Changelog](https://keepachangelog.com/).
4. Open a PR against `main` and complete the PR checklist.
