"""Verify the public no-auth production MCP via the official SDK."""
import argparse
import asyncio
import base64
import hashlib
from datetime import date, datetime, time
import json
from pathlib import Path
from zoneinfo import ZoneInfo


LONDON = ZoneInfo("Europe/London")
EXPECTED_TOOLS = {
    "getNextDepartures", "searchStationServices", "getTigerServiceDetails",
    "getServiceDetails", "getRttApiInfo", "getApiUsage", "suggestRailRoute",
    "getJourneyRoute", "getRailMapSnapshot", "getServiceProgress",
    "findJourneys", "getTrainLocation", "getRouteDetails", "getServiceSchematic", "showJourneyCard",
}


def journey_parameters(args, now=None):
    # Pick a populated same-day window, even when CI runs overnight or late.
    # An explicitly requested date is a diagnostic override, not a fixture.
    day = date.fromisoformat(args.date) if args.date else (now or datetime.now(LONDON)).astimezone(LONDON).date()
    if args.multi_interchange:
        return {"origin": "ABD", "destination": "PLY",
                "time_from": datetime.combine(day, time(8, 20), LONDON).isoformat(),
                "minutes": 180, "interchanges": ["EDB", "BHM"]}
    return {"origin": "BRI", "destination": "BTH",
            "time_from": datetime.combine(day, time(7), LONDON).isoformat(),
            "minutes": 180, "interchanges": [], "max_changes": 0}


def exact_legs(journeys):
    assert journeys["itineraries"], "No itinerary in the bounded live search"
    chosen = journeys["itineraries"][0]
    legs = [{"unique_identity": leg["uniqueIdentity"], "origin": leg["origin"],
             "destination": leg["destination"]} for leg in chosen["legs"]]
    assert legs and all(leg["unique_identity"] for leg in legs)
    return chosen, legs


def assert_identity(data, identity):
    assert data["uniqueIdentity"] == identity, "Service identity mismatch"


async def verify(args):
    import httpx
    from jsonschema import validate
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    if args.progress_image:
        from rtt_app.platform_verification import verify_platform_fixture
        images = verify_platform_fixture()
        print(json.dumps({"platformFixture": "PASS", "modes": list(images)}), flush=True)

    url = "https://rail.mikegtn.net/mcp"
    async with httpx.AsyncClient(timeout=200, follow_redirects=False, trust_env=False) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                initialized = await session.initialize()
                listed = await session.list_tools()
                assert len(listed.tools) == len(EXPECTED_TOOLS)
                assert {tool.name for tool in listed.tools} == EXPECTED_TOOLS
                assert initialized.serverInfo.name == "trainbrain"
                assert initialized.capabilities.resources
                uri = "ui://trainbrain/journey-v2.html"
                resources = await session.list_resources()
                assert {str(r.uri) for r in resources.resources} == {uri}
                resource = await session.read_resource(uri)
                assert len(resource.contents) == 1
                view = resource.contents[0]
                assert view.mimeType == "text/html;profile=mcp-app"
                assert "ui/initialize" in view.text
                assert view.meta["ui"]["csp"]["resourceDomains"] == ["https://rail.mikegtn.net"]
                assert "domain" not in view.meta["ui"]
                assert view.meta["openai/widgetDomain"] == "https://rail.mikegtn.net"
                assert view.meta["ui"]["csp"]["connectDomains"] == []
                assert view.meta["openai/ui"]["availableDisplayModes"] == ["inline", "fullscreen"]
                schemas = {tool.name: tool.outputSchema for tool in listed.tools}
                for tool in listed.tools:
                    raw = tool.model_dump(by_alias=True)
                    assert raw.get("securitySchemes") == [{"type": "noauth"}], (
                        f"{tool.name} missing top-level noauth security scheme"
                    )
                    assert (raw.get("_meta") or {}).get("securitySchemes") == [{"type": "noauth"}], (
                        f"{tool.name} missing noauth compatibility mirror"
                    )
                    assert tool.outputSchema, f"{tool.name} missing output schema"
                    ui = (raw.get("_meta") or {}).get("ui")
                    if tool.name in {"getServiceSchematic", "getJourneyRoute", "showJourneyCard"}:
                        assert ui == {"resourceUri": uri}
                        assert raw["_meta"]["openai/outputTemplate"] == uri
                    else:
                        assert ui is None
                print(json.dumps({
                    "protocol": initialized.protocolVersion,
                    "tools": [t.name for t in listed.tools],
                    "authentication": "none",
                }), flush=True)
                if args.protocol_only:
                    return

                parameters = journey_parameters(args)
                report = {"journeySearch": parameters, "calls": []}

                async def call(name, parameters):
                    print(json.dumps({"tool": name, "parameters": parameters}), flush=True)
                    result = await session.call_tool(name, parameters)
                    data = result.structuredContent
                    report["calls"].append({"tool": name, "parameters": parameters, "response": data})
                    if args.output:
                        Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
                    assert not result.isError, f'{name} failed: {result.content}'
                    assert isinstance(data, dict), f'{name} missing structured result'
                    assert 'requestEvidence' not in data and 'sourceRequestEvidence' not in data
                    validate(data, schemas[name])
                    if name == "getJourneyRoute":
                        assert (result.meta or {})["trainbrainJourney"]["legs"] == parameters["legs"]
                    if name in {"getServiceSchematic", "showJourneyCard"}:
                        ui_data = (result.meta or {}).get("trainbrainSchematic")
                        assert ui_data and ui_data["uniqueIdentity"] == parameters["unique_identity"]
                        assert ui_data["stops"] and len(ui_data["stops"]) <= 120
                    if name == "showJourneyCard":
                        assert (result.meta or {}).get("trainbrainNativeOnly") is True
                        assert not any(c.type == "image" for c in result.content)
                        assert "imageUrl" not in data and "imageError" not in data
                    if parameters.get('include_image') or name == 'getServiceSchematic':
                        value = data
                        assert 'imageError' not in value, value
                        native = [c for c in result.content if c.type == 'image']
                        assert len(native) == 1 and native[0].mimeType == 'image/png'
                        png = base64.b64decode(native[0].data, validate=True)
                        assert png.startswith(b'\x89PNG\r\n\x1a\n')
                        from io import BytesIO
                        from PIL import Image
                        with Image.open(BytesIO(png)) as image:
                            assert image.size == (value['imageWidth'], value['imageHeight'])
                            image.verify()
                        assert 'Platforms (' in value['imageAlt']
                        async with httpx.AsyncClient(timeout=30, trust_env=False) as public:
                            fetched = await public.get(value['imageUrl'])
                        assert fetched.status_code == 200 and fetched.headers['content-type'].startswith('image/png')
                        assert fetched.content == png
                        report['calls'][-1]['imageVerification'] = {'publicStatus': fetched.status_code,
                            'nativeImageMatchesPublic': True, 'sha256': hashlib.sha256(png).hexdigest(), 'bytes': len(png)}
                        if args.output:
                            target = Path(args.output).with_name(Path(args.output).stem + '-' + value['state'] + '.png')
                            target.write_bytes(png)
                            Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
                    print(json.dumps({'tool': name, 'ok': True}), flush=True)
                    return data
                journeys = await call("findJourneys", parameters)
                chosen, legs = exact_legs(journeys)
                for leg in legs:
                    identity = leg["unique_identity"]
                    details = await call("getServiceDetails", {"unique_identity": identity})
                    assert details["scheduleMetadata"]["uniqueIdentity"] == identity
                    assert_identity(await call("showJourneyCard", {"unique_identity": identity}), identity)
                    if args.service_progress or args.read_only:
                        progress = await call("getServiceProgress", {"unique_identity": identity})
                        assert_identity(progress, identity)
                        assert progress["state"] in {"not_started", "at_station", "between_calls", "completed"}
                        print(json.dumps({"uniqueIdentity": identity, "state": progress["state"]}), flush=True)
                        if args.progress_image:
                            schematic = await call("getServiceSchematic", {"unique_identity": identity})
                            assert_identity(schematic, identity)
                        if args.service_progress:
                            continue
                    assert_identity(await call("getTrainLocation", {"unique_identity": identity}), identity)
                    assert_identity(await call("getRouteDetails", {"unique_identity": identity}), identity)
                if args.service_progress or args.read_only:
                    print(json.dumps({"liveVerification": "PASS", "legs": legs,
                                      "generatedArtifacts": args.progress_image}), flush=True)
                    return

                route = await call("getJourneyRoute", {"legs": legs})
                snapshot = await call(
                    "getRailMapSnapshot",
                    {"map_id": route["mapUrl"].rsplit("/", 1)[-1]},
                )

                async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as public:
                    page = await public.get(route["mapUrl"])
                    png = await public.get(snapshot["mapImageUrl"])
                    assert page.status_code == 200 and "leaflet" in page.text.lower()
                    assert png.status_code == 200 and png.content.startswith(b"\x89PNG\r\n\x1a\n")

                print(json.dumps({
                    "journey": chosen,
                    "mapUrl": route["mapUrl"],
                    "mapImageUrl": snapshot["mapImageUrl"],
                    "pngBytes": len(png.content),
                }), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol-only', action='store_true')
    parser.add_argument('--multi-interchange', action='store_true')
    parser.add_argument('--service-progress', action='store_true')
    parser.add_argument('--progress-image', action='store_true', help='With --service-progress, verify native and public PNGs for a current service')
    parser.add_argument('--read-only', action='store_true', help='Do not generate maps or schematic files; verify current progress and service details')
    parser.add_argument('--date', help='Explicit diagnostic date (default: today in Europe/London)')
    parser.add_argument('--output')
    args = parser.parse_args()
    if args.date:
        date.fromisoformat(args.date)
    if args.progress_image and (not args.service_progress or args.read_only or args.protocol_only):
        parser.error("--progress-image requires --service-progress without --read-only or --protocol-only")
    asyncio.run(verify(args))


if __name__ == "__main__":
    main()

