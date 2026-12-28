# -*- coding: utf-8 -*-
r"""
arcgis_pro_state_reporter.py
============================
Export a fast, universal, read-only state snapshot of the currently open
ArcGIS Pro project (.aprx) to ``arcgis_pro_state_report_v<version>.txt`` in the
same folder as the ``.aprx``, printing only concise probing progress to the
ArcGIS Pro Python window.

This file is the entrypoint and global configuration reference; operational
logic lives in individual modules under ``modules/``.

Run from the ArcGIS Pro Python window (Analysis > Python > Python Window):
    import runpy; runpy.run_path(r"C:\path\to\arcgis-pro-state-reporter\arcgis_pro_state_reporter.py", run_name="__main__").clear()

Or import as a module (after ``pip install -e .`` or adding the repo to ``sys.path``):
    import arcgis_pro_state_reporter
    arcgis_pro_state_reporter.run()
"""

import importlib
import os
import re
import sys
import time

__version__ = "0.7.1"

_ARCPY_IMPORT_ERROR = None
try:
    import arcpy
except (ImportError, RuntimeError) as _exc:
    arcpy = None
    _ARCPY_IMPORT_ERROR = _exc


# =============================================================================
# Configuration (Global Variable Reference)
# =============================================================================
REPORT_FILENAME = f"arcgis_pro_state_report_v{__version__}.txt"
EXTENT_DECIMALS = 2
INCLUDE_CIM_DETAILS = True      # Fill/outline/alpha/shapes, blend modes, Maplex, layout QA
INCLUDE_LAYER_STATS = True      # Single-pass numeric + categorical stats on visible/selected layers
STATS_ACTIVE_MAP_ONLY = True    # When multiple maps exist, skip stats/cats on inactive maps
MAX_STATS_ROWS = 25000          # Skip SearchCursor stats on tables larger than this
MAX_STATS_FIELDS = 16           # Max numeric fields summarized per layer (None = all)
MAX_TEXT_STATS_FIELDS = 8       # Max string fields summarized per layer (None = all)
MAX_CAT_VALUES_SHOWN = 6        # Print value counts when unique values <= this threshold
MAX_CAT_LABEL_LEN = 24          # Truncate long category strings in value counts
MIN_SELECTION_STATS_ROWS = 2    # Also print selection-only stats when sel >= this (None = off)
STATS_PER_LINE = 3              # Wrap layer stats cleanly across indented lines
MAX_FIELDS_SHOWN = 60           # Truncate very wide tables cleanly (None = all)
MAX_BREAKS_SHOWN = 8            # Max class-break upper bounds shown per renderer
MAX_TEXT_SNIPPET = 180          # Max characters shown per layout text element
MAX_LABEL_EXPR_LEN = 140        # Max characters shown per layer label expression
STALE_APRX_SECONDS = 60         # Flag .aprx if gdb/project files are newer by > this many seconds
BOUNDS_TOLERANCE = 0.02         # Page-unit tolerance before flagging [OFF-PAGE!]
ASPECT_TOLERANCE = 0.02         # 2% aspect-ratio divergence triggers [DISTORTED] on pictures
INCLUDE_VIEW_EXTENT = True      # Include compact camera extent=(xmin, ymin, xmax, ymax) on views/frames
PREVIEW_SMALL_TABLES = True     # Print compact row previews for small standalone GDB tables
MAX_TABLE_PREVIEW_ROWS = 15     # Max rows for standalone GDB table preview
MAX_TABLE_PREVIEW_COLS = 12     # Max user columns shown in table preview
MAX_TABLE_PREVIEW_CELL_LEN = 32 # Max characters per preview cell
MAX_NAMED_GRAPHICS_SHOWN = 12   # Max non-default named GRAPHIC_ELEMENT items shown per layout
DEDUPLICATE_SCHEMAS = True      # Deduplicate identical/superset GDB field lists
SCHEMA_DEDUP_MIN_FIELDS = 4     # Min fields required to deduplicate exact matches
SCHEMA_SUPERSET_MIN_BASE = 8    # Min base fields required for "+N added" delta view
SCHEMA_SUPERSET_MAX_ADDED = 6   # Max extra fields for "+N added" delta view
IGNORE_PROJECT_ENTRIES = {
    ".backups",
    "gpmessages",
    "importlog",
    "index",
    ".pyhistory",
}

_NUMERIC_FIELD_TYPES = {"SmallInteger", "Integer", "BigInteger", "Single", "Double"}
SKIP_STAT_FIELD_PREFIXES = ()   # Optional prefixes to skip in numeric stats (e.g., ("jurisdict_",))
SKIP_STAT_FIELD_SUFFIXES = (    # Universal numeric ID/code suffixes to skip in stats
    "_id",
    "_oid",
    "_fid",
    "_cd",
    "_code",
    "_fips",
    "_key",
)
_SKIP_STAT_FIELD_NAMES = {
    "objectid",
    "objectid_1",
    "fid",
    "orig_fid",
    "target_fid",
    "join_fid",
    "in_fid",
    "near_fid",
    "src_oid",
    "feat_seq",
    "edit_status",
    "shape_length",
    "shape_area",
    "shape_leng",
    "shape__length",
    "shape__area",
    "id",
    "zip",
    "zipcode",
    "zip_code",
    "postal_code",
    "latitude",
    "longitude",
    "lat",
    "lon",
    "lng",
    "x",
    "y",
    "point_x",
    "point_y",
    "reportingyear",
    "reporting_year",
}
_SKIP_TEXT_STAT_FIELD_NAMES = {
    "globalid",
    "guid",
    "url",
    "website",
    "web",
    "phone",
    "email",
    "street_address",
    "address",
    "directions",
    "location",
    "notes",
    "description",
    "comments",
}
SKIP_TEXT_STAT_FIELD_SUFFIXES = (   # Universal free-text/contact suffixes to skip in cats
    "_url",
    "_web",
    "_website",
    "_phone",
    "_email",
    "_address",
    "_directions",
)
HIDE_SENSITIVE_FIELDS = True        # Hide PII/credential-like field values in stats, cats & table previews
SENSITIVE_FIELD_SUBSTRINGS = (
    "phone", "email", "addr", "ownername", "firstname",
    "lastname", "fullname", "contactname", "password",
)
SENSITIVE_FIELD_NAMES = ("owner", "contact", "fax", "ssn", "dob", "birthdate", "dateofbirth")

_ARC_FMT_TAG_RE = re.compile(
    r"</?(?:FNT|CLR|BOL|ITA|UND|ACP|SCP|SUB|SUP|LIN|CHR|WRD|PART)\b[^>]*>",
    re.IGNORECASE,
)
_FNT_TAG_RE = re.compile(r"<FNT\b([^>]*)>", re.IGNORECASE)
_CLR_TAG_RE = re.compile(r"<CLR\b([^>]*)>", re.IGNORECASE)
_BOL_TAG_RE = re.compile(r"<BOL\b[^>]*>", re.IGNORECASE)
_ITA_TAG_RE = re.compile(r"<ITA\b[^>]*>", re.IGNORECASE)
_XML_ATTR_RE = re.compile(r"""(\w+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")

_UNIT_TO_INCHES = {
    "INCH": 1.0,
    "INCHES": 1.0,
    "CENTIMETER": 1.0 / 2.54,
    "CENTIMETERS": 1.0 / 2.54,
    "MILLIMETER": 1.0 / 25.4,
    "MILLIMETERS": 1.0 / 25.4,
    "POINT": 1.0 / 72.0,
    "POINTS": 1.0 / 72.0,
}


# =============================================================================
# Load Modular Operations from Sibling modules/ Package
# =============================================================================
_THIS_FILE = globals().get("__file__")
if _THIS_FILE:
    _BASE_DIR = os.path.dirname(os.path.abspath(_THIS_FILE))
    _SIBLING_MODULES_DIR = os.path.join(_BASE_DIR, "modules")
    if os.path.isdir(_SIBLING_MODULES_DIR):
        if _BASE_DIR not in sys.path:
            sys.path.insert(0, _BASE_DIR)
        if __name__ == "__main__":
            _mods_prefix = os.path.normcase(os.path.abspath(_SIBLING_MODULES_DIR))
            for _mod_name in list(sys.modules):
                if _mod_name == "modules" or _mod_name.startswith("modules."):
                    _mod_obj = sys.modules.get(_mod_name)
                    _mod_file = getattr(_mod_obj, "__file__", None) or ""
                    _mod_paths = list(getattr(_mod_obj, "__path__", []) or [])
                    _targets = ([_mod_file] if _mod_file else []) + _mod_paths
                    if not _targets or any(
                        os.path.normcase(os.path.abspath(p)) == _mods_prefix
                        or os.path.normcase(os.path.abspath(p)).startswith(_mods_prefix + os.sep)
                        for p in _targets
                    ):
                        sys.modules.pop(_mod_name, None)
            importlib.invalidate_caches()

try:
    from modules import (
        CIMMixin,
        GeodatabasesMixin,
        HelpersMixin,
        LayersMixin,
        LayoutsMixin,
        ProjectMixin,
        StatsMixin,
    )
except ImportError as _exc:
    raise ImportError(
        "Could not import the 'modules' package for arcgis_pro_state_reporter. "
        "Run via `import runpy; runpy.run_path(r'...\\arcgis_pro_state_reporter.py', run_name='__main__').clear()`, "
        "add the repository folder to sys.path, or install with `pip install -e .`."
    ) from _exc


# =============================================================================
# State Exporter
# =============================================================================
class ArcGISProStateReporter(
    HelpersMixin,
    CIMMixin,
    ProjectMixin,
    GeodatabasesMixin,
    StatsMixin,
    LayersMixin,
    LayoutsMixin,
):
    """Collects and writes a read-only state snapshot of the current .aprx."""

    _GLOBAL_REF = globals()

    @staticmethod
    def _normalize_str_tuple(val):
        if val is None:
            return None
        if isinstance(val, str):
            return (val.lower(),)
        return tuple(str(x).lower() for x in val)

    def __init__(
        self,
        skip_stat_prefixes=None,
        skip_stat_suffixes=None,
        skip_text_stat_suffixes=None,
        preview_small_tables=None,
        max_table_preview_rows=None,
    ):
        self.lines = []
        self.notes = []
        self.aprx = None
        self.project_dir = ""
        self._desc_cache = {}
        self._count_cache = {}
        self._stats_cache = {}
        self._aprx_stale = False
        self._skip_stat_prefixes = self._normalize_str_tuple(skip_stat_prefixes)
        self._skip_stat_suffixes = self._normalize_str_tuple(skip_stat_suffixes)
        self._skip_text_stat_suffixes = self._normalize_str_tuple(skip_text_stat_suffixes)
        self._preview_small_tables = preview_small_tables
        self._max_table_preview_rows = max_table_preview_rows

    # ---- orchestrator -------------------------------------------------------
    def run(self):
        t0 = time.perf_counter()
        if self._arcpy() is None:
            detail = f" ({_ARCPY_IMPORT_ERROR})" if _ARCPY_IMPORT_ERROR else ""
            raise SystemExit(
                f"arcpy not available{detail} - run this inside ArcGIS Pro's Python window."
            )

        version = self._cfg("__version__")
        report_filename = self._cfg("REPORT_FILENAME")

        self._progress(f"[ArcGIS Pro State Reporter v{version}] Starting probe...")
        self.resolve_project()
        report_path = os.path.join(self.project_dir, report_filename)

        self.out(f"##### ArcGIS Pro State Report (v{version}) #####")
        self.out("note: contains file paths, field names and data values - review before sharing")

        ver_str, lic_str = self.report_environment()
        self._progress(f"  1/5 Environment: ArcGIS Pro {ver_str} ({lic_str})")

        aprx_name, active_view = self.report_project_header()
        stale_note = " [UNSAVED CHANGES?]" if self._aprx_stale else ""
        self._progress(f"  2/5 Project: {aprx_name}{stale_note} | {active_view}")

        n_maps, n_lyrs, n_tbls, n_lyts = self.report_maps_and_layouts()
        self._progress(
            f"  3/5 Maps & Layouts: {n_maps} map(s), {n_lyrs} layer(s), "
            f"{n_tbls} table(s), {n_lyts} layout(s)"
        )

        n_gdbs, n_ds = self.report_gdbs()
        self._progress(f"  4/5 Geodatabases: {n_gdbs} gdb(s), {n_ds} dataset(s)")

        n_files = self.report_files()
        self._progress(f"  5/5 Project folder: {n_files} user item(s)")

        if self.notes:
            self.out("== Notes while inspecting (non-fatal) ==")
            for n in self.notes:
                self.out("  " + n)

        self.out("##### end of report #####")
        text = self._scrub_text("\n".join(self.lines) + "\n")

        try:
            with open(report_path, "w", encoding="utf-8") as f:
                f.write(text)
            elapsed = time.perf_counter() - t0
            size_str = self._fmt_size(len(text.encode("utf-8")))
            self._progress(
                f"[ArcGIS Pro State Reporter v{version}] Done ({elapsed:.2f}s, {size_str}) "
                f"-> {report_path} (review before sharing)"
            )
            if self.notes:
                self._progress(
                    f"  Warning: {len(self.notes)} non-fatal inspection note(s) logged in report."
                )
        except OSError as exc:
            self._progress(
                f"[ArcGIS Pro State Reporter v{version}] ERROR: Could not write {report_path}: {exc}"
            )


ArcGISProStateExporter = ArcGISProStateReporter  # Backwards-compatible alias


def run(
    skip_stat_prefixes=None,
    skip_stat_suffixes=None,
    skip_text_stat_suffixes=None,
    preview_small_tables=None,
    max_table_preview_rows=None,
):
    """Run the state reporter against the currently open ArcGIS Pro project."""
    return ArcGISProStateReporter(
        skip_stat_prefixes=skip_stat_prefixes,
        skip_stat_suffixes=skip_stat_suffixes,
        skip_text_stat_suffixes=skip_text_stat_suffixes,
        preview_small_tables=preview_small_tables,
        max_table_preview_rows=max_table_preview_rows,
    ).run()


def main():
    run()


if __name__ == "__main__":
    main()
