"""Offline checks for the public landing page and its Apache routing."""

from html.parser import HTMLParser
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
ACTION_PROXY = "    ProxyPass / http://127.0.0.1:8765/ connectiontimeout=5 timeout=60"
CHATGPT_LISTING = "https://chatgpt.com/plugins/plugin_asdk_app_6ab7792009d48191a87bf29b6b09c49d"
LIVE_LIKE_CONFIG = f"""\
<VirtualHost *:443>
    ServerName rail.mikegtn.net
    ProxyPass /privacy !
    Alias /privacy /var/www/rail-public/current/privacy.html
    # TrainBrain public pages
    ProxyPass /support !
    ProxyPass /terms !
    ProxyPass /licenses/ !
    Alias /support /var/www/rail-public/current/support-terms.html
    Alias /terms /var/www/rail-public/current/support-terms.html
    Alias /licenses/ /var/www/rail-public/current/licenses/
    <Directory /var/www/rail-public>
        Options -Indexes +FollowSymLinks
        Require all granted
        AddDefaultCharset UTF-8
    </Directory>
    ProxyPass /mcp http://127.0.0.1:8766/mcp connectiontimeout=5 timeout=200
    ProxyPassReverse /mcp http://127.0.0.1:8766/mcp
{ACTION_PROXY}
    ProxyPassReverse / http://127.0.0.1:8765/
</VirtualHost>
"""


class LandingMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = {}
        self.text = []

    def handle_starttag(self, tag, attrs):
        self.tags.setdefault(tag, []).append(dict(attrs))

    def handle_data(self, data):
        self.text.append(data)


class PublicLandingTests(unittest.TestCase):
    def setUp(self):
        html = ROOT / "public/index.html"
        self.assertTrue(html.is_file(), "Missing public landing page")
        self.page = LandingMarkup()
        self.page.feed(html.read_text(encoding="utf-8"))
        self.page.close()

    def test_page_has_language_viewport_and_main_heading(self):
        self.assertEqual(self.page.tags["html"][0]["lang"].split("-")[0], "en")
        viewport = next(tag["content"] for tag in self.page.tags["meta"] if tag.get("name") == "viewport")
        self.assertIn("width=device-width", viewport)
        self.assertEqual(len(self.page.tags["main"]), 1)
        self.assertEqual(len(self.page.tags["h1"]), 1)
        self.assertIn("TrainBrain", " ".join(self.page.text))

    def test_public_links_and_mcp_address(self):
        links = {tag.get("href", "") for tag in self.page.tags["a"]}
        self.assertLessEqual({CHATGPT_LISTING, "/support", "/privacy", "/terms"}, links)
        self.assertTrue(any(
            urlsplit(link).scheme == "https"
            and urlsplit(link).hostname in {"realtimetrains.co.uk", "www.realtimetrains.co.uk"}
            for link in links
        ))
        self.assertIn("https://rail.mikegtn.net/mcp", " ".join(self.page.text))


class PublicLandingRoutingTests(unittest.TestCase):
    def test_root_rule_precedes_catch_all_and_preserves_existing_routes(self):
        # Run the config edit in isolation without the root-only publishing steps.
        updater = (ROOT / "deploy/update_public_pages.sh").read_text(encoding="utf-8")
        config_editor = updater.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "rail-action.conf"
            config.write_text(LIVE_LIKE_CONFIG, encoding="utf-8")
            command = [sys.executable, "-c", config_editor, str(config)]
            subprocess.run(command, check=True, capture_output=True, text=True)
            updated = config.read_text(encoding="utf-8")
            subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual(config.read_text(encoding="utf-8"), updated)

        root_exclusion = "ProxyPassMatch ^/$ !"
        self.assertIn(root_exclusion, updated)
        self.assertLess(updated.index(root_exclusion), updated.index(ACTION_PROXY))
        self.assertIn("AliasMatch ^/$ /var/www/rail-public/current/index.html", updated)
        self.assertNotIn("ProxyPass / !", updated)
        existing_lines = LIVE_LIKE_CONFIG.splitlines()
        preserved_lines = [line for line in updated.splitlines() if line in existing_lines]
        self.assertEqual(preserved_lines, existing_lines)
