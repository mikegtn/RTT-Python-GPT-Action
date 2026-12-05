"""Deterministic platform snapshots and accessible image contract."""
import importlib.util
from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from rtt_app.platform_verification import CUTOFF, IDENTITY, platform_fixture, verify_platform_fixture
from rtt_app.progress_image import ProgressImages
from rtt_app.service_progress import service_progress


@unittest.skipUnless(importlib.util.find_spec("PIL"), "Install snapshots extra")
class PlatformVerificationTests(unittest.TestCase):
    def test_visual_snapshots(self):
        from PIL import Image, ImageChops
        images = verify_platform_fixture()
        if not Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf").exists():
            self.skipTest("Pixel references use DejaVu Sans; semantic fixture already passed")
        fixtures = Path(__file__).parent / 'fixtures' / 'platforms'
        for name, png in images.items():
            with self.subTest(name=name), Image.open(BytesIO(png)) as actual, Image.open(fixtures / (name + '.png')) as reference:
                self.assertEqual(actual.size, reference.size)
                # Compare platform-only crop; allow small antialiasing differences across
                # supported Pillow / DejaVu builds, but not displaced or missing text.
                a = actual.convert('RGB').crop((510, 305, 690, 600))
                b = reference.convert('RGB').crop((510, 305, 690, 600))
                diff = ImageChops.difference(a, b).convert('L')
                # Pixel counts are also checked per row/label so a missing booked
                # subline cannot hide in the mostly blank crop.
                for lo, hi in [(0, 30)] + [(30 + 48*i, 78 + 48*i) for i in range(5)]:
                    crop = diff.crop((0, lo, diff.width, hi))
                    self.assertLessEqual(sum(crop.histogram()[40:]), 450, (name, lo))

    def test_accessible_image_alt_and_no_new_fields(self):
        data = platform_fixture()
        replay = service_progress(data, IDENTITY, CUTOFF)
        with tempfile.TemporaryDirectory() as directory:
            store = ProgressImages(directory)
            historical = store.create(data, replay)
            current = store.create(data, {**replay, 'retrievedAt': replay['evaluatedAt']})
        self.assertEqual(set(historical), set(current))
        self.assertIn('Taunton: 2 Actual (Booked 4)', current['imageAlt'])
        self.assertIn('Taunton: 4 Booked', historical['imageAlt'])
        self.assertNotIn('2 Actual', historical['imageAlt'])
        self.assertNotIn('3B Forecast', historical['imageAlt'])
