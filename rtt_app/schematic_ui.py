"""Bounded, presentation-only data for the optional MCP Apps schematic."""
from pathlib import Path
from zoneinfo import ZoneInfo

UI_URI = "ui://trainbrain/schematic-v1.html"
UI_MIME = "text/html;profile=mcp-app"
UI_META = {"ui": {"prefersBorder": True,
                  "csp": {"connectDomains": [], "resourceDomains": ["https://rail.mikegtn.net"]}}}


def ui_html():
    return (Path(__file__).parent / "ui" / "schematic.html").read_text(encoding="utf-8")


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
        stops.append({"callIndex": i, "name": label((call.get("location") or {}).get("description"), "Unnamed stop"),
                      "calling": passenger_call(call), "platform": label(platform),
                      "bookedPlatform": label(booked) if booked else None, "times": times})
    if not stops:
        return None
    metadata = service.get("scheduleMetadata") or {}
    return {"uniqueIdentity": progress["uniqueIdentity"], "replay": replay,
            "operator": label((metadata.get("operator") or {}).get("name"), "Rail service"),
            "headcode": label(metadata.get("trainReportingIdentity")),
            "stops": stops}
