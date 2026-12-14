# -*- coding: utf-8 -*-
"""Geodatabase discovery, dataset inspection, NetworkDatasets, and schema deduplication."""

import os


class GeodatabasesMixin:
    """Inventories local file geodatabases with schema deduplication."""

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
