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
            types.SimpleNamespace(name="County", type="String"),
        ]
        src = "mock_override_fc"
        custom._desc_cache[custom._norm_key(src)] = ({"fields": fields}, True)
        num_fields, text_fields = custom._stat_field_lists(None, src, has_joins=False)
        self.assertEqual(num_fields, ["Site_ID", "Upgrade_Ports"])
        self.assertEqual(text_fields, ["Station_Phone", "County"])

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
            self.assertNotIn("[DISTORTED]", content)
            self.assertNotIn("Notes while inspecting", content)


if __name__ == "__main__":
    unittest.main()
