# -*- coding: utf-8 -*-
"""Map, layer, standalone table, chart, label, and Network Analyst inspection."""


class LayersMixin:
    """Inspects maps, layers, tables, joins, selections, renderers, labels, charts, and NA solvers."""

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

        if cim is None and self._cfg("INCLUDE_CIM_DETAILS"):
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

        max_expr_len = self._cfg("MAX_LABEL_EXPR_LEN")
        for idx, lc in enumerate(lclasses or []):
            if not self._try(lc, "visible", True):
                continue
            lc_name = self._try(lc, "name", "")
            expr = self._clean_snippet(self._try(lc, "expression", ""), max_expr_len)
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
            if cbreaks and len(cbreaks) <= self._cfg("MAX_BREAKS_SHOWN"):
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
        arcpy_mod = self._arcpy()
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
                nd_str = (
                    self._format_database_source(nd)
                    if self._is_sde_source_str(nd)
                    else self.short(nd)
                )
                details.append("nd=" + nd_str)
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
                    sub_src = self._try(sub, "dataSource")
                    sub_conn = self._try(sub, "connectionProperties")
                    sub_kind = self._source_kind(sub_src, conn=sub_conn)
                    if sub_kind not in ("web", "database"):
                        try:
                            c = int(arcpy_mod.management.GetCount(sub)[0])
                            cnt_str = f"={self._fmt_num(c)}"
                        except Exception:
                            cnt_str = ""
                sub_bits.append(f"{svis}{sname}{cnt_str}")
            details.append("sublayers: " + ", ".join(sub_bits))
        return details

    def _layer_lines(self, lyr, map_wkid, all_map_layers=None, include_stats=True, na_prefixes=()):
        arcpy_mod = self._arcpy()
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
        broken = " [BROKEN!]" if self._try(lyr, "isBroken") else ""
        details = []
        src = None
        if self._supports(lyr, "DATASOURCE"):
            src = self._try(lyr, "dataSource")
        conn = self._try(lyr, "connectionProperties")
        src_kind = self._source_kind(src, conn=conn)
        joined_to_db = src_kind == "database" and self._is_local_joined_to_database(src, conn=conn)
        if self._supports(lyr, "DATASOURCE"):
            if src_kind == "database" and not joined_to_db:
                details.append("src=" + self._format_database_source(src, conn=conn))
            else:
                details.append("src=" + self.short(src or "?"))
        mem_tag = " [MEMORY!]" if self._is_memory_source(src) else ""
        head = f"  [{vis}] {name} ({kind}){broken}{mem_tag}"

        is_tiled_web = self._is_tiled_or_map_service(src)
        is_local_data = (src_kind == "local") and kind in ("feature", "raster") and not broken
        can_describe_meta = (
            bool(src)
            and src_kind in ("local", "database")
            and kind in ("feature", "raster")
            and not broken
        )

        # Cached describe (metadata-only): CRS mismatch check + geometry hint for CIM fill/outline
        geom_hint = None
        if can_describe_meta:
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
        elif src_kind == "database" and kind == "feature" and not broken:
            if joined_to_db:
                details.append("rows=skipped (joined to enterprise database)")
            else:
                details.append("rows=skipped (enterprise database)")

        sel_n = self._selection_count(lyr) if kind == "feature" and not broken else 0
        if sel_n:
            if src_total is not None:
                details.append(f"selected={self._fmt_num(sel_n)}/{self._fmt_num(src_total)}")
            else:
                details.append(f"selected={self._fmt_num(sel_n)}")

        dq = self._try(lyr, "definitionQuery") if self._supports(lyr, "DEFINITIONQUERY") else None
        shown_n = None
        if dq:
            details.append(f"query={dq}")
            if is_local_data and kind == "feature" and sel_n == 0:
                try:
                    shown_n = int(arcpy_mod.management.GetCount(lyr)[0])
                    if src_total is not None:
                        details.append(f"shown={self._fmt_num(shown_n)}/{self._fmt_num(src_total)}")
                    else:
                        details.append(f"shown={self._fmt_num(shown_n)}")
                except Exception:
                    pass

        will_run_stats = (
            include_stats
            and self._cfg("INCLUDE_LAYER_STATS")
            and is_local_data
            and kind == "feature"
            and not is_na_child
            and (is_visible or sel_n > 0)
        )
        if (
            is_local_data
            and kind == "feature"
            and src_total is not None
            and shown_n is None
            and sel_n == 0
            and not will_run_stats
        ):
            details.append(f"n={self._fmt_num(src_total)}")

        joins = self._find_joins(lyr) if (kind == "feature" and not broken) else []
        if joins:
            details.append("joined=" + ",".join(joins))

        # Single CIM fetch reused for fill/outline/shapes, web/basemap blend modes, Maplex weights, labels & NA
        cim = None
        fetch_cim = (
            self._cfg("INCLUDE_CIM_DETAILS")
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
                if val not in (None, "", "None", "Normal", "Alpha"):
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
                rfields = arcpy_mod.ListFields(lyr)
                fstr = self._format_fields(rfields)
                if fstr:
                    lines.append("        fields: " + fstr)
            except Exception as exc:
                self.note(f"ListFields remote {name}", exc)

        # Single-pass numeric + categorical stats on visible/selected local feature layers
        if will_run_stats:
            full_bound = shown_n if shown_n is not None else src_total
            lines.extend(self._stats_lines(lyr, src, full_bound, dq, sel_n, bool(joins)))

        return lines

    def _table_lines(self, tbl, include_stats=True):
        arcpy_mod = self._arcpy()
        broken = " [BROKEN!]" if self._try(tbl, "isBroken") else ""
        src = self._try(tbl, "dataSource")
        conn = self._try(tbl, "connectionProperties")
        src_kind = self._source_kind(src, conn=conn)
        joined_to_db = src_kind == "database" and self._is_local_joined_to_database(src, conn=conn)
        mem_tag = " [MEMORY!]" if self._is_memory_source(src) else ""
        head = f"  [tbl] {tbl.name}{broken}{mem_tag}"
        if src_kind == "database" and not joined_to_db:
            details = ["src=" + self._format_database_source(src, conn=conn)]
        else:
            details = [f"src={self.short(src or '?')}"]

        is_local = (src_kind == "local") and not broken
        can_describe_meta = bool(src) and src_kind in ("local", "database") and not broken
        src_total = None
        if is_local:
            try:
                src_total = self._get_count_cached(src)
            except Exception as exc:
                self.note(f"GetCount tbl {tbl.name}", exc)
        elif src_kind == "database" and not broken:
            if joined_to_db:
                details.append("rows=skipped (joined to enterprise database)")
            else:
                details.append("rows=skipped (enterprise database)")

        sel_n = self._selection_count(tbl) if not broken else 0
        if sel_n:
            if src_total is not None:
                details.append(f"selected={self._fmt_num(sel_n)}/{self._fmt_num(src_total)}")
            else:
                details.append(f"selected={self._fmt_num(sel_n)}")

        dq = self._try(tbl, "definitionQuery")
        if dq:
            details.append(f"query={dq}")

        shown_n = None
        if is_local:
            if dq and not sel_n:
                try:
                    shown_n = int(arcpy_mod.management.GetCount(tbl)[0])
                    if src_total is not None:
                        details.append(f"shown={self._fmt_num(shown_n)}/{self._fmt_num(src_total)}")
                    else:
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
        if can_describe_meta:
            try:
                dp = self._describe_cached(src)
                field_str = self._format_fields(self._desc_get(dp, "fields"))
                if field_str:
                    lines.append("        fields: " + field_str)
            except Exception as exc:
                self.note(f"Describe tbl {tbl.name}", exc)
        if is_local and include_stats and self._cfg("INCLUDE_LAYER_STATS") and sel_n > 0:
            full_bound = shown_n if shown_n is not None else src_total
            lines.extend(self._stats_lines(tbl, src, full_bound, dq, sel_n, bool(joins)))
        return lines

    def report_maps_and_layouts(self):
        maps = self.aprx.listMaps()
        active_names = self._active_map_names(maps)
        include_cim = self._cfg("INCLUDE_CIM_DETAILS")
        include_stats_cfg = self._cfg("INCLUDE_LAYER_STATS")
        active_only = self._cfg("STATS_ACTIVE_MAP_ONLY")
        total_layers = 0
        total_tables = 0

        for m in maps:
            sr = self._try(m, "spatialReference")
            sr_name = self._try(sr, "name", "?")
            wkid = self._try(sr, "factoryCode", 0)
            include_map_stats = (not active_only) or (m.name in active_names)
            self.out(f"== Map: {m.name}  (sr: {sr_name}, WKID {wkid}) ==")

            map_meta = []
            rs = self._try(m, "referenceScale")
            if rs:
                map_meta.append(f"ref scale 1:{rs:,.0f}")
            if include_cim:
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
            if not include_map_stats and include_stats_cfg:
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
