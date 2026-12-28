# ArcGIS Pro State Reporter

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)
[![ArcGIS Pro 3.x](https://img.shields.io/badge/ArcGIS%20Pro-3.x-0079C1.svg)](https://www.esri.com/en-us/arcgis/products/arcgis-pro/overview)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![CI](https://github.com/hao-sh-en/arcgis-pro-state-reporter/actions/workflows/ci.yml/badge.svg)](https://github.com/hao-sh-en/arcgis-pro-state-reporter/actions/workflows/ci.yml)

A fast, zero-dependency, **strictly read-only** Python utility that exports a structured text snapshot of the currently open ArcGIS Pro project (`.aprx`).

Designed for **reproducible GIS troubleshooting, cartography & layout QA, and AI-assisted ArcGIS Pro workflows** — run one line in the ArcGIS Pro Python Window and attach the resulting `arcgis_pro_state_report_v0.7.1.txt` to share exact project state without screenshots or manual exports.

*(Affectionately known as **ArcGIS "Prostate" Reporter** — strictly non-invasive and read-only, we promise.)*

---

## Key Features

* **Zero Geodatabase or Project Writes:** Strictly read-only inspection; never modifies layers, selections, `.aprx` definitions, or geodatabase tables.
* **Project & Environment Audit:** Captures ArcGIS Pro version, license level, active view with scale/camera `center`/`extent`, all **open views** (`MapView`/`Layout` tabs with `*` marking active), connected folders, default `.gdb`, and an **unsaved `.aprx` staleness cue** (`[older than gdb/files - remember Ctrl+S]`).
* **Map & Layer Diagnostics:**
  * Visibility (`[on ]` / `[off]`), broken-source detection (`[BROKEN!]`), `memory\`/`in_memory\` layer warnings (`[MEMORY!]`), CRS mismatches (`sr=WKID 4326 (!=map)`), active selections (`selected=k/N`), Definition Queries with filtered counts (`shown=k/N`), lightweight row counts on inactive maps (`n=N`), and in-memory joins (`joined=...`).
  * **CIM Symbology & Cartography:** Explicit polygon fill vs. outline & alpha (`fill=none, outline=#000000/0.4pt`), dashed strokes (`dash=[5,3]`), multi-layer symbol notes (`3-layer fill`, `+2 symbol layers`), coded value + label pairs on `UniqueValueRenderer` (`4 ("4-port IS/US..."):...`), graduated color/symbol ramps, vector marker shape classification (`circle`, `square(4v)`, `diamond(4v)`, `poly(5v)`, `poly(6v)`, `star/poly(14v)`, `cross(12v)`), blend modes (`blend=Multiply`), Maplex obstacle weights (`obs_weight=1000`), and active label expressions + font/halo/placement flags.
  * **Single-Pass Data Verification:** Computes `sum`, `min..max`, `nulls=N`, and categorical value counts (`cats`) on visible/selected local layers without letting stray selections mask full-layer totals.
  * **Remote Service & Enterprise Geodatabase Safety:** Never calls `GetCount` or `SearchCursor` on remote web layers, enterprise geodatabases (`.sde`, `SDE` connections, connection strings, or local layers joined to enterprise tables), or unknown sources, and skips cursor scans whenever `GetCount` fails. Runs metadata-only `ListFields` strictly on top-level `FeatureServer` layers and redacts enterprise connection details as `<database>\...`.
  * **Privacy-Minded Redaction:** Hides obvious PII/credential-like field values (`HIDE_SENSITIVE_FIELDS = True`) from `stats`, `cats`, and small-table previews without requesting hidden columns in `SearchCursor`, and scrubs the user's home folder (`%USERPROFILE%`), URL query parameters ending in `token`, `key`, `sig`, `signature`, `secret`, or `password`, database connection secrets, and `.sde` filenames before writing.
  * **Network Analyst Awareness:** Discovers `FeatureDataset` containers, clean `NetworkDataset` summaries (`built=yes|no`, `elevation=...`, `travel_modes=[...]`, `edges`/`junctions`/`costs`), and `isNetworkAnalystLayer` solvers with sublayer counts.
* **Layout & Print QA:** Deterministically sorted layout elements with page size, map frame scales/camera `center`/`extent`/extent indicators, element anchor codes (`anchor=BL`/`TL`/`CENTER`) and page bounding boxes (`box=[x0..x1, y0..y1]`), `[OFF-PAGE!]` checks, `TEXT_ELEMENT` typography + `[OVERFLOW!]` + `[UNESCAPED-&!]` / `[RAW-XML?]` checks, named `GRAPHIC_ELEMENT` listing, and `PICTURE_ELEMENT` native pixel dimensions, effective DPI, `[MISSING!]`, and `[DISTORTED]` aspect-ratio flags (via stdlib `struct` — no Pillow required).
* **Compact Geodatabase Inventory:** Uses cached `arcpy.da.Describe` with automatic exact and superset-delta schema deduplication (`(same as BaseFC +2: ...)`) plus optional compact row previews for small standalone GDB tables (`preview_small_tables=True`, default max 15 rows).
* **Clean Terminal Output:** Prints only concise 5-step progress to the ArcGIS Pro Python Window and writes the full report directly alongside the active `.aprx`.

---

## Quick Start

### Option 1: Direct Execution in ArcGIS Pro (Recommended — Zero Install)

1. Clone or download this repository anywhere on your machine (for example, `C:\Users\<you>\repos\arcgis-pro-state-reporter`).
2. Open your `.aprx` in ArcGIS Pro and open the **Python Window** (**Analysis** tab → **Python** → **Python Window**).
3. Run:

```python
import runpy; runpy.run_path(r"C:\path\to\arcgis-pro-state-reporter\arcgis_pro_state_reporter.py", run_name="__main__").clear()
```

*(Using `runpy.run_path(...).clear()` sets `__file__` automatically so `arcgis_pro_state_reporter.py` locates its sibling `modules/` package from any working directory without installing, while `.clear()` returns `None` and frees the temporary globals dict so the ArcGIS Pro Python Window never echoes it to the console. If you installed via `pip install -e .` or added the repo folder to `sys.path`, `exec(open(..., encoding="utf-8").read())` also works.)*

The Python Window displays a 5-step progress summary and writes `arcgis_pro_state_report_v0.7.1.txt` in the same folder as your open `.aprx`.

> **Before you share a report:** Although the reporter hides sensitive fields by default and scrubs your home folder, URL tokens, and enterprise database connection strings, **reports are not anonymous or automatically safe to share**. Sensitive values can still appear in definition queries, renderer class values, label expressions, layout text, file names, and neutrally named columns (such as `Name`). Always review the `.txt` file before posting it publicly or sending it to an external tool.

### Option 2: Install into a Cloned ArcGIS Pro Conda Environment

```bash
pip install -e .
```

Then inside the ArcGIS Pro Python Window:

```python
import arcgis_pro_state_reporter
arcgis_pro_state_reporter.run()
# Or with optional per-run overrides:
# arcgis_pro_state_reporter.run(skip_stat_prefixes=("jurisdict_",), preview_small_tables=True, max_table_preview_rows=15)
```

---

## Configuration

All tunable constants sit at the top of `arcgis_pro_state_reporter.py`:

| Setting | Default | Purpose |
| :--- | :--- | :--- |
| `REPORT_FILENAME` | `f"arcgis_pro_state_report_v{__version__}.txt"` | Output filename written beside the active `.aprx`. |
| `INCLUDE_CIM_DETAILS` | `True` | Inspect CIM renderers, marker shapes, blend modes, Maplex weights, label fonts, and layout metadata. |
| `INCLUDE_LAYER_STATS` | `True` | Run single-pass numeric + categorical stats on visible/selected local layers. |
| `STATS_ACTIVE_MAP_ONLY` | `True` | When multiple maps exist, skip `stats`/`cats` on inactive backup maps. |
| `MAX_STATS_ROWS` | `25000` | Row ceiling above which `SearchCursor` stats are skipped for speed. |
| `MAX_STATS_FIELDS` | `16` | Max numeric fields summarized per layer (`None` = all). |
| `MAX_TEXT_STATS_FIELDS` | `8` | Max string fields summarized per layer (`None` = all). |
| `SKIP_STAT_FIELD_PREFIXES` | `()` | Optional tuple of field-name prefixes to skip in numeric stats (e.g., `("jurisdict_",)`). |
| `SKIP_STAT_FIELD_SUFFIXES` | `("_id", "_oid", "_fid", "_cd", "_code", "_fips", "_key")` | Universal numeric ID/code suffixes skipped in `stats`. |
| `SKIP_TEXT_STAT_FIELD_SUFFIXES` | `("_url", "_web", "_website", "_phone", "_email", "_address", "_directions")` | Universal contact/URL/free-text suffixes skipped in `cats`. |
| `HIDE_SENSITIVE_FIELDS` | `True` | Hide PII/credential-like field values in `stats`, `cats`, and table previews (set `False` to opt out). |
| `SENSITIVE_FIELD_SUBSTRINGS` | `("phone", "email", "addr", "ownername", "firstname", "lastname", "fullname", "contactname", "password")` | Normalized field-name substrings treated as sensitive. |
| `SENSITIVE_FIELD_NAMES` | `("owner", "contact", "fax", "ssn", "dob", "birthdate", "dateofbirth")` | Normalized exact field names treated as sensitive. |
| `INCLUDE_VIEW_EXTENT` | `True` | Include compact camera `extent=(xmin, ymin, xmax, ymax)` on active MapView and layout MapFrames. |
| `PREVIEW_SMALL_TABLES` | `True` | Print compact aligned row previews for small standalone GDB tables. |
| `MAX_TABLE_PREVIEW_ROWS` | `15` | Row ceiling for standalone GDB table row previews. |
| `BOUNDS_TOLERANCE` | `0.02` | Page-unit tolerance before flagging `[OFF-PAGE!]` on layout elements. |
| `DEDUPLICATE_SCHEMAS` | `True` | Collapse repeated or minor-superset GDB schemas into concise references. |
| `ASPECT_TOLERANCE` | `0.02` | Maximum aspect-ratio divergence (2%) before flagging `[DISTORTED]` on layout pictures. |

---

## Sample Output

See [`examples/sample_report.txt`](examples/sample_report.txt) for a full report example. A brief excerpt:

```text
##### ArcGIS Pro State Report (v0.7.1) #####
note: contains file paths, field names and data values - review before sharing
== Project ==
aprx          %USERPROFILE%\Documents\ArcGIS\Projects\WA-EV-Charging-Expansion-2030\WA-EV-Charging-Expansion-2030.aprx
aprx saved    2026-12-18 22:37
project dir   %USERPROFILE%\Documents\ArcGIS\Projects\WA-EV-Charging-Expansion-2030
default gdb   <project>\WA-EV-Charging-Expansion-2030.gdb
active map    Map_Executive_2030
active view   Layout -> WA_EV_Expansion_2030_11x17
open views    MapView(Map_Executive_2030, 1:2,250,000, center=(1563975, 718736)), Layout(WA_EV_Expansion_2030_11x17)*

== Map: Map_Executive_2030  (sr: NAD_1983_HARN_StatePlane_Washington_South_FIPS_4602_Feet, WKID 2927) ==
  label_engine=Maplex
  [on ] P2_Upgrades_Q3 (feature)
        src=<project>\WA-EV-Charging-Expansion-2030.gdb\P2_Upgrades_Q3 | renderer=UniqueValueRenderer fields=Upgrade_Ports classes=4 (styles=[4 ("+4 ports (4→8)"):square(4v) #D95F02/6.3pt, 5 ("+5 ports (3→8)"):poly(5v) #E27E02/7.9pt, 6 ("+6 ports (2→8)"):poly(6v) #EB9B03/7.7pt, 7 ("+7 ports (1→8)"):star/poly(14v) #F2B705/9.9pt], outline=#3B2200/0.7pt) | obs_weight=1000
        stats (n=52): NonTesla_Ports[sum=160, 1..4]; Max_AADT_1p5Mi[sum=4,748,000, 29,000..252,000, nulls=2]; Upgrade_Ports[sum=256, 4..7]
        cats (n=52, 0 nulls): Station_Name[52 unique]; City[38 unique]; Match_Type[2 vals: Within 1.5 mi=50, Closest Fallback=2]
  [on ] P3_Counties_L2 (feature)
        src=<project>\WA-EV-Charging-Expansion-2030.gdb\P3_Counties_L2 | renderer=GraduatedColorsRenderer field=Pct_Uns_MF5R method=ManualInterval classes=5 breaks=[65, 75, 85, 95, 100] (colors=[#F3F7FB, #DCE7F2, #BACFE3, #8FAFD0, #6489B0], outline=#FFFFFF/0.5pt) | labels=on [Arcade: var nm = $feature.County; ... | Segoe UI 7.5pt semibold #1E293B, halo=#FFFFFF@92%/1.4pt | never_remove, outside_ok, callout]
  [on ] Regional_Parcels_SDE (feature)
        src=<database>\GISDB.sde.Parcels | sr=WKID 4326 (!=map) | rows=skipped (enterprise database) | renderer=SimpleRenderer [fill=none, outline=#64748B/0.4pt]
  [on ] P1_Site_Candidates_Joined (feature)
        src=<project>\WA-EV-Charging-Expansion-2030.gdb\P1_New_Stations_V2 | rows=skipped (joined to enterprise database) | joined=GISDB.sde.Utility_Capacity | renderer=SimpleRenderer [shape=diamond(4v), size=8.6pt, fill=#38C9B5, outline=#0F2F2B/0.85pt]

== Layouts (1) ==
  WA_EV_Expansion_2030_11x17  (17.0 x 11.0 INCH)
    frame 'Z2_Main_Map_Frame' -> map 'Map_Executive_2030'  scale 1:2,250,000  center=(1563975, 718736)  extent=(556162, 34361, 2571787, 1403111)  pos=(0.35, 2.3) size=10.75x7.3 anchor=BL box=[0.35..11.1, 2.3..9.6]
    picture 'Z4_Integrated_Budget_Legend'  pos=(11.35, 3.9) size=5.3x6.75 anchor=BL box=[11.35..16.65, 3.9..10.65]  1590x2025px (300 dpi)  src=<project>\exports\legend_executive_2030.png
    text 'Z1_Title_Text'  pos=(0.57, 10.58) size=10.35x0.36 anchor=TL box=[0.57..10.92, 10.22..10.58]  font=Segoe UI 17.5pt bold #0F172A: "2030 Washington EV Charging Network Expansion: +915 New Public Ports (+10%)"
    other elements: GRAPHIC_ELEMENT=9 (named: Z1_Header_Accent, Z1_Header_Card, Z3_Accent_P1, Z5_Caveats_Card)
```

---

## Versioning & Releases

This repository follows [Semantic Versioning](https://semver.org/) and [Keep a Changelog](https://keepachangelog.com/):

* The Python module filename (`arcgis_pro_state_reporter.py`) **never** contains a version number so paths, imports, and Git diffs stay stable.
* `__version__` in `arcgis_pro_state_reporter.py` is the single source of truth (dynamically read by `pyproject.toml`).
* Releases are tracked in [`CHANGELOG.md`](CHANGELOG.md) and tagged in Git as `vX.Y.Z` (e.g., `v0.7.1`).

---

## Running Tests

The unit test suite mocks `arcpy` and ArcGIS CIM objects so it runs in standard Python 3.9+ without needing ArcGIS Pro installed:

```bash
python -m unittest discover -s tests -v
```

---

## Requirements

* **Runtime:** ArcGIS Pro 3.x (tested on 3.7.3) with its built-in Python 3 environment (`arcpy` + Python standard library only).
* **Development / Tests:** Python 3.9+ standard library (zero third-party packages).

---

## License

Released under the [MIT License](LICENSE).
