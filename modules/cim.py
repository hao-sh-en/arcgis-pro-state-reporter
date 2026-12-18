# -*- coding: utf-8 -*-
"""CIM color, vector marker shape, symbol/renderer, and typography inspection."""

import colorsys
import math


class CIMMixin:
    """Extracts readable symbology, marker shapes, and text styles from ArcGIS CIM objects."""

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

    def _extract_dash_effect(self, obj):
        """Detect CIMGeometricEffectDashes on a symbol or stroke layer."""
        if obj is None:
            return None
        effects = getattr(obj, "effects", None) or []
        for eff in effects:
            ename = type(eff).__name__
            if "Dashes" in ename:
                tmpl = getattr(eff, "dashTemplate", None)
                if tmpl:
                    vals = [self._fmt_float(v) for v in list(tmpl)[:6]]
                    return f"dash=[{','.join(vals)}]"
                return "dashed"
        return None

    def _cim_symbol_parts(self, sym_obj, depth=0):
        """Inspect a CIM symbol separating geom kind, fill, outline/strokes, size, and marker shape."""
        info = {
            "kind": "unknown",   # polygon | point | line | unknown
            "fill": None,        # "#RRGGBB[@XX%]" | "none" | "hatch(...)" | "gradient" | None
            "outline": None,     # "#RRGGBB[@XX%]/Wpt[ dash=...]" | None
            "size": None,        # float pt (for point markers)
            "shape": None,       # "circle" | "square(4v)" | "diamond(4v)" | "poly(5v)" | ...
            "strokes": [],       # list of "#RRGGBB[@XX%]/Wpt[ dash=...]" (top-to-bottom for lines)
            "fill_count": 0,     # count of enabled visible fill layers
            "stroke_count": 0,   # count of enabled visible stroke layers
            "marker_count": 0,   # count of enabled marker layers
            "layer_count": 0,    # total enabled symbol layers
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
        sym_dash = self._extract_dash_effect(sym_obj)

        top_size = getattr(sym_obj, "size", None)
        if isinstance(top_size, (int, float)) and top_size > 0:
            info["size"] = float(top_size)

        found_fill = None
        found_strokes = []
        saw_marker = False
        saw_fill_layer = False
        fill_count = 0
        marker_count = 0
        enabled_layers = 0

        for sl in layers:
            if getattr(sl, "enable", True) is False:
                continue
            enabled_layers += 1
            sl_name = type(sl).__name__

            if "SolidFill" in sl_name:
                saw_fill_layer = True
                c = self._cim_color_hex(getattr(sl, "color", None))
                if c and c != "none":
                    fill_count += 1
                    if found_fill is None:
                        found_fill = c
            elif "HatchFill" in sl_name:
                saw_fill_layer = True
                fill_count += 1
                sub = self._cim_symbol_parts(getattr(sl, "lineSymbol", None), depth + 1)
                if found_fill is None:
                    found_fill = f"hatch({sub['strokes'][0]})" if sub["strokes"] else "hatch"
            elif "GradientFill" in sl_name:
                saw_fill_layer = True
                fill_count += 1
                if found_fill is None:
                    found_fill = "gradient"
            elif "PictureFill" in sl_name:
                saw_fill_layer = True
                fill_count += 1
                if found_fill is None:
                    found_fill = "picture"
            elif "SolidStroke" in sl_name:
                c = self._cim_color_hex(getattr(sl, "color", None))
                w = getattr(sl, "width", None)
                dash = self._extract_dash_effect(sl) or sym_dash
                dash_bit = f" {dash}" if dash else ""
                if c and c != "none" and isinstance(w, (int, float)) and w > 0:
                    found_strokes.append(f"{c}/{self._fmt_float(w)}pt{dash_bit}")
                elif c and c != "none" and w is None:
                    found_strokes.append(f"{c}{dash_bit}")
            elif "Marker" in sl_name:
                saw_marker = True
                marker_count += 1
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
        info["fill_count"] = fill_count
        info["stroke_count"] = len(found_strokes)
        info["marker_count"] = marker_count
        info["layer_count"] = enabled_layers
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

        fill_count = info.get("fill_count", 0)
        stroke_count = info.get("stroke_count", len(info.get("strokes") or []))
        marker_count = info.get("marker_count", 0)

        if kind == "polygon":
            fill = info["fill"] or "none"
            bits = [f"fill={fill}"]
            if fill_count > 1:
                bits.append(f"{fill_count}-layer fill")
            if info["outline"]:
                bits.append(f"outline={info['outline']}")
            elif fill != "none":
                bits.append("outline=none")
            extra_layers = max(0, stroke_count - 1) + marker_count
            if extra_layers > 0:
                bits.append(f"+{extra_layers} symbol layer{'s' if extra_layers > 1 else ''}")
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
            if marker_count > 1:
                extra = marker_count - 1
                bits.append(f"+{extra} symbol layer{'s' if extra > 1 else ''}")
            return ", ".join(bits)

        if kind == "line":
            strokes = info["strokes"]
            if not strokes:
                return None
            if len(strokes) == 1:
                bits = [f"stroke={strokes[0]}"]
            else:
                bits = [f"stroke={strokes[0]}", f"casing={strokes[1]}"]
            extra_layers = max(0, len(strokes) - 2) + marker_count
            if extra_layers > 0:
                bits.append(f"+{extra_layers} symbol layer{'s' if extra_layers > 1 else ''}")
            return ", ".join(bits)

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
                    lbl = str(getattr(cls, "label", "") or "").strip()
                    val_str = self._uvr_class_value(cls)
                    p = self._cim_symbol_parts(getattr(cls, "symbol", None))
                    if geom_hint == "polygon" and p["kind"] == "line":
                        p["kind"] = "polygon"
                        p["fill"] = "none"
                    entries.append((val_str, lbl, p))
            if not entries:
                return None

            kind = geom_hint or next((p["kind"] for _, _, p in entries if p["kind"] != "unknown"), "unknown")
            if len(entries) <= 6:
                rendered = []
                outlines = []
                for val_str, lbl, p in entries:
                    if val_str and lbl and val_str != lbl:
                        tag = f'{self._clean_snippet(val_str, 18)} ("{self._clean_snippet(lbl, 18)}")'
                    elif val_str:
                        tag = self._clean_snippet(val_str, 18)
                    else:
                        tag = self._clean_snippet(lbl, 18)

                    if kind == "line":
                        if p["strokes"]:
                            s = p["strokes"][0]
                            if len(p["strokes"]) > 1:
                                s += f"+casing({p['strokes'][1]})"
                            extra = max(0, len(p["strokes"]) - 2) + p.get("marker_count", 0)
                            if extra > 0:
                                s += f"+{extra}L"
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
                        if p.get("fill_count", 0) > 1:
                            s += f" ({p['fill_count']}-layer fill)"
                        if p["outline"]:
                            outlines.append(p["outline"])
                    rendered.append(f"{tag}:{s}" if tag else s)

                out_suffix = ""
                if outlines and len(outlines) == len(entries):
                    uniq_o = list(dict.fromkeys(outlines))
                    if len(uniq_o) == 1:
                        out_suffix = f", outline={uniq_o[0]}"
                return "(" + "styles=[" + ", ".join(rendered) + "]" + out_suffix + ")"

            first_p, last_p = entries[0][2], entries[-1][2]
            c0 = (first_p["strokes"][0] if kind == "line" and first_p["strokes"] else first_p["fill"]) or "?"
            c1 = (last_p["strokes"][0] if kind == "line" and last_p["strokes"] else last_p["fill"]) or "?"
            return f"(styles=[{c0} .. {c1}], {len(entries)} classes)"

        return None

    def _uvr_class_value(self, cls):
        """Extract underlying coded value(s) from a CIMUniqueValueClass."""
        vals = []
        for uv in getattr(cls, "values", None) or []:
            fvals = self._item_get(uv, "fieldValues")
            if fvals is not None:
                if isinstance(fvals, (list, tuple)):
                    vals.append("/".join(str(x) for x in fvals))
                else:
                    vals.append(str(fvals))
        if not vals:
            return ""
        if len(vals) > 3:
            return ",".join(vals[:2]) + f",+{len(vals) - 2}"
        return ",".join(vals)

    # ---- typography & label style extraction --------------------------------
    @classmethod
    def _parse_xml_attrs(cls, attr_str):
        out_map = {}
        for k, v1, v2 in cls._cfg("_XML_ATTR_RE").findall(attr_str or ""):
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

        m_fnt = self._cfg("_FNT_TAG_RE").search(s)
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
        if self._cfg("_BOL_TAG_RE").search(s) and not any("bold" in x for x in styles):
            styles.append("bold")
        if self._cfg("_ITA_TAG_RE").search(s) and not any("italic" in x for x in styles):
            styles.append("italic")

        m_clr = self._cfg("_CLR_TAG_RE").search(s)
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
