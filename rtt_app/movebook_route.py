"""Adapter for the topology-backed route engine used by the Movebook."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any


LOG = logging.getLogger(__name__)
CACHE_WARMING_MESSAGE = "Building the railway network cache. Try again in about 40 seconds."
_CACHE_COMMAND = """
import sys
from pathlib import Path

script = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(script.parent))
from route_network_cache import cache_directory, fingerprint

topology = script.parents[1] / "storage/reference/railway-topology.gpkg"
key = fingerprint(topology, 25.0, topology.parent / "tiploc-public-export.json.gz")
target = cache_directory() / ("network-" + key + ".json")
if sys.argv[2] == "check":
    sys.exit(0 if target.is_file() else 10)

from match_movebook_vias import load_geopackage_route_network
load_geopackage_route_network(topology)
sys.exit(0 if target.is_file() else 10)
"""


class MovebookRouteError(RuntimeError):
    """Raised when the Movebook route engine cannot produce a route."""


class MovebookRouteEngine:
    """Run the existing Movebook route script with a bounded JSON request."""

    def __init__(self, script: str | Path, *, python: str = "/usr/bin/python3", timeout: int = 20):
        self.script = Path(script)
        self.python = python
        self.timeout = timeout
        self._cache_lock = threading.Lock()
        self._cache_build: threading.Thread | None = None
        self._cache_retry_after = 0.0

    def _check_cache(self) -> None:
        if (not os.environ.get("MOVEBOOK_NETWORK_CACHE_DIR")
                or os.environ.get("MOVEBOOK_NETWORK_CACHE") == "off"
                or not self.script.with_name("route_network_cache.py").is_file()):
            return

        command = [self.python, "-c", _CACHE_COMMAND, str(self.script)]
        try:
            check = subprocess.run([*command, "check"], capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            LOG.warning("Movebook cache check could not run", exc_info=True)
            return
        if check.returncode == 0:
            return
        if check.returncode != 10:
            LOG.warning("Movebook cache check failed with exit code %s", check.returncode)
            return

        with self._cache_lock:
            if self._cache_build is not None and self._cache_build.is_alive():
                raise MovebookRouteError(CACHE_WARMING_MESSAGE)
            if time.monotonic() < self._cache_retry_after:
                raise MovebookRouteError("Could not build the railway network cache. Try again in about a minute.")
            self._cache_build = threading.Thread(
                target=self._build_cache, args=([*command, "build"],), daemon=True,
                name="movebook-cache-build",
            )
            self._cache_build.start()
        raise MovebookRouteError(CACHE_WARMING_MESSAGE)

    def _build_cache(self, command: list[str]) -> None:
        try:
            subprocess.run(command, capture_output=True, timeout=120, check=True)
        except (OSError, subprocess.SubprocessError):
            LOG.warning("Movebook network cache rebuild failed", exc_info=True)
            with self._cache_lock:
                self._cache_retry_after = time.monotonic() + 60
        else:
            LOG.info("Movebook network cache rebuild completed")

    def route(self, origin: str, destination: str, via_tiplocs: list[str] | None = None) -> dict[str, Any]:
        origin = origin.strip()
        destination = destination.strip()
        via = [code.strip().upper() for code in (via_tiplocs or []) if code.strip()]
        if not origin or not destination:
            raise ValueError("origin and destination are required")
        if len(via) > 12:
            raise ValueError("Choose up to 12 via TIPLOCs")
        if len(via) != len(set(via)):
            raise ValueError("A via TIPLOC can only be selected once")
        return self._run({"origin": origin, "destination": destination, "via_tiplocs": via})

    def route_schedule(self, origin: str, destination: str, origin_code: str,
                       destination_code: str, calls: list[str], guidance: list[str]) -> dict[str, Any]:
        """Keep every passenger call and use RTT's ordered passing points as guidance."""
        if not 2 <= len(guidance) <= 2000:
            raise ValueError("The journey must contain 2 to 2000 schedule points")
        result = self._run({
            "origin": origin, "destination": destination,
            "origin_code": origin_code, "destination_code": destination_code,
            "via_tiplocs": calls, "route_guidance": guidance,
        })
        # An older engine may silently ignore the new request fields. Never publish
        # its unconstrained shortest path as the service's route.
        if result.get("requested_route_guidance") != guidance:
            raise MovebookRouteError("The route engine did not preserve schedule guidance")
        return result

    def _run(self, request: dict[str, Any]) -> dict[str, Any]:
        if not self.script.is_file():
            raise MovebookRouteError("The Movebook route engine is unavailable")

        self._check_cache()
        try:
            completed = subprocess.run(
                [self.python, str(self.script)],
                input=json.dumps(request),
                text=True,
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MovebookRouteError("The Movebook route engine did not respond") from exc

        try:
            payload = json.loads(completed.stdout)
        except (TypeError, json.JSONDecodeError) as exc:
            raise MovebookRouteError("The Movebook route engine returned an invalid response") from exc
        if completed.returncode != 0 or not isinstance(payload, dict) or payload.get("error"):
            message = payload.get("error") if isinstance(payload, dict) else None
            raise MovebookRouteError(str(message or "No connected railway route was found"))

        # Keep the Action response focused while retaining topology-backed alternatives.
        candidates = payload.get("candidates", [])
        payload["candidates"] = [
            {
                "tiploc": row.get("tiploc"),
                "label": row.get("label") or row.get("name") or row.get("tiploc"),
                "coordinate": row.get("coordinate"),
            }
            for row in candidates
            if isinstance(row, dict) and row.get("tiploc")
        ][:120]
        return payload
