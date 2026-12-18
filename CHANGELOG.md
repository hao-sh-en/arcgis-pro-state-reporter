# Changelog

All notable changes to **ArcGIS Pro State Reporter** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- Updated documented direct ArcGIS Pro Python Window invocation from `_ = runpy.run_path(...)` to `runpy.run_path(..., run_name="__main__").clear()` so the expression always evaluates to `None` and never echoes the returned globals dict in interactive consoles.

## [0.6.1] - 2026-12-14

### Added
- Universal numeric noise-field suffix filtering (`SKIP_STAT_FIELD_SUFFIXES = ("_id", "_oid", "_fid", "_cd", "_code", "_fips", "_key")`) to exclude non-additive ID and admin code columns from layer `stats`.
- Universal text/categorical noise-field suffix filtering (`SKIP_TEXT_STAT_FIELD_SUFFIXES = ("_url", "_web", "_website", "_phone", "_email", "_address", "_directions")`) to exclude suffixed contact/URL/free-text columns from `cats`.
- Optional runtime override arguments on `run()` and `ArcGISProStateReporter()` (`skip_stat_prefixes`, `skip_stat_suffixes`, `skip_text_stat_suffixes`) for per-run filtering without editing installed files.

### Changed
- Refactored internal inspection operations out of `arcgis_pro_state_reporter.py` into individual modules under `modules/` (`helpers`, `cim`, `project`, `geodatabases`, `stats`, `layers`, `layouts`), keeping `arcgis_pro_state_reporter.py` as the entrypoint and single global configuration reference.
- Updated direct zero-install ArcGIS Pro Python Window invocation to `import runpy; _ = runpy.run_path(..., run_name="__main__")` so sibling `modules/` resolve cleanly from any working directory without echoing the returned globals dict to the console, and automatically reload sibling `modules.*` on `__main__` re-runs in persistent ArcGIS Pro sessions.

### Fixed
- Fixed Python 3.13 `SyntaxWarning` for the raw Windows path in the module docstring.
- Handled `RuntimeError` during optional `arcpy` import (e.g., unlicensed/headless `arcgispro-py3` environments) and stubbed `arcpy` in unit tests for fast, license-independent local test runs.

## [0.6.0] - 2026-12-13

### Added
- Exposed CIM `blendingMode` on top-level `web` and `basemap` layers (e.g., `blend=Multiply`).
- Maplex obstacle weight reporting (`obs_weight=N`) for layers with positive `featureWeight` and placement flags (`never_remove`, `outside_ok`, `callout`) on labeled layers.
- Vector marker shape classification (`circle`, `triangle(3v)`, `square(4v)`, `diamond(4v)`, `poly(5v)`, `poly(6v)`, `star/poly(14v)`, `cross(12v)`) in point renderer summaries.
- `PICTURE_ELEMENT` pixel dimension, effective DPI, `[MISSING FILE]`, and `[DISTORTED]` (>2% aspect divergence) audit using Python's stdlib `struct` (PNG, JPEG, GIF, BMP).
- `[OVERFLOW!]` detection on truncated layout `TEXT_ELEMENT` boxes.
- Network Analyst support: `FeatureDataset` & `NetworkDataset` discovery in `== Geodatabases ==` and `isNetworkAnalystLayer` solver/sublayer inspection in maps.
- `STATS_ACTIVE_MAP_ONLY = True` flag to skip heavy `stats`/`cats` scans on inactive backup maps while preserving layout-referenced maps in `LayoutView`.
- Packaged repository structure (`arcgis_pro_state_reporter.py`, `pyproject.toml`, `CHANGELOG.md`, `tests/`, GitHub Actions CI).

### Fixed
- Eliminated `listCharts` `AttributeError` and remote `ListFields` `ERROR 999999` noise on `MapServer`/tiled services and child sublayers (`\` in `longName`).
- Eliminated false `halo=1pt` reporting on layout text boxes whose `haloSymbol` is `None` or disabled.

## [0.5.0] - 2026-12-06

### Added
- Explicit polygon fill vs. outline & alpha (`@XX%`) reporting in CIM renderer summaries.
- Individual `PICTURE_ELEMENT` geometry and source path reporting in `== Layouts ==`.
- Layout `TEXT_ELEMENT` font/weight/color extraction (inline tags + CIM `textSymbol`) and map label font/halo audit.
- Layout `[OUT-OF-BOUNDS]` page margin validation and `MAPFRAME_ELEMENT` CIM `extentIndicators`.
- Unsaved `.aprx` staleness cue (`aprx saved` + `[older than gdb/files - remember Ctrl+S]`).
- Expanded numeric noise-field filtering and bumped `MAX_STATS_FIELDS` to `16`.

### Changed
- Switched terminal output to concise 5-step progress logging; full report written exclusively to a versioned `.txt` file beside the `.aprx`.
- Removed Windows clipboard writing.

## [0.4.0] - 2026-12-06

### Added
- `sel=k/N` selection reporting without masking full-layer totals during single-row spot-checks.
- Single-pass categorical/text cardinality (`cats`) alongside numeric stats.
- Metadata-only `arcpy.ListFields()` reporting for visible remote `FeatureServer` layers (zero row scans).
- Expanded cartography and layout audit (`label_engine=Maplex`, active label expressions, CIM renderer colors/sizes, layout frame geometry, legend columns/items, text snippets, chart frames).

## [0.3.0] - 2026-12-05

### Added
- Compact numeric field stats (`sum`, `min..max`, `nulls=N`) on visible/selected local layers.
- Attached chart reporting via `listCharts()` with CIM fallback on layers and standalone tables.
- Geodatabase schema deduplication (exact matches and superset deltas).

## [0.2.0] - 2026-12-03

### Added
- Active view resolution (`MapView -> <name> scale 1:X`, `LayoutView -> <name>`).
- Active selection counts, filtered Definition Query row counts (`shown=N`), layer CRS mismatch flags (`!=map`), and in-memory join detection.
- Standalone table row/schema reporting, connected project folders/databases, cached `arcpy.da.Describe`/`GetCount`, and boilerplate project file filtering.

## [0.1.0] - 2026-12-03

### Added
- Initial universal, read-only ArcGIS Pro state exporter anchored dynamically to the active `.aprx` folder.
