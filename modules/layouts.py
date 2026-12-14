# -*- coding: utf-8 -*-
"""Layout and print QA: geometry, bounds, typography, pictures, DPI, and text overflow."""

import os
import struct
from urllib.parse import unquote


class LayoutsMixin:
    """Audits ArcGIS Pro layouts, frames, legends, text elements, and placed pictures."""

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
        eps = self._cfg("BOUNDS_TOLERANCE")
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
        unit_scale = self._cfg("_UNIT_TO_INCHES").get(str(page_units or "").upper())
        aspect_tol = self._cfg("ASPECT_TOLERANCE")

        dpi_bit = ""
        dist_bit = ""
        if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0:
            native_ar = px_w / float(px_h)
            placed_ar = float(w) / float(h)
            if abs(placed_ar - native_ar) / native_ar > aspect_tol:
                dist_bit = " [DISTORTED]"
            if unit_scale:
                w_in = float(w) * unit_scale
                h_in = float(h) * unit_scale
                dpi_x = px_w / w_in
                dpi_y = px_h / h_in
                if abs(dpi_x - dpi_y) / max(dpi_x, dpi_y) <= aspect_tol:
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

        include_cim = self._cfg("INCLUDE_CIM_DETAILS")
        max_text_snippet = self._cfg("MAX_TEXT_SNIPPET")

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
                if include_cim and etype in (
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
                    snippet = self._clean_snippet(raw_txt, max_text_snippet, strip_fmt_tags=True)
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
