import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
from matcher import match


class LensTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(app, 'DB', str(Path(tmp.name) / 'sub' / 'db'))
        p.start()
        self.addCleanup(p.stop)
        self.c = TestClient(app.app)
        self.data = self.c.get('/demo').json()

    def test_invoice(self):
        out = self.c.post('/compare', json=self.data).json()
        self.assertEqual(out['excess'], 3500000)
        self.assertEqual(out['billed'] - out['expected'], 3500000)
        self.assertEqual([x['flags'] for x in out['lines']], [['Quantity'], ['Unit price'], [], [], []])

    def test_bank(self):
        data = self.c.get('/demo?bank=true').json()
        result = self.c.post('/compare', json=data).json()
        self.assertEqual(result['excess'], 48500)
        self.assertEqual(result['billed'] - result['expected'], -71500)

    def test_history(self):
        rec = self.c.post('/compare?save=true', json=self.data).json()
        self.assertFalse(rec['duplicate'])
        self.assertTrue(self.c.post('/compare', json=self.data).json()['duplicate'])
        self.c.put('/history/' + str(rec['id']), json={'status': 'Disputed', 'note': 'rate'})
        self.assertEqual(self.c.get('/history').json()[0]['note'], 'rate')

    def test_delete_history(self):
        rec = self.c.post('/compare?save=true', json=self.data).json()
        res = self.c.delete('/history/' + str(rec['id']))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['deleted'], rec['id'])
        self.assertEqual(self.c.get('/history').json(), [])
        self.assertEqual(self.c.delete('/history/99999').status_code, 404)

    def test_health_and_headers(self):
        res = self.c.get('/health')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body['status'], 'ok')
        self.assertEqual(body['db'], 'ok')
        self.assertIsInstance(body['ocr'], bool)
        self.assertEqual(res.headers.get('x-content-type-options'), 'nosniff')
        self.assertEqual(res.headers.get('x-frame-options'), 'DENY')

    def test_sample_csv_templates(self):
        res = self.c.get('/sample-csv/invoice4col')
        self.assertEqual(res.status_code, 200)
        self.assertIn('attachment;', res.headers.get('content-disposition', ''))
        parsed = self.c.post('/extract', files={'file': ('inv4.csv', res.content)}).json()
        self.assertEqual(len(parsed['rows']), 5)
        self.assertEqual(len(parsed['skipped']), 2)
        self.assertEqual(self.c.get('/sample-csv/missing').status_code, 404)

    def test_sample_pdf_endpoint(self):
        res = self.c.get('/samples/order.pdf')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get('content-type'), 'application/pdf')
        self.assertEqual(self.c.get('/samples/../app.py').status_code, 404)
        self.assertEqual(self.c.get('/samples/nonexistent.pdf').status_code, 404)

    def test_anomaly(self):
        for i in range(3):
            self.data['reference'] = str(i)
            self.c.post('/compare?save=true', json=self.data)
        self.data['reference'] = 'new'
        self.data['right'][1]['price'] = '6500'
        flags = self.c.post('/compare', json=self.data).json()['lines'][0]['flags']
        self.assertIn('Above historical median of ₹5000', flags)

    def test_override(self):
        self.data['overrides'] = {'0': -1}
        self.assertEqual(len(self.c.post('/compare', json=self.data).json()['lines']), 6)
        self.data['overrides'] = {'0': 1, '1': 1}
        self.assertEqual(self.c.post('/compare', json=self.data).status_code, 422)

    def test_regressions(self):
        self.assertFalse(match(['Cartridge magenta'], ['Bamboo desktop organiser']))
        self.assertFalse(match(['SSD 1TB'], ['SSD 2TB']))
        self.assertEqual(len(match(['Mouse', 'Mouse'], ['Mouse'])), 1)

    def test_csv(self):
        result = self.c.post('/extract', files={'file': ('a.csv', b'Item,Qty,Rate\nCable,2,17.25')})
        self.assertEqual(result.json()['rows'][0]['price'], '17.25')
        self.assertEqual(len(result.json()['skipped']), 1)

    def test_csv_errors(self):
        empty = self.c.post('/extract', files={'file': ('empty.csv', b'')})
        self.assertEqual(empty.status_code, 422)
        self.assertIn('empty', empty.json()['detail'].lower())
        bad_utf8 = self.c.post('/extract', files={'file': ('bad.csv', b'\xff\xfe\x00\x00')})
        self.assertEqual(bad_utf8.status_code, 422)
        self.assertIn('utf-8', bad_utf8.json()['detail'].lower())

    @unittest.skipUnless(shutil.which('tesseract'), 'Optional Tesseract')
    def test_scan(self):
        scan = (app.ROOT / 'samples' / 'scan.pdf').read_bytes()
        result = self.c.post('/extract', files={'file': ('scan.pdf', scan)})
        self.assertEqual([x['price'] for x in result.json()['rows']],
                         [x['price'] for x in self.data['right']])

    def test_totals(self):
        data = b"Item,Qty,Rate,Amount\nCable,2,17.25,34.50\nChair,3,100,400"
        result = self.c.post("/extract", files={"file": ("table.csv", data)}).json()
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["qty"], 2)

    def test_invalid(self):
        self.data['left'][0]['price'] = '-1'
        self.assertEqual(self.c.post('/compare', json=self.data).status_code, 422)
        self.assertEqual(self.c.post('/extract', files={'file': ('bad.pdf', b'bad')}).status_code, 422)
