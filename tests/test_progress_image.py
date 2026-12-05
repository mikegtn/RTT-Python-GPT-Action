import base64
import importlib.util
from copy import deepcopy
from io import BytesIO
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from rtt_app.mcp_tools import RailWorkflows
from rtt_app.progress_image import ProgressImages, render, TTL, timing_color, platform_label, RED, TEAL, MUTED
from rtt_app.service_progress import service_progress
from rtt_app.mcp_tools import timestamp
from tests.test_service_progress import fixture


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.call = fixture()['calls'][0]
        self.cutoff = timestamp('2026-09-19T20:35:00+01:00')

    def label(self, platform, **kwargs):
        self.call['locationMetadata'] = {'platform': platform}
        return platform_label(self.call, self.cutoff, **kwargs)

    def test_actual_and_changed_booked_platform(self):
        self.assertEqual(self.label({'actual': '2', 'forecast': '3', 'planned': '4'}),
                         ('2 · Actual', 'Booked 4'))
        self.assertEqual(self.label({'actual': '2A', 'planned': '2A'}), ('2A · Actual', None))
        self.assertEqual(self.label({'actual': '1'}), ('1 · Actual', None))

    def test_forecast_and_booked_fallbacks(self):
        self.assertEqual(self.label({'forecast': '3B', 'planned': '4'}), ('3B · Forecast', 'Booked 4'))
        self.assertEqual(self.label({'planned': '0'}), ('0 · Booked', None))
        self.assertEqual(self.label({'planned': ' '}), ('—', None))
        self.assertEqual(self.label(None), ('—', None))
        self.assertEqual(self.label('1'), ('—', None))
        self.call.pop('locationMetadata')
        self.assertEqual(platform_label(self.call, self.cutoff), ('—', None))

    def test_individual_cancellation_flags_and_malformed_metadata(self):
        for event in ('arrival', 'departure'):
            with self.subTest(event=event):
                self.call = fixture()['calls'][0]
                self.call['temporalData'][event]['isCancelled'] = True
                self.assertEqual(self.label({'actual': '2', 'forecast': '3', 'planned': '4'}), ('—', None))
                self.assertEqual(self.label({'planned': '4'}, replay=True), ('—', None))
        self.call = fixture()['calls'][0]
        self.call['locationMetadata'] = 'malformed'
        self.assertEqual(platform_label(self.call, self.cutoff), ('—', None))

    def test_no_actual_platform_without_observed_movement(self):
        self.cutoff = timestamp('2026-09-19T20:00:00+01:00')
        self.assertEqual(self.label({'actual': '2', 'forecast': '3', 'planned': '4'}),
                         ('3 · Forecast', 'Booked 4'))
        self.assertEqual(self.label({'actual': '2'}), ('—', None))
        self.cutoff = timestamp('2026-09-19T20:35:00+01:00')
        self.call['temporalData']['isInterpolated'] = True
        self.assertEqual(self.label({'actual': '2', 'planned': '4'}), ('4 · Booked', None))

    def test_replay_does_not_expose_untimestamped_actual_or_forecast(self):
        self.assertEqual(self.label({'actual': '2', 'forecast': '3', 'planned': '4'}, replay=True),
                         ('4 · Booked', None))
        self.assertEqual(self.label({'actual': '2', 'forecast': '3'}, replay=True), ('—', None))

    def test_cancelled_or_diverted_calls_do_not_advertise_platform(self):
        for kind in ('CANCELLED', 'DIVERTED', 'PASS'):
            self.call['temporalData']['displayAs'] = kind
            self.assertEqual(self.label({'actual': '2', 'forecast': '3', 'planned': '4'}), ('—', None))


@unittest.skipUnless(importlib.util.find_spec('PIL'), 'Install snapshots extra')
class ImageTests(unittest.TestCase):
    def test_platform_column_drawn_with_provenance_and_replay_redaction(self):
        from PIL import Image, ImageDraw
        data = fixture()
        data['calls'][0]['locationMetadata'] = {'platform': {'actual': '2', 'planned': '4'}}
        data['calls'][1]['locationMetadata'] = {'platform': {'forecast': '3B'}}
        data['calls'][2]['locationMetadata'] = {'platform': {'planned': '1'}}
        original = ImageDraw.ImageDraw.text
        labels = []
        def record(draw, xy, label, *args, **kwargs):
            labels.append((xy[0], label))
            return original(draw, xy, label, *args, **kwargs)
        with patch.object(ImageDraw.ImageDraw, 'text', record):
            png, size, _ = render(data, service_progress(data, 'opaque'))
        self.assertIn((520, 'PLATFORM'), labels)
        self.assertIn((520, '2 · Actual'), labels)
        self.assertIn((520, 'Booked 4'), labels)
        self.assertIn((520, '3B · Forecast'), labels)
        self.assertIn((520, '1 · Booked'), labels)
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size, size)
            image.verify()
        labels.clear()
        with patch.object(ImageDraw.ImageDraw, 'text', record):
            render(data, self.progress(data))
        self.assertIn((520, '4 · Booked'), labels)
        self.assertNotIn((520, '2 · Actual'), labels)
        self.assertNotIn((520, '3B · Forecast'), labels)

    def test_exact_minute_threshold_and_unknown_booked_time(self):
        timing = {'scheduleAdvertised': '2026-09-19T20:00:00+01:00'}
        for actual, expected in [('19:59:00', TEAL), ('20:01:00', TEAL), ('20:01:01', RED)]:
            timing['realtimeActual'] = '2026-09-19T' + actual + '+01:00'
            self.assertEqual(timing_color(timing), expected)
        timing['realtimeActual'] = '2026-09-19T19:01:00Z'
        self.assertEqual(timing_color(timing), TEAL)
        self.assertEqual(timing_color({'realtimeActual': timing['realtimeActual']}), MUTED)

    def test_completed_segment_uses_arrival_and_current_segment_glows(self):
        from PIL import Image, ImageColor
        data = fixture()
        # Arrival just within the tolerance, departure late: completed inbound
        # section stays teal while the currently occupied outbound section is red.
        data['calls'][1]['temporalData']['arrival']['scheduleAdvertised'] = '2026-09-19T20:41:00'
        png = render(data, self.progress(data, '20:44:00'))[0]
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.getpixel((84, 392)), ImageColor.getrgb(TEAL))
            self.assertEqual(image.getpixel((84, 440)), ImageColor.getrgb(RED))
            self.assertNotEqual(image.getpixel((101, 440)), ImageColor.getrgb('#f5f8fa'))
        data['calls'][1]['temporalData']['arrival']['scheduleAdvertised'] = '2026-09-19T20:40:00'
        with Image.open(BytesIO(render(data, self.progress(data, '20:44:00'))[0])) as image:
            self.assertEqual(image.getpixel((84, 392)), ImageColor.getrgb(RED))

    def progress(self, data=None, clock='20:35:00'):
        return service_progress(data or fixture(), 'opaque', '2026-09-19T' + clock + '+01:00')

    def test_four_states_render_and_future_actuals_are_invisible(self):
        from PIL import Image
        data = fixture()
        for clock, phrase in [('20:20:00', 'No actual'), ('20:30:00', 'Reported at Taunton'),
                              ('20:35:00', 'Between Taunton and Tiverton Parkway'), ('22:00:00', 'Completed at Plymouth')]:
            png, size, alt = render(data, self.progress(data, clock))
            self.assertIn(phrase, alt)
            with Image.open(BytesIO(png)) as image:
                self.assertEqual(image.size, size)
                self.assertEqual(image.format, 'PNG')
                image.verify()
        before = render(data, self.progress(data))[0]
        data['calls'][1]['temporalData']['arrival']['realtimeActual'] = '2026-09-19T20:49:00'
        data['calls'][1]['temporalData']['departure']['realtimeActual'] = '2026-09-19T20:50:00'
        data['calls'][1]['temporalData']['departure']['realtimeForecast'] = '2026-09-19T20:36:00'
        self.assertEqual(before, render(data, self.progress(data))[0])

    def test_cancelled_call_shown_but_not_selected(self):
        data = fixture()
        data['calls'][1]['temporalData']['realtimeCallType'] = 'CANCELLED_CALL'
        progress = self.progress(data)
        png, _, alt = render(data, progress)
        self.assertIn('Between Taunton and Plymouth', alt)
        self.assertGreater(len(png), 1000)

    def test_repeated_names_use_exact_call_index(self):
        data = fixture()
        earlier = deepcopy(data['calls'][0])
        earlier['temporalData']['arrival']['realtimeActual'] = '2026-09-19T19:00:00'
        earlier['temporalData']['departure']['realtimeActual'] = '2026-09-19T19:01:00'
        data['calls'].insert(0, earlier)
        progress = self.progress(data)
        self.assertEqual(progress['from']['callIndex'], 1)
        render(data, progress)

    def test_storage_public_read_expiry_limits_and_invalid_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProgressImages(directory)
            with patch('rtt_app.progress_image.MAX_IMAGES', 2):
                old = store.create(fixture(), self.progress())
                store.create(fixture(), self.progress())
                latest = store.create(fixture(), self.progress())
            self.assertIsNone(store.read(old['schematicId']))
            self.assertTrue(store.read(latest['schematicId']).startswith(b'\x89PNG'))
            self.assertIsNone(store.read('../oauth.sqlite3'))
            self.assertIsNone(store.read('x' * 32))
            target = Path(directory) / (latest['schematicId'] + '.png')
            os.utime(target, (time.time()-TTL-1, time.time()-TTL-1))
            self.assertIsNone(store.read(latest['schematicId']))
            self.assertEqual(len(list(Path(directory).glob('*.png'))), 2)

    def test_oversized_service_is_rejected(self):
        data = fixture()
        data['calls'] *= 41
        with self.assertRaises(ValueError):
            render(data, self.progress())


class ImageWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_opt_in_only_and_graceful_image_failure(self):
        async def backend(path, args):
            return {'ok': True, 'result': fixture(), 'requestEvidence': {'requestId': 'source'}}
        args = {'unique_identity': 'opaque', 'as_of': '2026-09-19T20:35:00+01:00'}
        with tempfile.TemporaryDirectory() as directory:
            store = ProgressImages(directory)
            workflows = RailWorkflows(backend, store)
            result = await workflows.call('getServiceProgress', args)
            self.assertNotIn('imageUrl', result['result'])
            self.assertEqual(list(Path(directory).iterdir()), [])
            with patch.object(store, 'create', side_effect=OSError('private path must not leak')):
                failed = await workflows.call('getServiceProgress', {**args, 'include_image': True})
            self.assertTrue(failed['ok'])
            self.assertEqual(failed['result']['state'], 'between_calls')
            self.assertIn('imageError', failed['result'])
            self.assertNotIn('private path', str(failed))
            self.assertEqual(failed['sourceRequestEvidence'], [{'requestId': 'source'}])


@unittest.skipUnless(importlib.util.find_spec('PIL') and importlib.util.find_spec('mcp'), 'Install mcp and snapshots extras')
class ImageTransportTests(unittest.TestCase):
    def test_public_mcp_native_image_matches_public_png_without_diagnostics(self):
        from starlette.testclient import TestClient
        from rtt_app.mcp_server import create_server, create_http_app
        async def backend(path, args):
            return {'ok': True, 'result': fixture(), 'requestEvidence': {'requestId': 'exact-source'}}
        with tempfile.TemporaryDirectory() as directory:
            store = ProgressImages(directory)
            app = create_http_app(create_server(backend, progress_images=store), progress_images=store)
            with TestClient(app) as client:
                params = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
                    'name': 'getServiceSchematic', 'arguments': {'unique_identity': 'opaque',
                    'as_of': '2026-09-19T20:35:00+01:00'}}}
                self.assertEqual(list(Path(directory).iterdir()), [])
                response = client.post('/mcp', json=params, headers={'Accept': 'application/json, text/event-stream'}).json()['result']
                self.assertFalse(response['isError'])
                body = response['structuredContent']
                self.assertNotIn('requestEvidence', body)
                self.assertNotIn('sourceRequestEvidence', body)
                native = next(c for c in response['content'] if c['type'] == 'image')
                fallback = response['structuredContent']['imageLinkMarkdown']
                self.assertTrue(fallback.startswith('[Open schematic](https://'))
                self.assertTrue(any(fallback in c.get('text', '') and 'fallback link' in c.get('text', '')
                                    for c in response['content']))
                public = client.get('/mcp/progress/' + body['schematicId'] + '.png')
                self.assertEqual(public.status_code, 200)
                self.assertEqual(public.headers['content-type'], 'image/png')
                self.assertEqual(public.content, base64.b64decode(native['data']))
                self.assertEqual(client.get('/mcp/progress/invalid.png').status_code, 404)
                self.assertEqual(client.get('/mcp/progress/' + 'f'*32 + '.png').status_code, 404)
