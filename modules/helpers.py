# -*- coding: utf-8 -*-
"""Shared formatting, path, URL classification, and cached arcpy helpers."""

import datetime as dt
import math
import os
import re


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
