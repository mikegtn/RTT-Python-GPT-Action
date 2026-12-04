import importlib.util
import tempfile
import unittest

from rtt_app.schematic_ui import UI_URI, UI_MIME, schematic_data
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
                self.assertEqual(len(tools), 14)
                linked = [t for t in tools if t.get("_meta", {}).get("ui")]
                self.assertEqual([t["name"] for t in linked], ["getServiceSchematic"])
                self.assertEqual(linked[0]["_meta"]["ui"]["resourceUri"], UI_URI)
                self.assertEqual(linked[0]["_meta"]["securitySchemes"], [{"type": "noauth"}])
                resources = rpc("resources/list")["result"]["resources"]
                self.assertEqual([r["uri"] for r in resources], [UI_URI])
                content = rpc("resources/read", {"uri": UI_URI})["result"]["contents"][0]
                self.assertEqual(content["mimeType"], UI_MIME)
                self.assertIn("ui/initialize", content["text"])
                self.assertEqual(content["_meta"]["ui"]["csp"]["connectDomains"], [])
                self.assertEqual(content["_meta"]["ui"]["csp"]["resourceDomains"], ["https://rail.mikegtn.net"])
                self.assertIn("error", rpc("resources/read", {"uri": "file:///etc/passwd"}))
                self.assertEqual(calls, [])
                args = {"unique_identity": "opaque", "as_of": "2026-09-19T20:35:00+01:00"}
                result = rpc("tools/call", {"name": "getServiceSchematic", "arguments": args})["result"]
                self.assertFalse(result["isError"])
                self.assertEqual(calls, [("/v1/service", {"unique_identity": "opaque"})])
                structured = result["structuredContent"]
                validate(structured, linked[0]["outputSchema"])
                self.assertNotIn("trainbrainSchematic", structured)
                self.assertNotIn("server-only", str(result))
                self.assertEqual(result["_meta"]["trainbrainSchematic"]["stops"][0]["platform"], "4 · Booked")
                if importlib.util.find_spec("PIL"):
                    native = next(c for c in result["content"] if c["type"] == "image")
                    self.assertEqual(client.get("/mcp/progress/" + structured["schematicId"] + ".png").content,
                                     base64.b64decode(native["data"]))
                progress = rpc("tools/call", {"name": "getServiceProgress", "arguments": args})["result"]
                self.assertNotIn("trainbrainSchematic", progress.get("_meta", {}))
