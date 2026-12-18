# Workspace Rules: ArcGIS Pro State Reporter

This repository provides a fast, zero-dependency, **strictly read-only** Python utility that exports a structured text state snapshot of an open ArcGIS Pro (`.aprx`) project.

## Non-Negotiable Invariants

1. **Strictly read-only:** Never modify `.aprx` definitions, maps, layers, active selections, CIM objects, layouts, or geodatabase tables.
2. **Zero third-party runtime dependencies:** Use only `arcpy` and the Python 3.9+ standard library. Keep `arcpy` optional at import time (`try: import arcpy except (ImportError, RuntimeError): arcpy = None`) so the module can be imported and tested without ArcGIS Pro installed or licensed.
3. **Remote service safety:** Never call `arcpy.management.GetCount` or `arcpy.da.SearchCursor` on remote web/service layers. Only run metadata-only `arcpy.ListFields` on top-level `FeatureServer` layers (skip `MapServer`/tiled services and child sublayers containing `\` in `longName`).
4. **Defensive ArcGIS / CIM access:** ArcGIS Pro versions, layer types, and CIM objects vary widely. Guard attribute and CIM lookups defensively so partial inspection failures degrade gracefully instead of aborting the report.
5. **Dual entry-point compatibility:** Preserve both execution modes documented in `README.md`:
   * Direct execution in the ArcGIS Pro Python Window: `import runpy; runpy.run_path(r"...\arcgis_pro_state_reporter.py", run_name="__main__").clear()` (call `.clear()` so the expression evaluates to `None` and interactive consoles never echo the returned globals dict; keep `exec(open(...).read())` working when installed or on `sys.path`)
   * Module import: `import arcgis_pro_state_reporter; arcgis_pro_state_reporter.run()`
6. **Clean terminal output:** Keep stdout limited to concise 5-step progress logging; write the full report exclusively to `REPORT_FILENAME` beside the active `.aprx`.

## Module, Packaging & Versioning

* Never embed a version number in `arcgis_pro_state_reporter.py` (keep paths, imports, and git diffs stable).
* Keep `arcgis_pro_state_reporter.py` as the entrypoint and single global configuration reference; keep operational logic split cleanly across `modules/` (`helpers`, `cim`, `project`, `geodatabases`, `stats`, `layers`, `layouts`) and read globals dynamically via `_cfg(...)` / `_arcpy()` rather than copying constants at import time.
* `__version__` in `arcgis_pro_state_reporter.py` is the single source of truth and is dynamically read by `pyproject.toml`.
* If refactoring changes module layout or entry points, update `pyproject.toml`, `README.md`, `tests/`, and `.github/workflows/ci.yml` together.
* Keep `CHANGELOG.md` updated under `## [Unreleased]` (Keep a Changelog + Semantic Versioning). If report output formatting changes, update `examples/sample_report.txt` accordingly.
* Never commit generated `arcgis_pro_state_report*.txt` files or local ArcGIS Pro artifacts (`.aprx`, `.gdb/`, `.lock`, etc.).

## Testing & Verification

Run the same checks enforced by `.github/workflows/ci.yml` after every code change.

On this Windows machine, `python` on `PATH` may resolve to Python 3.8; use ArcGIS Pro's Python 3.13 interpreter (or another Python 3.9+ interpreter):

```powershell
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" -m compileall -q arcgis_pro_state_reporter.py modules
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" -m unittest discover -s tests -v
```

* Add or update mocked `arcpy`/CIM unit tests in `tests/test_state_reporter.py` for every bug fix, refactor, or new inspection feature.
* Because unit tests mock `arcpy`, remind the user to run a live smoke test inside the ArcGIS Pro Python Window on a real `.aprx` before merging major CIM/layout changes or tagging a release.
