# -*- coding: utf-8 -*-
"""Geodatabase discovery, dataset inspection, NetworkDatasets, and schema deduplication."""

import datetime as dt
import math
import os


class GeodatabasesMixin:
    """Inventories local file geodatabases with schema deduplication."""

    def list_gdbs(self):
        seen = set()
        gdbs = []

        def add_gdb(path):
            if not path or self._is_sde_source_str(path) or not os.path.isdir(path):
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

    @classmethod
    def _datasets_in(cls, gdb):
        """Walk FeatureDatasets, FeatureClasses, Tables, RasterDatasets, and NetworkDatasets."""
        feature_datasets = []
        items = []
        gdb_norm = os.path.normcase(os.path.normpath(gdb))
        for dirpath, dirnames, filenames in cls._arcpy().da.Walk(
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

        if not self._cfg("DEDUPLICATE_SCHEMAS") or len(pairs) < self._cfg("SCHEMA_DEDUP_MIN_FIELDS"):
            return self._format_field_pairs(pairs)

        if pairs in seen_schemas:
            base_label = seen_schemas[pairs]
            return f"(same as {base_label}, {len(pairs)} fields)"

        min_base = self._cfg("SCHEMA_SUPERSET_MIN_BASE")
        max_added = self._cfg("SCHEMA_SUPERSET_MAX_ADDED")
        pair_set = set(pairs)
        best_base = None
        best_base_len = 0
        for base_pairs, base_label in seen_schemas.items():
            blen = len(base_pairs)
            if blen < min_base or blen >= len(pairs):
                continue
            added_n = len(pairs) - blen
            if added_n > max_added:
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

        # NetworkDataset has no row count — report clean structured network metadata
        if dtype == "NetworkDataset":
            self._report_network_dataset(rel_name, desc_pair, path=path)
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
            if ext is not None:
                xmin = self._try(ext, "XMin")
                xmax = self._try(ext, "XMax")
                ymin = self._try(ext, "YMin")
                ymax = self._try(ext, "YMax")
                if all(
                    isinstance(v, (int, float)) and not (math.isnan(float(v)) or math.isinf(float(v)))
                    for v in (xmin, xmax, ymin, ymax)
                ):
                    self.out(
                        f"      extent: X {self._rnd(xmin)} .. {self._rnd(xmax)}  "
                        f"Y {self._rnd(ymin)} .. {self._rnd(ymax)}"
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

        if dtype == "Table":
            self._report_table_preview(path, rel_name, self._desc_get(desc_pair, "fields"), count)

    @staticmethod
    def _normalize_elevation_model(val):
        if val is None:
            return None
        s = str(val).strip()
        if not s:
            return None
        low = s.lower().replace("_", "").replace(" ", "")
        if low in ("none", "noelevation"):
            return "NO_ELEVATION"
        if low == "elevationfields":
            return "ELEVATION_FIELDS"
        if low == "zcoordinates":
            return "Z_COORDINATES"
        return s

    @staticmethod
    def _parse_built_flag(built_val, status_val=None):
        if isinstance(built_val, bool):
            return built_val
        if built_val is not None:
            low = str(built_val).strip().lower()
            if low in ("true", "1", "yes", "built"):
                return True
            if low in ("false", "0", "no", "unbuilt", "notbuilt"):
                return False
        if isinstance(status_val, bool):
            return status_val
        if status_val is not None:
            low = str(status_val).strip().lower()
            if low:
                return ("unbuilt" not in low) and (low not in ("false", "0", "no", "notbuilt"))
        return None

    def _extract_travel_mode_names(self, raw_tm):
        names = []
        if isinstance(raw_tm, dict):
            names = [str(k) for k in raw_tm.keys()]
        elif raw_tm:
            for tm in raw_tm:
                nm = self._item_get(tm, "name", "Name", "travelModeName", default=None)
                names.append(str(nm) if nm is not None else str(tm))
        return names

    def _report_network_dataset(self, rel_name, desc_pair, path=None):
        """Format NetworkDataset metadata cleanly without dumping raw Python dicts."""
        built = self._parse_built_flag(
            self._desc_get(desc_pair, "isBuilt"),
            self._desc_get(desc_pair, "buildStatus"),
        )
        elev = self._normalize_elevation_model(self._desc_get(desc_pair, "elevationModel"))
        tmode_names = self._extract_travel_mode_names(self._desc_get(desc_pair, "travelModes"))
        raw_attrs = list(self._desc_get(desc_pair, "attributes") or [])

        def _attrs_have_usage(attr_list):
            return any(
                self._item_get(a, "usageType", "UsageType", "attributeUsageType", default=None)
                for a in (attr_list or [])
            )

        arcpy_mod = self._arcpy()
        # arcpy.da.Describe omits isBuilt, travelModes, and attribute usageType on NetworkDatasets
        # in ArcGIS Pro 3.x; fall back cleanly to classic Describe / nax / na.GetTravelModes.
        if path and arcpy_mod is not None:
            need_classic = (
                built is None
                or elev is None
                or not tmode_names
                or not raw_attrs
                or not _attrs_have_usage(raw_attrs)
            )
            if need_classic and desc_pair[1] and hasattr(arcpy_mod, "Describe"):
                try:
                    classic = arcpy_mod.Describe(path)
                    if built is None:
                        built = self._parse_built_flag(
                            self._try(classic, "isBuilt"),
                            self._try(classic, "buildStatus"),
                        )
                    if elev is None:
                        elev = self._normalize_elevation_model(self._try(classic, "elevationModel"))
                    if not tmode_names:
                        tmode_names = self._extract_travel_mode_names(self._try(classic, "travelModes"))
                    classic_attrs = list(self._try(classic, "attributes") or [])
                    if classic_attrs and (not raw_attrs or not _attrs_have_usage(raw_attrs)):
                        raw_attrs = classic_attrs
                except Exception:
                    pass

            if (built is None or not tmode_names) and hasattr(arcpy_mod, "nax"):
                nd_cls = self._try(arcpy_mod.nax, "NetworkDataset")
                if nd_cls is not None:
                    try:
                        nds = nd_cls(path)
                        if built is None:
                            built = self._parse_built_flag(self._try(nds, "isBuilt"))
                        if not tmode_names:
                            tmode_names = self._extract_travel_mode_names(self._try(nds, "travelModes"))
                    except Exception:
                        pass

            if not tmode_names and hasattr(arcpy_mod, "na"):
                get_tm = self._try(arcpy_mod.na, "GetTravelModes")
                if callable(get_tm):
                    try:
                        tmode_names = self._extract_travel_mode_names(get_tm(path))
                    except Exception:
                        pass

        head_bits = [f"  {rel_name}  [NetworkDataset]"]
        if built is not None:
            head_bits.append(f"built={'yes' if built else 'no'}")
        if elev is not None:
            head_bits.append(f"elevation={elev}")
        if tmode_names:
            head_bits.append(f"travel_modes=[{', '.join(tmode_names)}]")
        else:
            head_bits.append("travel_modes=NONE")
        self.out("  ".join(head_bits))

        sr = self._desc_get(desc_pair, "spatialReference")
        if sr is not None:
            self.out(f"      sr: {self._try(sr, 'name', '?')} (WKID {self._try(sr, 'factoryCode', 0)})")

        edges = [
            str(self._item_get(e, "name", "Name", "sourceName", default=e))
            for e in (self._desc_get(desc_pair, "edgeSources") or [])
        ]
        juncs = [
            str(self._item_get(j, "name", "Name", "sourceName", default=j))
            for j in (self._desc_get(desc_pair, "junctionSources") or [])
        ]
        turns = [
            str(self._item_get(t, "name", "Name", "sourceName", default=t))
            for t in (self._desc_get(desc_pair, "turnSources") or [])
        ]

        costs = []
        restrictions = []
        other_attrs = []
        for a in raw_attrs:
            aname = str(self._item_get(a, "name", "Name", default="?"))
            usage = str(self._item_get(a, "usageType", "UsageType", "attributeUsageType", default="") or "")
            adtype = str(
                self._item_get(a, "dataType", "DataType", "attributeDataType", "units", default="") or ""
            )
            ulow = usage.lower()
            if "cost" in ulow:
                costs.append(f"{aname} ({adtype})" if adtype else aname)
            elif "restriction" in ulow:
                restrictions.append(aname)
            else:
                other_attrs.append(f"{aname} ({usage})" if usage else aname)

        summary_bits = []
        if edges:
            summary_bits.append("edges=" + ", ".join(edges))
        if juncs:
            summary_bits.append("junctions=" + ", ".join(juncs))
        if turns:
            summary_bits.append("turns=" + ", ".join(turns))
        if costs:
            summary_bits.append("costs=[" + ", ".join(costs[:8]) + "]")
        if restrictions:
            summary_bits.append("restrictions=[" + ", ".join(restrictions[:8]) + "]")
        if other_attrs:
            summary_bits.append("attrs=[" + ", ".join(other_attrs[:8]) + "]")
        if summary_bits:
            self.out("      " + " | ".join(summary_bits))

    def _format_preview_cell(self, val, max_len, col_name=None):
        if val is None:
            return ""
        if isinstance(val, bool):
            return "True" if val else "False"
        if isinstance(val, int) and col_name and "year" in str(col_name).lower() and 1800 <= val <= 2200:
            return str(val)
        if isinstance(val, (int, float)):
            return self._fmt_stat_val(val)
        if isinstance(val, dt.datetime):
            return self._fmt_dt(val)
        return self._clean_snippet(val, max_len)

    def _report_table_preview(self, path, rel_name, raw_fields, count):
        """Print a compact tabular preview for small standalone GDB tables."""
        preview_on = (
            self._preview_small_tables
            if self._preview_small_tables is not None
            else self._cfg("PREVIEW_SMALL_TABLES")
        )
        max_rows = (
            self._max_table_preview_rows
            if self._max_table_preview_rows is not None
            else self._cfg("MAX_TABLE_PREVIEW_ROWS")
        )
        if not preview_on or not max_rows or count is None or count <= 0 or count > max_rows:
            return

        fields = self._user_fields(raw_fields)
        if not fields:
            return

        max_cols = self._cfg("MAX_TABLE_PREVIEW_COLS")
        extra_cols = 0
        if max_cols and len(fields) > max_cols:
            extra_cols = len(fields) - max_cols
            fields = fields[:max_cols]

        col_names = [f.name for f in fields]
        sensitive_mask = [self._is_sensitive_field(c) for c in col_names]
        visible_cols = [c for c, is_s in zip(col_names, sensitive_mask) if not is_s]
        if not visible_cols:
            return

        max_cell_len = self._cfg("MAX_TABLE_PREVIEW_CELL_LEN")
        rows = []
        try:
            with self._arcpy().da.SearchCursor(path, visible_cols) as cur:
                for row in cur:
                    vis_iter = iter(row)
                    formatted = []
                    for col_name, is_s in zip(col_names, sensitive_mask):
                        if is_s:
                            formatted.append("<hidden>")
                        else:
                            formatted.append(
                                self._format_preview_cell(next(vis_iter), max_cell_len, col_name=col_name)
                            )
                    rows.append(formatted)
                    if len(rows) >= max_rows:
                        break
        except Exception as exc:
            self.note(f"preview {rel_name}", exc)
            return

        if not rows:
            return

        widths = [len(c) for c in col_names]
        for r in rows:
            for i, cell in enumerate(r):
                if len(cell) > widths[i]:
                    widths[i] = len(cell)

        col_note = f", +{extra_cols} more cols" if extra_cols else ""
        self.out(f"      preview ({len(rows)} row{'s' if len(rows) != 1 else ''}{col_note}):")
        header_line = " | ".join(col_names[i].ljust(widths[i]) for i in range(len(col_names))).rstrip()
        self.out("        " + header_line)
        for r in rows:
            row_line = " | ".join(r[i].ljust(widths[i]) for i in range(len(col_names))).rstrip()
            self.out("        " + row_line)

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
