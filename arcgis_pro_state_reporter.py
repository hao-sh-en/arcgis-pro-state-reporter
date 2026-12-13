# -*- coding: utf-8 -*-
"""
arcgis_pro_state_reporter.py
============================
Export a fast, universal, read-only state snapshot of the currently open
ArcGIS Pro project (.aprx) to ``arcgis_pro_state_report_v<version>.txt`` in the
same folder as the ``.aprx``, printing only concise probing progress to the
ArcGIS Pro Python window.

Run from the ArcGIS Pro Python window (Analysis > Python > Python Window):
    exec(open(r"C:\path\to\arcgis_pro_state_reporter.py", encoding="utf-8").read())

Or import as a module:
    import arcgis_pro_state_reporter
    arcgis_pro_state_reporter.run()
"""

import colorsys
import datetime as dt
import math
import os
import platform
import re
import struct
import time
from collections import Counter
from urllib.parse import unquote

__version__ = "0.6.0"

try:
    import arcpy
except ImportError:
    arcpy = None


# =============================================================================
# Configuration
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
BOUNDS_TOLERANCE = 0.01         # Page-unit tolerance before flagging [OUT-OF-BOUNDS]
ASPECT_TOLERANCE = 0.02         # 2% aspect-ratio divergence triggers [DISTORTED] on pictures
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
# State Exporter
# =============================================================================
class ArcGISProStateReporter:
    """Collects and writes a read-only state snapshot of the current .aprx."""

    def __init__(self):
        self.lines = []
        self.notes = []
        self.aprx = None
        self.project_dir = ""
        self._desc_cache = {}
        self._count_cache = {}
        self._stats_cache = {}
        self._aprx_stale = False

    # ---- terminal progress & report helpers ---------------------------------
    @staticmethod
    def _progress(msg):
        print(msg, flush=True)

    def out(self, text=""):
        self.lines.append(text)

    def note(self, where, exc):
        self.notes.append(f"{where}: {type(exc).__name__}: {exc}")

    @staticmethod
    def _try(obj, attr, default=None):
        try:
            return getattr(obj, attr)
        except Exception:
            return default

    @staticmethod
    def _supports(lyr, prop):
        try:
            return lyr.supports(prop)
        except Exception:
            return False

    @staticmethod
    def _is_remote(path):
        if not path:
            return False
        s = str(path).lower()
        return s.startswith(("http://", "https://", "http:", "https:")) or (
            "://" in s and not s.startswith("file://")
        )

    @classmethod
    def _is_feature_server(cls, path):
        if not cls._is_remote(path):
            return False
        return "/featureserver" in str(path).lower()

    @classmethod
    def _is_tiled_or_map_service(cls, path):
        if not cls._is_remote(path):
            return False
        low = str(path).lower()
        return any(
            tok in low
            for tok in (
                "/mapserver",
                "/imageserver",
                "/vectortileserver",
                "/sceneserver",
                ".tpk",
                ".vtpk",
            )
        )

    @staticmethod
    def _is_ignored_project_entry(name):
        low = str(name).lower()
        if low in IGNORE_PROJECT_ENTRIES:
            return True
        if low.startswith(("arcgis_pro_state_report", "arcgispro_state_report")) and low.endswith(".txt"):
            return True
        return False

    @staticmethod
    def _fmt_num(val):
        return f"{val:,}" if isinstance(val, int) else str(val)

    @staticmethod
    def _fmt_stat_val(val):
        if isinstance(val, bool):
            return str(int(val))
        if isinstance(val, int):
            return f"{val:,}"
        try:
            f = float(val)
            if math.isnan(f) or math.isinf(f):
                return str(f)
            if abs(f - round(f)) < 1e-9:
                return f"{int(round(f)):,}"
            if abs(f) >= 1000:
                return f"{f:,.1f}"
            return f"{round(f, 2):g}"
        except (TypeError, ValueError):
            return str(val)

    @staticmethod
    def _fmt_float(val):
        try:
            f = float(val)
            if abs(f) >= 1000:
                return f"{f:,.1f}"
            return f"{round(f, 3):g}"
        except (TypeError, ValueError):
            return str(val)

    @staticmethod
    def _fmt_dt(val):
        if isinstance(val, dt.datetime):
            return val.strftime("%Y-%m-%d %H:%M")
        return str(val)

    @staticmethod
    def _fmt_size(size_bytes):
        if size_bytes >= 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        return f"{max(1, size_bytes // 1024):,} KB"

    @staticmethod
    def _rnd(val):
        try:
            return round(float(val), EXTENT_DECIMALS)
        except (TypeError, ValueError):
            return val

    @staticmethod
    def _clean_snippet(text, max_len, strip_fmt_tags=False):
        if not text:
            return ""
        s = str(text)
        if strip_fmt_tags:
            s = _ARC_FMT_TAG_RE.sub("", s)
        s = re.sub(r"\r\n|\r|\n", " / ", s)
        s = re.sub(r"\s+", " ", s).strip()
        if max_len and len(s) > max_len:
            return s[: max_len - 3].rstrip() + "..."
        return s

    def short(self, path):
        """Shorten paths under the active project folder to <project>."""
        if not path:
            return str(path)
        s = str(path)
        if self._is_remote(s):
            return s
        p_norm = os.path.normpath(s)
        if not self.project_dir:
            return p_norm
        base_norm = os.path.normpath(self.project_dir)
        p_case = os.path.normcase(p_norm)
        base_case = os.path.normcase(base_norm)
        if p_case == base_case:
            return "<project>"
        if p_case.startswith(base_case + os.sep):
            return "<project>" + p_norm[len(base_norm):]
        return p_norm

    def _norm_key(self, path):
        if self._is_remote(path):
            return str(path)
        return os.path.normcase(os.path.normpath(str(path)))

    def _describe_cached(self, path):
        """Cached fast arcpy.da.Describe (dict), falling back to arcpy.Describe."""
        key = self._norm_key(path)
        if key in self._desc_cache:
            return self._desc_cache[key]
        try:
            res = (arcpy.da.Describe(path), True)
        except Exception:
            res = (arcpy.Describe(path), False)
        self._desc_cache[key] = res
        return res

    def _get_count_cached(self, path):
        """Cached GetCount for local dataset paths."""
        key = self._norm_key(path)
        if key in self._count_cache:
            return self._count_cache[key]
        val = int(arcpy.management.GetCount(path)[0])
        self._count_cache[key] = val
        return val

    @staticmethod
    def _desc_get(desc_pair, attr, default=None):
        desc, is_dict = desc_pair
        return desc.get(attr, default) if is_dict else getattr(desc, attr, default)

    def _user_fields(self, raw_fields):
        return [
            f
            for f in (raw_fields or [])
            if self._try(f, "type") not in {"OID", "Geometry"}
            and str(self._try(f, "name", "")).lower() not in ("shape_length", "shape_area")
        ]

    def _format_field_pairs(self, pairs):
        if not pairs:
            return None
        if MAX_FIELDS_SHOWN and len(pairs) > MAX_FIELDS_SHOWN:
            shown = pairs[:MAX_FIELDS_SHOWN]
            extra = len(pairs) - MAX_FIELDS_SHOWN
            return ", ".join(f"{n}:{t}" for n, t in shown) + f", ... (+{extra} more)"
        return ", ".join(f"{n}:{t}" for n, t in pairs)

    def _format_fields(self, raw_fields):
        fields = self._user_fields(raw_fields)
        pairs = [(f.name, f.type) for f in fields]
        return self._format_field_pairs(pairs)

    # ---- stdlib image header reader (PNG / JPEG / GIF / BMP, zero deps) -----
    @staticmethod
    def _read_image_pixels(path):
        """Read (width_px, height_px) from PNG/JPEG/GIF/BMP header using stdlib struct."""
        try:
            with open(path, "rb") as f:
                head = f.read(32)
                if len(head) < 10:
                    return None

                # PNG: 8-byte signature + 4-byte length + 'IHDR' + width(4) + height(4)
                if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24 and head[12:16] == b"IHDR":
                    w, h = struct.unpack(">II", head[16:24])
                    return (int(w), int(h)) if (w > 0 and h > 0) else None

                # GIF: 'GIF87a' or 'GIF89a' + width(2) + height(2) little-endian
                if head[:6] in (b"GIF87a", b"GIF89a"):
                    w, h = struct.unpack("<HH", head[6:10])
                    return (int(w), int(h)) if (w > 0 and h > 0) else None

                # BMP: 'BM' + DIB header width(4) + height(4) at bytes 18..26
                if head[:2] == b"BM" and len(head) >= 26:
                    w, h = struct.unpack("<ii", head[18:26])
                    w, h = abs(w), abs(h)
                    return (int(w), int(h)) if (w > 0 and h > 0) else None

                # JPEG: SOI 0xFFD8, scan markers to SOF0..SOF15 (excluding DHT/DAC/JPG)
                if head[:2] == b"\xff\xd8":
                    f.seek(2)
                    sof_markers = {
                        0xC0, 0xC1, 0xC2, 0xC3,
                        0xC5, 0xC6, 0xC7,
                        0xC9, 0xCA, 0xCB,
                        0xCD, 0xCE, 0xCF,
                    }
                    standalone = {0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9}
                    while True:
                        b = f.read(1)
                        if not b:
                            return None
                        if b != b"\xff":
                            continue
                        # Skip fill 0xFF bytes
                        m = f.read(1)
                        while m == b"\xff":
                            m = f.read(1)
                        if not m:
                            return None
                        marker = m[0]
                        if marker == 0xD9 or marker == 0xDA:  # EOI or SOS
                            return None
                        if marker in standalone:
                            continue
                        len_bytes = f.read(2)
                        if len(len_bytes) < 2:
                            return None
                        seg_len = struct.unpack(">H", len_bytes)[0]
                        if seg_len < 2:
                            return None
                        if marker in sof_markers:
                            sof_data = f.read(5)
                            if len(sof_data) < 5:
                                return None
                            h, w = struct.unpack(">HH", sof_data[1:5])
                            return (int(w), int(h)) if (w > 0 and h > 0) else None
                        f.seek(seg_len - 2, 1)
        except OSError:
            return None
        return None

    # ---- CIM color, marker shape, fill/outline & typography helpers ---------
    @staticmethod
    def _rgb_to_hex(r, g, b, alpha=100.0):
        try:
            a = float(alpha)
            if a <= 0:
                return "none"
            ri = max(0, min(255, int(round(float(r)))))
            gi = max(0, min(255, int(round(float(g)))))
            bi = max(0, min(255, int(round(float(b)))))
            hex_str = f"#{ri:02X}{gi:02X}{bi:02X}"
            if a < 99.5:
                return f"{hex_str}@{int(round(a))}%"
            return hex_str
        except Exception:
            return None

    def _cim_color_hex(self, color_obj):
        """Convert CIMRGBColor / CIMHSVColor / CIMCMYKColor / CIMGrayColor to #RRGGBB[@XX%]."""
        if color_obj is None:
            return None
        vals = getattr(color_obj, "values", None)
        if not vals:
            return None
        cname = type(color_obj).__name__
        try:
            nums = [float(x) for x in vals]
            alpha = 100.0
            if "HSV" in cname and len(nums) >= 3:
                h, s, v = nums[0] / 360.0, nums[1] / 100.0, nums[2] / 100.0
                r, g, b = [c * 255.0 for c in colorsys.hsv_to_rgb(h, s, v)]
                if len(nums) >= 4:
                    alpha = nums[3]
            elif "CMYK" in cname and len(nums) >= 4:
                c, m, y, k = [x / 100.0 for x in nums[:4]]
                r = 255.0 * (1.0 - c) * (1.0 - k)
                g = 255.0 * (1.0 - m) * (1.0 - k)
                b = 255.0 * (1.0 - y) * (1.0 - k)
                if len(nums) >= 5:
                    alpha = nums[4]
            elif "Gray" in cname and len(nums) >= 1:
                gval = nums[0] * 2.55 if nums[0] <= 100 else nums[0]
                r = g = b = gval
                if len(nums) >= 2:
                    alpha = nums[1]
            elif len(nums) >= 3:
                r, g, b = nums[:3]
                if len(nums) >= 4:
                    alpha = nums[3]
            else:
                return None
            return self._rgb_to_hex(r, g, b, alpha)
        except Exception:
            return None

    @staticmethod
    def _extract_ring_points(ring):
        """Extract clean (x, y) vertices from a CIM ring (dict list or arcpy Point array)."""
        pts = []
        for item in ring or []:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                try:
                    pts.append((float(item[0]), float(item[1])))
                except (TypeError, ValueError):
                    continue
            elif hasattr(item, "X") and hasattr(item, "Y"):
                pts.append((float(item.X), float(item.Y)))
            elif hasattr(item, "x") and hasattr(item, "y"):
                pts.append((float(item.x), float(item.y)))
        if not pts:
            return []
        # Deduplicate consecutive identical points
        dedup = [pts[0]]
        for p in pts[1:]:
            if math.hypot(p[0] - dedup[-1][0], p[1] - dedup[-1][1]) > 1e-5:
                dedup.append(p)
        # Drop closing duplicate vertex
        if len(dedup) > 1 and math.hypot(dedup[0][0] - dedup[-1][0], dedup[0][1] - dedup[-1][1]) <= 1e-5:
            dedup.pop()
        return dedup

    def _classify_marker_shape(self, marker_layer):
        """Classify CIMVectorMarker geometry (circle, square, diamond, poly, star, cross)."""
        mgraphics = getattr(marker_layer, "markerGraphics", None) or []
        if not mgraphics:
            return None

        geom = getattr(mgraphics[0], "geometry", None)
        if geom is None:
            return None

        if isinstance(geom, dict):
            curve_rings = geom.get("curveRings")
            rings = geom.get("rings")
        else:
            curve_rings = getattr(geom, "curveRings", None)
            rings = getattr(geom, "rings", None)

        if curve_rings and not rings:
            return "circle"

        if not rings:
            return None

        pts = self._extract_ring_points(rings[0])
        n = len(pts)
        if n < 3:
            return None

        # Compute edges, edge lengths, convexity, and centroid radii
        edges = []
        elens = []
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            dx, dy = x1 - x0, y1 - y0
            edges.append((dx, dy))
            elens.append(math.hypot(dx, dy))

        if any(L <= 1e-7 for L in elens):
            return f"poly({n}v)"

        cross_signs = []
        for i in range(n):
            dx0, dy0 = edges[i]
            dx1, dy1 = edges[(i + 1) % n]
            cz = dx0 * dy1 - dy0 * dx1
            if abs(cz) > 1e-6 * elens[i] * elens[(i + 1) % n]:
                cross_signs.append(1 if cz > 0 else -1)
        is_convex = len(set(cross_signs)) <= 1

        cx = sum(p[0] for p in pts) / n
        cy = sum(p[1] for p in pts) / n
        rs = [math.hypot(p[0] - cx, p[1] - cy) for p in pts]
        r_max = max(rs) if rs else 0.0
        r_min = min(rs) if rs else 0.0

        if n == 3:
            return "triangle(3v)"

        if n == 4:
            axis_aligned = all(
                abs(dx) <= 0.06 * L or abs(dy) <= 0.06 * L for (dx, dy), L in zip(edges, elens)
            )
            diag_aligned = all(
                abs(abs(dx) - abs(dy)) <= 0.15 * max(abs(dx), abs(dy))
                for dx, dy in edges
            )
            equal_sides = (max(elens) - min(elens)) <= 0.08 * max(elens)
            if axis_aligned:
                return "square(4v)" if equal_sides else "rect(4v)"
            if diag_aligned or (equal_sides and r_max > 0 and (r_max - r_min) <= 0.15 * r_max):
                return "diamond(4v)"
            return "poly(4v)"

        if n == 5:
            return "poly(5v)"

        if n == 6:
            return "poly(6v)"

        # Orthogonal or rotated cross: 12 vertices, concave, all adjacent edges ~90 degrees
        if n == 12 and not is_convex:
            all_perp = all(
                abs(edges[i][0] * edges[(i + 1) % n][0] + edges[i][1] * edges[(i + 1) % n][1])
                <= 0.15 * elens[i] * elens[(i + 1) % n]
                for i in range(n)
            )
            if all_perp:
                return "cross(12v)"

        # Star polygon: even n >= 8, concave, alternating outer/inner vertex radii
        if n >= 8 and n % 2 == 0 and not is_convex and r_max > 0:
            evens = rs[0::2]
            odds = rs[1::2]
            e_mean = sum(evens) / len(evens)
            o_mean = sum(odds) / len(odds)
            hi_grp, lo_grp = (evens, odds) if e_mean >= o_mean else (odds, evens)
            hi_m, lo_m = max(e_mean, o_mean), min(e_mean, o_mean)
            if (
                hi_m > 0
                and (lo_m / hi_m) < 0.85
                and (max(hi_grp) - min(hi_grp)) <= 0.12 * hi_m
                and (max(lo_grp) - min(lo_grp)) <= 0.12 * hi_m
            ):
                return f"star/poly({n}v)"

        # High-vertex regular circle approximation
        if n >= 20 and is_convex and r_max > 0 and (r_max - r_min) <= 0.06 * r_max:
            return "circle"

        return f"poly({n}v)"

    def _cim_symbol_parts(self, sym_obj, depth=0):
        """Inspect a CIM symbol separating geom kind, fill, outline/strokes, size, and marker shape."""
        info = {
            "kind": "unknown",   # polygon | point | line | unknown
            "fill": None,        # "#RRGGBB[@XX%]" | "none" | "hatch(...)" | "gradient" | None
            "outline": None,     # "#RRGGBB[@XX%]/Wpt" | None
            "size": None,        # float pt (for point markers)
            "shape": None,       # "circle" | "square(4v)" | "diamond(4v)" | "poly(5v)" | ...
            "strokes": [],       # list of "#RRGGBB[@XX%]/Wpt" (top-to-bottom for lines)
        }
        if sym_obj is None or depth > 3:
            return info

        # Unwrap CIMSymbolReference
        if hasattr(sym_obj, "symbol") and getattr(sym_obj, "symbol", None) is not None:
            sym_obj = sym_obj.symbol

        sname = type(sym_obj).__name__
        if "PolygonSymbol" in sname:
            info["kind"] = "polygon"
        elif "PointSymbol" in sname:
            info["kind"] = "point"
        elif "LineSymbol" in sname:
            info["kind"] = "line"

        layers = getattr(sym_obj, "symbolLayers", None) or []

        top_size = getattr(sym_obj, "size", None)
        if isinstance(top_size, (int, float)) and top_size > 0:
            info["size"] = float(top_size)

        found_fill = None
        found_strokes = []
        saw_marker = False
        saw_fill_layer = False

        for sl in layers:
            if getattr(sl, "enable", True) is False:
                continue
            sl_name = type(sl).__name__

            if "SolidFill" in sl_name:
                saw_fill_layer = True
                c = self._cim_color_hex(getattr(sl, "color", None))
                if c and c != "none" and found_fill is None:
                    found_fill = c
            elif "HatchFill" in sl_name:
                saw_fill_layer = True
                sub = self._cim_symbol_parts(getattr(sl, "lineSymbol", None), depth + 1)
                if found_fill is None:
                    found_fill = f"hatch({sub['strokes'][0]})" if sub["strokes"] else "hatch"
            elif "GradientFill" in sl_name:
                saw_fill_layer = True
                if found_fill is None:
                    found_fill = "gradient"
            elif "PictureFill" in sl_name:
                saw_fill_layer = True
                if found_fill is None:
                    found_fill = "picture"
            elif "SolidStroke" in sl_name:
                c = self._cim_color_hex(getattr(sl, "color", None))
                w = getattr(sl, "width", None)
                if c and c != "none" and isinstance(w, (int, float)) and w > 0:
                    found_strokes.append(f"{c}/{self._fmt_float(w)}pt")
                elif c and c != "none" and w is None:
                    found_strokes.append(c)
            elif "Marker" in sl_name:
                saw_marker = True
                ms = getattr(sl, "size", None)
                if isinstance(ms, (int, float)) and ms > 0 and info["size"] is None:
                    info["size"] = float(ms)

                if info["shape"] is None and "VectorMarker" in sl_name:
                    info["shape"] = self._classify_marker_shape(sl)

                sub_parts = None
                sub_sym = getattr(sl, "symbol", None)
                if sub_sym is not None:
                    sub_parts = self._cim_symbol_parts(sub_sym, depth + 1)
                else:
                    for mg in getattr(sl, "markerGraphics", None) or []:
                        cand = self._cim_symbol_parts(getattr(mg, "symbol", None), depth + 1)
                        if cand["fill"] not in (None, "none") or cand["outline"] or cand["strokes"]:
                            sub_parts = cand
                            break
                        if sub_parts is None:
                            sub_parts = cand

                if sub_parts is not None:
                    if found_fill is None and sub_parts["fill"] not in (None, "none"):
                        found_fill = sub_parts["fill"]
                    if not found_strokes and sub_parts["outline"]:
                        found_strokes.append(sub_parts["outline"])
                    elif not found_strokes and sub_parts["strokes"]:
                        found_strokes.extend(sub_parts["strokes"])

        if info["kind"] == "unknown":
            if saw_marker or info["size"] is not None:
                info["kind"] = "point"
            elif saw_fill_layer:
                info["kind"] = "polygon"
            elif found_strokes:
                info["kind"] = "line"

        info["strokes"] = found_strokes
        if info["kind"] == "polygon":
            info["fill"] = found_fill if found_fill is not None else "none"
            info["outline"] = found_strokes[0] if found_strokes else None
        elif info["kind"] == "point":
            info["fill"] = found_fill if found_fill is not None else "none"
            info["outline"] = found_strokes[0] if found_strokes else None
        elif info["kind"] == "line":
            info["outline"] = found_strokes[0] if found_strokes else None

        return info

    def _format_single_symbol(self, info, geom_hint=None):
        """Format a single CIM symbol (SimpleRenderer)."""
        kind = info["kind"]
        if kind == "unknown" and geom_hint:
            kind = geom_hint

        if kind == "polygon":
            fill = info["fill"] or "none"
            bits = [f"fill={fill}"]
            if info["outline"]:
                bits.append(f"outline={info['outline']}")
            elif fill != "none":
                bits.append("outline=none")
            return ", ".join(bits)

        if kind == "point":
            bits = []
            if info["shape"]:
                bits.append(f"shape={info['shape']}")
            if info["size"] is not None:
                bits.append(f"size={self._fmt_float(info['size'])}pt")
            bits.append(f"fill={info['fill'] or 'none'}")
            if info["outline"]:
                bits.append(f"outline={info['outline']}")
            return ", ".join(bits)

        if kind == "line":
            strokes = info["strokes"]
            if not strokes:
                return None
            if len(strokes) == 1:
                return f"stroke={strokes[0]}"
            return f"stroke={strokes[0]}, casing={strokes[1]}"

        bits = []
        if info["fill"]:
            bits.append(f"fill={info['fill']}")
        if info["outline"]:
            bits.append(f"outline={info['outline']}")
        return ", ".join(bits) if bits else None

    def _cim_renderer_style(self, cim, geom_hint=None):
        """Return explicit fill/outline/size/shape/alpha hint from CIM renderer."""
        rend = self._try(cim, "renderer") if cim is not None else None
        if rend is None:
            return None
        rname = type(rend).__name__

        # 1. SimpleRenderer
        if "SimpleRenderer" in rname:
            info = self._cim_symbol_parts(getattr(rend, "symbol", None))
            if geom_hint == "polygon" and info["kind"] == "line":
                info["kind"] = "polygon"
                info["fill"] = "none"
            text = self._format_single_symbol(info, geom_hint=geom_hint)
            return f"[{text}]" if text else None

        # 2. ClassBreaksRenderer (Graduated Colors / Graduated Symbols)
        if "ClassBreaksRenderer" in rname:
            breaks = getattr(rend, "breaks", None) or []
            if not breaks:
                return None
            parts_list = []
            for br in breaks:
                p = self._cim_symbol_parts(getattr(br, "symbol", None))
                if geom_hint == "polygon" and p["kind"] == "line":
                    p["kind"] = "polygon"
                    p["fill"] = "none"
                parts_list.append(p)

            kind = geom_hint or next((p["kind"] for p in parts_list if p["kind"] != "unknown"), "unknown")
            sizes = [p["size"] for p in parts_list if p["size"] is not None]
            shapes = [p["shape"] for p in parts_list if p["shape"]]
            fills = [p["fill"] for p in parts_list if p["fill"] is not None]
            outlines = [p["outline"] for p in parts_list if p["outline"] is not None]
            strokes = [p["strokes"][0] for p in parts_list if p["strokes"]]

            bits = []
            if kind == "point":
                if shapes:
                    uniq_sh = list(dict.fromkeys(shapes))
                    if len(uniq_sh) == 1:
                        bits.append(f"shape={uniq_sh[0]}")
                    elif len(shapes) <= 6:
                        bits.append("shapes=[" + ", ".join(shapes) + "]")
                if sizes:
                    lo, hi = min(sizes), max(sizes)
                    if hi - lo > 0.05:
                        bits.append(f"sizes={self._fmt_float(lo)}..{self._fmt_float(hi)}pt")
                    else:
                        bits.append(f"size={self._fmt_float(lo)}pt")
                if fills:
                    uniq = list(dict.fromkeys(fills))
                    if len(uniq) == 1:
                        bits.append(f"fill={uniq[0]}")
                    elif len(fills) <= 6:
                        bits.append("fills=[" + ", ".join(fills) + "]")
                    else:
                        bits.append(f"fills=[{fills[0]} -> {fills[-1]}]")
                if outlines:
                    uniq_o = list(dict.fromkeys(outlines))
                    bits.append(f"outline={uniq_o[0]}" if len(uniq_o) == 1 else "outline=varies")
            elif kind == "line":
                if strokes:
                    uniq_s = list(dict.fromkeys(strokes))
                    if len(uniq_s) <= 6:
                        bits.append("strokes=[" + ", ".join(uniq_s) + "]")
                    else:
                        bits.append(f"strokes=[{strokes[0]} -> {strokes[-1]}]")
            else:
                if fills:
                    uniq = list(dict.fromkeys(fills))
                    if len(uniq) == 1:
                        bits.append(f"fill={uniq[0]}")
                    elif len(fills) <= 6:
                        bits.append("colors=[" + ", ".join(fills) + "]")
                    else:
                        bits.append(f"colors=[{fills[0]} -> {fills[-1]}]")
                if outlines:
                    uniq_o = list(dict.fromkeys(outlines))
                    bits.append(f"outline={uniq_o[0]}" if len(uniq_o) == 1 else "outline=varies")
                elif fills and all(f != "none" for f in fills):
                    bits.append("outline=none")

            return "(" + ", ".join(bits) + ")" if bits else None

        # 3. UniqueValueRenderer
        if "UniqueValueRenderer" in rname:
            entries = []
            for grp in getattr(rend, "groups", None) or []:
                for cls in getattr(grp, "classes", None) or []:
                    lbl = str(getattr(cls, "label", "") or "")
                    p = self._cim_symbol_parts(getattr(cls, "symbol", None))
                    if geom_hint == "polygon" and p["kind"] == "line":
                        p["kind"] = "polygon"
                        p["fill"] = "none"
                    entries.append((lbl, p))
            if not entries:
                return None

            kind = geom_hint or next((p["kind"] for _, p in entries if p["kind"] != "unknown"), "unknown")
            if len(entries) <= 6:
                rendered = []
                outlines = []
                for lbl, p in entries:
                    tag = self._clean_snippet(lbl, 18)
                    if kind == "line":
                        if p["strokes"]:
                            s = p["strokes"][0]
                            if len(p["strokes"]) > 1:
                                s += f"+casing({p['strokes'][1]})"
                        else:
                            s = "none"
                    elif kind == "point":
                        sh_bit = f"{p['shape']} " if p["shape"] else ""
                        sz_bit = f"/{self._fmt_float(p['size'])}pt" if p["size"] is not None else ""
                        s = f"{sh_bit}{p['fill'] or 'none'}{sz_bit}"
                        if p["outline"]:
                            outlines.append(p["outline"])
                    else:
                        s = p["fill"] or "none"
                        if p["outline"]:
                            outlines.append(p["outline"])
                    rendered.append(f"{tag}:{s}" if tag else s)

                out_suffix = ""
                if outlines and len(outlines) == len(entries):
                    uniq_o = list(dict.fromkeys(outlines))
                    if len(uniq_o) == 1:
                        out_suffix = f", outline={uniq_o[0]}"
                return "(" + "styles=[" + ", ".join(rendered) + "]" + out_suffix + ")"

            first_p, last_p = entries[0][1], entries[-1][1]
            c0 = (first_p["strokes"][0] if kind == "line" and first_p["strokes"] else first_p["fill"]) or "?"
            c1 = (last_p["strokes"][0] if kind == "line" and last_p["strokes"] else last_p["fill"]) or "?"
            return f"(styles=[{c0} .. {c1}], {len(entries)} classes)"

        return None

    # ---- typography & label style extraction --------------------------------
    @staticmethod
    def _parse_xml_attrs(attr_str):
        out_map = {}
        for k, v1, v2 in _XML_ATTR_RE.findall(attr_str or ""):
            out_map[k.lower()] = v1 if v1 != "" else v2
        return out_map

    @staticmethod
    def _unwrap_text_symbol(text_sym):
        if text_sym is None:
            return None
        if hasattr(text_sym, "symbol") and "TextSymbol" not in type(text_sym).__name__:
            inner = getattr(text_sym, "symbol", None)
            if inner is not None and "TextSymbol" in type(inner).__name__:
                return inner
        return text_sym

    def _extract_cim_text_style(self, text_sym):
        """Extract {family, size, style, color, halo} from a CIMTextSymbol."""
        info = {"family": None, "size": None, "style": None, "color": None, "halo": None}
        text_sym = self._unwrap_text_symbol(text_sym)
        if text_sym is None:
            return info

        fam = self._try(text_sym, "fontFamilyName")
        if fam:
            info["family"] = str(fam)
        ht = self._try(text_sym, "height")
        if isinstance(ht, (int, float)) and ht > 0:
            info["size"] = float(ht)
        st = self._try(text_sym, "fontStyleName")
        if st and str(st).strip().lower() != "regular":
            info["style"] = str(st).strip().lower()

        sym_poly = self._try(text_sym, "symbol")
        if sym_poly is not None:
            p = self._cim_symbol_parts(sym_poly)
            if p["fill"] and p["fill"] != "none":
                info["color"] = p["fill"]

        # Halo metadata: ONLY report when haloSymbol has an enabled visible fill or stroke!
        halo_sz = self._try(text_sym, "haloSize")
        hsym = self._try(text_sym, "haloSymbol")
        if isinstance(halo_sz, (int, float)) and halo_sz > 0 and hsym is not None:
            hp = self._cim_symbol_parts(hsym)
            if hp["fill"] and hp["fill"] != "none":
                info["halo"] = f"{hp['fill']}/{self._fmt_float(halo_sz)}pt"
            elif hp["outline"]:
                info["halo"] = f"outline({hp['outline']})/{self._fmt_float(halo_sz)}pt"

        return info

    def _format_text_style(self, raw_text=None, cim_text_sym=None):
        """Combine CIMTextSymbol defaults with inline <FNT>/<BOL>/<ITA>/<CLR> overrides."""
        info = self._extract_cim_text_style(cim_text_sym)
        s = str(raw_text or "")

        m_fnt = _FNT_TAG_RE.search(s)
        if m_fnt:
            attrs = self._parse_xml_attrs(m_fnt.group(1))
            if attrs.get("name"):
                info["family"] = attrs["name"]
            if attrs.get("size"):
                try:
                    info["size"] = float(attrs["size"])
                except ValueError:
                    pass
            if attrs.get("style") and attrs["style"].strip().lower() != "regular":
                info["style"] = attrs["style"].strip().lower()

        styles = []
        if info["style"]:
            styles.append(info["style"])
        if _BOL_TAG_RE.search(s) and not any("bold" in x for x in styles):
            styles.append("bold")
        if _ITA_TAG_RE.search(s) and not any("italic" in x for x in styles):
            styles.append("italic")

        m_clr = _CLR_TAG_RE.search(s)
        if m_clr:
            attrs = self._parse_xml_attrs(m_clr.group(1))
            if all(k in attrs for k in ("red", "green", "blue")):
                col = self._rgb_to_hex(
                    attrs["red"], attrs["green"], attrs["blue"], attrs.get("alpha", 100.0)
                )
                if col:
                    info["color"] = col
            elif all(k in attrs for k in ("cyan", "magenta", "yellow", "black")):
                try:
                    c = float(attrs["cyan"]) / 100.0
                    m = float(attrs["magenta"]) / 100.0
                    y = float(attrs["yellow"]) / 100.0
                    k = float(attrs["black"]) / 100.0
                    col = self._rgb_to_hex(
                        255 * (1 - c) * (1 - k),
                        255 * (1 - m) * (1 - k),
                        255 * (1 - y) * (1 - k),
                        attrs.get("alpha", 100.0),
                    )
                    if col:
                        info["color"] = col
                except ValueError:
                    pass

        bits = []
        if info["family"]:
            bits.append(info["family"])
        if info["size"] is not None:
            bits.append(f"{self._fmt_float(info['size'])}pt")
        if styles:
            bits.append(" ".join(styles))
        if info["color"]:
            bits.append(info["color"])

        out_str = " ".join(bits)
        if info["halo"]:
            out_str = f"{out_str}, halo={info['halo']}" if out_str else f"halo={info['halo']}"
        return out_str or None

    # ---- project discovery & unsaved .aprx check ----------------------------
    def resolve_project(self):
        try:
            self.aprx = arcpy.mp.ArcGISProject("CURRENT")
        except Exception as exc:
            raise RuntimeError(
                "Could not open the active ArcGIS Pro project ('CURRENT'). "
                "Run this script from inside ArcGIS Pro's Python window."
            ) from exc

        aprx_path = self._try(self.aprx, "filePath", "") or ""
        home_dir = self._try(self.aprx, "homeFolder", "") or ""

        if aprx_path and os.path.isdir(os.path.dirname(aprx_path)):
            self.project_dir = os.path.dirname(aprx_path)
        elif home_dir and os.path.isdir(home_dir):
            self.project_dir = home_dir
        else:
            self.project_dir = os.getcwd()

    def _active_map_names(self, maps):
        """Resolve which map(s) count as active for STATS_ACTIVE_MAP_ONLY."""
        if len(maps) <= 1:
            return {m.name for m in maps}

        active_map = self._try(self.aprx, "activeMap")
        if active_map is not None and self._try(active_map, "name"):
            return {active_map.name}

        # If currently viewing a LayoutView, treat maps referenced by its map frames as active
        view = self._try(self.aprx, "activeView")
        if view is not None and type(view).__name__ == "LayoutView":
            lyt = self._try(view, "layout")
            if lyt is not None:
                names = set()
                try:
                    for mf in lyt.listElements("MAPFRAME_ELEMENT"):
                        mname = self._try(self._try(mf, "map"), "name")
                        if mname:
                            names.add(mname)
                except Exception:
                    pass
                if names:
                    return names

        # Fallback: first map if no view is active
        return {maps[0].name} if maps else set()

    def _aprx_save_status(self):
        """Return (saved_str, is_stale) comparing .aprx mtime vs project & default GDB files."""
        aprx_path = self._try(self.aprx, "filePath", "") or ""
        if not aprx_path or not os.path.isfile(aprx_path):
            return "(unsaved)", True
        try:
            aprx_mtime = os.path.getmtime(aprx_path)
        except OSError:
            return "(unknown)", False

        saved_str = dt.datetime.fromtimestamp(aprx_mtime).strftime("%Y-%m-%d %H:%M")
        newest_other = aprx_mtime
        aprx_case = os.path.normcase(os.path.normpath(aprx_path))

        try:
            for entry in os.scandir(self.project_dir):
                if entry.is_dir() or self._is_ignored_project_entry(entry.name):
                    continue
                if os.path.normcase(os.path.normpath(entry.path)) == aprx_case:
                    continue
                if entry.name.lower().endswith(".lock"):
                    continue
                try:
                    mt = entry.stat().st_mtime
                    if mt > newest_other:
                        newest_other = mt
                except OSError:
                    pass
        except OSError:
            pass

        default_gdb = self._try(self.aprx, "defaultGeodatabase")
        if default_gdb and os.path.isdir(default_gdb):
            try:
                for entry in os.scandir(default_gdb):
                    if entry.is_dir():
                        continue
                    low = entry.name.lower()
                    if low.endswith(".lock") or low == "timestamps":
                        continue
                    try:
                        mt = entry.stat().st_mtime
                        if mt > newest_other:
                            newest_other = mt
                    except OSError:
                        pass
            except OSError:
                pass

        is_stale = (newest_other - aprx_mtime) > STALE_APRX_SECONDS
        return saved_str, is_stale

    # ---- environment --------------------------------------------------------
    def report_environment(self):
        self.out("== Environment ==")
        self.out(f"report time   {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}")
        ver_str = "?"
        lic_str = "?"
        try:
            info = arcpy.GetInstallInfo()
            ver_str = str(info.get("Version", "?"))
            self.out(f"ArcGIS Pro    {ver_str} ({info.get('ProductName', '')})")
        except Exception as exc:
            self.note("GetInstallInfo", exc)
        try:
            levels = {"ArcInfo": "Advanced", "ArcEditor": "Standard", "ArcView": "Basic"}
            prod = arcpy.ProductInfo()
            lic_str = str(levels.get(prod, prod))
            self.out(f"license       {lic_str}")
        except Exception as exc:
            self.note("ProductInfo", exc)
        self.out(f"Python        {platform.python_version()} on {platform.system()}")
        self.out()
        return ver_str, lic_str

    # ---- active view helper -------------------------------------------------
    def _format_active_view(self):
        view = self._try(self.aprx, "activeView")
        if view is None:
            return "(none)"
        vtype = type(view).__name__
        if vtype == "MapView":
            mname = self._try(self._try(view, "map"), "name", "?")
            scale = self._try(self._try(view, "camera"), "scale")
            scale_str = f"  scale 1:{scale:,.0f}" if scale else ""
            return f"MapView -> {mname}{scale_str}"
        if vtype == "LayoutView":
            lname = self._try(self._try(view, "layout"), "name") or self._try(view, "name", "?")
            return f"LayoutView -> {lname}"
        vname = self._try(view, "name")
        return f"{vtype} -> {vname}" if vname else vtype

    # ---- geodatabases (FeatureDatasets, NetworkDatasets & schema dedup) -----
    def list_gdbs(self):
        seen = set()
        gdbs = []

        def add_gdb(path):
            if not path or not os.path.isdir(path):
                return
            key = os.path.normcase(os.path.normpath(path))
            if key not in seen:
                seen.add(key)
                gdbs.append(os.path.normpath(path))

        add_gdb(self._try(self.aprx, "defaultGeodatabase"))

        for db in (self._try(self.aprx, "databases") or []):
            db_path = db.get("databasePath") if isinstance(db, dict) else None
            if db_path and str(db_path).lower().endswith(".gdb"):
                add_gdb(db_path)

        search_dirs = [self.project_dir]
        home_dir = self._try(self.aprx, "homeFolder")
        if home_dir and os.path.normcase(os.path.normpath(home_dir)) != os.path.normcase(
            os.path.normpath(self.project_dir)
        ):
            search_dirs.append(home_dir)

        for folder in search_dirs:
            try:
                for entry in sorted(os.scandir(folder), key=lambda e: e.name.lower()):
                    if entry.is_dir() and entry.name.lower().endswith(".gdb"):
                        add_gdb(entry.path)
            except OSError as exc:
                self.note(f"scandir {folder}", exc)

        return gdbs

    @staticmethod
    def _datasets_in(gdb):
        """Walk FeatureDatasets, FeatureClasses, Tables, RasterDatasets, and NetworkDatasets."""
        feature_datasets = []
        items = []
        gdb_norm = os.path.normcase(os.path.normpath(gdb))
        for dirpath, dirnames, filenames in arcpy.da.Walk(
            gdb, datatype=["FeatureClass", "Table", "RasterDataset", "NetworkDataset"]
        ):
            if os.path.normcase(os.path.normpath(dirpath)) == gdb_norm:
                for dname in sorted(dirnames):
                    feature_datasets.append(os.path.join(dirpath, dname))
            for fname in sorted(filenames):
                items.append(os.path.join(dirpath, fname))
        return feature_datasets, items

    def _format_gdb_fields(self, raw_fields, label, seen_schemas):
        """Format GDB fields with exact-match and superset-delta deduplication."""
        fields = self._user_fields(raw_fields)
        if not fields:
            return None
        pairs = tuple((f.name, f.type) for f in fields)

        if not DEDUPLICATE_SCHEMAS or len(pairs) < SCHEMA_DEDUP_MIN_FIELDS:
            return self._format_field_pairs(pairs)

        if pairs in seen_schemas:
            base_label = seen_schemas[pairs]
            return f"(same as {base_label}, {len(pairs)} fields)"

        pair_set = set(pairs)
        best_base = None
        best_base_len = 0
        for base_pairs, base_label in seen_schemas.items():
            blen = len(base_pairs)
            if blen < SCHEMA_SUPERSET_MIN_BASE or blen >= len(pairs):
                continue
            added_n = len(pairs) - blen
            if added_n > SCHEMA_SUPERSET_MAX_ADDED:
                continue
            if blen > best_base_len and set(base_pairs).issubset(pair_set):
                best_base = (base_pairs, base_label)
                best_base_len = blen

        seen_schemas[pairs] = label
        if best_base is not None:
            base_pairs, base_label = best_base
            base_set = set(base_pairs)
            added = [(n, t) for n, t in pairs if (n, t) not in base_set]
            added_str = ", ".join(f"{n}:{t}" for n, t in added)
            return f"(same as {base_label} +{len(added)}: {added_str})"

        return self._format_field_pairs(pairs)

    def _report_feature_dataset(self, path, gdb):
        rel_name = os.path.relpath(path, gdb)
        try:
            desc_pair = self._describe_cached(path)
        except Exception as exc:
            self.note(f"Describe FDS {rel_name}", exc)
            self.out(f"  {rel_name}/  [FeatureDataset]")
            return
        sr = self._desc_get(desc_pair, "spatialReference")
        sr_bit = ""
        if sr is not None:
            sr_bit = f"  sr: {self._try(sr, 'name', '?')} (WKID {self._try(sr, 'factoryCode', 0)})"
        self.out(f"  {rel_name}/  [FeatureDataset]{sr_bit}")

    def report_dataset(self, path, gdb, seen_schemas, multi_gdb):
        rel_name = os.path.relpath(path, gdb)
        schema_label = f"{os.path.basename(gdb)}\\{rel_name}" if multi_gdb else rel_name
        try:
            desc_pair = self._describe_cached(path)
        except Exception as exc:
            self.note(f"Describe {rel_name}", exc)
            self.out(f"  {rel_name}  (could not describe)")
            return

        dtype = self._desc_get(desc_pair, "dataType", "?")

        # NetworkDataset has no row count — report network metadata cleanly
        if dtype == "NetworkDataset":
            ntype = self._desc_get(desc_pair, "networkType")
            built = self._desc_get(desc_pair, "isBuilt")
            meta = []
            if ntype:
                meta.append(str(ntype))
            if built is not None:
                meta.append("built" if built else "unbuilt")
            meta_str = f"  ({', '.join(meta)})" if meta else ""
            self.out(f"  {rel_name}  [NetworkDataset]{meta_str}")

            sr = self._desc_get(desc_pair, "spatialReference")
            if sr is not None:
                self.out(f"      sr: {self._try(sr, 'name', '?')} (WKID {self._try(sr, 'factoryCode', 0)})")

            edges = [self._try(e, "name", str(e)) for e in (self._desc_get(desc_pair, "edgeSources") or [])]
            juncs = [self._try(j, "name", str(j)) for j in (self._desc_get(desc_pair, "junctionSources") or [])]
            turns = [self._try(t, "name", str(t)) for t in (self._desc_get(desc_pair, "turnSources") or [])]
            src_bits = []
            if edges:
                src_bits.append("edges=" + ",".join(edges))
            if juncs:
                src_bits.append("junctions=" + ",".join(juncs))
            if turns:
                src_bits.append("turns=" + ",".join(turns))
            if src_bits:
                self.out("      sources: " + " | ".join(src_bits))

            attrs = [
                f"{self._try(a, 'name', '?')}({self._try(a, 'usageType', '')})"
                if self._try(a, "usageType")
                else str(self._try(a, "name", a))
                for a in (self._desc_get(desc_pair, "attributes") or [])
            ]
            if attrs:
                self.out("      attributes: " + ", ".join(attrs[:12]))

            tmodes = [self._try(tm, "name", str(tm)) for tm in (self._desc_get(desc_pair, "travelModes") or [])]
            if tmodes:
                self.out("      travel_modes: " + ", ".join(tmodes))
            return

        try:
            count = self._get_count_cached(path)
        except Exception as exc:
            self.note(f"GetCount {rel_name}", exc)
            count = None

        head = f"  {rel_name}  [{dtype}"
        if dtype == "FeatureClass":
            flags = "".join(
                flag
                for flag, on in (
                    ("M", self._desc_get(desc_pair, "hasM", False)),
                    ("Z", self._desc_get(desc_pair, "hasZ", False)),
                )
                if on
            )
            shape = self._desc_get(desc_pair, "shapeType", "?")
            head += f" {shape}{'+' + flags if flags else ''}"
        head += f"]  rows={self._fmt_num(count)}"
        self.out(head)

        if dtype in ("FeatureClass", "RasterDataset"):
            sr = self._desc_get(desc_pair, "spatialReference")
            if sr is not None:
                sr_name = self._try(sr, "name", "?")
                wkid = self._try(sr, "factoryCode", 0)
                self.out(f"      sr: {sr_name} (WKID {wkid})")
            ext = self._desc_get(desc_pair, "extent")
            if ext is not None and self._try(ext, "XMin") is not None:
                self.out(
                    f"      extent: X {self._rnd(ext.XMin)} .. {self._rnd(ext.XMax)}  "
                    f"Y {self._rnd(ext.YMin)} .. {self._rnd(ext.YMax)}"
                )

        if dtype == "RasterDataset":
            cw = self._desc_get(desc_pair, "meanCellWidth")
            ch = self._desc_get(desc_pair, "meanCellHeight")
            bands = self._desc_get(desc_pair, "bandCount")
            if cw is not None or bands is not None:
                self.out(f"      cell {self._rnd(cw)} x {self._rnd(ch)}, bands {bands}")
            return

        field_str = self._format_gdb_fields(
            self._desc_get(desc_pair, "fields"), schema_label, seen_schemas
        )
        if field_str:
            self.out("      fields: " + field_str)

        raw_indexes = self._desc_get(desc_pair, "indexes") or []
        idx = [
            i.name
            for i in raw_indexes
            if not str(self._try(i, "name", "")).upper().startswith(("FDO_", "GDB_"))
        ]
        if idx:
            self.out("      indexes: " + ", ".join(idx))

    def report_gdbs(self):
        gdbs = self.list_gdbs()
        self.out(f"== Geodatabases ({len(gdbs)}) ==")
        if not gdbs:
            self.out("  (none found)")
        seen_schemas = {}
        multi_gdb = len(gdbs) > 1
        total_datasets = 0
        for gdb in gdbs:
            self.out(self.short(gdb))
            try:
                fds_list, items = self._datasets_in(gdb)
            except Exception as exc:
                self.note(f"Walk {gdb}", exc)
                continue
            if not fds_list and not items:
                self.out("  (empty)")
            for fds_path in fds_list:
                self._report_feature_dataset(fds_path, gdb)
            total_datasets += len(items)
            for item_path in items:
                self.report_dataset(item_path, gdb, seen_schemas, multi_gdb)
        self.out()
        return len(gdbs), total_datasets

    # ---- charts, labels, Maplex weights, selections, joins, stats -----------
    def _selection_count(self, obj):
        try:
            sel = obj.getSelectionSet()
            return len(sel) if sel else 0
        except Exception:
            return 0

    def _find_joins(self, obj):
        """Detect active in-memory attribute joins via connectionProperties."""
        joins = []
        try:
            cp = obj.connectionProperties
        except Exception:
            return joins

        def walk(node):
            if not isinstance(node, dict):
                return
            if "source" in node and "destination" in node:
                src_ds = node["source"].get("dataset") if isinstance(node["source"], dict) else None
                if src_ds:
                    joins.append(str(src_ds))
                walk(node["source"])
                walk(node["destination"])

        walk(cp)
        return joins

    def _maplex_obstacle_weight(self, cim):
        """Return max positive Maplex featureWeight across labelClasses, or 0."""
        if cim is None:
            return 0
        max_w = 0.0
        for lc in getattr(cim, "labelClasses", None) or []:
            mpp = getattr(lc, "maplexLabelPlacementProperties", None)
            if mpp is not None:
                w = self._try(mpp, "featureWeight", 0)
                if isinstance(w, (int, float)) and w > max_w:
                    max_w = float(w)
        return int(round(max_w)) if max_w > 0 else 0

    def _chart_summaries(self, obj, cim=None):
        """Return compact chart labels using listCharts() with CIM fallback."""
        labels = []
        charts = []
        try:
            if hasattr(obj, "listCharts"):
                charts = obj.listCharts() or []
        except AttributeError:
            # Sublayers / non-chart-capable wrappers raise AttributeError; ignore cleanly
            charts = []
        except Exception as exc:
            self.note(f"listCharts {self._try(obj, 'name', '?')}", exc)

        for ch in charts:
            ctype = type(ch).__name__
            if ctype == "Chart":
                ctype = str(self._try(ch, "type") or "Chart").capitalize()
            title = self._try(ch, "title") or self._try(ch, "name") or "(untitled)"
            labels.append(f"{ctype} '{title}'")

        if labels:
            return labels

        if cim is None and INCLUDE_CIM_DETAILS:
            try:
                cim = obj.getDefinition("V3")
            except Exception:
                cim = None
        cim_charts = self._try(cim, "charts") or [] if cim is not None else []
        for ch in cim_charts:
            title = self._try(ch, "title") or self._try(ch, "name") or "(untitled)"
            series = self._try(ch, "series") or []
            stype = ""
            if series:
                raw_type = type(series[0]).__name__
                stype = raw_type.replace("CIMChart", "").replace("Series", "")
            labels.append(f"{stype} '{title}'".strip() if stype else f"'{title}'")

        return labels

    def _label_summary(self, lyr, cim=None):
        """Return active label-class expressions, font/halo styling, and Maplex flags."""
        if not (self._supports(lyr, "SHOWLABELS") and self._try(lyr, "showLabels")):
            return None

        cim_lclasses = list(getattr(cim, "labelClasses", None) or []) if cim is not None else []
        cim_by_name = {}
        for clc in cim_lclasses:
            cname = self._try(clc, "name")
            if cname:
                cim_by_name[cname] = clc

        active = []
        try:
            lclasses = lyr.listLabelClasses() if hasattr(lyr, "listLabelClasses") else []
        except Exception:
            lclasses = []

        for idx, lc in enumerate(lclasses or []):
            if not self._try(lc, "visible", True):
                continue
            lc_name = self._try(lc, "name", "")
            expr = self._clean_snippet(self._try(lc, "expression", ""), MAX_LABEL_EXPR_LEN)
            clc = cim_by_name.get(lc_name)
            if clc is None and idx < len(cim_lclasses):
                clc = cim_lclasses[idx]

            eng = str(self._try(clc, "expressionEngine") or "") if clc is not None else ""
            tsym_raw = self._try(clc, "textSymbol") if clc is not None else None
            tstyle = self._format_text_style(raw_text=None, cim_text_sym=tsym_raw)
            wc = self._try(lc, "SQLQuery") or self._try(lc, "whereClause")

            # Concise Maplex placement flags
            pflags = []
            if clc is not None:
                mpp = getattr(clc, "maplexLabelPlacementProperties", None)
                if mpp is not None:
                    if self._try(mpp, "neverRemoveLabel", False):
                        pflags.append("never_remove")
                    if self._try(mpp, "canPlaceLabelOutsidePolygon", False):
                        pflags.append("outside_ok")
                tsym_obj = self._unwrap_text_symbol(tsym_raw)
                if tsym_obj is not None and self._try(tsym_obj, "callout") is not None:
                    pflags.append("callout")

            parts = []
            if eng:
                parts.append(f"{eng}: {expr}" if expr else eng)
            elif expr:
                parts.append(expr)
            if wc:
                parts.append(f"where={wc}")
            if tstyle:
                parts.append(tstyle)
            if pflags:
                parts.append(", ".join(pflags))

            desc = " | ".join(parts)
            if len(lclasses) > 1 and lc_name:
                active.append(f"{lc_name}({desc})" if desc else lc_name)
            elif desc:
                active.append(desc)

        if active:
            return "labels=on [" + "; ".join(active) + "]"
        return "labels=on"

    @staticmethod
    def _is_skipped_numeric_field(base_low):
        if base_low in _SKIP_STAT_FIELD_NAMES:
            return True
        return any(base_low.startswith(pref.lower()) for pref in SKIP_STAT_FIELD_PREFIXES)

    def _stat_field_lists(self, obj, src, has_joins):
        """Return (numeric_fields, text_fields) excluding noise/ID/admin/free-text columns."""
        raw_fields = None
        if has_joins:
            try:
                raw_fields = arcpy.ListFields(obj)
            except Exception:
                raw_fields = None
        if raw_fields is None and src:
            try:
                dp = self._describe_cached(src)
                raw_fields = self._desc_get(dp, "fields") or []
            except Exception:
                raw_fields = []

        num_fields = []
        text_fields = []
        for f in raw_fields or []:
            ftype = self._try(f, "type")
            fname = str(self._try(f, "name", ""))
            base_low = fname.lower().rsplit(".", 1)[-1]
            if ftype in _NUMERIC_FIELD_TYPES and not self._is_skipped_numeric_field(base_low):
                num_fields.append(fname)
            elif ftype == "String" and base_low not in _SKIP_TEXT_STAT_FIELD_NAMES:
                text_fields.append(fname)
        return num_fields, text_fields

    def _compute_combined_stats(self, cursor_target, num_fields, text_fields, where_clause=None):
        """Single-pass SearchCursor aggregation for numeric + categorical fields."""
        all_fields = list(num_fields) + list(text_fields)
        n_num = len(num_fields)
        n_txt = len(text_fields)

        num_nulls = [0] * n_num
        num_non_null = [0] * n_num
        sums = [0.0] * n_num
        all_int = [True] * n_num
        mins = [None] * n_num
        maxs = [None] * n_num

        txt_nulls = [0] * n_txt
        txt_blanks = [0] * n_txt
        txt_counters = [Counter() for _ in range(n_txt)]
        row_total = 0

        cursor_kwargs = {"where_clause": where_clause} if where_clause else {}
        with arcpy.da.SearchCursor(cursor_target, all_fields, **cursor_kwargs) as cur:
            for row in cur:
                row_total += 1
                for i in range(n_num):
                    val = row[i]
                    if val is None or (isinstance(val, float) and math.isnan(val)):
                        num_nulls[i] += 1
                        continue
                    num_non_null[i] += 1
                    if not isinstance(val, int) or isinstance(val, bool):
                        all_int[i] = False
                    sums[i] += val
                    if mins[i] is None or val < mins[i]:
                        mins[i] = val
                    if maxs[i] is None or val > maxs[i]:
                        maxs[i] = val

                for j in range(n_txt):
                    val = row[n_num + j]
                    if val is None:
                        txt_nulls[j] += 1
                        continue
                    sval = str(val).strip()
                    if not sval:
                        txt_blanks[j] += 1
                        continue
                    txt_counters[j][sval] += 1

        num_items = []
        num_any_nulls = False
        for i, fname in enumerate(num_fields):
            n_null = num_nulls[i]
            if n_null:
                num_any_nulls = True
            if num_non_null[i] == 0:
                num_items.append(f"{fname}[all-null, nulls={self._fmt_num(n_null)}]")
                continue
            lo, hi = mins[i], maxs[i]
            tot = int(round(sums[i])) if all_int[i] else sums[i]
            null_bit = f", nulls={self._fmt_num(n_null)}" if n_null else ""
            if lo == hi:
                num_items.append(f"{fname}[all={self._fmt_stat_val(lo)}{null_bit}]")
            else:
                num_items.append(
                    f"{fname}[sum={self._fmt_stat_val(tot)}, "
                    f"{self._fmt_stat_val(lo)}..{self._fmt_stat_val(hi)}{null_bit}]"
                )

        txt_items = []
        txt_any_missing = False
        for j, fname in enumerate(text_fields):
            n_null = txt_nulls[j]
            n_blank = txt_blanks[j]
            if n_null or n_blank:
                txt_any_missing = True
            miss_bits = []
            if n_null:
                miss_bits.append(f"nulls={self._fmt_num(n_null)}")
            if n_blank:
                miss_bits.append(f"blank={self._fmt_num(n_blank)}")
            miss_str = (", " + ", ".join(miss_bits)) if miss_bits else ""

            ctr = txt_counters[j]
            n_uniq = len(ctr)
            if n_uniq == 0:
                txt_items.append(f"{fname}[all-empty{miss_str}]")
            elif n_uniq == 1:
                only_val = next(iter(ctr))
                lbl = self._clean_snippet(only_val, MAX_CAT_LABEL_LEN)
                txt_items.append(f"{fname}[all='{lbl}'{miss_str}]")
            elif n_uniq <= MAX_CAT_VALUES_SHOWN:
                top_parts = [
                    f"{self._clean_snippet(k, MAX_CAT_LABEL_LEN)}={self._fmt_num(v)}"
                    for k, v in ctr.most_common(MAX_CAT_VALUES_SHOWN)
                ]
                txt_items.append(f"{fname}[{n_uniq} vals: {', '.join(top_parts)}{miss_str}]")
            else:
                txt_items.append(f"{fname}[{self._fmt_num(n_uniq)} unique{miss_str}]")

        return row_total, num_any_nulls, num_items, txt_any_missing, txt_items

    def _wrap_stat_block(self, label, meta_parts, items, extra_note=None):
        all_items = list(items)
        if extra_note:
            all_items.append(extra_note)
        if not all_items:
            return []
        prefix = f"        {label} ({', '.join(meta_parts)}): "
        lines = []
        chunk = max(1, STATS_PER_LINE)
        for idx in range(0, len(all_items), chunk):
            part = "; ".join(all_items[idx : idx + chunk])
            lines.append((prefix + part) if idx == 0 else ("          " + part))
        return lines

    def _stats_lines(self, obj, src, full_bound, dq, sel_n, has_joins):
        """Build numeric + categorical stats lines without letting selections mask totals."""
        if not INCLUDE_LAYER_STATS:
            return []

        num_fields, text_fields = self._stat_field_lists(obj, src, has_joins)
        if not num_fields and not text_fields:
            return []

        extra_num = 0
        if MAX_STATS_FIELDS and len(num_fields) > MAX_STATS_FIELDS:
            extra_num = len(num_fields) - MAX_STATS_FIELDS
            num_fields = num_fields[:MAX_STATS_FIELDS]

        extra_txt = 0
        if MAX_TEXT_STATS_FIELDS and len(text_fields) > MAX_TEXT_STATS_FIELDS:
            extra_txt = len(text_fields) - MAX_TEXT_STATS_FIELDS
            text_fields = text_fields[:MAX_TEXT_STATS_FIELDS]

        lines = []

        if full_bound is not None and full_bound > MAX_STATS_ROWS:
            lines.append(
                f"        stats: (skipped, {self._fmt_num(full_bound)} rows > {self._fmt_num(MAX_STATS_ROWS)})"
            )
        elif full_bound == 0:
            lines.append("        stats: (0 rows)")
        else:
            use_src = bool(src) and not has_joins
            can_cache = use_src and not dq
            cache_key = (self._norm_key(src), tuple(num_fields), tuple(text_fields)) if can_cache else None

            try:
                if cache_key and cache_key in self._stats_cache:
                    res = self._stats_cache[cache_key]
                elif use_src:
                    res = self._compute_combined_stats(
                        src, num_fields, text_fields, where_clause=dq or None
                    )
                    if can_cache:
                        self._stats_cache[cache_key] = res
                else:
                    res = self._compute_combined_stats(obj, num_fields, text_fields)

                row_total, num_nulls, num_items, txt_miss, txt_items = res
                if row_total == 0:
                    lines.append("        stats: (0 rows)")
                else:
                    base_meta = [f"n={self._fmt_num(row_total)}"]
                    if not use_src and sel_n:
                        base_meta.append("selected")
                    elif dq:
                        base_meta.append("filtered")

                    if num_items:
                        n_meta = list(base_meta) + ([] if num_nulls else ["0 nulls"])
                        extra = f"... (+{extra_num} more numeric)" if extra_num else None
                        lines.extend(self._wrap_stat_block("stats", n_meta, num_items, extra))
                    if txt_items:
                        t_meta = list(base_meta) + ([] if txt_miss else ["0 nulls"])
                        extra = f"... (+{extra_txt} more text)" if extra_txt else None
                        lines.extend(self._wrap_stat_block("cats", t_meta, txt_items, extra))
            except Exception as exc:
                self.note(f"stats {self._try(obj, 'name', '?')}", exc)

        if (
            MIN_SELECTION_STATS_ROWS is not None
            and sel_n >= MIN_SELECTION_STATS_ROWS
            and sel_n <= MAX_STATS_ROWS
            and (full_bound is None or sel_n < full_bound)
            and not has_joins
        ):
            try:
                s_total, s_num_nulls, s_num_items, _, _ = self._compute_combined_stats(
                    obj, num_fields, []
                )
                if s_total > 0 and s_num_items:
                    s_meta = [f"n={self._fmt_num(s_total)}", "selected"]
                    if not s_num_nulls:
                        s_meta.append("0 nulls")
                    lines.extend(self._wrap_stat_block("sel stats", s_meta, s_num_items))
            except Exception as exc:
                self.note(f"sel stats {self._try(obj, 'name', '?')}", exc)

        return lines

    def _renderer_summary(self, lyr, cim=None, geom_hint=None):
        sym = self._try(lyr, "symbology")
        rend = self._try(sym, "renderer") if sym is not None else None
        if rend is None:
            return None
        rtype = str(self._try(rend, "type", "?"))
        bits = [rtype]

        cfield = self._try(rend, "classificationField")
        if cfield:
            bits.append(f"field={cfield}")
            norm = self._try(rend, "normalizationField")
            if norm:
                bits.append(f"norm={norm}")
            method = self._try(rend, "classificationMethod")
            if method:
                bits.append(f"method={method}")
            bcount = self._try(rend, "breakCount")
            if bcount:
                bits.append(f"classes={bcount}")
            cbreaks = self._try(rend, "classBreaks") or []
            if cbreaks and len(cbreaks) <= MAX_BREAKS_SHOWN:
                uppers = [self._fmt_float(self._try(cb, "upperBound")) for cb in cbreaks]
                bits.append("breaks=[" + ", ".join(uppers) + "]")
        else:
            ufields = self._try(rend, "fields")
            if ufields:
                bits.append("fields=" + ",".join(str(x) for x in ufields))
                groups = self._try(rend, "groups") or []
                n_items = sum(len(self._try(g, "items") or []) for g in groups)
                if n_items:
                    bits.append(f"classes={n_items}")

        style_hint = self._cim_renderer_style(cim, geom_hint=geom_hint)
        if style_hint:
            bits.append(style_hint)

        return "renderer=" + " ".join(bits)

    def _na_layer_details(self, lyr, cim, all_map_layers):
        """Extract Network Analyst solver metadata and active sublayer counts."""
        details = []
        solver = None
        if cim is not None:
            solver = (
                self._try(cim, "solverName")
                or self._try(cim, "naLayerType")
                or self._try(self._try(cim, "solver"), "solverName")
            )
            if not solver:
                cname = type(cim).__name__
                if cname.startswith("CIM") and "NALayer" in cname:
                    solver = cname.replace("CIM", "").replace("NALayer", "") or None
            nd = (
                self._try(cim, "networkDataset")
                or self._try(self._try(cim, "networkDatasetConnection"), "dataset")
            )
            if nd:
                details.append("nd=" + self.short(nd))
        if solver:
            details.insert(0, f"solver={solver}")

        # Gather direct child sublayers (prefer lyr.listLayers(), else match prefix in map layers)
        sublayers = []
        try:
            if hasattr(lyr, "listLayers"):
                sublayers = [s for s in (lyr.listLayers() or []) if s is not lyr]
        except Exception:
            sublayers = []

        if not sublayers:
            prefix = (self._try(lyr, "longName") or self._try(lyr, "name") or "") + "\\"
            for cand in all_map_layers or []:
                clname = str(self._try(cand, "longName", "") or "")
                if clname.startswith(prefix) and "\\" not in clname[len(prefix):]:
                    sublayers.append(cand)

        if sublayers:
            sub_bits = []
            for sub in sublayers:
                sname = self._try(sub, "name", "?")
                svis = "" if self._try(sub, "visible", True) else "[off]"
                cnt_str = ""
                if not self._try(sub, "isBroken"):
                    try:
                        c = int(arcpy.management.GetCount(sub)[0])
                        cnt_str = f"={self._fmt_num(c)}"
                    except Exception:
                        cnt_str = ""
                sub_bits.append(f"{svis}{sname}{cnt_str}")
            details.append("sublayers: " + ", ".join(sub_bits))
        return details

    def _layer_lines(self, lyr, map_wkid, all_map_layers=None, include_stats=True, na_prefixes=()):
        # Check isNetworkAnalystLayer BEFORE isGroupLayer (NA layers also report isGroupLayer=True)
        kind = (
            "na" if self._try(lyr, "isNetworkAnalystLayer") else
            "group" if self._try(lyr, "isGroupLayer") else
            "basemap" if self._try(lyr, "isBasemapLayer") else
            "feature" if self._try(lyr, "isFeatureLayer") else
            "raster" if self._try(lyr, "isRasterLayer") else
            "web" if self._try(lyr, "isWebLayer") else "layer"
        )
        is_visible = bool(self._try(lyr, "visible"))
        vis = "on " if is_visible else "off"
        name = str(self._try(lyr, "longName", self._try(lyr, "name", "?")) or "?")
        is_child_sublayer = "\\" in name
        is_na_child = any(name.startswith(p) for p in na_prefixes)
        broken = " [BROKEN]" if self._try(lyr, "isBroken") else ""
        head = f"  [{vis}] {name} ({kind}){broken}"

        details = []
        src = None
        if self._supports(lyr, "DATASOURCE"):
            src = self._try(lyr, "dataSource")
            details.append("src=" + self.short(src or "?"))

        is_remote = self._is_remote(src)
        is_tiled_web = self._is_tiled_or_map_service(src)
        is_local_data = bool(src) and not is_remote and kind in ("feature", "raster") and not broken

        # Cached local describe: CRS mismatch check + geometry hint for CIM fill/outline
        geom_hint = None
        if is_local_data:
            try:
                dp = self._describe_cached(src)
                if map_wkid:
                    sr = self._desc_get(dp, "spatialReference")
                    lyr_wkid = self._try(sr, "factoryCode", 0)
                    if lyr_wkid and lyr_wkid != map_wkid:
                        details.append(f"sr=WKID {lyr_wkid} (!=map)")
                stype = str(self._desc_get(dp, "shapeType", "") or "").lower()
                if "polygon" in stype:
                    geom_hint = "polygon"
                elif "polyline" in stype or "line" in stype:
                    geom_hint = "line"
                elif "point" in stype:
                    geom_hint = "point"
            except Exception:
                pass

        src_total = None
        if is_local_data and kind == "feature":
            try:
                src_total = self._get_count_cached(src)
            except Exception:
                src_total = None

        sel_n = self._selection_count(lyr) if kind == "feature" and not broken else 0
        if sel_n:
            if src_total is not None:
                details.append(f"sel={self._fmt_num(sel_n)}/{self._fmt_num(src_total)}")
            else:
                details.append(f"sel={self._fmt_num(sel_n)}")

        dq = self._try(lyr, "definitionQuery") if self._supports(lyr, "DEFINITIONQUERY") else None
        shown_n = None
        if dq:
            details.append(f"query={dq}")
            if is_local_data and kind == "feature" and sel_n == 0:
                try:
                    shown_n = int(arcpy.management.GetCount(lyr)[0])
                    details.append(f"shown={self._fmt_num(shown_n)}")
                except Exception:
                    pass

        joins = self._find_joins(lyr) if (kind == "feature" and not broken) else []
        if joins:
            details.append("joined=" + ",".join(joins))

        # Single CIM fetch reused for fill/outline/shapes, web/basemap blend modes, Maplex weights, labels & NA
        cim = None
        fetch_cim = (
            INCLUDE_CIM_DETAILS
            and not broken
            and (
                kind in ("feature", "raster", "group", "na")
                or (kind in ("web", "basemap") and not is_child_sublayer)
            )
        )
        if fetch_cim:
            try:
                cim = lyr.getDefinition("V3")
            except Exception:
                cim = None

        if kind == "na":
            details.extend(self._na_layer_details(lyr, cim, all_map_layers))

        if self._supports(lyr, "SYMBOLOGY") and kind != "na":
            rsum = self._renderer_summary(lyr, cim=cim, geom_hint=geom_hint)
            if rsum:
                details.append(rsum)
        if self._supports(lyr, "TRANSPARENCY") and self._try(lyr, "transparency"):
            details.append(f"transparency={lyr.transparency}%")

        if cim is not None:
            for attr, label in (("blendingMode", "blend"), ("featureBlendingMode", "feat_blend")):
                val = getattr(cim, attr, None)
                if val not in (None, "None", "Normal", "Alpha"):
                    details.append(f"{label}={val}")

        # Maplex obstacle weight (even when layer's own labels are OFF!)
        if kind == "feature" and cim is not None:
            obs_w = self._maplex_obstacle_weight(cim)
            if obs_w > 0:
                details.append(f"obs_weight={obs_w}")

        lbl_sum = self._label_summary(lyr, cim=cim)
        if lbl_sum:
            details.append(lbl_sum)

        if self._try(lyr, "isTimeEnabled"):
            t = self._try(lyr, "time")
            details.append(
                f"time: start={self._try(t, 'startTimeField')} end={self._try(t, 'endTimeField')}"
            )

        # Attached charts: skip MapServer/tiled services, web/basemap/NA, and child sublayers
        if (
            kind in ("feature", "raster")
            and not is_child_sublayer
            and not is_tiled_web
            and not broken
        ):
            charts = self._chart_summaries(lyr, cim=cim)
            if charts:
                details.append("charts=[" + ", ".join(charts) + "]")

        lines = [head]
        if details:
            lines.append("        " + " | ".join(details))

        # Metadata-only remote ListFields strictly on top-level FeatureServer layers (zero row scans!)
        if (
            is_visible
            and self._is_feature_server(src)
            and not is_child_sublayer
            and kind != "basemap"
            and not broken
        ):
            try:
                rfields = arcpy.ListFields(lyr)
                fstr = self._format_fields(rfields)
                if fstr:
                    lines.append("        fields: " + fstr)
            except Exception as exc:
                self.note(f"ListFields remote {name}", exc)

        # Single-pass numeric + categorical stats on visible/selected local feature layers
        if (
            include_stats
            and INCLUDE_LAYER_STATS
            and is_local_data
            and kind == "feature"
            and not is_na_child
            and (is_visible or sel_n > 0)
        ):
            full_bound = shown_n if shown_n is not None else src_total
            lines.extend(self._stats_lines(lyr, src, full_bound, dq, sel_n, bool(joins)))

        return lines

    def _table_lines(self, tbl, include_stats=True):
        broken = " [BROKEN]" if self._try(tbl, "isBroken") else ""
        src = self._try(tbl, "dataSource")
        head = f"  [tbl] {tbl.name}{broken}"
        details = [f"src={self.short(src or '?')}"]

        is_local = bool(src) and not self._is_remote(src) and not broken
        src_total = None
        if is_local:
            try:
                src_total = self._get_count_cached(src)
            except Exception as exc:
                self.note(f"GetCount tbl {tbl.name}", exc)

        sel_n = self._selection_count(tbl) if not broken else 0
        if sel_n:
            if src_total is not None:
                details.append(f"sel={self._fmt_num(sel_n)}/{self._fmt_num(src_total)}")
            else:
                details.append(f"sel={self._fmt_num(sel_n)}")

        dq = self._try(tbl, "definitionQuery")
        if dq:
            details.append(f"query={dq}")

        shown_n = None
        if is_local:
            if dq and not sel_n:
                try:
                    shown_n = int(arcpy.management.GetCount(tbl)[0])
                    details.append(f"shown={self._fmt_num(shown_n)}")
                except Exception as exc:
                    self.note(f"GetCount tbl {tbl.name}", exc)
            elif src_total is not None:
                details.append(f"rows={self._fmt_num(src_total)}")

        joins = self._find_joins(tbl) if not broken else []
        if joins:
            details.append("joined=" + ",".join(joins))

        if not broken:
            charts = self._chart_summaries(tbl)
            if charts:
                details.append("charts=[" + ", ".join(charts) + "]")

        lines = [head, "        " + " | ".join(details)]
        if is_local:
            try:
                dp = self._describe_cached(src)
                field_str = self._format_fields(self._desc_get(dp, "fields"))
                if field_str:
                    lines.append("        fields: " + field_str)
            except Exception as exc:
                self.note(f"Describe tbl {tbl.name}", exc)
            if include_stats and INCLUDE_LAYER_STATS and sel_n > 0:
                full_bound = shown_n if shown_n is not None else src_total
                lines.extend(self._stats_lines(tbl, src, full_bound, dq, sel_n, bool(joins)))
        return lines

    # ---- layout audit (geometry, bounds, typography, pictures, overflow) ----
    def _elm_bbox(self, el, cim=None):
        """Return (x0, y0, x1, y1) bounding box in layout page units, or None."""
        if cim is not None:
            frame = self._try(cim, "frame")
            if frame is not None:
                xmin = self._try(frame, "xmin")
                ymin = self._try(frame, "ymin")
                xmax = self._try(frame, "xmax")
                ymax = self._try(frame, "ymax")
                if all(isinstance(v, (int, float)) for v in (xmin, ymin, xmax, ymax)):
                    return (float(xmin), float(ymin), float(xmax), float(ymax))

        x = self._try(el, "elementPositionX")
        y = self._try(el, "elementPositionY")
        w = self._try(el, "elementWidth")
        h = self._try(el, "elementHeight")
        if not all(isinstance(v, (int, float)) for v in (x, y, w, h)):
            return None

        x, y, w, h = float(x), float(y), float(w), float(h)
        anchor = str(self._try(cim, "anchor") or self._try(el, "anchor") or "").lower()
        if "center" in anchor:
            return (x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0)
        if "topleft" in anchor or "upper_left" in anchor:
            return (x, y - h, x + w, y)
        if "topright" in anchor or "upper_right" in anchor:
            return (x - w, y - h, x, y)
        if "bottomright" in anchor or "lower_right" in anchor:
            return (x - w, y, x, y + h)
        if "topmid" in anchor or "top_mid" in anchor:
            return (x - w / 2.0, y - h, x + w / 2.0, y)
        if "bottommid" in anchor or "bottom_mid" in anchor:
            return (x - w / 2.0, y, x + w / 2.0, y + h)
        if "leftmid" in anchor or "left_mid" in anchor:
            return (x, y - h / 2.0, x + w, y + h / 2.0)
        if "rightmid" in anchor or "right_mid" in anchor:
            return (x - w, y - h / 2.0, x, y + h / 2.0)
        return (x, y, x + w, y + h)

    def _is_out_of_bounds(self, el, page_w, page_h, cim=None):
        if not (isinstance(page_w, (int, float)) and isinstance(page_h, (int, float))):
            return False
        bbox = self._elm_bbox(el, cim=cim)
        if bbox is None:
            return False
        x0, y0, x1, y1 = bbox
        eps = BOUNDS_TOLERANCE
        return (x0 < -eps) or (y0 < -eps) or (x1 > page_w + eps) or (y1 > page_h + eps)

    def _elm_geom(self, el):
        x = self._try(el, "elementPositionX")
        y = self._try(el, "elementPositionY")
        w = self._try(el, "elementWidth")
        h = self._try(el, "elementHeight")
        if None in (x, y, w, h):
            return ""
        return f"pos=({self._fmt_float(x)}, {self._fmt_float(y)}) size={self._fmt_float(w)}x{self._fmt_float(h)}"

    def _normalize_local_uri(self, val):
        s = str(val).strip()
        if s.lower().startswith("file:///"):
            s = unquote(s[8:])
            if os.name != "nt" and not s.startswith("/"):
                s = "/" + s
        elif s.lower().startswith("file://"):
            s = unquote(s[7:])
        if not self._is_remote(s) and not os.path.isabs(s) and self.project_dir:
            cand = os.path.join(self.project_dir, s)
            if os.path.exists(cand):
                return cand
        return s

    def _picture_source(self, el, cim=None):
        """Return (raw_path_or_None, display_src) for a layout PICTURE_ELEMENT."""
        for attr in ("sourceImage", "picturePath", "filePath"):
            val = self._try(el, attr)
            if val:
                raw = self._normalize_local_uri(val)
                return raw, self.short(raw)

        if cim is not None:
            candidates = [
                self._try(cim, "sourceURI"),
                self._try(cim, "sourceURL"),
                self._try(self._try(cim, "graphic"), "sourceURL"),
                self._try(self._try(cim, "graphic"), "sourceURI"),
                self._try(self._try(self._try(cim, "graphic"), "picture"), "sourceURL"),
                self._try(self._try(self._try(cim, "graphic"), "picture"), "sourceURI"),
            ]
            for val in candidates:
                if val:
                    raw = self._normalize_local_uri(val)
                    return raw, self.short(raw)
            gsym = self._try(self._try(cim, "graphic"), "symbol")
            if gsym is not None and hasattr(gsym, "symbol"):
                gsym = gsym.symbol
            for sl in (self._try(gsym, "symbolLayers") or []):
                url = self._try(sl, "url") or self._try(sl, "sourceURL")
                if url:
                    raw = self._normalize_local_uri(url)
                    return raw, self.short(raw)
        return None, "(embedded)"

    def _picture_pixel_audit(self, raw_path, el, page_units):
        """Return pixel size, effective DPI, and [MISSING FILE]/[DISTORTED] flags."""
        if not raw_path or self._is_remote(raw_path):
            return ""
        if not os.path.isfile(raw_path):
            return "  [MISSING FILE]"

        dims = self._read_image_pixels(raw_path)
        if dims is None:
            return ""

        px_w, px_h = dims
        w = self._try(el, "elementWidth")
        h = self._try(el, "elementHeight")
        unit_scale = _UNIT_TO_INCHES.get(str(page_units or "").upper())

        dpi_bit = ""
        dist_bit = ""
        if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0:
            native_ar = px_w / float(px_h)
            placed_ar = float(w) / float(h)
            if abs(placed_ar - native_ar) / native_ar > ASPECT_TOLERANCE:
                dist_bit = " [DISTORTED]"
            if unit_scale:
                w_in = float(w) * unit_scale
                h_in = float(h) * unit_scale
                dpi_x = px_w / w_in
                dpi_y = px_h / h_in
                if abs(dpi_x - dpi_y) / max(dpi_x, dpi_y) <= ASPECT_TOLERANCE:
                    dpi_bit = f" ({int(round((dpi_x + dpi_y) / 2.0))} dpi)"
                else:
                    dpi_bit = f" ({int(round(dpi_x))}x{int(round(dpi_y))} dpi)"

        return f"  {px_w}x{px_h}px{dpi_bit}{dist_bit}"

    def _is_text_overflowing(self, el, cim=None):
        """Check arcpy TextElement.isOverflowing and CIM overflow properties."""
        if self._try(el, "isOverflowing", False):
            return True
        if cim is not None:
            for obj in (cim, self._try(cim, "graphic")):
                if obj is None:
                    continue
                for attr in ("isOverflowing", "textOverflow", "hasOverflow"):
                    if self._try(obj, attr, False):
                        return True
        return False

    def _report_layouts(self):
        try:
            layouts = self.aprx.listLayouts()
        except Exception as exc:
            self.note("listLayouts", exc)
            return 0
        if not layouts:
            return 0

        self.out(f"== Layouts ({len(layouts)}) ==")
        for lyt in layouts:
            pw = self._try(lyt, "pageWidth")
            ph = self._try(lyt, "pageHeight")
            units = self._try(lyt, "pageUnits", "")
            self.out(f"  {lyt.name}  ({pw} x {ph} {units})")

            try:
                all_elms = lyt.listElements()
            except Exception as exc:
                self.note(f"listElements {lyt.name}", exc)
                continue

            other_counts = {}
            surrounds = []

            for el in all_elms:
                etype = self._try(el, "type", "ELEMENT")
                vis_tag = "[off] " if self._try(el, "visible", True) is False else ""
                geom = self._elm_geom(el)
                geom_bit = f"  {geom}" if geom else ""

                ecim = None
                if INCLUDE_CIM_DETAILS and etype in (
                    "MAPFRAME_ELEMENT",
                    "LEGEND_ELEMENT",
                    "TEXT_ELEMENT",
                    "PICTURE_ELEMENT",
                    "CHART_ELEMENT",
                ):
                    try:
                        ecim = el.getDefinition("V3")
                    except Exception:
                        ecim = None

                oob_bit = " [OUT-OF-BOUNDS]" if self._is_out_of_bounds(el, pw, ph, cim=ecim) else ""

                if etype == "MAPFRAME_ELEMENT":
                    cam = self._try(el, "camera")
                    scale = self._try(cam, "scale")
                    heading = self._try(cam, "heading")
                    scale_str = f"  scale 1:{scale:,.0f}" if scale else ""
                    rot_str = (
                        f"  rot={self._fmt_float(heading)}deg"
                        if heading and abs(heading) > 0.01
                        else ""
                    )
                    ext_ind_str = ""
                    if ecim is not None:
                        einds = getattr(ecim, "extentIndicators", None) or []
                        ind_names = [
                            str(self._try(ei, "sourceMapFrame") or self._try(ei, "name") or "?")
                            for ei in einds
                        ]
                        if ind_names:
                            ext_ind_str = "  extent_ind=[" + ", ".join(f"'{n}'" for n in ind_names) + "]"
                    t = self._try(el, "time")
                    tinfo = ""
                    if t is not None and self._try(t, "isTimeEnabled"):
                        tinfo = (
                            f"  time {self._fmt_dt(self._try(t, 'currentTimeStart'))}"
                            f" .. {self._fmt_dt(self._try(t, 'currentTimeEnd'))}"
                        )
                    self.out(
                        f"    {vis_tag}frame '{el.name}' -> map '{self._try(self._try(el, 'map'), 'name', '(none)')}'"
                        f"{scale_str}{rot_str}{geom_bit}{ext_ind_str}{tinfo}{oob_bit}"
                    )

                elif etype == "LEGEND_ELEMENT":
                    items = self._try(el, "items") or []
                    item_names = [
                        f"{'[off]' if self._try(it, 'visible', True) is False else ''}{self._try(it, 'name', '?')}"
                        for it in items
                    ]
                    cols = getattr(ecim, "columnCount", None) if ecim is not None else None
                    col_bit = f"  cols={cols}" if cols else ""
                    title = self._try(el, "title")
                    title_bit = f"  title='{self._clean_snippet(title, 40)}'" if title else ""
                    self.out(
                        f"    {vis_tag}legend '{el.name}'{title_bit}{col_bit}{geom_bit}{oob_bit} | "
                        f"items({len(item_names)}): {', '.join(item_names) or '(none)'}"
                    )

                elif etype == "TEXT_ELEMENT":
                    raw_txt = self._try(el, "text", "")
                    cim_tsym = self._try(self._try(ecim, "graphic"), "symbol") if ecim is not None else None
                    font_str = self._format_text_style(raw_text=raw_txt, cim_text_sym=cim_tsym)
                    font_bit = f"  font={font_str}" if font_str else ""
                    ovf_bit = " [OVERFLOW!]" if self._is_text_overflowing(el, cim=ecim) else ""
                    snippet = self._clean_snippet(raw_txt, MAX_TEXT_SNIPPET, strip_fmt_tags=True)
                    self.out(
                        f"    {vis_tag}text '{el.name}'{geom_bit}{font_bit}{oob_bit}{ovf_bit}: \"{snippet}\""
                    )

                elif etype == "PICTURE_ELEMENT":
                    raw_pic, src_pic = self._picture_source(el, cim=ecim)
                    px_bit = self._picture_pixel_audit(raw_pic, el, units)
                    self.out(f"    {vis_tag}picture '{el.name}'{geom_bit}{px_bit}{oob_bit}  src={src_pic}")

                elif etype == "CHART_ELEMENT":
                    cname = self._try(self._try(el, "chart"), "title") or self._try(
                        self._try(el, "chart"), "name", ""
                    )
                    cbit = f" -> '{cname}'" if cname else ""
                    self.out(f"    {vis_tag}chart '{el.name}'{cbit}{geom_bit}{oob_bit}")

                elif etype == "MAPSURROUND_ELEMENT":
                    surrounds.append(f"{vis_tag}{el.name}{oob_bit}")
                else:
                    other_counts[etype] = other_counts.get(etype, 0) + 1

            if surrounds:
                self.out(f"    surrounds: {', '.join(surrounds)}")
            if other_counts:
                summary = ", ".join(f"{k}={v}" for k, v in sorted(other_counts.items()))
                self.out(f"    other elements: {summary}")
        self.out()
        return len(layouts)

    # ---- project maps & connections -----------------------------------------
    def report_project_header(self):
        aprx_path = self._try(self.aprx, "filePath", "?")
        saved_str, is_stale = self._aprx_save_status()
        self._aprx_stale = is_stale
        stale_flag = "  [older than gdb/files - remember Ctrl+S]" if is_stale else ""
        active_view_str = self._format_active_view()

        self.out("== Project ==")
        self.out(f"aprx          {aprx_path}")
        self.out(f"aprx saved    {saved_str}{stale_flag}")
        self.out(f"project dir   {self.project_dir}")
        self.out(f"default gdb   {self.short(self._try(self.aprx, 'defaultGeodatabase', '(none)'))}")
        active_map = self._try(self.aprx, "activeMap")
        self.out(f"active map    {self._try(active_map, 'name', '(none)')}")
        self.out(f"active view   {active_view_str}")

        folders = []
        proj_case = os.path.normcase(os.path.normpath(self.project_dir))
        for fc in (self._try(self.aprx, "folderConnections") or []):
            if not isinstance(fc, dict):
                continue
            cstr = fc.get("connectionString")
            if not cstr:
                continue
            if os.path.normcase(os.path.normpath(cstr)) != proj_case:
                folders.append(cstr)
        if folders:
            self.out("folders       " + "; ".join(folders))
        self.out()
        return os.path.basename(str(aprx_path)), active_view_str

    def report_maps_and_layouts(self):
        maps = self.aprx.listMaps()
        active_names = self._active_map_names(maps)
        total_layers = 0
        total_tables = 0

        for m in maps:
            sr = self._try(m, "spatialReference")
            sr_name = self._try(sr, "name", "?")
            wkid = self._try(sr, "factoryCode", 0)
            include_map_stats = (not STATS_ACTIVE_MAP_ONLY) or (m.name in active_names)
            self.out(f"== Map: {m.name}  (sr: {sr_name}, WKID {wkid}) ==")

            map_meta = []
            rs = self._try(m, "referenceScale")
            if rs:
                map_meta.append(f"ref scale 1:{rs:,.0f}")
            if INCLUDE_CIM_DETAILS:
                try:
                    mcim = m.getDefinition("V3")
                    gpp = getattr(mcim, "generalPlacementProperties", None)
                    if gpp is not None:
                        gname = type(gpp).__name__
                        if "Maplex" in gname:
                            map_meta.append("label_engine=Maplex")
                        elif "Standard" in gname:
                            map_meta.append("label_engine=Standard")
                except Exception:
                    pass
            try:
                bms = [b.name for b in m.listBookmarks()]
                if bms:
                    map_meta.append("bookmarks: " + ", ".join(bms))
            except Exception as exc:
                self.note(f"listBookmarks {m.name}", exc)
            if not include_map_stats and INCLUDE_LAYER_STATS:
                map_meta.append("stats=skipped (inactive map)")
            if map_meta:
                self.out("  " + " | ".join(map_meta))

            try:
                layers = m.listLayers()
            except Exception as exc:
                self.note(f"listLayers {m.name}", exc)
                layers = []

            na_prefixes = tuple(
                str(self._try(l, "longName", self._try(l, "name", ""))) + "\\"
                for l in layers
                if self._try(l, "isNetworkAnalystLayer")
            )

            total_layers += len(layers)
            if not layers:
                self.out("  (no layers)")
            for lyr in layers:
                try:
                    for line in self._layer_lines(
                        lyr,
                        wkid,
                        all_map_layers=layers,
                        include_stats=include_map_stats,
                        na_prefixes=na_prefixes,
                    ):
                        self.out(line)
                except Exception as exc:
                    self.note(f"layer {self._try(lyr, 'name', '?')}", exc)

            try:
                tables = m.listTables()
                total_tables += len(tables)
                for tbl in tables:
                    for line in self._table_lines(tbl, include_stats=include_map_stats):
                        self.out(line)
            except Exception as exc:
                self.note(f"listTables {m.name}", exc)
            self.out()

        n_layouts = self._report_layouts()
        return len(maps), total_layers, total_tables, n_layouts

    # ---- project files ------------------------------------------------------
    def report_files(self):
        self.out("== Files in <project> ==")
        try:
            entries = sorted(
                os.scandir(self.project_dir),
                key=lambda e: (not e.is_dir(), e.name.lower()),
            )
        except OSError as exc:
            self.note("scandir project_dir", exc)
            return 0

        shown = 0
        for entry in entries:
            if self._is_ignored_project_entry(entry.name):
                continue
            shown += 1
            if entry.is_dir():
                self.out(f"  {entry.name}/")
            else:
                try:
                    st = entry.stat()
                    mtime = dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                    self.out(f"  {entry.name}  {self._fmt_size(st.st_size)}  {mtime}")
                except OSError:
                    self.out(f"  {entry.name}")
        if shown == 0:
            self.out("  (no user files)")
        self.out()
        return shown

    # ---- orchestrator -------------------------------------------------------
    def run(self):
        t0 = time.perf_counter()
        if arcpy is None:
            raise SystemExit("arcpy not found - run this inside ArcGIS Pro's Python window.")

        self._progress(f"[ArcGIS Pro State Reporter v{__version__}] Starting probe...")
        self.resolve_project()
        report_path = os.path.join(self.project_dir, REPORT_FILENAME)

        self.out(f"##### ArcGIS Pro State Report (v{__version__}) #####")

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
        text = "\n".join(self.lines) + "\n"

        try:
            with open(report_path, "w", encoding="utf-8") as f:
                f.write(text)
            elapsed = time.perf_counter() - t0
            size_str = self._fmt_size(len(text.encode("utf-8")))
            self._progress(
                f"[ArcGIS Pro State Reporter v{__version__}] Done ({elapsed:.2f}s, {size_str}) -> {report_path}"
            )
            if self.notes:
                self._progress(
                    f"  Warning: {len(self.notes)} non-fatal inspection note(s) logged in report."
                )
        except OSError as exc:
            self._progress(
                f"[ArcGIS Pro State Reporter v{__version__}] ERROR: Could not write {report_path}: {exc}"
            )


ArcGISProStateExporter = ArcGISProStateReporter  # Backwards-compatible alias


def run():
    """Run the state reporter against the currently open ArcGIS Pro project."""
    return ArcGISProStateReporter().run()


def main():
    run()


if __name__ == "__main__":
    main()
