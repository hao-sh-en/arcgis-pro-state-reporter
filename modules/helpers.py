# -*- coding: utf-8 -*-
"""Shared formatting, path, URL classification, and cached arcpy helpers."""

import datetime as dt
import math
import ntpath
import os
import posixpath
import re

_SDE_CONN_STR_RE = re.compile(
    r"(?:^|[;,\s])(?:SERVER|INSTANCE|DB_CONNECTION_PROPERTIES)\s*=",
    re.IGNORECASE,
)
_DATASET_KEY_RE = re.compile(
    r"(?:^|[;,])\s*(?:Dataset|FeatureClass|Table)\s*=\s*([^;,\r\n]+)",
    re.IGNORECASE,
)
_URL_TOKEN_RE = re.compile(
    r"(?<=[?&])([^&#=?\s]*(?:token|key|sig|signature|secret|password))=([^&#]*)",
    re.IGNORECASE,
)
_HTTP_URL_RE = re.compile(r"https?://[^\s\"'<>)\]|]+", re.IGNORECASE)
_CONN_SECRET_KEYS = frozenset({
    "server",
    "instance",
    "user",
    "password",
    "encrypted_password",
    "db_connection_properties",
})
_CONN_VAL_PAT = r'(?:"[^"\r\n]*"|\'[^\'\r\n]*\'|\{[^}\r\n]*\}|[^;,\s"\'|\]=]*=*)'
_CONN_PAIR_RE = re.compile(rf"([A-Za-z_][A-Za-z0-9_]*)=({_CONN_VAL_PAT})")
_CONN_BLOCK_RE = re.compile(
    rf"(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]*={_CONN_VAL_PAT}"
    rf"(?:[;,][A-Za-z_][A-Za-z0-9_]*={_CONN_VAL_PAT})+"
)
_PASSWORD_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(PASSWORD|ENCRYPTED_PASSWORD)"
    r"(\s*=\s*)"
    r'(?:"[^"\r\n]*"|\'[^\'\r\n]*\'|[^\s;,\r\n"\'|\]]*)',
    re.IGNORECASE,
)
_QUOTED_SDE_PATH_RE = re.compile(
    r"""(?<=["'])((?:[A-Za-z]:[\\/]|\\\\|/|%USERPROFILE%[\\/]|<project>[\\/])[^"'<>|\r\n]*?[\\/])([^\\/"'<>|*?:\r\n]+\.sde)(?=[\\/]|["'])""",
    re.IGNORECASE,
)
_SDE_FILENAME_RE = re.compile(
    r"""(?<![A-Za-z0-9_])[^\s"'<>|*?=(\[{}),;:/\\.][^\s"'<>|*?=(\[{}),;:/\\]*\.sde(?=$|[^A-Za-z0-9_])""",
    re.IGNORECASE,
)


class HelpersMixin:
    """Base helpers and dynamic config/arcpy accessors for ArcGISProStateReporter."""

    _GLOBAL_REF = {}

    @classmethod
    def _cfg(cls, name):
        """Read a global configuration constant live from the entrypoint module."""
        return cls._GLOBAL_REF[name]

    @classmethod
    def _arcpy(cls):
        """Read the live arcpy reference from the entrypoint module."""
        return cls._GLOBAL_REF.get("arcpy")

    # ---- terminal progress & report helpers ---------------------------------
    @staticmethod
    def _progress(msg):
        print(msg, flush=True)

    def out(self, text=""):
        self.lines.append(text)

    def note(self, where, exc):
        msg = f"{where}: {type(exc).__name__}: {exc}"
        self.notes.append(self._scrub_sde_filenames(msg))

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
    def _is_memory_source(path):
        if not path:
            return False
        s = str(path).strip().lower().replace("/", "\\")
        return s in ("memory", "in_memory") or s.startswith(("memory\\", "in_memory\\"))

    @classmethod
    def _iter_conn_nodes(cls, node):
        """Yield a connectionProperties dict and any nested source/destination dicts."""
        if not isinstance(node, dict):
            return
        yield node
        for key in ("source", "destination"):
            child = node.get(key)
            if isinstance(child, dict):
                yield from cls._iter_conn_nodes(child)

    @staticmethod
    def _is_sde_source_str(path):
        if not path:
            return False
        s = str(path).strip()
        if not s:
            return False
        if _SDE_CONN_STR_RE.search(s):
            return True
        parts = re.split(r"[\\/]+", s)
        return any(part.lower().endswith(".sde") for part in parts if part)

    @staticmethod
    def _node_is_sde(node):
        if not isinstance(node, dict):
            return False
        wf = node.get("workspace_factory")
        if wf is not None and str(wf).strip().lower() == "sde":
            return True
        ci = node.get("connection_info")
        if isinstance(ci, dict):
            ci_keys = {str(k).strip().lower() for k in ci.keys()}
            if "server" in ci_keys or "instance" in ci_keys:
                return True
        return False

    @classmethod
    def _iter_conn_leaves(cls, node):
        """Yield leaf connectionProperties dicts (those without nested source/destination)."""
        if not isinstance(node, dict):
            return
        children = [node[k] for k in ("source", "destination") if isinstance(node.get(k), dict)]
        if not children:
            yield node
        else:
            for child in children:
                yield from cls._iter_conn_leaves(child)

    @classmethod
    def _source_kind(cls, src, conn=None):
        """Classify a layer/table source as 'web', 'database', 'local', or 'unknown'.

        Only 'local' sources may be counted (GetCount) or scanned (SearchCursor).
        """
        if cls._is_remote(src):
            return "web"

        saw_database = False
        saw_web = False
        for node in cls._iter_conn_nodes(conn):
            if cls._node_is_sde(node):
                saw_database = True
            ci = node.get("connection_info")
            if isinstance(ci, dict):
                ci_keys = {str(k).strip().lower() for k in ci.keys()}
                if "url" in ci_keys:
                    saw_web = True
        if saw_database:
            return "database"
        if saw_web:
            return "web"

        if cls._is_sde_source_str(src):
            return "database"

        if cls._is_memory_source(src):
            return "local"

        if src:
            s = str(src).strip()
            if s and (ntpath.isabs(s) or posixpath.isabs(s) or os.path.isabs(s)):
                return "local"

        return "unknown"

    @classmethod
    def _is_local_joined_to_database(cls, src, conn=None):
        """Return True when a local layer/table is joined to an enterprise database table."""
        if cls._source_kind(src, conn=None) != "local":
            return False
        if not (isinstance(conn, dict) and "source" in conn and "destination" in conn):
            return False
        if cls._source_kind(src, conn=conn) != "database":
            return False
        return any(not cls._node_is_sde(leaf) for leaf in cls._iter_conn_leaves(conn))

    @classmethod
    def _format_database_source(cls, src, conn=None):
        """Format an enterprise database source as '<database>\\<dataset>' without leaking secrets."""
        s = str(src or "").strip()
        if s:
            # 1. Path containing a .sde component: keep everything after the .sde segment
            parts = [p for p in re.split(r"[\\/]+", s) if p]
            for idx, part in enumerate(parts):
                if part.lower().endswith(".sde"):
                    tail = "\\".join(parts[idx + 1 :])
                    return f"<database>\\{tail}" if tail else "<database>"

            # 2. Connection string with Dataset=...
            m_ds = _DATASET_KEY_RE.search(s)
            if m_ds:
                ds_name = m_ds.group(1).strip()
                if ds_name:
                    return f"<database>\\{ds_name}"

        # 3. Check connectionProperties for a dataset name
        for node in cls._iter_conn_nodes(conn):
            ds = node.get("dataset")
            if ds and not cls._is_sde_source_str(ds):
                return f"<database>\\{str(ds).strip()}"

        # 4. Neutral path fallback (e.g., workspace_factory='SDE' with a non-.sde path)
        if s and not _SDE_CONN_STR_RE.search(s):
            parts = [p for p in re.split(r"[\\/]+", s) if p]
            if parts:
                return f"<database>\\{parts[-1]}"

        return "<database>"

    @staticmethod
    def _item_get(item, *keys, default=None):
        """Read the first non-None key/attribute from a dict or object."""
        if item is None:
            return default
        if isinstance(item, dict):
            for k in keys:
                if k in item and item[k] is not None:
                    return item[k]
            return default
        for k in keys:
            try:
                v = getattr(item, k)
                if v is not None:
                    return v
            except Exception:
                pass
        return default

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
    def _norm_field_token(value):
        return re.sub(r"[^a-z0-9]", "", str(value or "").lower())

    @classmethod
    def _is_sensitive_field(cls, name):
        """Return True when a field name looks like PII/contact/credential data."""
        if not cls._cfg("HIDE_SENSITIVE_FIELDS"):
            return False
        base = str(name or "").rsplit(".", 1)[-1]
        norm = cls._norm_field_token(base)
        if not norm:
            return False
        names = {
            tok
            for x in cls._cfg("SENSITIVE_FIELD_NAMES")
            for tok in (cls._norm_field_token(x),)
            if tok
        }
        if norm in names:
            return True
        subs = tuple(
            tok
            for x in cls._cfg("SENSITIVE_FIELD_SUBSTRINGS")
            for tok in (cls._norm_field_token(x),)
            if tok
        )
        return any(sub in norm for sub in subs)

    @staticmethod
    def _scrub_sde_filenames(text):
        """Replace .sde connection filenames with '<database>.sde'."""
        if not text:
            return text
        out = _QUOTED_SDE_PATH_RE.sub(r"\1<database>.sde", str(text))
        return _SDE_FILENAME_RE.sub("<database>.sde", out)

    @classmethod
    def _scrub_text(cls, text, home_dir=None):
        """Scrub home directory paths, URL secret query params, DB connection secrets, and .sde filenames."""
        if not text:
            return text
        out = str(text)

        # 1. Replace user's home folder with %USERPROFILE% (case-insensitive, either slash, full segment)
        home = home_dir if home_dir is not None else os.path.expanduser("~")
        if home and home != "~":
            home_clean = str(home).rstrip("/\\")
            if home_clean:
                parts = [p for p in re.split(r"[\\/]+", home_clean) if p]
                if parts:
                    if home_clean.startswith(("\\\\", "//")):
                        leading = r"[\\/]{2}"
                    elif home_clean.startswith(("/", "\\")):
                        leading = r"[\\/]"
                    else:
                        leading = ""
                    pat_body = leading + r"[\\/]+".join(re.escape(p) for p in parts)
                    home_re = re.compile(
                        r"(?<![A-Za-z0-9_.-])" + pat_body + r"(?=$|[\\/\s\"'`,;)\]>}])",
                        re.IGNORECASE,
                    )
                    out = home_re.sub(lambda _m: "%USERPROFILE%", out)

        # 2. Replace sensitive URL query parameter values with <hidden>
        def _scrub_url(match):
            return _URL_TOKEN_RE.sub(r"\1=<hidden>", match.group(0))

        out = _HTTP_URL_RE.sub(_scrub_url, out)

        # 3. Replace DB connection-string secrets (only when 2+ KEY=value pairs are joined by , or ; with no spaces)
        def _scrub_conn_block(match):
            def _scrub_pair(pair_match):
                key = pair_match.group(1)
                if key.lower() in _CONN_SECRET_KEYS:
                    return f"{key}=<hidden>"
                return pair_match.group(0)

            return _CONN_PAIR_RE.sub(_scrub_pair, match.group(0))

        out = _CONN_BLOCK_RE.sub(_scrub_conn_block, out)

        # 4. Always redact PASSWORD / ENCRYPTED_PASSWORD values, quoted or unquoted
        out = _PASSWORD_SECRET_RE.sub(r"\1\2<hidden>", out)

        # 5. Redact .sde connection filenames
        out = cls._scrub_sde_filenames(out)
        return out

    @classmethod
    def _is_ignored_project_entry(cls, name):
        low = str(name).lower()
        if low in cls._cfg("IGNORE_PROJECT_ENTRIES"):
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

    @classmethod
    def _is_geographic_sr(cls, sr=None, coords=()):
        """Return True if spatialReference (or coordinate values) represent geographic degrees."""
        if sr is not None:
            stype = str(cls._try(sr, "type", "") or "").lower()
            if "geographic" in stype:
                return True
            if "projected" in stype:
                return False
            wkid = cls._try(sr, "factoryCode", 0)
            if wkid in (4326, 4269, 4267, 4152):
                return True
            lunit = cls._try(sr, "linearUnitName", "")
            aunit = cls._try(sr, "angularUnitName", "")
            if aunit and not lunit:
                return True
            if lunit:
                return False
        nums = []
        for c in coords or ():
            try:
                nums.append(float(c))
            except (TypeError, ValueError):
                pass
        if nums and all(abs(v) <= 180.0 for v in nums):
            if any(abs(v - round(v)) > 1e-4 for v in nums):
                return True
        return False

    @staticmethod
    def _fmt_coord(val, is_geo=False):
        """Format a map coordinate cleanly (5 decimals for degrees, integer/1-dec for projected)."""
        try:
            f = float(val)
            if math.isnan(f) or math.isinf(f):
                return str(f)
            if is_geo:
                return f"{f:.5f}"
            if abs(f) >= 1000.0 or abs(f - round(f)) < 0.05:
                return str(int(round(f)))
            return f"{round(f, 1):g}"
        except (TypeError, ValueError):
            return str(val)

    def _format_camera_geometry(self, cam, sr=None, include_extent=True):
        """Return (center_str, extent_str) from an ArcPy Camera object."""
        if cam is None:
            return "", ""
        cx = self._try(cam, "X")
        cy = self._try(cam, "Y")
        ext = None
        if hasattr(cam, "getExtent"):
            try:
                ext = cam.getExtent()
            except Exception:
                ext = None

        xmin = self._try(ext, "XMin") if ext is not None else None
        ymin = self._try(ext, "YMin") if ext is not None else None
        xmax = self._try(ext, "XMax") if ext is not None else None
        ymax = self._try(ext, "YMax") if ext is not None else None
        has_ext = all(isinstance(v, (int, float)) for v in (xmin, ymin, xmax, ymax))

        if (not isinstance(cx, (int, float)) or not isinstance(cy, (int, float))) and has_ext:
            cx = (float(xmin) + float(xmax)) / 2.0
            cy = (float(ymin) + float(ymax)) / 2.0

        if sr is None and ext is not None:
            sr = self._try(ext, "spatialReference")

        sample_coords = [v for v in (cx, cy, xmin, ymin, xmax, ymax) if isinstance(v, (int, float))]
        is_geo = self._is_geographic_sr(sr, coords=sample_coords)

        center_str = ""
        if isinstance(cx, (int, float)) and isinstance(cy, (int, float)):
            center_str = f"center=({self._fmt_coord(cx, is_geo)}, {self._fmt_coord(cy, is_geo)})"

        extent_str = ""
        if include_extent and has_ext:
            extent_str = (
                f"extent=({self._fmt_coord(xmin, is_geo)}, {self._fmt_coord(ymin, is_geo)}, "
                f"{self._fmt_coord(xmax, is_geo)}, {self._fmt_coord(ymax, is_geo)})"
            )
        return center_str, extent_str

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

    @classmethod
    def _rnd(cls, val):
        try:
            return round(float(val), cls._cfg("EXTENT_DECIMALS"))
        except (TypeError, ValueError):
            return val

    @classmethod
    def _clean_snippet(cls, text, max_len, strip_fmt_tags=False):
        if not text:
            return ""
        s = str(text)
        if strip_fmt_tags:
            s = cls._cfg("_ARC_FMT_TAG_RE").sub("", s)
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
        arcpy_mod = self._arcpy()
        try:
            res = (arcpy_mod.da.Describe(path), True)
        except Exception:
            res = (arcpy_mod.Describe(path), False)
        self._desc_cache[key] = res
        return res

    def _get_count_cached(self, path):
        """Cached GetCount for local dataset paths."""
        key = self._norm_key(path)
        if key in self._count_cache:
            return self._count_cache[key]
        val = int(self._arcpy().management.GetCount(path)[0])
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
        max_shown = self._cfg("MAX_FIELDS_SHOWN")
        if max_shown and len(pairs) > max_shown:
            shown = pairs[:max_shown]
            extra = len(pairs) - max_shown
            return ", ".join(f"{n}:{t}" for n, t in shown) + f", ... (+{extra} more)"
        return ", ".join(f"{n}:{t}" for n, t in pairs)

    def _format_fields(self, raw_fields):
        fields = self._user_fields(raw_fields)
        pairs = [(f.name, f.type) for f in fields]
        return self._format_field_pairs(pairs)
