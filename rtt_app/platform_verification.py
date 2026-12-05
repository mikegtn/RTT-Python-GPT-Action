"""Offline acceptance fixture shared by CI and the installed production verifier."""
from io import BytesIO
from unittest.mock import patch

from .progress_image import render, platform_summary
from .schematic_ui import schematic_data
from .service_progress import service_progress

IDENTITY = "fixture-platform-provenance"
CUTOFF = "2026-09-19T19:35:00+00:00"
EXPECTED_CURRENT = [("2 · Actual", "Booked 4"), ("3B · Forecast", "Booked 1"),
                    ("—", None), ("0 · Booked", None), ("—", None)]
EXPECTED_REPLAY = [("4 · Booked", None), ("1 · Booked", None),
                   ("—", None), ("0 · Booked", None), ("—", None)]


def platform_fixture():
    def stop(name, platform, **timings):
        return {"location": {"description": name},
                "locationMetadata": {"platform": platform},
                "temporalData": {"scheduledCallType": "ADVERTISED_OPEN", **timings}}

    def timing(clock, **extra):
        return {"scheduleAdvertised": "2026-09-19T" + clock + "+01:00", **extra}

    return {"scheduleMetadata": {"uniqueIdentity": IDENTITY, "operator": {"name": "Fixture Railway"}},
            "destination": [{"description": "Plymouth"}],
            "calls": [
                stop("Taunton", {"actual": "2", "forecast": "3", "planned": "4"},
                     departure=timing("20:30:00", realtimeActual="2026-09-19T20:30:00+01:00")),
                stop("Tiverton Parkway", {"forecast": "3B", "planned": "1"},
                     arrival=timing("20:42:00"), departure=timing("20:44:00")),
                stop("A very long cancelled passenger station name", {"actual": "8", "forecast": "9", "planned": "7"},
                     arrival=timing("20:50:00", isCancelled=True), departure=timing("20:51:00")),
                stop("Newton Abbot", {"planned": "0"}, arrival=timing("21:00:00")),
                stop("Plymouth", {}, arrival=timing("21:55:00")),
            ]}


def verify_platform_fixture():
    """Assert independent expected values in UI, accessibility and rendered PNG text.

    Fixed replay cutoff and synthetic current retrieval time make images deterministic.
    No RTT requests, public image creation, or clock-dependent expected values.
    """
    from PIL import Image, ImageDraw

    service = platform_fixture()
    replay = service_progress(service, IDENTITY, CUTOFF)
    replay["retrievedAt"] = "2026-09-19T20:35:00+00:00"
    current = {**replay, "retrievedAt": CUTOFF}
    images = {}
    original = ImageDraw.ImageDraw.text
    for name, progress, expected in (("current", current, EXPECTED_CURRENT),
                                      ("replay", replay, EXPECTED_REPLAY)):
        ui = schematic_data(service, progress, replay=name == "replay")
        assert [(s["platform"], s["bookedPlatform"]) for s in ui["stops"]] == expected
        assert ui["stops"][2]["calling"] is False
        summary = platform_summary(service, progress)
        assert "not calling" in summary and "unavailable" in summary
        if name == "replay":
            assert "Taunton: 4 Booked" in summary and "2 Actual" not in summary and "3B Forecast" not in summary
        else:
            assert "Taunton: 2 Actual (Booked 4)" in summary and "Tiverton Parkway: 3B Forecast (Booked 1)" in summary
        labels = []
        def record(draw, xy, text, *args, **kwargs):
            if xy[0] == 520 and xy[1] != 315:
                labels.append((xy[1], text))
            return original(draw, xy, text, *args, **kwargs)
        with patch.object(ImageDraw.ImageDraw, "text", record):
            png, size, _ = render(service, progress)
        expected_labels = []
        for row, (label, booked) in enumerate(expected):
            y = 368 + 48 * row
            expected_labels.append((y - (18 if booked else 12), label))
            if booked:
                expected_labels.append((y + 3, booked))
        assert labels == expected_labels, (name, labels, expected_labels)
        with Image.open(BytesIO(png)) as image:
            assert image.size == size == (1120, 840)
            image.verify()
        images[name] = png
    return images
