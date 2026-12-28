# -*- coding: utf-8 -*-
"""Unit tests for arcgis_pro_state_reporter (runs without ArcGIS Pro installed)."""

import code
import contextlib
import io
import math
import os
import runpy
import struct
import sys
import tempfile
import types
import unittest
import zlib

# Allow running via `python -m unittest discover -s tests` from repo root
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# Keep unit tests fast and license-independent even under ArcGIS Pro's Python env
sys.modules.setdefault("arcpy", None)

import arcgis_pro_state_reporter as reporter
import modules as reporter_modules


def _write_png(path, w, h):
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    ihdr_crc = zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", ihdr_crc)
    iend_crc = zlib.crc32(b"IEND") & 0xFFFFFFFF
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", iend_crc)
    with open(path, "wb") as f:
        f.write(sig + ihdr + iend)


def _write_jpeg(path, w, h):
    soi = b"\xff\xd8"
    app0_payload = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    app0 = b"\xff\xe0" + struct.pack(">H", len(app0_payload) + 2) + app0_payload
    sof0_payload = struct.pack(">BHHB", 8, h, w, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    with open(path, "wb") as f:
        f.write(soi + app0 + sof0 + b"\xff\xd9")


def _reg_poly(n, r=5.0, start_deg=90.0):
    pts = [
        [round(r * math.cos(math.radians(start_deg - i * 360.0 / n)), 4),
         round(r * math.sin(math.radians(start_deg - i * 360.0 / n)), 4)]
        for i in range(n)
    ]
    pts.append(pts[0])
    return pts


def _star(n_pts=7, outer=5.0, inner=2.5, start_deg=90.0):
    pts = []
    for i in range(2 * n_pts):
        r = outer if i % 2 == 0 else inner
        ang = math.radians(start_deg - i * 360.0 / (2 * n_pts))
        pts.append([round(r * math.cos(ang), 4), round(r * math.sin(ang), 4)])
    pts.append(pts[0])
    return pts


def _cross(a=5.0, w=1.5):
    return [
        [-w, a], [w, a], [w, w], [a, w], [a, -w], [w, -w],
        [w, -a], [-w, -a], [-w, -w], [-a, -w], [-a, w], [-w, w], [-w, a],
    ]


class TestReporterHelpers(unittest.TestCase):
    def setUp(self):
        self.exp = reporter.ArcGISProStateReporter()

    def test_version_semver(self):
        parts = reporter.__version__.split(".")
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(p.isdigit() for p in parts))

    def test_image_header_reader(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            png = os.path.join(tmpdir, "sample.png")
            jpg = os.path.join(tmpdir, "sample.jpg")
            _write_png(png, 1590, 2025)
            _write_jpeg(jpg, 900, 600)
            self.assertEqual(self.exp._read_image_pixels(png), (1590, 2025))
            self.assertEqual(self.exp._read_image_pixels(jpg), (900, 600))

    def test_marker_shape_classification(self):
        def mk(geom):
            return types.SimpleNamespace(markerGraphics=[types.SimpleNamespace(geometry=geom)])

        self.assertEqual(self.exp._classify_marker_shape(mk({"curveRings": [[[0, 5]]]})), "circle")
        self.assertEqual(
            self.exp._classify_marker_shape(mk({"rings": [[[-5, 5], [5, 5], [5, -5], [-5, -5], [-5, 5]]]})),
            "square(4v)",
        )
        self.assertEqual(
            self.exp._classify_marker_shape(mk({"rings": [[[0, 5], [5, 0], [0, -5], [-5, 0], [0, 5]]]})),
            "diamond(4v)",
        )
        self.assertEqual(self.exp._classify_marker_shape(mk({"rings": [_reg_poly(5)]})), "poly(5v)")
        self.assertEqual(self.exp._classify_marker_shape(mk({"rings": [_reg_poly(6)]})), "poly(6v)")
        self.assertEqual(self.exp._classify_marker_shape(mk({"rings": [_star(7)]})), "star/poly(14v)")
        self.assertEqual(self.exp._classify_marker_shape(mk({"rings": [_cross()]})), "cross(12v)")

    def test_false_halo_suppressed(self):
        class CIMRGBColor:
            def __init__(self, vals):
                self.values = vals

        class CIMSolidFill:
            def __init__(self, col, enable=True):
                self.color = col
                self.enable = enable

        class CIMPolygonSymbol:
            def __init__(self, layers):
                self.symbolLayers = layers

        class CIMTextSymbol:
            def __init__(self, halo_sym=None):
                self.fontFamilyName = "Segoe UI"
                self.height = 9.0
                self.fontStyleName = "Regular"
                self.symbol = CIMPolygonSymbol([CIMSolidFill(CIMRGBColor([15, 23, 42, 100]))])
                self.haloSize = 1.0
                self.haloSymbol = halo_sym

        self.assertNotIn("halo=", self.exp._format_text_style(cim_text_sym=CIMTextSymbol(halo_sym=None)))
        disabled_halo = CIMPolygonSymbol([CIMSolidFill(CIMRGBColor([255, 255, 255, 100]), enable=False)])
        self.assertNotIn("halo=", self.exp._format_text_style(cim_text_sym=CIMTextSymbol(halo_sym=disabled_halo)))
        visible_halo = CIMPolygonSymbol([CIMSolidFill(CIMRGBColor([255, 255, 255, 90]), enable=True)])
        self.assertIn("halo=#FFFFFF@90%/1pt", self.exp._format_text_style(cim_text_sym=CIMTextSymbol(halo_sym=visible_halo)))

    def test_remote_url_classification(self):
        self.assertTrue(self.exp._is_feature_server("https://example.org/arcgis/rest/services/Parcels/FeatureServer/0"))
        self.assertFalse(self.exp._is_feature_server("https://example.org/arcgis/rest/services/Hillshade/MapServer"))
        self.assertTrue(self.exp._is_tiled_or_map_service("https://example.org/arcgis/rest/services/Hillshade/MapServer"))

    def test_modular_architecture(self):
        for mixin in (
            reporter_modules.HelpersMixin,
            reporter_modules.CIMMixin,
            reporter_modules.ProjectMixin,
            reporter_modules.GeodatabasesMixin,
            reporter_modules.StatsMixin,
            reporter_modules.LayersMixin,
            reporter_modules.LayoutsMixin,
        ):
            self.assertTrue(issubclass(reporter.ArcGISProStateReporter, mixin))
        self.assertIs(reporter.ArcGISProStateExporter, reporter.ArcGISProStateReporter)

    def test_global_config_reference_live(self):
        prev_max = reporter.MAX_FIELDS_SHOWN
        prev_dec = reporter.EXTENT_DECIMALS
        prev_dedup = reporter.DEDUPLICATE_SCHEMAS
        try:
            reporter.MAX_FIELDS_SHOWN = 2
            pairs = [("A", "Integer"), ("B", "String"), ("C", "Double")]
            self.assertEqual(self.exp._format_field_pairs(pairs), "A:Integer, B:String, ... (+1 more)")

            reporter.EXTENT_DECIMALS = 1
            self.assertEqual(self.exp._rnd(12.345), 12.3)

            fields = [types.SimpleNamespace(name=f"F{i}", type="Integer") for i in range(5)]
            seen = {}
            self.exp._format_gdb_fields(fields, "BaseFC", seen)
            reporter.DEDUPLICATE_SCHEMAS = False
            out = self.exp._format_gdb_fields(fields, "CopyFC", seen)
            self.assertNotIn("same as BaseFC", out)
        finally:
            reporter.MAX_FIELDS_SHOWN = prev_max
            reporter.EXTENT_DECIMALS = prev_dec
            reporter.DEDUPLICATE_SCHEMAS = prev_dedup

    def test_runpy_entrypoint_resolves_modules_from_other_cwd(self):
        entry = os.path.join(REPO_ROOT, "arcgis_pro_state_reporter.py")
        orig_cwd = os.getcwd()
        orig_path = list(sys.path)
        saved_mods = {
            k: v for k, v in sys.modules.items() if k == "modules" or k.startswith("modules.")
        }
        try:
            for k in list(saved_mods):
                sys.modules.pop(k, None)
            sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or ".")) != os.path.normcase(REPO_ROOT)]
            with tempfile.TemporaryDirectory() as tmpdir:
                os.chdir(tmpdir)
                try:
                    ns = runpy.run_path(entry, run_name="runpy_probe")
                finally:
                    os.chdir(orig_cwd)
            self.assertEqual(ns["__version__"], reporter.__version__)
            self.assertTrue(callable(ns["run"]))
            self.assertIn("ArcGISProStateReporter", ns)
        finally:
            os.chdir(orig_cwd)
            sys.path[:] = orig_path
            for k in list(sys.modules):
                if k == "modules" or k.startswith("modules."):
                    sys.modules.pop(k, None)
            sys.modules.update(saved_mods)

    def test_runpy_clear_suppresses_repl_echo(self):
        entry = os.path.join(REPO_ROOT, "arcgis_pro_state_reporter.py")
        interp = code.InteractiveInterpreter()
        buf = io.StringIO()
        cmd = f"import runpy; runpy.run_path({entry!r}, run_name='repl_probe').clear()"
        with contextlib.redirect_stdout(buf):
            more = interp.runsource(cmd)
        self.assertFalse(more)
        self.assertEqual(buf.getvalue(), "")

    def test_runpy_assignment_suppresses_repl_echo(self):
        entry = os.path.join(REPO_ROOT, "arcgis_pro_state_reporter.py")
        interp = code.InteractiveInterpreter()
        buf = io.StringIO()
        cmd = f"import runpy; _ = runpy.run_path({entry!r}, run_name='repl_probe')"
        with contextlib.redirect_stdout(buf):
            more = interp.runsource(cmd)
        self.assertFalse(more)
        self.assertEqual(buf.getvalue(), "")

    def test_runpy_main_reloads_stale_sibling_modules(self):
        entry = os.path.join(REPO_ROOT, "arcgis_pro_state_reporter.py")
        saved_mods = {
            k: v for k, v in sys.modules.items() if k == "modules" or k.startswith("modules.")
        }
        try:
            sys.modules["modules.stats"]._STALE_SENTINEL = True
            self.assertTrue(getattr(sys.modules["modules.stats"], "_STALE_SENTINEL", False))
            with self.assertRaises(SystemExit):
                runpy.run_path(entry, run_name="__main__")
            self.assertFalse(hasattr(sys.modules["modules.stats"], "_STALE_SENTINEL"))
        finally:
            for k in list(sys.modules):
                if k == "modules" or k.startswith("modules."):
                    sys.modules.pop(k, None)
            sys.modules.update(saved_mods)

    def test_numeric_suffix_noise_filtering(self):
        fields = [
            types.SimpleNamespace(name=n, type="Integer")
            for n in (
                "JURISDICT_SYST_ID",
                "JURISDICT_TYPE_CD",
                "JURISDICT_DESG_CD",
                "JURISDICT_FIPS_DESG_CD",
                "Parcel_OID",
                "Src_FID",
                "State_Code",
                "County_FIPS",
                "Join_Key",
                "AdminTbl.District_ID",
                "Upgrade_Ports",
                "Join_Count",
                "RT_TYPEB",
                "Gap_Miles",
                "P2_Eligible",
                "BARM",
                "EARM",
                "MF5_Renter_Tot",
                "P3_New_L2_Ports",
            )
        ]
        src = "mock_numeric_fc"
        self.exp._desc_cache[self.exp._norm_key(src)] = ({"fields": fields}, True)
        num_fields, text_fields = self.exp._stat_field_lists(None, src, has_joins=False)
        self.assertEqual(
            num_fields,
            [
                "Upgrade_Ports",
                "Join_Count",
                "RT_TYPEB",
                "Gap_Miles",
                "P2_Eligible",
                "BARM",
                "EARM",
                "MF5_Renter_Tot",
                "P3_New_L2_Ports",
            ],
        )
        self.assertEqual(text_fields, [])

    def test_text_suffix_noise_filtering(self):
        fields = [
            types.SimpleNamespace(name=n, type="String")
            for n in (
                "Station_Phone",
                "EV_Network_Web",
                "Agency_URL",
                "Portal_Website",
                "Contact_Email",
                "Situs_Address",
                "Intersection_Directions",
                "Sites.Support_Phone",
                "City",
                "County",
                "RT_TYPEA",
                "Cap_Tier",
            )
        ]
        src = "mock_text_fc"
        self.exp._desc_cache[self.exp._norm_key(src)] = ({"fields": fields}, True)
        num_fields, text_fields = self.exp._stat_field_lists(None, src, has_joins=False)
        self.assertEqual(num_fields, [])
        self.assertEqual(text_fields, ["City", "County", "RT_TYPEA", "Cap_Tier"])

    def test_runtime_skip_overrides(self):
        custom = reporter.ArcGISProStateReporter(
            skip_stat_prefixes=("custom_",),
            skip_stat_suffixes=("_num",),
            skip_text_stat_suffixes=("_memo",),
        )
        fields = [
            types.SimpleNamespace(name="Custom_Metric", type="Double"),
            types.SimpleNamespace(name="Route_Num", type="Integer"),
            types.SimpleNamespace(name="Site_ID", type="Integer"),
            types.SimpleNamespace(name="Upgrade_Ports", type="Integer"),
            types.SimpleNamespace(name="Field_Memo", type="String"),
            types.SimpleNamespace(name="Station_Phone", type="String"),
            types.SimpleNamespace(name="Agency_URL", type="String"),
            types.SimpleNamespace(name="County", type="String"),
        ]
        src = "mock_override_fc"
        custom._desc_cache[custom._norm_key(src)] = ({"fields": fields}, True)
        # Sensitive fields (Station_Phone) stay hidden even when suffix list is overridden
        num_fields, text_fields = custom._stat_field_lists(None, src, has_joins=False)
        self.assertEqual(num_fields, ["Site_ID", "Upgrade_Ports"])
        self.assertEqual(text_fields, ["Agency_URL", "County"])

        # HIDE_SENSITIVE_FIELDS = False is the only way to opt out and show Station_Phone
        prev_hide = reporter.HIDE_SENSITIVE_FIELDS
        reporter.HIDE_SENSITIVE_FIELDS = False
        try:
            _, text_fields_optout = custom._stat_field_lists(None, src, has_joins=False)
        finally:
            reporter.HIDE_SENSITIVE_FIELDS = prev_hide
        self.assertEqual(text_fields_optout, ["Station_Phone", "Agency_URL", "County"])

        # Verify run() forwards runtime override kwargs to ArcGISProStateReporter
        captured = {}
        orig_cls = reporter.ArcGISProStateReporter

        class SpyReporter:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            def run(self):
                return "ok"

        reporter.ArcGISProStateReporter = SpyReporter
        try:
            res = reporter.run(
                skip_stat_prefixes=("jurisdict_",),
                skip_stat_suffixes=("_id", "_cd"),
            )
        finally:
            reporter.ArcGISProStateReporter = orig_cls

        self.assertEqual(res, "ok")
        self.assertEqual(captured["skip_stat_prefixes"], ("jurisdict_",))
        self.assertEqual(captured["skip_stat_suffixes"], ("_id", "_cd"))

    def test_end_to_end_with_mock_arcpy(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            aprx_dir = os.path.join(tmpdir, "DemoProject")
            gdb_dir = os.path.join(aprx_dir, "DemoProject.gdb")
            os.makedirs(gdb_dir)
            aprx_path = os.path.join(aprx_dir, "DemoProject.aprx")
            open(aprx_path, "w").close()
            png_path = os.path.join(aprx_dir, "chart.png")
            _write_png(png_path, 1500, 900)

            mock_arcpy = types.ModuleType("arcpy")
            mock_arcpy.GetInstallInfo = lambda: {"Version": "3.7.3", "ProductName": "ArcGISPro"}
            mock_arcpy.ProductInfo = lambda: "ArcInfo"

            class MockField:
                def __init__(self, name, ftype):
                    self.name = name
                    self.type = ftype

            sr = types.SimpleNamespace(name="NAD_1983_UTM_Zone_10N", factoryCode=26910)
            ext = types.SimpleNamespace(XMin=500000.0, XMax=550000.0, YMin=5200000.0, YMax=5300000.0)
            flds = [MockField("OBJECTID", "OID"), MockField("Shape", "Geometry"), MockField("County", "String"), MockField("Ports", "Integer")]

            class MockCursor:
                def __init__(self, target, fields, where_clause=None):
                    self._rows = [(10, "King"), (20, "Pierce")]
                def __enter__(self):
                    return iter(self._rows)
                def __exit__(self, *args):
                    pass

            mock_arcpy.da = types.SimpleNamespace(
                Walk=lambda gdb, datatype=None: [(gdb, [], ["Sites"])],
                Describe=lambda p: {
                    "dataType": "FeatureClass", "shapeType": "Point",
                    "hasM": False, "hasZ": False, "spatialReference": sr,
                    "extent": ext, "fields": flds, "indexes": [],
                },
                SearchCursor=MockCursor,
            )
            mock_arcpy.management = types.SimpleNamespace(GetCount=lambda p: ["2"])

            class MockLayer:
                name = "Sites"
                longName = "Sites"
                visible = True
                isBroken = False
                isNetworkAnalystLayer = False
                isGroupLayer = False
                isBasemapLayer = False
                isFeatureLayer = True
                isRasterLayer = False
                isWebLayer = False
                dataSource = os.path.join(gdb_dir, "Sites")
                definitionQuery = ""
                symbology = types.SimpleNamespace(renderer=types.SimpleNamespace(type="SimpleRenderer"))
                transparency = 0
                showLabels = False
                isTimeEnabled = False
                connectionProperties = {"dataset": "Sites"}
                def supports(self, prop):
                    return prop in ("DATASOURCE", "DEFINITIONQUERY", "SYMBOLOGY", "TRANSPARENCY", "SHOWLABELS")
                def getSelectionSet(self):
                    return None
                def listCharts(self):
                    return []
                def getDefinition(self, v):
                    return types.SimpleNamespace(blendingMode="Alpha", featureBlendingMode="None", charts=[], labelClasses=[])

            class MockMap:
                name = "MainMap"
                spatialReference = sr
                referenceScale = 0
                def getDefinition(self, v):
                    return types.SimpleNamespace(generalPlacementProperties=None)
                def listBookmarks(self):
                    return []
                def listLayers(self):
                    return [MockLayer()]
                def listTables(self):
                    return []

            class MockPic:
                type = "PICTURE_ELEMENT"
                name = "SummaryChart"
                visible = True
                elementPositionX = 1.0
                elementPositionY = 1.0
                elementWidth = 5.0
                elementHeight = 3.0
                def getDefinition(self, v):
                    return types.SimpleNamespace(graphic=types.SimpleNamespace(sourceURL=png_path))

            class MockLayout:
                name = "Brief"
                pageWidth = 17.0
                pageHeight = 11.0
                pageUnits = "INCH"
                def listElements(self, wildcard=None):
                    return [] if wildcard == "MAPFRAME_ELEMENT" else [MockPic()]

            class MapView:
                map = MockMap()
                camera = types.SimpleNamespace(scale=500000.0)

            class MockAPRX:
                filePath = aprx_path
                homeFolder = aprx_dir
                defaultGeodatabase = gdb_dir
                databases = [{"databasePath": gdb_dir}]
                folderConnections = [{"connectionString": aprx_dir}]
                activeMap = MockMap()
                activeView = MapView()
                def listMaps(self):
                    return [MockMap()]
                def listLayouts(self):
                    return [MockLayout()]

            mock_arcpy.mp = types.SimpleNamespace(ArcGISProject=lambda arg: MockAPRX())

            prev_arcpy = reporter.arcpy
            reporter.arcpy = mock_arcpy
            try:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    reporter.run()
            finally:
                reporter.arcpy = prev_arcpy

            report_file = os.path.join(aprx_dir, f"arcgis_pro_state_report_v{reporter.__version__}.txt")
            self.assertTrue(os.path.isfile(report_file))
            self.assertNotIn("##### ArcGIS Pro State Report", buf.getvalue())
            with open(report_file, encoding="utf-8") as f:
                content = f.read()
            self.assertIn("Ports[sum=30, 10..20]", content)
            self.assertIn("1500x900px (300 dpi)", content)
            self.assertIn("open views    MapView(MainMap, 1:500,000)*", content)
            self.assertIn(
                "note: contains file paths, field names and data values - review before sharing",
                content,
            )
            self.assertIn("(review before sharing)", buf.getvalue())
            self.assertNotIn("[DISTORTED]", content)
            self.assertNotIn("Notes while inspecting", content)

    def test_open_views_and_camera_geometry(self):
        sr_proj = types.SimpleNamespace(
            name="NAD_1983_HARN_StatePlane_Washington_South_FIPS_4602_Feet",
            factoryCode=2927,
            type="Projected",
        )
        sr_geo = types.SimpleNamespace(name="GCS_WGS_1984", factoryCode=4326, type="Geographic")

        class MockCam:
            def __init__(self, scale, x, y, ext):
                self.scale = scale
                self.X = x
                self.Y = y
                self._ext = ext

            def getExtent(self):
                return self._ext

        cam_p2 = MockCam(
            500000.0,
            1186727.4,
            737056.8,
            types.SimpleNamespace(XMin=1000000.2, YMin=600000.4, XMax=1373454.6, YMax=874113.2),
        )
        cam_p3 = MockCam(
            100000.0,
            1205124.1,
            838802.2,
            types.SimpleNamespace(XMin=1150000.0, YMin=800000.0, XMax=1260248.2, YMax=877604.4),
        )
        cam_geo = MockCam(
            250000.0,
            -122.332071,
            47.606209,
            types.SimpleNamespace(XMin=-122.5, YMin=47.4, XMax=-122.1, YMax=47.8),
        )

        c_geo, e_geo = self.exp._format_camera_geometry(cam_geo, sr=sr_geo, include_extent=True)
        self.assertEqual(c_geo, "center=(-122.33207, 47.60621)")
        self.assertEqual(e_geo, "extent=(-122.50000, 47.40000, -122.10000, 47.80000)")

        class MapView:
            def __init__(self, mname, cam):
                self.map = types.SimpleNamespace(name=mname, spatialReference=sr_proj)
                self.camera = cam

        class LayoutView:
            def __init__(self, lname):
                self.layout = types.SimpleNamespace(name=lname)

        v1 = MapView("Map_Method_P2", cam_p2)
        v2 = MapView("Map_Method_P3", cam_p3)
        v3 = LayoutView("Plate_Method_P3")
        # Distinct wrapper instance for activeView to verify identity fallback
        v2_wrapper = MapView("Map_Method_P3", cam_p3)

        self.exp.aprx = types.SimpleNamespace(
            activeView=v2_wrapper,
            listViews=lambda: [v1, v2, v3],
        )
        open_str = self.exp._format_open_views()
        self.assertEqual(
            open_str,
            "MapView(Map_Method_P2, 1:500,000, center=(1186727, 737057)), "
            "MapView(Map_Method_P3, 1:100,000, center=(1205124, 838802))*, "
            "Layout(Plate_Method_P3)",
        )
        active_str = self.exp._format_active_view()
        self.assertIn("MapView -> Map_Method_P3  scale 1:100,000  center=(1205124, 838802)", active_str)
        self.assertIn("extent=(1150000, 800000, 1260248, 877604)", active_str)

        # ArcGIS Pro 3.7.3 returns a Layout object (not LayoutView) for activeView
        class Layout:
            name = "Executive_Layout"

            def listElements(self, wildcard=None):
                return [types.SimpleNamespace(map=types.SimpleNamespace(name="Map_Exec"))]

        self.exp.aprx = types.SimpleNamespace(activeMap=None, activeView=Layout())
        maps = [types.SimpleNamespace(name="Map_Draft"), types.SimpleNamespace(name="Map_Exec")]
        self.assertEqual(self.exp._active_map_names(maps), {"Map_Exec"})

    def test_layout_anchor_bbox_offpage_missing_and_xml_checks(self):
        class MockEl:
            def __init__(self, x, y, w, h, anchor):
                self.elementPositionX = x
                self.elementPositionY = y
                self.elementWidth = w
                self.elementHeight = h
                self._anchor = anchor

            def getAnchor(self):
                return self._anchor

        # TOP_LEFT_CORNER at y=3.0, height=6.75 -> y0 = -3.75 (off-page!)
        el_tl_oob = MockEl(11.35, 3.0, 5.3, 6.75, "TOP_LEFT_CORNER")
        self.assertEqual(self.exp._elm_bbox(el_tl_oob), (11.35, -3.75, 16.65, 3.0))
        self.assertTrue(self.exp._is_out_of_bounds(el_tl_oob, 17.0, 11.0))
        geom_str = self.exp._elm_geom(el_tl_oob)
        self.assertIn("anchor=TL", geom_str)
        self.assertIn("box=[11.35..16.65, -3.75..3]", geom_str)

        # BOTTOM_LEFT_CORNER at y=3.0, height=6.75 -> y0 = 3.0..9.75 (on-page)
        el_bl_ok = MockEl(11.35, 3.0, 5.3, 6.75, "BOTTOM_LEFT_CORNER")
        self.assertFalse(self.exp._is_out_of_bounds(el_bl_ok, 17.0, 11.0))
        self.assertIn("anchor=BL", self.exp._elm_geom(el_bl_ok))

        # Within 0.02 tolerance is not flagged off-page
        el_tol = MockEl(-0.015, 0.0, 1.0, 1.0, "BOTTOM_LEFT_CORNER")
        self.assertFalse(self.exp._is_out_of_bounds(el_tol, 17.0, 11.0))

        # Missing image file flagged [MISSING!]
        missing_audit = self.exp._picture_pixel_audit(
            r"C:\nonexistent_dir_xyz\missing_legend.png", el_bl_ok, "INCH"
        )
        self.assertEqual(missing_audit, "  [MISSING!]")

        # XML text tag warnings
        self.assertIn(
            "[UNESCAPED-&!]",
            self.exp._text_xml_warnings("Data & Sources: https://example.org/data"),
        )
        self.assertEqual(
            self.exp._text_xml_warnings("Data &amp; Sources: https://example.org/data"),
            "",
        )
        self.assertEqual(
            self.exp._text_xml_warnings("Plain text with A & B and no URL"),
            "",
        )
        self.assertIn(
            "[RAW-XML?]",
            self.exp._text_xml_warnings("Visit <LINK>https://example.org</LINK>"),
        )

    def test_layer_broken_memory_selection_and_inactive_map_counts(self):
        mock_arcpy = types.ModuleType("arcpy")
        cursor_called = {"count": 0}

        def fail_cursor(*args, **kwargs):
            cursor_called["count"] += 1
            raise AssertionError("SearchCursor must not run on inactive map")

        mock_arcpy.da = types.SimpleNamespace(
            Describe=lambda p: {"shapeType": "Polygon", "spatialReference": types.SimpleNamespace(factoryCode=2927)},
            SearchCursor=fail_cursor,
        )
        mock_arcpy.management = types.SimpleNamespace(
            GetCount=lambda target: ["5"] if hasattr(target, "definitionQuery") else ["20"]
        )

        class MockLyr:
            def __init__(self, name, src, broken=False, sel=None, dq="", blend="Alpha"):
                self.name = name
                self.longName = name
                self.visible = True
                self.isBroken = broken
                self.isNetworkAnalystLayer = False
                self.isGroupLayer = False
                self.isBasemapLayer = False
                self.isFeatureLayer = True
                self.isRasterLayer = False
                self.isWebLayer = False
                self.dataSource = src
                self.definitionQuery = dq
                self.symbology = None
                self.transparency = 0
                self.showLabels = False
                self.isTimeEnabled = False
                self.connectionProperties = {}
                self._sel = sel
                self._blend = blend

            def supports(self, prop):
                return prop in ("DATASOURCE", "DEFINITIONQUERY")

            def getSelectionSet(self):
                return self._sel

            def listCharts(self):
                return []

            def getDefinition(self, v):
                return types.SimpleNamespace(blendingMode=self._blend, featureBlendingMode="None", charts=[], labelClasses=[])

        prev_arcpy = reporter.arcpy
        reporter.arcpy = mock_arcpy
        try:
            broken_lines = "\n".join(self.exp._layer_lines(MockLyr("DeadLayer", r"C:\x.gdb\Dead", broken=True), 2927, include_stats=False))
            self.assertIn("[BROKEN!]", broken_lines)

            mem_lines = "\n".join(self.exp._layer_lines(MockLyr("TempBuf", r"memory\TempBuf", sel=[1, 2, 3], blend="Multiply"), 2927, include_stats=False))
            self.assertIn("[MEMORY!]", mem_lines)
            self.assertIn("selected=3/20", mem_lines)
            self.assertIn("blend=Multiply", mem_lines)

            inactive_plain = "\n".join(self.exp._layer_lines(MockLyr("Counties", r"C:\x.gdb\Counties"), 2927, include_stats=False))
            self.assertIn("n=20", inactive_plain)
            self.assertNotIn("blend=", inactive_plain)

            inactive_dq = "\n".join(self.exp._layer_lines(MockLyr("Filtered", r"C:\x.gdb\Counties", dq="Pop > 100"), 2927, include_stats=False))
            self.assertIn("shown=5/20", inactive_dq)
            self.assertEqual(cursor_called["count"], 0)
        finally:
            reporter.arcpy = prev_arcpy

    def test_cim_dashes_multilayer_and_uvr_coded_values(self):
        class CIMRGBColor:
            def __init__(self, vals):
                self.values = vals

        class CIMGeometricEffectDashes:
            def __init__(self, tmpl=None):
                self.dashTemplate = tmpl

        class CIMSolidStroke:
            def __init__(self, col, width, effects=None):
                self.color = col
                self.width = width
                self.effects = effects or []
                self.enable = True

        class CIMSolidFill:
            def __init__(self, col):
                self.color = col
                self.enable = True

        class CIMPolygonSymbol:
            def __init__(self, layers):
                self.symbolLayers = layers

        class CIMLineSymbol:
            def __init__(self, layers):
                self.symbolLayers = layers

        class CIMVectorMarker:
            def __init__(self, size, sym, geom):
                self.size = size
                self.markerGraphics = [types.SimpleNamespace(symbol=sym, geometry=geom)]
                self.enable = True

        class CIMPointSymbol:
            def __init__(self, layers):
                self.symbolLayers = layers

        class CIMSimpleRenderer:
            def __init__(self, sym):
                self.symbol = sym

        class CIMUniqueValueRenderer:
            def __init__(self, classes):
                self.groups = [types.SimpleNamespace(classes=classes)]

        # 3-layer feathered fill + dashed outline
        poly_sym = CIMPolygonSymbol([
            CIMSolidFill(CIMRGBColor([203, 213, 225, 40])),
            CIMSolidFill(CIMRGBColor([203, 213, 225, 25])),
            CIMSolidFill(CIMRGBColor([203, 213, 225, 10])),
            CIMSolidStroke(CIMRGBColor([30, 41, 59, 100]), 1.5, [CIMGeometricEffectDashes([5.0, 3.0])]),
        ])
        poly_style = self.exp._cim_renderer_style(types.SimpleNamespace(renderer=CIMSimpleRenderer(poly_sym)))
        self.assertIn("3-layer fill", poly_style)
        self.assertIn("outline=#1E293B/1.5pt dash=[5,3]", poly_style)

        # 3-stroke line with dashed top stroke
        line_sym = CIMLineSymbol([
            CIMSolidStroke(CIMRGBColor([0, 137, 123, 100]), 2.0, [CIMGeometricEffectDashes()]),
            CIMSolidStroke(CIMRGBColor([255, 255, 255, 100]), 4.0),
            CIMSolidStroke(CIMRGBColor([0, 0, 0, 50]), 5.0),
        ])
        line_style = self.exp._cim_renderer_style(types.SimpleNamespace(renderer=CIMSimpleRenderer(line_sym)))
        self.assertIn("stroke=#00897B/2pt dashed", line_style)
        self.assertIn("+1 symbol layer", line_style)

        # UniqueValueRenderer coded value + label vs matching value/label
        diamond_geom = {"rings": [[[0, 5], [5, 0], [0, -5], [-5, 0], [0, 5]]]}
        pt_sym = CIMPointSymbol([
            CIMVectorMarker(
                8.6,
                CIMPolygonSymbol([CIMSolidFill(CIMRGBColor([56, 201, 181, 100]))]),
                diamond_geom,
            )
        ])
        uvr = CIMUniqueValueRenderer([
            types.SimpleNamespace(
                label="4-port IS/US Station",
                values=[types.SimpleNamespace(fieldValues=["4"])],
                symbol=pt_sym,
            ),
            types.SimpleNamespace(
                label="Interstate",
                values=[types.SimpleNamespace(fieldValues=["Interstate"])],
                symbol=pt_sym,
            ),
        ])
        uvr_style = self.exp._cim_renderer_style(types.SimpleNamespace(renderer=uvr), geom_hint="point")
        self.assertIn('4 ("4-port IS/US St..."):diamond(4v) #38C9B5/8.6pt', uvr_style)
        self.assertIn("Interstate:diamond(4v) #38C9B5/8.6pt", uvr_style)

    def test_network_dataset_clean_reporting(self):
        sr = types.SimpleNamespace(
            name="NAD_1983_HARN_StatePlane_Washington_South_FIPS_4602_Feet",
            factoryCode=2927,
        )
        nd_desc = {
            "dataType": "NetworkDataset",
            "isBuilt": True,
            "elevationModel": "None",
            "spatialReference": sr,
            "edgeSources": [{"name": "PNW_Roads", "sourceType": "EdgeFeature"}],
            "junctionSources": [{"name": "PNW_Highway_ND_Junctions", "sourceType": "SystemJunction"}],
            "attributes": [{"name": "Length", "usageType": "Cost", "dataType": "Double"}],
            "travelModes": [{"name": "Driving Distance", "type": "AUTOMOBILE"}],
        }
        self.exp.lines = []
        self.exp._report_network_dataset(r"P1_Network_FD\PNW_Highway_ND", (nd_desc, True))
        out = "\n".join(self.exp.lines)
        self.assertIn(
            r"P1_Network_FD\PNW_Highway_ND  [NetworkDataset]  built=yes  elevation=NO_ELEVATION  travel_modes=[Driving Distance]",
            out,
        )
        self.assertIn("edges=PNW_Roads | junctions=PNW_Highway_ND_Junctions | costs=[Length (Double)]", out)
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)

        # Empty travel modes -> travel_modes=NONE
        nd_empty_tm = dict(nd_desc, isBuilt=False, travelModes=[])
        self.exp.lines = []
        self.exp._report_network_dataset("Empty_ND", (nd_empty_tm, True))
        out2 = "\n".join(self.exp.lines)
        self.assertIn("built=no  elevation=NO_ELEVATION  travel_modes=NONE", out2)

        # Fallback when da.Describe omits isBuilt, travelModes, and attribute usageType
        da_sparse = {
            "dataType": "NetworkDataset",
            "elevationModel": "None",
            "spatialReference": sr,
            "edgeSources": [{"name": "PNW_Roads"}],
            "junctionSources": [{"name": "PNW_Highway_ND_Junctions"}],
            "attributes": [{"name": "Length"}],
        }
        mock_arcpy = types.ModuleType("arcpy")
        mock_arcpy.Describe = lambda p: types.SimpleNamespace(
            isBuilt=True,
            elevationModel="NO_ELEVATION",
            travelModes=[],
            attributes=[types.SimpleNamespace(name="Length", usageType="Cost", dataType="Double")],
        )
        mock_arcpy.nax = types.SimpleNamespace(
            NetworkDataset=lambda p: types.SimpleNamespace(
                isBuilt=True,
                travelModes={"Driving Distance": object()},
            )
        )
        prev_arcpy = reporter.arcpy
        reporter.arcpy = mock_arcpy
        try:
            self.exp.lines = []
            self.exp._report_network_dataset(
                r"P1_Network_FD\PNW_Highway_ND",
                (da_sparse, True),
                path=r"C:\x.gdb\P1_Network_FD\PNW_Highway_ND",
            )
        finally:
            reporter.arcpy = prev_arcpy
        out3 = "\n".join(self.exp.lines)
        self.assertIn("built=yes  elevation=NO_ELEVATION  travel_modes=[Driving Distance]", out3)
        self.assertIn("costs=[Length (Double)]", out3)

        # Empty 0-row FC with NaN extent omits noisy 'X nan .. nan' line
        nan_fc_desc = {
            "dataType": "FeatureClass",
            "shapeType": "Polyline",
            "hasM": False,
            "hasZ": False,
            "spatialReference": sr,
            "extent": types.SimpleNamespace(XMin=float("nan"), XMax=float("nan"), YMin=float("nan"), YMax=float("nan")),
            "fields": [],
            "indexes": [],
        }
        self.exp._desc_cache[self.exp._norm_key(r"C:\x.gdb\EmptyFC")] = (nan_fc_desc, True)
        self.exp._count_cache[self.exp._norm_key(r"C:\x.gdb\EmptyFC")] = 0
        self.exp.lines = []
        self.exp.report_dataset(r"C:\x.gdb\EmptyFC", r"C:\x.gdb", {}, multi_gdb=False)
        out_nan = "\n".join(self.exp.lines)
        self.assertIn("EmptyFC  [FeatureClass Polyline]  rows=0", out_nan)
        self.assertNotIn("nan", out_nan.lower())

    def test_small_table_preview_and_runtime_override(self):
        mock_arcpy = types.ModuleType("arcpy")
        sample_rows = [("P2_Base", 2026, 7597, 45.2), ("P3_Exp", 2025, 210, 78.5)]

        class MockCur:
            def __init__(self, path, fields):
                self._rows = sample_rows

            def __enter__(self):
                return iter(self._rows)

            def __exit__(self, *args):
                pass

        mock_arcpy.da = types.SimpleNamespace(SearchCursor=MockCur)
        fields = [
            types.SimpleNamespace(name="OBJECTID", type="OID"),
            types.SimpleNamespace(name="Scenario", type="String"),
            types.SimpleNamespace(name="Actual_Year", type="Integer"),
            types.SimpleNamespace(name="Record_Count", type="Integer"),
            types.SimpleNamespace(name="Cost_M", type="Double"),
        ]

        prev_arcpy = reporter.arcpy
        reporter.arcpy = mock_arcpy
        try:
            self.exp.lines = []
            self.exp._report_table_preview("mock_tbl", "Scenario_Summary", fields, 2)
            out = "\n".join(self.exp.lines)
            self.assertIn("preview (2 rows):", out)
            self.assertIn("Scenario | Actual_Year | Record_Count | Cost_M", out)
            self.assertIn("P2_Base  | 2026        | 7,597        | 45.2", out)
            self.assertIn("P3_Exp   | 2025        | 210          | 78.5", out)

            # Exceeding max rows skips preview
            self.exp.lines = []
            self.exp._report_table_preview("mock_tbl", "Big_Table", fields, 50)
            self.assertEqual(self.exp.lines, [])

            # Disabling via runtime parameter skips preview
            no_prev = reporter.ArcGISProStateReporter(preview_small_tables=False)
            no_prev._report_table_preview("mock_tbl", "Scenario_Summary", fields, 2)
            self.assertEqual(no_prev.lines, [])
        finally:
            reporter.arcpy = prev_arcpy

        # Verify run() forwards preview kwargs
        captured = {}
        orig_cls = reporter.ArcGISProStateReporter

        class SpyReporter:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            def run(self):
                return "ok"

        reporter.ArcGISProStateReporter = SpyReporter
        try:
            reporter.run(preview_small_tables=False, max_table_preview_rows=5)
        finally:
            reporter.ArcGISProStateReporter = orig_cls
        self.assertEqual(captured["preview_small_tables"], False)
        self.assertEqual(captured["max_table_preview_rows"], 5)

    def test_deterministic_layout_ordering_and_named_graphics(self):
        def mk_el(etype, name, x=1.0, y=1.0, w=2.0, h=1.0, **extra):
            ns = types.SimpleNamespace(
                type=etype,
                name=name,
                visible=True,
                elementPositionX=x,
                elementPositionY=y,
                elementWidth=w,
                elementHeight=h,
                getAnchor=lambda: "BOTTOM_LEFT_CORNER",
                **extra,
            )
            return ns

        # Intentionally scrambled order
        el_text_bottom = mk_el("TEXT_ELEMENT", "Footnote", x=0.5, y=0.3, w=10.0, h=0.4, text="Source: DOT", isOverflowing=False)
        el_text_top = mk_el("TEXT_ELEMENT", "Title", x=0.5, y=9.8, w=10.0, h=0.6, text="Main Title", isOverflowing=False)
        el_frame = mk_el(
            "MAPFRAME_ELEMENT",
            "Plate_MapFrame",
            x=0.3,
            y=3.06,
            w=10.4,
            h=4.48,
            map=types.SimpleNamespace(name="Map_P2", spatialReference=types.SimpleNamespace(type="Projected", factoryCode=2927)),
            camera=types.SimpleNamespace(scale=500000.0, X=1186727.0, Y=737057.0, heading=0.0),
            time=None,
        )
        el_g_generic = mk_el("GRAPHIC_ELEMENT", "Rectangle 1")
        el_g_named_b = mk_el("GRAPHIC_ELEMENT", "Header_Accent_Bar")
        el_g_named_a = mk_el("GRAPHIC_ELEMENT", "Card_Divider")

        lyt = types.SimpleNamespace(
            name="Plate_1",
            pageWidth=17.0,
            pageHeight=11.0,
            pageUnits="INCH",
            listElements=lambda: [el_text_bottom, el_g_named_b, el_frame, el_g_generic, el_text_top, el_g_named_a],
        )
        self.exp.aprx = types.SimpleNamespace(listLayouts=lambda: [lyt])
        self.exp.lines = []
        self.exp._report_layouts()
        out = "\n".join(self.exp.lines)

        idx_frame = out.index("frame 'Plate_MapFrame'")
        idx_top = out.index("text 'Title'")
        idx_bot = out.index("text 'Footnote'")
        self.assertLess(idx_frame, idx_top)
        self.assertLess(idx_top, idx_bot)
        self.assertIn("center=(1186727, 737057)", out)
        self.assertIn("other elements: GRAPHIC_ELEMENT=3 (named: Card_Divider, Header_Accent_Bar)", out)

        # Generic-only graphics show count only
        lyt_generic = types.SimpleNamespace(
            name="Plate_2",
            pageWidth=17.0,
            pageHeight=11.0,
            pageUnits="INCH",
            listElements=lambda: [mk_el("GRAPHIC_ELEMENT", "Rectangle"), mk_el("GRAPHIC_ELEMENT", "Line 2")],
        )
        self.exp.aprx = types.SimpleNamespace(listLayouts=lambda: [lyt_generic])
        self.exp.lines = []
        self.exp._report_layouts()
        out2 = "\n".join(self.exp.lines)
        self.assertIn("other elements: GRAPHIC_ELEMENT=2", out2)
        self.assertNotIn("named:", out2)

    def test_source_kind_classification(self):
        # Local file-based paths (Windows drive, UNC, POSIX) and memory sources
        self.assertEqual(self.exp._source_kind(r"C:\proj\data.gdb\Parcels", {}), "local")
        self.assertEqual(self.exp._source_kind(r"\\nas\gis\a.gdb\x", {}), "local")
        self.assertEqual(self.exp._source_kind("/mnt/gis/data.gdb/Parcels", {}), "local")
        self.assertEqual(self.exp._source_kind(r"memory\TempBuf", {}), "local")
        self.assertEqual(self.exp._source_kind(r"in_memory\Scratch", {}), "local")

        # Web sources
        self.assertEqual(self.exp._source_kind("https://example.org/FeatureServer/0", {}), "web")
        self.assertEqual(
            self.exp._source_kind(r"C:\neutral\Layer", {"connection_info": {"url": "https://example.org"}}),
            "web",
        )

        # Enterprise database sources
        self.assertEqual(self.exp._source_kind(r"C:\proj\prod.sde\GIS.DBO.Parcels", {}), "database")
        self.assertEqual(
            self.exp._source_kind("SERVER=sql01,INSTANCE=sde:sqlserver:sql01,USER=jroe,Dataset=GIS.DBO.Parcels", {}),
            "database",
        )
        self.assertEqual(
            self.exp._source_kind(
                r"C:\proj\neutral\Parcels",
                {"workspace_factory": "SDE", "dataset": "GIS.DBO.Parcels"},
            ),
            "database",
        )
        self.assertEqual(
            self.exp._source_kind(
                r"C:\proj\local.gdb\Parcels",
                {
                    "source": {"workspace_factory": "File Geodatabase", "connection_info": {"database": r"C:\proj\local.gdb"}},
                    "destination": {
                        "source": {"workspace_factory": "File Geodatabase"},
                        "destination": {"workspace_factory": "SDE", "connection_info": {"server": "gis-sql01"}},
                    },
                },
            ),
            "database",
        )

        # Unknown relative / empty sources
        self.assertEqual(self.exp._source_kind("GIS.DBO.Parcels", {}), "unknown")
        self.assertEqual(self.exp._source_kind("", {}), "unknown")

    def test_enterprise_geodatabase_layers_and_tables_never_scanned(self):
        mock_arcpy = types.ModuleType("arcpy")
        calls = {"get_count": 0, "cursor": 0, "describe": 0}

        def fail_get_count(target):
            calls["get_count"] += 1
            raise AssertionError(f"GetCount must not be called on enterprise source: {target}")

        def fail_cursor(*args, **kwargs):
            calls["cursor"] += 1
            raise AssertionError("SearchCursor must not be called on enterprise source")

        def mock_describe(path):
            calls["describe"] += 1
            return {
                "shapeType": "Polygon",
                "spatialReference": types.SimpleNamespace(factoryCode=4326),
                "fields": [
                    types.SimpleNamespace(name="OBJECTID", type="OID"),
                    types.SimpleNamespace(name="Parcel_Acres", type="Double"),
                ],
            }

        mock_arcpy.da = types.SimpleNamespace(Describe=mock_describe, SearchCursor=fail_cursor)
        mock_arcpy.management = types.SimpleNamespace(GetCount=fail_get_count)

        class MockEntLayer:
            def __init__(self, name, src, conn=None, dq=""):
                self.name = name
                self.longName = name
                self.visible = True
                self.isBroken = False
                self.isNetworkAnalystLayer = False
                self.isGroupLayer = False
                self.isBasemapLayer = False
                self.isFeatureLayer = True
                self.isRasterLayer = False
                self.isWebLayer = False
                self.dataSource = src
                self.connectionProperties = conn if conn is not None else {}
                self.definitionQuery = dq
                self.symbology = None
                self.transparency = 0
                self.showLabels = False
                self.isTimeEnabled = False

            def supports(self, prop):
                return prop in ("DATASOURCE", "DEFINITIONQUERY")

            def getSelectionSet(self):
                return None

            def listCharts(self):
                return []

            def getDefinition(self, v):
                return types.SimpleNamespace(blendingMode="Alpha", featureBlendingMode="None", charts=[], labelClasses=[])

        class MockEntTable:
            def __init__(self, name, src, conn=None):
                self.name = name
                self.isBroken = False
                self.dataSource = src
                self.connectionProperties = conn if conn is not None else {}
                self.definitionQuery = ""

            def getSelectionSet(self):
                return [1, 2]

            def listCharts(self):
                return []

        ent_cases = [
            ("SdePath", r"C:\proj\prod.sde\GIS.DBO.Parcels", {}),
            (
                "ConnString",
                "SERVER=sql-prod01,INSTANCE=sde:sqlserver:sql-prod01,USER=alice,PASSWORD=topsecret,Dataset=GIS.DBO.Parcels",
                {},
            ),
            (
                "NeutralSdeConn",
                r"C:\proj\neutral\Parcels",
                {"workspace_factory": "SDE", "dataset": "GIS.DBO.Parcels", "connection_info": {"server": "sql-prod01"}},
            ),
        ]

        joined_cases = [
            (
                "JoinedToSdeDest",
                r"C:\proj\local.gdb\LocalParcels",
                {
                    "source": {"workspace_factory": "File Geodatabase", "dataset": "LocalParcels"},
                    "destination": {
                        "workspace_factory": "SDE",
                        "dataset": "GIS.DBO.OwnerLookup",
                        "connection_info": {"instance": "sde:postgresql:sql-prod01"},
                    },
                },
            ),
            (
                "JoinedToSdeSource",
                r"C:\proj\local.gdb\LocalParcels",
                {
                    "source": {
                        "workspace_factory": "SDE",
                        "dataset": "GIS.DBO.OwnerLookup",
                        "connection_info": {"server": "sql-prod01"},
                    },
                    "destination": {
                        "workspace_factory": "File Geodatabase",
                        "dataset": "LocalParcels",
                        "connection_info": {"database": r"C:\proj\local.gdb"},
                    },
                },
            ),
        ]

        prev_arcpy = reporter.arcpy
        reporter.arcpy = mock_arcpy
        try:
            for label, src, conn in ent_cases:
                lyr = MockEntLayer(label, src, conn=conn, dq="Status = 1")
                out = "\n".join(self.exp._layer_lines(lyr, 2927, include_stats=True))
                self.assertIn("src=<database>\\", out, label)
                self.assertIn("rows=skipped (enterprise database)", out, label)
                self.assertIn("sr=WKID 4326 (!=map)", out, label)
                for secret in ("prod.sde", "sql-prod01", "alice", "topsecret", "SERVER=", "INSTANCE="):
                    self.assertNotIn(secret, out, f"{label} leaked {secret}")

                tbl = MockEntTable(label + "_Tbl", src, conn=conn)
                tout = "\n".join(self.exp._table_lines(tbl, include_stats=True))
                self.assertIn("src=<database>\\", tout, label)
                self.assertIn("rows=skipped (enterprise database)", tout, label)
                for secret in ("prod.sde", "sql-prod01", "alice", "topsecret", "SERVER=", "INSTANCE="):
                    self.assertNotIn(secret, tout, f"{label} table leaked {secret}")

            # Local layers/tables joined to enterprise tables keep real local src path
            for label, src, conn in joined_cases:
                lyr = MockEntLayer(label, src, conn=conn, dq="Status = 1")
                out = "\n".join(self.exp._layer_lines(lyr, 2927, include_stats=True))
                self.assertIn(r"src=C:\proj\local.gdb\LocalParcels", out, label)
                self.assertNotIn("src=<database>", out, label)
                self.assertIn("rows=skipped (joined to enterprise database)", out, label)
                for secret in ("sql-prod01", "sde:postgresql", "SERVER=", "INSTANCE="):
                    self.assertNotIn(secret, out, f"{label} leaked {secret}")

                tbl = MockEntTable(label + "_Tbl", src, conn=conn)
                tout = "\n".join(self.exp._table_lines(tbl, include_stats=True))
                self.assertIn(r"src=C:\proj\local.gdb\LocalParcels", tout, label)
                self.assertNotIn("src=<database>", tout, label)
                self.assertIn("rows=skipped (joined to enterprise database)", tout, label)
                for secret in ("sql-prod01", "sde:postgresql", "SERVER=", "INSTANCE="):
                    self.assertNotIn(secret, tout, f"{label} table leaked {secret}")

            # Network Analyst sublayers: skip database/web, keep unknown
            na_counts = []
            mock_arcpy.management = types.SimpleNamespace(
                GetCount=lambda sub: (na_counts.append(sub.name) or ["7"])
            )
            sub_unknown = types.SimpleNamespace(name="Facilities", visible=True, isBroken=False, dataSource="", connectionProperties={})
            sub_db = types.SimpleNamespace(name="Barriers", visible=True, isBroken=False, dataSource=r"C:\p\x.sde\GIS.Barriers", connectionProperties={})
            sub_web = types.SimpleNamespace(name="WebSub", visible=True, isBroken=False, dataSource="https://example.org/FeatureServer/0", connectionProperties={})
            na_lyr = types.SimpleNamespace(listLayers=lambda: [sub_unknown, sub_db, sub_web])
            na_details = " | ".join(self.exp._na_layer_details(na_lyr, None, []))
            self.assertEqual(na_counts, ["Facilities"])
            self.assertIn("Facilities=7", na_details)
            self.assertIn("Barriers", na_details)
            self.assertNotIn("Barriers=7", na_details)
        finally:
            reporter.arcpy = prev_arcpy

        self.assertEqual(calls["get_count"], 0)
        self.assertEqual(calls["cursor"], 0)
        self.assertGreater(calls["describe"], 0)

    def test_local_layer_getcount_failure_skips_searchcursor(self):
        mock_arcpy = types.ModuleType("arcpy")
        cursor_called = {"count": 0}

        def raising_get_count(target):
            raise RuntimeError("locked table")

        def fail_cursor(*args, **kwargs):
            cursor_called["count"] += 1
            raise AssertionError("SearchCursor must not run when GetCount fails")

        mock_arcpy.da = types.SimpleNamespace(
            Describe=lambda p: {
                "shapeType": "Point",
                "spatialReference": types.SimpleNamespace(factoryCode=2927),
                "fields": [
                    types.SimpleNamespace(name="OBJECTID", type="OID"),
                    types.SimpleNamespace(name="Ports", type="Integer"),
                ],
            },
            SearchCursor=fail_cursor,
        )
        mock_arcpy.management = types.SimpleNamespace(GetCount=raising_get_count)

        class MockLocalLyr:
            name = "LockedSites"
            longName = "LockedSites"
            visible = True
            isBroken = False
            isNetworkAnalystLayer = False
            isGroupLayer = False
            isBasemapLayer = False
            isFeatureLayer = True
            isRasterLayer = False
            isWebLayer = False
            dataSource = r"C:\proj\local.gdb\LockedSites"
            connectionProperties = {}
            definitionQuery = ""
            symbology = None
            transparency = 0
            showLabels = False
            isTimeEnabled = False

            def supports(self, prop):
                return prop in ("DATASOURCE", "DEFINITIONQUERY")

            def getSelectionSet(self):
                return [1, 2, 3]

            def listCharts(self):
                return []

            def getDefinition(self, v):
                return types.SimpleNamespace(blendingMode="Alpha", featureBlendingMode="None", charts=[], labelClasses=[])

        prev_arcpy = reporter.arcpy
        reporter.arcpy = mock_arcpy
        try:
            out = "\n".join(self.exp._layer_lines(MockLocalLyr(), 2927, include_stats=True))
        finally:
            reporter.arcpy = prev_arcpy

        self.assertEqual(cursor_called["count"], 0)
        self.assertIn("stats: (skipped, row count unavailable)", out)

    def test_sensitive_field_detection_and_table_preview_redaction(self):
        for name in (
            "PhoneNumber",
            "E-Mail",
            "EmailAddr",
            "OWNER",
            "Owner_Name",
            "GIS.DBO.Parcels.OWNER",
            "First_Name",
            "LastName",
            "Full_Name",
            "ContactName",
            "Street_Addr",
            "User_Password",
            "SSN",
            "DOB",
            "Birth_Date",
        ):
            self.assertTrue(self.exp._is_sensitive_field(name), f"Expected sensitive: {name}")

        for name in ("OWNERSHIP", "OwnerType", "ClassName", "Description", "Notes", "County", "Upgrade_Ports"):
            self.assertFalse(self.exp._is_sensitive_field(name), f"Expected non-sensitive: {name}")

        # Sensitive numeric and text fields excluded from stats/cats
        fields = [
            types.SimpleNamespace(name="SSN", type="Integer"),
            types.SimpleNamespace(name="PhoneNumber", type="String"),
            types.SimpleNamespace(name="EmailAddr", type="String"),
            types.SimpleNamespace(name="OWNER", type="String"),
            types.SimpleNamespace(name="OWNERSHIP", type="String"),
            types.SimpleNamespace(name="OwnerType", type="String"),
            types.SimpleNamespace(name="Upgrade_Ports", type="Integer"),
        ]
        self.exp._desc_cache[self.exp._norm_key("mock_pii")] = ({"fields": fields}, True)
        num_f, txt_f = self.exp._stat_field_lists(None, "mock_pii", has_joins=False)
        self.assertEqual(num_f, ["Upgrade_Ports"])
        self.assertEqual(txt_f, ["OWNERSHIP", "OwnerType"])

        # Table preview: cursor must NEVER request hidden columns, cells show <hidden>, Description stays visible
        requested_cols = []
        mock_arcpy = types.ModuleType("arcpy")

        class SpyCursor:
            def __init__(self, path, cols):
                requested_cols.append(list(cols))
                self._rows = [("P1", "Primary route"), ("P2", "Backup route")]

            def __enter__(self):
                return iter(self._rows)

            def __exit__(self, *args):
                pass

        mock_arcpy.da = types.SimpleNamespace(SearchCursor=SpyCursor)
        tbl_fields = [
            types.SimpleNamespace(name="OBJECTID", type="OID"),
            types.SimpleNamespace(name="Code", type="String"),
            types.SimpleNamespace(name="Owner_Name", type="String"),
            types.SimpleNamespace(name="PhoneNumber", type="String"),
            types.SimpleNamespace(name="Description", type="String"),
        ]
        all_sensitive_fields = [
            types.SimpleNamespace(name="OBJECTID", type="OID"),
            types.SimpleNamespace(name="OWNER", type="String"),
            types.SimpleNamespace(name="EmailAddr", type="String"),
        ]

        prev_arcpy = reporter.arcpy
        reporter.arcpy = mock_arcpy
        try:
            self.exp.lines = []
            self.exp._report_table_preview("mock_tbl", "Lookup", tbl_fields, 2)
            out = "\n".join(self.exp.lines)
            self.assertEqual(requested_cols, [["Code", "Description"]])
            self.assertIn("Code | Owner_Name | PhoneNumber | Description", out)
            self.assertIn("P1   | <hidden>   | <hidden>    | Primary route", out)

            # All-sensitive table skips preview completely without opening cursor
            self.exp.lines = []
            self.exp._report_table_preview("mock_tbl2", "OnlyPII", all_sensitive_fields, 2)
            self.assertEqual(self.exp.lines, [])
            self.assertEqual(len(requested_cols), 1)
        finally:
            reporter.arcpy = prev_arcpy

    def test_custom_sensitive_field_settings_normalized(self):
        prev_names = reporter.SENSITIVE_FIELD_NAMES
        prev_subs = reporter.SENSITIVE_FIELD_SUBSTRINGS
        try:
            reporter.SENSITIVE_FIELD_NAMES = prev_names + ("Tenant_Name", "___")
            reporter.SENSITIVE_FIELD_SUBSTRINGS = prev_subs + ("Tax-ID", "")

            for name in ("Tenant_Name", "TenantName", "Parcels.TENANT_NAME", "Tenant-Name", "Primary_Tax_ID", "TaxIDNum"):
                self.assertTrue(self.exp._is_sensitive_field(name), f"Expected sensitive: {name}")
            for name in ("County", "Upgrade_Ports", "TenantCode"):
                self.assertFalse(self.exp._is_sensitive_field(name), f"Expected non-sensitive: {name}")

            fields = [
                types.SimpleNamespace(name="Tenant_Name", type="String"),
                types.SimpleNamespace(name="Primary_Tax_ID", type="Integer"),
                types.SimpleNamespace(name="County", type="String"),
            ]
            self.exp._desc_cache[self.exp._norm_key("mock_custom_pii")] = ({"fields": fields}, True)
            num_f, txt_f = self.exp._stat_field_lists(None, "mock_custom_pii", has_joins=False)
            self.assertEqual(num_f, [])
            self.assertEqual(txt_f, ["County"])
        finally:
            reporter.SENSITIVE_FIELD_NAMES = prev_names
            reporter.SENSITIVE_FIELD_SUBSTRINGS = prev_subs

    def test_scrub_text_paths_tokens_and_connection_strings(self):
        raw = "\n".join([
            r"aprx          C:\Users\jroe\Projects\Demo\Demo.aprx",
            r"alt           c:/users/JROE/Projects/Demo/Demo.aprx",
            r"exact         C:\Users\jroe",
            r"sibling       C:\Users\jroe2\Projects\Other.aprx",
            r"sibling2      C:\Users\jroe_old\Projects\Other.aprx",
            "url1          https://gis.example.org/FeatureServer/0?token=SecretTok123&f=json",
            "url2          https://maps.example.org/tiles?api_key=K99&sig=abc123&key=val&signature=xyz#top",
            "url3          https://api.example.org/data?access_token=AT1&apikey=AK2&subscription-key=SK3&X-Amz-Signature=SIG4&X-Amz-Expires=300&client_secret=CS5&user_password=PW6&auth_sig=AS7&where=key=1",
            "conn1         SERVER=gis-sql01,INSTANCE=sde:sqlserver:gis-sql01,USER=jroe,PASSWORD=p@ss!,Dataset=GIS.DBO.Parcels",
            "conn2         ENCRYPTED_PASSWORD=000022ff;DB_CONNECTION_PROPERTIES=prod.corp.local",
            'conn3         SERVER=gis-sql02;USER="alice smith";PASSWORD="my secret";DATABASE=prod',
            "conn4         note=SERVER=gis-sql03;ENCRYPTED_PASSWORD=0000ab==;USER=carol",
            'pw_dq         PASSWORD="quoted_secret"',
            "pw_sq         PASSWORD='single_secret'",
            "pw_sp         query=Password = 'spaced_secret' AND Status = 'Open'",
            "normal_q      query=User = 5 AND Status = 'Open'",
            "normal_cats   cats (n=15, 0 nulls): Role[2 vals: User=12, Admin=3]",
            "normal_sep    notes: Server=5, Local=2; User=12; Admin=3",
        ])
        scrubbed = self.exp._scrub_text(raw, home_dir=r"C:\Users\jroe")

        self.assertIn(r"aprx          %USERPROFILE%\Projects\Demo\Demo.aprx", scrubbed)
        self.assertIn("alt           %USERPROFILE%/Projects/Demo/Demo.aprx", scrubbed)
        self.assertIn("exact         %USERPROFILE%", scrubbed)
        # jroe2 and jroe_old must NOT be corrupted
        self.assertIn(r"sibling       C:\Users\jroe2\Projects\Other.aprx", scrubbed)
        self.assertIn(r"sibling2      C:\Users\jroe_old\Projects\Other.aprx", scrubbed)
        # URL query secrets (including suffix matches) hidden, non-secret params preserved
        self.assertIn("https://gis.example.org/FeatureServer/0?token=<hidden>&f=json", scrubbed)
        self.assertIn("https://maps.example.org/tiles?api_key=<hidden>&sig=<hidden>&key=<hidden>&signature=<hidden>#top", scrubbed)
        self.assertIn(
            "https://api.example.org/data?access_token=<hidden>&apikey=<hidden>&subscription-key=<hidden>"
            "&X-Amz-Signature=<hidden>&X-Amz-Expires=300&client_secret=<hidden>&user_password=<hidden>"
            "&auth_sig=<hidden>&where=key=1",
            scrubbed,
        )
        # DB connection secrets hidden, Dataset/DATABASE preserved
        self.assertIn(
            "SERVER=<hidden>,INSTANCE=<hidden>,USER=<hidden>,PASSWORD=<hidden>,Dataset=GIS.DBO.Parcels",
            scrubbed,
        )
        self.assertIn("ENCRYPTED_PASSWORD=<hidden>;DB_CONNECTION_PROPERTIES=<hidden>", scrubbed)
        self.assertIn("SERVER=<hidden>;USER=<hidden>;PASSWORD=<hidden>;DATABASE=prod", scrubbed)
        self.assertIn("note=SERVER=<hidden>;ENCRYPTED_PASSWORD=<hidden>;USER=<hidden>", scrubbed)
        # PASSWORD always redacted, quoted or unquoted
        self.assertIn("pw_dq         PASSWORD=<hidden>", scrubbed)
        self.assertIn("pw_sq         PASSWORD=<hidden>", scrubbed)
        self.assertIn("pw_sp         query=Password = <hidden> AND Status = 'Open'", scrubbed)
        # Normal report text with User/Server is NOT damaged
        self.assertIn("normal_q      query=User = 5 AND Status = 'Open'", scrubbed)
        self.assertIn("normal_cats   cats (n=15, 0 nulls): Role[2 vals: User=12, Admin=3]", scrubbed)
        self.assertIn("normal_sep    notes: Server=5, Local=2; User=12; Admin=3", scrubbed)
        for secret in (
            "SecretTok123", "K99", "AT1", "AK2", "SK3", "SIG4", "CS5", "PW6", "AS7",
            "p@ss!", "000022ff", "0000ab==", "prod.corp.local", "gis-sql01", "gis-sql02", "gis-sql03", "carol",
            "alice smith", "my secret", "quoted_secret", "single_secret", "spaced_secret",
        ):
            self.assertNotIn(secret, scrubbed)

    def test_sde_filenames_redacted_in_default_gdb_files_and_notes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            aprx_path = os.path.join(tmpdir, "Demo.aprx")
            sde_path = os.path.join(tmpdir, "gis_prod_jroe.sde")
            note_path = os.path.join(tmpdir, "readme.txt")
            open(aprx_path, "w").close()
            open(sde_path, "w").close()
            open(note_path, "w").close()

            self.exp.project_dir = tmpdir
            self.exp.aprx = types.SimpleNamespace(
                filePath=aprx_path,
                defaultGeodatabase=sde_path,
                activeMap=None,
                activeView=None,
                folderConnections=[],
            )

            # 1. default gdb prints <database>.sde
            self.exp.lines = []
            self.exp.report_project_header()
            header_out = "\n".join(self.exp.lines)
            self.assertIn("default gdb   <database>.sde", header_out)
            self.assertNotIn("gis_prod_jroe", header_out)

            # External .sde path as default gdb also prints <database>.sde
            self.exp.aprx.defaultGeodatabase = r"C:\Connections\sql01_alice.sde"
            self.exp.lines = []
            self.exp.report_project_header()
            header_ext = "\n".join(self.exp.lines)
            self.assertIn("default gdb   <database>.sde", header_ext)
            self.assertNotIn("sql01_alice", header_ext)

            # 2. project file list prints <database>.sde
            self.exp.lines = []
            self.exp.report_files()
            files_out = "\n".join(self.exp.lines)
            self.assertIn("  <database>.sde  ", files_out)
            self.assertIn("  readme.txt  ", files_out)
            self.assertNotIn("gis_prod_jroe", files_out)

            # 3. error notes replace .sde filenames with <database>.sde (idempotently)
            self.exp.notes = []
            self.exp.note(
                "Describe tbl Owner",
                OSError(r'"C:\Connections\sql01_alice.sde\GIS.DBO.Owner" does not exist'),
            )
            self.exp.note(
                "Describe tbl Spaced",
                OSError(r'"C:\Users\jroe\My Docs\prod sql01.sde\GIS.DBO.Owner" does not exist'),
            )
            self.exp.note(
                "layer Parcels",
                RuntimeError("Cannot open prod_sql02_bob.SDE"),
            )
            self.exp.note(
                "layer Parens",
                RuntimeError("Cannot open prod(gis_editor).sde"),
            )
            notes_raw = "\n".join(self.exp.notes)
            notes_scrubbed = self.exp._scrub_text(notes_raw, home_dir=r"C:\Users\jroe")
            for text in (notes_raw, notes_scrubbed):
                self.assertIn(r'"C:\Connections\<database>.sde\GIS.DBO.Owner"', text)
                self.assertIn("Cannot open <database>.sde", text)
                self.assertIn("layer Parens: RuntimeError: Cannot open <database>.sde", text)
                for leaked in ("sql01_alice.sde", "prod sql01.sde", "prod_sql02_bob.SDE", "prod(gis_editor).sde"):
                    self.assertNotIn(leaked, text)
            self.assertIn(r'"%USERPROFILE%\My Docs\<database>.sde\GIS.DBO.Owner"', notes_scrubbed)
            # Idempotent on repeated scrubbing
            self.assertEqual(self.exp._scrub_text(notes_scrubbed, home_dir=r"C:\Users\jroe"), notes_scrubbed)

            # Table/layer names owned by the 'sde' schema must NOT be mangled
            sde_owner_text = (
                r"src=<database>\GISDB.sde.Parcels | joined=GISDB.sde.Parcels "
                r"| query=GISDB.sde.Parcels.Status = 1"
            )
            self.assertEqual(self.exp._scrub_text(sde_owner_text, home_dir=r"C:\Users\jroe"), sde_owner_text)


if __name__ == "__main__":
    unittest.main()
