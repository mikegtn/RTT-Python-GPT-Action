"""Isolated verifier policy and exact historical progress regression."""
from datetime import datetime
from types import SimpleNamespace
import unittest

from deploy.verify_mcp import journey_parameters, exact_legs, assert_identity
from rtt_app.service_progress import service_progress
from tests.test_service_progress import fixture


class VerifierTests(unittest.TestCase):
    def test_london_day_and_dst(self):
        args = SimpleNamespace(date=None, multi_interchange=False)
        for now, expected in [
            ("2026-09-19T23:30:00+00:00", "2026-09-20T07:00:00+01:00"),
            ("2026-12-04T04:19:00+00:00", "2026-12-04T07:00:00+00:00"),
            ("2026-10-25T02:00:00+00:00", "2026-10-25T07:00:00+00:00"),
        ]:
            self.assertEqual(journey_parameters(args, datetime.fromisoformat(now))["time_from"], expected)
        args.date = "2026-09-19"
        self.assertEqual(journey_parameters(args)["time_from"], "2026-09-19T07:00:00+01:00")

    def test_opaque_dated_identities_are_preserved(self):
        original = "gb-nr:G01162:2026-09-19"
        _, legs = exact_legs({"itineraries": [{"legs": [
            {"uniqueIdentity": original, "origin": "TAU", "destination": "PLY"}]}]})
        self.assertEqual(legs[0]["unique_identity"], original)
        with self.assertRaises(AssertionError):
            exact_legs({"itineraries": []})
        with self.assertRaises(AssertionError):
            assert_identity({"uniqueIdentity": "different"}, original)

    def test_historical_progress_is_offline(self):
        identity = "gb-nr:G01162:2026-09-19"
        data = fixture()
        data["scheduleMetadata"]["uniqueIdentity"] = identity
        for clock, state in [("14:00:00", "not_started"), ("20:30:00", "at_station"),
                             ("20:35:00", "between_calls"), ("22:00:00", "completed")]:
            with self.subTest(state=state):
                progress = service_progress(data, identity, "2026-09-19T" + clock + "+01:00")
                self.assertEqual(progress["state"], state)
                assert_identity(progress, identity)
                if state == "between_calls":
                    self.assertEqual(progress["from"]["name"], "Taunton")
                    self.assertEqual(progress["from"]["actualDeparture"], "2026-09-19T20:30:30")
                    self.assertEqual(progress["to"]["name"], "Tiverton Parkway")
                    self.assertIsNone(progress["to"]["actualArrival"])
                    self.assertEqual(progress["latenessMinutes"], 13)
                elif state == "at_station":
                    self.assertEqual(progress["at"]["name"], "Taunton")
                    self.assertIsNone(progress["at"]["actualDeparture"])
                elif state == "completed":
                    self.assertEqual(progress["at"]["name"], "Plymouth")

