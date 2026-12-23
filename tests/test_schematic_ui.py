import importlib.util
import tempfile
import unittest

from rtt_app.schematic_ui import UI_URI, LEGACY_UI_URI, UI_MIME, schematic_data
from rtt_app.service_progress import service_progress
from tests.test_service_progress import fixture


class SchematicDataTests(unittest.TestCase):
    def test_exact_identity_order_platform_and_cutoff(self):
        data = fixture()
        data["calls"][0]["locationMetadata"] = {"platform": {"actual": "2", "planned": "4"}}
        data["calls"][1]["locationMetadata"] = {"platform": {"actual": "1", "forecast": "3", "planned": "5"}}
        data["calls"][1]["private"] = "never in UI metadata"
        progress = service_progress(data, "opaque", "2026-09-19T20:35:00+01:00")
        replay = schematic_data(data, progress, replay=True)
        self.assertEqual(replay["uniqueIdentity"], "opaque")
        self.assertEqual([s["callIndex"] for s in replay["stops"]], [0, 1, 2])
        self.assertEqual(replay["stops"][0]["platform"], "4 · Booked")
        self.assertEqual(replay["stops"][1]["platform"], "5 · Booked")
        self.assertIsNone(replay["stops"][1]["times"]["arrival"]["actual"])
        self.assertNotIn("never in UI metadata", str(replay))
        live = schematic_data(data, service_progress(data, "opaque"))
        self.assertEqual(live["stops"][0]["platform"], "2 · Actual")
        self.assertEqual(live["stops"][0]["bookedPlatform"], "Booked 4")
        self.assertEqual(live["stops"][1]["times"]["arrival"]["actual"], "20:41:45")

    def test_allocations_are_per_stop_and_suppressed_identity_is_not_exposed(self):
        data = fixture()
        data["allocationData"] = [{"allocationIndex": 0, "leadingClass": "802", "passengerVehicles": 9,
            "allocationItems": [{"identity": "802112", "stockType": "unit", "numberOfVehicles": 9},
                                {"identity": "SECRET", "identitySuppressed": True}]},
            {"allocationIndex": 1, "leadingClass": "800", "allocationItems": []}]
        data["calls"][0]["locationMetadata"] = {"allocationIndex": 0}
        data["calls"][1]["locationMetadata"] = {"allocationIndex": 1}
        data["calls"][0]["location"]["shortCodes"] = ["TAU"]
        live = schematic_data(data, service_progress(data, "opaque"))
        self.assertEqual([s["allocationIndex"] for s in live["stops"]], [0, 1, None])
        self.assertEqual(live["stops"][0]["code"], "TAU")
        self.assertEqual(live["allocations"][0]["units"][0]["identity"], "802112")
        self.assertNotIn("SECRET", str(live))
        replay = schematic_data(data, service_progress(data, "opaque"), replay=True)
        self.assertEqual(replay["allocations"], [])
        self.assertTrue(all(s["allocationIndex"] is None for s in replay["stops"]))

    def test_tiger_lookup_requires_exact_identity_and_unambiguous_call(self):
        data = fixture()
        identity = "gb-nr:G01153:2026-09-18"
        data["scheduleMetadata"]["uniqueIdentity"] = identity
        data["calls"][0]["location"].update(shortCodes=["TAU"], longCodes=["TAUNTON"])
        data["calls"][1]["location"].update(shortCodes=["TVP"], longCodes=["TIVIPW"])
        data["calls"][2]["location"].update(shortCodes=["PLY"], longCodes=["PLYMTH"])
        progress = service_progress(data, identity)
        lookup = schematic_data(data, progress)["tigerLookup"]
        self.assertEqual(lookup["uid"], "G01153")
        self.assertEqual(lookup["departure_date"], "2026-09-18")
        self.assertEqual(lookup["unique_identity"], identity)
        self.assertEqual([s["tiploc"] for s in lookup["stations"]], ["TAUNTON", "TIVIPW", "PLYMTH"])
        self.assertIsNone(schematic_data(data, progress, replay=True)["tigerLookup"])
        data["calls"][1]["location"].update(shortCodes=["TAU"], longCodes=["TAUNTON"])
        self.assertEqual([s["station"] for s in schematic_data(data, progress)["tigerLookup"]["stations"]], ["PLY"])
        data["calls"][2]["location"]["longCodes"] = ["PLYMTH", "OTHER"]
        self.assertIsNone(schematic_data(data, progress)["tigerLookup"])
        self.assertIsNone(schematic_data(data, {**progress, "uniqueIdentity": "opaque"})["tigerLookup"])

    def test_cancelled_and_oversized(self):
        data = fixture()
        data["calls"][1]["temporalData"]["displayAs"] = "CANCELLED"
        progress = service_progress(data, "opaque", "2026-09-19T20:35:00+01:00")
        result = schematic_data(data, progress, replay=True)
        self.assertFalse(result["stops"][1]["calling"])
        self.assertEqual(result["stops"][1]["platform"], "—")
        data["calls"] *= 41
        self.assertIsNone(schematic_data(data, progress))


@unittest.skipUnless(importlib.util.find_spec("mcp"), "Install MCP extra")
class SchematicResourceTests(unittest.TestCase):
    def test_resource_discovery_read_and_native_fallback(self):
        from starlette.testclient import TestClient
        from rtt_app.mcp_server import create_server, create_http_app
        from rtt_app.progress_image import ProgressImages
        import base64
        from jsonschema import validate
        data = fixture()
        data["calls"][0]["locationMetadata"] = {"platform": {"planned": "4", "actual": "2"}}
        calls = []
        async def backend(path, args):
            calls.append((path, args))
            if path == "/v1/journey-route":
                return {"ok": True, "result": {"origin": "Taunton", "destination": "Plymouth",
                    "legs": [{"uniqueIdentity": "opaque", "origin": {"code": "TAU", "name": "Taunton"},
                              "destination": {"code": "PLY", "name": "Plymouth"}}],
                    "mapUrl": "https://rail.mikegtn.net/mcp/assets/maps/" + "a"*24}}
            return {"ok": True, "result": data, "requestEvidence": {"secret": "server-only"}}
        with tempfile.TemporaryDirectory() as directory:
            store = ProgressImages(directory)
            with TestClient(create_http_app(create_server(backend, store), progress_images=store)) as client:
                def rpc(method, params=None):
                    return client.post("/mcp", headers={"Accept": "application/json, text/event-stream"},
                                       json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).json()
                init = rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                           "clientInfo": {"name": "test", "version": "1"}})
                self.assertIn("resources", init["result"]["capabilities"])
                tools = rpc("tools/list")["result"]["tools"]
                self.assertEqual(len(tools), 15)
                linked = [t for t in tools if t.get("_meta", {}).get("ui")]
                self.assertEqual({t["name"] for t in linked}, {"getJourneyRoute", "getServiceSchematic", "showJourneyCard"})
                card_tool = next(t for t in linked if t["name"] == "showJourneyCard")
                self.assertEqual(card_tool["_meta"]["ui"]["resourceUri"], UI_URI)
                self.assertEqual(card_tool["_meta"]["openai/outputTemplate"], UI_URI)
                self.assertTrue(card_tool["annotations"]["readOnlyHint"])
                self.assertIn("showJourneyCard", init["result"]["instructions"])
                linked = [next(t for t in linked if t["name"] == "getServiceSchematic")]
                self.assertEqual(linked[0]["_meta"]["ui"]["resourceUri"], UI_URI)
                self.assertEqual(linked[0]["_meta"]["openai/outputTemplate"], UI_URI)
                self.assertEqual(linked[0]["_meta"]["securitySchemes"], [{"type": "noauth"}])
                resources = rpc("resources/list")["result"]["resources"]
                self.assertEqual([r["uri"] for r in resources], [UI_URI])
                content = rpc("resources/read", {"uri": UI_URI})["result"]["contents"][0]
                self.assertEqual(content["mimeType"], UI_MIME)
                self.assertIn("ui/initialize", content["text"])
                self.assertIn("Route map", content["text"])
                self.assertIn("View this information as a static image", content["text"])
                self.assertNotIn("domain", content["_meta"]["ui"])
                self.assertEqual(content["_meta"]["openai/widgetDomain"], "https://rail.mikegtn.net")
                self.assertEqual(content["_meta"]["openai/ui"]["availableDisplayModes"], ["inline", "fullscreen"])
                legacy = rpc("resources/read", {"uri": LEGACY_UI_URI})["result"]["contents"][0]
                self.assertNotIn("domain", legacy["_meta"]["ui"])
                self.assertEqual(legacy["_meta"]["openai/widgetDomain"], "https://rail.mikegtn.net")
                self.assertEqual(legacy["_meta"]["ui"]["csp"], content["_meta"]["ui"]["csp"])
                self.assertEqual(content["_meta"]["ui"]["csp"]["connectDomains"], [])
                self.assertEqual(content["_meta"]["ui"]["csp"]["resourceDomains"], ["https://rail.mikegtn.net"])
                self.assertIn("error", rpc("resources/read", {"uri": "file:///etc/passwd"}))
                self.assertEqual(calls, [])
                args = {"unique_identity": "opaque", "as_of": "2026-09-19T20:35:00+01:00"}
                card = rpc("tools/call", {"name": "showJourneyCard", "arguments": args})["result"]
                self.assertFalse(card["isError"])
                validate(card["structuredContent"], card_tool["outputSchema"])
                self.assertTrue(card["_meta"]["trainbrainNativeOnly"])
                self.assertNotIn("imageUrl", card["structuredContent"])
                self.assertNotIn("imageError", card["structuredContent"])
                self.assertFalse(any(c["type"] == "image" for c in card["content"]))
                self.assertEqual(list(store.directory.iterdir()), [])

                result = rpc("tools/call", {"name": "getServiceSchematic", "arguments": args})["result"]
                self.assertFalse(result["isError"])
                self.assertEqual(calls, [("/v1/service", {"unique_identity": "opaque"})] * 2)
                structured = result["structuredContent"]
                validate(structured, linked[0]["outputSchema"])
                self.assertEqual(structured["uniqueIdentity"], card["structuredContent"]["uniqueIdentity"])
                self.assertEqual(structured["evaluatedAt"], card["structuredContent"]["evaluatedAt"])
                self.assertEqual(result["_meta"]["trainbrainSchematic"], card["_meta"]["trainbrainSchematic"])
                self.assertNotIn("trainbrainSchematic", structured)
                self.assertNotIn("server-only", str(result))
                self.assertEqual(result["_meta"]["trainbrainSchematic"]["stops"][0]["platform"], "4 · Booked")
                if importlib.util.find_spec("PIL"):
                    native = next(c for c in result["content"] if c["type"] == "image")
                    self.assertEqual(client.get("/mcp/progress/" + structured["schematicId"] + ".png").content,
                                     base64.b64decode(native["data"]))
                progress = rpc("tools/call", {"name": "getServiceProgress", "arguments": args})["result"]
                self.assertNotIn("trainbrainSchematic", progress.get("_meta", {}))

                legs = [{"unique_identity": "opaque", "origin": "TAU", "destination": "PLY"}]
                mapped = rpc("tools/call", {"name": "getJourneyRoute", "arguments": {"legs": legs}})["result"]
                self.assertFalse(mapped["isError"])
                self.assertEqual(mapped["_meta"]["trainbrainJourney"]["legs"], legs)
                self.assertNotIn("trainbrainJourney", mapped["structuredContent"])
