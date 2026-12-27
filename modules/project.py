# -*- coding: utf-8 -*-
"""Project discovery, environment audit, unsaved .aprx detection, and folder listing."""

import datetime as dt
import os
import platform


class ProjectMixin:
    """Inspects ArcGIS Pro runtime environment, project header, active view, and project files."""

    # ---- project discovery & unsaved .aprx check ----------------------------
    def resolve_project(self):
        arcpy_mod = self._arcpy()
        try:
            self.aprx = arcpy_mod.mp.ArcGISProject("CURRENT")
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

        # If currently viewing a Layout / LayoutView, treat maps referenced by its map frames as active
        view = self._try(self.aprx, "activeView")
        vtype = type(view).__name__ if view is not None else ""
        if vtype in ("Layout", "LayoutView"):
            lyt = view if vtype == "Layout" else self._try(view, "layout")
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

        is_stale = (newest_other - aprx_mtime) > self._cfg("STALE_APRX_SECONDS")
        return saved_str, is_stale

    # ---- environment --------------------------------------------------------
    def report_environment(self):
        arcpy_mod = self._arcpy()
        self.out("== Environment ==")
        self.out(f"report time   {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}")
        ver_str = "?"
        lic_str = "?"
        try:
            info = arcpy_mod.GetInstallInfo()
            ver_str = str(info.get("Version", "?"))
            self.out(f"ArcGIS Pro    {ver_str} ({info.get('ProductName', '')})")
        except Exception as exc:
            self.note("GetInstallInfo", exc)
        try:
            levels = {"ArcInfo": "Advanced", "ArcEditor": "Standard", "ArcView": "Basic"}
            prod = arcpy_mod.ProductInfo()
            lic_str = str(levels.get(prod, prod))
            self.out(f"license       {lic_str}")
        except Exception as exc:
            self.note("ProductInfo", exc)
        self.out(f"Python        {platform.python_version()} on {platform.system()}")
        self.out()
        return ver_str, lic_str

    # ---- active & open views helpers ----------------------------------------
    def _view_identity(self, view):
        """Return (vtype, name) for an open MapView, LayoutView, or other view."""
        if view is None:
            return ("None", "")
        vtype = type(view).__name__
        if vtype == "MapView":
            return (vtype, str(self._try(self._try(view, "map"), "name") or self._try(view, "name", "?")))
        if vtype in ("Layout", "LayoutView"):
            return ("Layout", str(self._try(self._try(view, "layout"), "name") or self._try(view, "name", "?")))
        return (vtype, str(self._try(view, "name") or ""))

    def _is_same_view(self, view, active_view):
        if view is None or active_view is None:
            return False
        if view is active_view:
            return True
        try:
            arc_a = getattr(view, "_arc_object", None)
            arc_b = getattr(active_view, "_arc_object", None)
            if arc_a is not None and arc_b is not None and arc_a == arc_b:
                return True
        except Exception:
            pass
        try:
            if type(view) is type(active_view) and view == active_view:
                return True
        except Exception:
            pass
        return False

    def _format_open_view_item(self, view, is_active=False):
        vtype, vname = self._view_identity(view)
        star = "*" if is_active else ""
        if vtype == "MapView":
            m = self._try(view, "map")
            sr = self._try(m, "spatialReference")
            cam = self._try(view, "camera")
            scale = self._try(cam, "scale")
            center_str, _ = self._format_camera_geometry(cam, sr=sr, include_extent=False)
            parts = [vname]
            if scale:
                parts.append(f"1:{scale:,.0f}")
            if center_str:
                parts.append(center_str)
            return f"MapView({', '.join(parts)}){star}"
        if vtype in ("Layout", "LayoutView"):
            return f"Layout({vname}){star}"
        return f"{vtype}({vname}){star}" if vname else f"{vtype}{star}"

    def _format_open_views(self):
        """Return formatted comma-separated list of all open MapView/LayoutView objects."""
        active_view = self._try(self.aprx, "activeView")
        views = None
        if hasattr(self.aprx, "listViews"):
            try:
                views = list(self.aprx.listViews() or [])
            except Exception as exc:
                self.note("listViews", exc)
                views = None

        if views is None:
            views = [active_view] if active_view is not None else []
        if not views:
            return "(none)"

        active_idx = None
        if active_view is not None:
            for idx, v in enumerate(views):
                if self._is_same_view(v, active_view):
                    active_idx = idx
                    break
            if active_idx is None:
                active_id = self._view_identity(active_view)
                for idx, v in enumerate(views):
                    if self._view_identity(v) == active_id:
                        active_idx = idx
                        break

        return ", ".join(
            self._format_open_view_item(v, is_active=(idx == active_idx))
            for idx, v in enumerate(views)
        )

    def _format_active_view(self):
        view = self._try(self.aprx, "activeView")
        if view is None:
            return "(none)"
        vtype = type(view).__name__
        if vtype == "MapView":
            m = self._try(view, "map")
            mname = self._try(m, "name", "?")
            sr = self._try(m, "spatialReference")
            cam = self._try(view, "camera")
            scale = self._try(cam, "scale")
            scale_str = f"  scale 1:{scale:,.0f}" if scale else ""
            center_str, ext_str = self._format_camera_geometry(
                cam, sr=sr, include_extent=self._cfg("INCLUDE_VIEW_EXTENT")
            )
            center_bit = f"  {center_str}" if center_str else ""
            ext_bit = f"  {ext_str}" if ext_str else ""
            return f"MapView -> {mname}{scale_str}{center_bit}{ext_bit}"
        if vtype == "LayoutView":
            lname = self._try(self._try(view, "layout"), "name") or self._try(view, "name", "?")
            return f"LayoutView -> {lname}"
        vname = self._try(view, "name")
        return f"{vtype} -> {vname}" if vname else vtype

    # ---- project header -----------------------------------------------------
    def report_project_header(self):
        aprx_path = self._try(self.aprx, "filePath", "?")
        saved_str, is_stale = self._aprx_save_status()
        self._aprx_stale = is_stale
        stale_flag = "  [older than gdb/files - remember Ctrl+S]" if is_stale else ""
        active_view_str = self._format_active_view()
        open_views_str = self._format_open_views()

        self.out("== Project ==")
        self.out(f"aprx          {aprx_path}")
        self.out(f"aprx saved    {saved_str}{stale_flag}")
        self.out(f"project dir   {self.project_dir}")
        default_gdb = self._try(self.aprx, "defaultGeodatabase")
        if default_gdb and self._is_sde_source_str(default_gdb):
            default_gdb_str = "<database>.sde"
        else:
            default_gdb_str = self.short(default_gdb or "(none)")
        self.out(f"default gdb   {default_gdb_str}")
        active_map = self._try(self.aprx, "activeMap")
        self.out(f"active map    {self._try(active_map, 'name', '(none)')}")
        self.out(f"active view   {active_view_str}")
        self.out(f"open views    {open_views_str}")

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
                display_name = "<database>.sde" if entry.name.lower().endswith(".sde") else entry.name
                try:
                    st = entry.stat()
                    mtime = dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                    self.out(f"  {display_name}  {self._fmt_size(st.st_size)}  {mtime}")
                except OSError:
                    self.out(f"  {display_name}")
        if shown == 0:
            self.out("  (no user files)")
        self.out()
        return shown
