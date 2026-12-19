## Summary
<!-- Briefly describe what this PR changes and why. -->

## Type of Change
- [ ] Bug fix (non-breaking change that fixes an issue)
- [ ] Feature / diagnostic enhancement
- [ ] Refactor / cleanup
- [ ] Documentation / CI / repo tooling

## Safety & Invariants Checklist
- [ ] **Strictly read-only:** Never modifies `.aprx` definitions, maps, layers, active selections, CIM objects, layouts, or geodatabase tables.
- [ ] **Zero third-party dependencies:** Uses only `arcpy` (optional at import time) and the Python 3.9+ standard library.
- [ ] **Remote service safety:** Never runs `GetCount` or `SearchCursor` on remote web/service layers.
- [ ] **Defensive ArcPy / CIM access:** Optional attributes and CIM lookups fail gracefully without aborting the report.
- [ ] **Clean terminal output:** Stdout remains limited to the 5-step progress summary.

## Verification
- [ ] Byte-compilation passed: `python -W error::SyntaxWarning -m compileall -q arcgis_pro_state_reporter.py modules`
- [ ] Unit tests added/updated and passing: `python -m unittest discover -s tests -v`
- [ ] Live smoke test run inside ArcGIS Pro Python Window on a real `.aprx` *(required for ArcPy/CIM/layout changes)*
- [ ] Updated `CHANGELOG.md` under `## [Unreleased]` *(and `examples/sample_report.txt` if output format changed)*
