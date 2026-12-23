"""Bounded, presentation-only data for the optional MCP Apps schematic."""
from pathlib import Path
import re
from collections import Counter
from datetime import date
from zoneinfo import ZoneInfo

LEGACY_UI_URI = "ui://trainbrain/schematic-v1.html"
UI_URI = "ui://trainbrain/journey-v2.html"
UI_TOOLS = {"getServiceSchematic", "getJourneyRoute", "showJourneyCard"}
UI_MIME = "text/html;profile=mcp-app"
UI_META = {"ui": {"prefersBorder": True,
                  "csp": {"connectDomains": [], "resourceDomains": ["https://rail.mikegtn.net"]}},
           "openai/widgetDomain": "https://rail.mikegtn.net",
           "openai/ui": {"availableDisplayModes": ["inline", "fullscreen"]},
           "openai/widgetDescription": "TrainBrain journey: selected rail legs, service progress, platform and allocation details, on-demand route map and original PNG."}


def ui_html(uri=UI_URI):
    filename = "schematic.html" if uri == LEGACY_UI_URI else "journey.html"
    return (Path(__file__).parent / "ui" / filename).read_text(encoding="utf-8")


def schematic_data(service, progress, *, replay=False):
    # Import here to avoid a cycle with mcp_tools and to reuse PNG rules.
    from .mcp_tools import timestamp
    from .progress_image import observed, platform_label
    from .service_progress import PASSENGER_TYPES, passenger_call

    cutoff = timestamp(progress["evaluatedAt"], require_offset=True)
    london = ZoneInfo("Europe/London")
    def clock(value):
        return timestamp(value).astimezone(london).strftime("%H:%M:%S") if value else None

    def label(value, default=""):
        return " ".join(value.split())[:200] if isinstance(value, str) else default

    allocations = []
    # Allocation index is per call; do not assume the first allocation serves every stop.
    raw_allocations = service.get("allocationData")
    for allocation in (raw_allocations if isinstance(raw_allocations, list) else [])[:40]:
        if not isinstance(allocation, dict) or type(allocation.get("allocationIndex")) is not int:
            continue
        units = []
        raw_items = allocation.get("allocationItems")
        for item in (raw_items if isinstance(raw_items, list) else [])[:30]:
            if not isinstance(item, dict):
                continue
            units.append({"identity": label(item.get("identity")) if not item.get("identitySuppressed") else "",
                          "stockType": label(item.get("stockType")),
                          "vehicles": item.get("numberOfVehicles") if type(item.get("numberOfVehicles")) is int else None})
        allocations.append({"index": allocation["allocationIndex"],
                            "leadingClass": label(allocation.get("leadingClass")),
                            "vehicles": allocation.get("passengerVehicles") if type(allocation.get("passengerVehicles")) is int else None,
                            "units": units})
    # The public TIGER tool requires a UID and scheduled origin date. Extract
    # only the documented exact dated identity format, never a headcode.
    identity = progress["uniqueIdentity"]
    matched = re.fullmatch(r"gb-nr:([A-Z][0-9]{5}):(\d{4}-\d{2}-\d{2})", identity)
    tiger_lookup = None
    if matched and not replay:
        try:
            date.fromisoformat(matched[2])
            tiger_lookup = {"uid": matched[1], "departure_date": matched[2],
                            "unique_identity": identity, "stations": []}
        except ValueError:
            pass
    # Only unambiguous calling locations in the full RTT record are eligible.
    all_codes = Counter(code for call in service.get("calls") or []
                        for code in set((call.get("location") or {}).get("shortCodes") or [])
                        if isinstance(code, str))
    stops = []
    for i, call in enumerate(service.get("calls") or []):
        temporal = call.get("temporalData") or {}
        if not any(temporal.get(k) in PASSENGER_TYPES for k in ("scheduledCallType", "realtimeCallType")):
            continue
        if len(stops) == 120:
            return None  # never silently truncate the route
        platform, booked = platform_label(call, cutoff, replay=replay)
        times = {}
        for kind in ("arrival", "departure"):
            timing = temporal.get(kind) or {}
            actual = observed(call, kind, cutoff)
            scheduled = timing.get("scheduleAdvertised")
            seconds = ((timestamp(actual["realtimeActual"]) - timestamp(scheduled)).total_seconds()
                       if actual and scheduled else None)
            times[kind] = {"booked": clock(scheduled),
                           "actual": clock(actual["realtimeActual"]) if actual else None,
                           "delaySeconds": seconds}
        location = call.get("location") or {}
        codes = location.get("shortCodes") or []
        code = next((c for c in codes if isinstance(c, str) and len(c) == 3 and c.isalnum()), None)
        location_metadata = call.get("locationMetadata")
        allocation_index = location_metadata.get("allocationIndex") if isinstance(location_metadata, dict) else None
        if tiger_lookup is not None and passenger_call(call) and code and all_codes[code] == 1:
            from .tiger import resolve_tiger_tiploc
            try:
                tiploc = resolve_tiger_tiploc(code, service)
            except ValueError:
                pass
            else:
                tiger_lookup["stations"].append({"station": code, "tiploc": tiploc,
                    "name": label(location.get("description"), code), "callIndex": i})
        stops.append({"callIndex": i, "code": code,
                      "allocationIndex": allocation_index if type(allocation_index) is int and not replay else None, "name": label((call.get("location") or {}).get("description"), "Unnamed stop"),
                      "calling": passenger_call(call), "platform": label(platform),
                      "bookedPlatform": label(booked) if booked else None, "times": times})
    if not stops:
        return None
    metadata = service.get("scheduleMetadata") or {}
    return {"uniqueIdentity": progress["uniqueIdentity"], "replay": replay,
            "operator": label((metadata.get("operator") or {}).get("name"), "Rail service"),
            "headcode": label(metadata.get("trainReportingIdentity")),
            "stops": stops, "allocations": [] if replay else allocations,
            "tigerLookup": tiger_lookup if tiger_lookup and tiger_lookup["stations"] else None}
