import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from rtt_app.movebook_route import MovebookRouteEngine, MovebookRouteError


class MovebookCacheRetryTests(unittest.TestCase):
    def test_cold_routes_share_a_build_and_retry_reads_the_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            scripts = Path(directory) / "scripts"
            scripts.mkdir()
            route = scripts / "route.py"
            route.write_text('print(\'{"mileage": 11.4532}\')\n')
            cache = Path(directory) / "cache"
            cache.mkdir()
            (scripts / "route_network_cache.py").write_text(
                "import os\nfrom pathlib import Path\n"
                "def cache_directory(): return Path(os.environ['MOVEBOOK_NETWORK_CACHE_DIR'])\n"
                "def fingerprint(*args): return 'test'\n"
            )
            (scripts / "match_movebook_vias.py").write_text(
                "import time\nfrom route_network_cache import cache_directory\n"
                "def load_geopackage_route_network(path):\n"
                "    with (cache_directory() / 'builds').open('a') as stream: stream.write('1')\n"
                "    time.sleep(0.7)\n"
                "    (cache_directory() / 'network-test.json').write_text('{}')\n"
            )
            with patch.dict(os.environ, {"MOVEBOOK_NETWORK_CACHE_DIR": str(cache)}):
                engine = MovebookRouteEngine(route, python=sys.executable)
                for _ in range(2):
                    with self.assertRaisesRegex(MovebookRouteError, "Building the railway network cache"):
                        engine.route("BRI", "BTH")
                deadline = time.monotonic() + 5
                while not (cache / "network-test.json").exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(engine.route("BRI", "BTH")["mileage"], 11.4532)
                self.assertEqual((cache / "builds").read_text(), "1")
