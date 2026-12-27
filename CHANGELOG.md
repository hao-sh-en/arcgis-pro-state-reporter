# Changelog

All notable changes to **ArcGIS Pro State Reporter** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.1] - 2026-12-27

### Added
- **Enterprise geodatabase source classification:** Added `_source_kind(src, conn)` in `modules/helpers.py` to classify layer and table sources as `"web"`, `"database"`, `"local"`, or `"unknown"` (recursively inspecting nested `connectionProperties` for joins, `.sde` path segments, and `SERVER=`/`INSTANCE=` connection strings). Only `"local"` sources (Windows drive paths, UNC paths, POSIX paths, and `memory\`/`in_memory\`) are counted or scanned.
- **Sensitive field redaction:** Added `HIDE_SENSITIVE_FIELDS = True`, `SENSITIVE_FIELD_SUBSTRINGS`, `SENSITIVE_FIELD_NAMES`, and `_is_sensitive_field()` to suppress PII/contact/credential field values across `stats`, `cats`, and small-table previews (printing `<hidden>` while excluding hidden columns from `SearchCursor`, and skipping previews entirely if all columns are sensitive).
- **Output text scrubbing:** Added `_scrub_text()` before report write to replace the user's home folder with `%USERPROFILE%` (matching full path segments case-insensitively with either slash), redact sensitive URL query parameters (`token`, `key`, `sig`, `signature`, `api_key`), and redact database connection string secrets (`SERVER=`, `INSTANCE=`, `USER=`, `PASSWORD=`, `ENCRYPTED_PASSWORD=`, `DB_CONNECTION_PROPERTIES=`).
- **Share-review notices:** Added `note: contains file paths, field names and data values - review before sharing` beneath the report header and `(review before sharing)` at the end of the final `Done` progress line.

### Fixed
- Prevented `GetCount` and `SearchCursor` from running on enterprise geodatabase layers, standalone tables, Network Analyst `"database"`/`"web"` sublayers, and local layers joined to enterprise tables; formatted enterprise sources safely as `src=<database>\<dataset>` with `rows=skipped (enterprise database)` without leaking server, instance, user, password, or `.sde` filenames.
- Prevented `_stats_lines` from opening an unbounded `SearchCursor` when `GetCount` fails (`full_bound is None`), printing `stats: (skipped, row count unavailable)` instead.
- Fixed Pro 3.7.3 `NetworkDataset` reporting when `arcpy.da.Describe` omits `isBuilt`, `travelModes`, or attribute `usageType`/`dataType` by adding read-only fallbacks to classic `arcpy.Describe`, `arcpy.nax.NetworkDataset`, and `arcpy.na.GetTravelModes`.
- Fixed `_active_map_names()` to handle Pro 3.7.3 `Layout` active views alongside `LayoutView`, suppressed `NaN` extents on empty 0-row feature classes, and formatted 4-digit integer `*year*` preview cells without thousands commas.

## [0.7.0] - 2026-12-18

### Added
- **Open views & camera framing:** Added `open views` line in `== Project ==` listing all open `MapView` and `LayoutView` tabs (marking the active view with `*`), plus camera `center=(X, Y)` and compact `extent=(xmin, ymin, xmax, ymax)` on active `MapView` and layout `MapFrame` elements (formatted cleanly for projected vs. geographic spatial references).
- **Layout anchor, bounding box & XML checks:** Added `anchor=<CODE>` (`BL`, `TL`, `TR`, `BR`, `CENTER`, etc.) via `getAnchor()` / CIM `anchor`, computed page bounding boxes `box=[x0..x1, y0..y1]`, and `TextElement` XML hazard flags (`[UNESCAPED-&!]` for bare `&` alongside URLs/formatting tags and `[RAW-XML?]` for literal `<LINK>` tags).
- **Memory-layer warning:** Added `[MEMORY!]` warning on layers and tables whose data source starts with `memory\` or `in_memory\`.
- **CIM V3 dashes & multi-layer symbols:** Detected `CIMGeometricEffectDashes` (`dash=[...]` / `dashed`) on stroke layers and noted multi-layer symbol stacks (`3-layer fill`, `+N symbol layer(s)`).
- **UniqueValueRenderer coded values:** Formatted `UniqueValueRenderer` classes as `<value> ("<label>"):<symbol>` when the underlying field value differs from the display label.
- **Lightweight inactive-map row counts:** Included cached `n=<total>` (and `shown=<filtered>/<total>` when a definition query is active) on local feature layers in inactive maps and hidden layers without running expensive `SearchCursor` stats.
- **Optional small-table row preview:** Added `PREVIEW_SMALL_TABLES = True` / `MAX_TABLE_PREVIEW_ROWS = 15` (and runtime `run(preview_small_tables=..., max_table_preview_rows=...)` overrides) to print compact aligned tabular previews for small standalone GDB tables.
- **Deterministic layout ordering & named graphics:** Sorted layout elements deterministically by type and top-to-bottom / left-to-right page position, and listed non-default named `GRAPHIC_ELEMENT` items under `other elements:`.

### Changed
- Standardized loud diagnostic flags to `[OFF-PAGE!]` (with `BOUNDS_TOLERANCE = 0.02`), `[MISSING!]` on missing `PictureElement` files, `[BROKEN!]` on broken layers/tables, and `selected=<N>/<total>` (or `selected=<N>`) on active selections.
- Replaced raw Python dict dumps on `[NetworkDataset]` entries with clean structured metadata (`built=yes|no`, `elevation=...`, `travel_modes=[...]` / `NONE`, `edges=... | junctions=... | costs=[...]`).
- Updated documented direct ArcGIS Pro Python Window invocation from `_ = runpy.run_path(...)` to `runpy.run_path(..., run_name="__main__").clear()` so the expression always evaluates to `None` and never echoes the returned globals dict in interactive consoles.

### Fixed
- Fixed `_elm_bbox` anchor parsing to read `el.getAnchor()` and normalize underscored ArcPy anchor names (e.g., `TOP_LEFT_CORNER`, `BOTTOM_LEFT_CORNER`) before computing page bounding boxes and `[OFF-PAGE!]` checks.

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
