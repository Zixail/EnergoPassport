import base64
import inspect
import unittest
from unittest.mock import patch
from ml import receipt_ocr as ocr

# A complete 1x1 PNG; the OCR engine is mocked, not its recognition accuracy.
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
KEYS = {'recognized', 'confidence', 'resource_code', 'serial_number', 'period', 'reading_value', 'total_cost_rub', 'raw_text'}


def engine_text(*lines):
    return lambda _: ([[[[0, 0], [1, 0], [1, 1], [0, 1]], text, score] for text, score in lines], 0.01)


class OCRTests(unittest.TestCase):
    def test_public_signature(self):
        self.assertEqual(list(inspect.signature(ocr.parse_meter_image).parameters), ['file_bytes', 'filename'])

    def assert_failure(self, result):
        self.assertEqual(set(result), KEYS)
        self.assertFalse(result['recognized'])
        self.assertEqual(result['confidence'], 0)
        self.assertEqual(result['reading_value'], 0)
        self.assertIsNone(result['total_cost_rub'])
        self.assertTrue(result['raw_text'])

    def test_bad_inputs(self):
        for data in (b'', b'not an image', None, 'image', 42):
            with self.subTest(data=data):
                self.assert_failure(ocr.parse_meter_image(data, 'meter_12345.png'))

    def test_corrupt_image_engine_error(self):
        with patch.object(ocr, '_get_ocr_engine', return_value=lambda _: (_ for _ in ()).throw(ValueError())):
            self.assert_failure(ocr.parse_meter_image(b'\x89PNG\r\n\x1a\ninvalid', 'x.png'))

    def test_missing_engine_and_initialization_error(self):
        with patch.object(ocr, 'RapidOCR', None), patch.object(ocr, '_OCR_INSTANCE', None):
            self.assert_failure(ocr.parse_meter_image(PNG, 'meter_12345.png'))
        with patch.object(ocr, 'RapidOCR', side_effect=RuntimeError()), patch.object(ocr, '_OCR_INSTANCE', None):
            self.assert_failure(ocr.parse_meter_image(PNG, 'x.png'))

    def test_empty_and_invalid_results(self):
        for result in (None, [], [[[], 'Привет', 0.9]], [[[], 'Показание: -12345', 0.9]],
                       [[[], 'Показание: NaN', 0.9]], [[[], 'Показание: Infinity', 0.9]],
                       [[[], 'Показание: 1.2.3', 0.9]], [[[], 'Показание: 12345', 0.9], [[], 'Показание: 67890', 0.8]],
                       [[[], 'Показание: 12345', 0.9], [[], 'Итого: -50', 0.8]]):
            with self.subTest(result=result), patch.object(ocr, '_get_ocr_engine', return_value=lambda _: (result, 0.01)):
                self.assert_failure(ocr.parse_meter_image(PNG, 'meter_12345.png'))

    def test_receipt_and_filename_independence(self):
        engine = engine_text(('Счётчик № ABC123', 0.9), ('Период 2026-10', 0.8),
                             ('Текущее показание: 12 345,67', 0.95), ('Итого к оплате: 1 234,50 руб', 0.85))
        with patch.object(ocr, '_get_ocr_engine', return_value=engine):
            r = ocr.parse_meter_image(PNG, '../../meter_99999.png')
            self.assertEqual(r, ocr.parse_meter_image(PNG, 'meter_11111.png'))
        self.assertEqual(set(r), KEYS)
        self.assertTrue(r['recognized'])
        self.assertEqual(r['reading_value'], 12345.67)
        self.assertEqual(r['total_cost_rub'], 1234.5)
        self.assertEqual(r['serial_number'], 'ABC123')
        self.assertEqual(r['period'], '2026-10')
        self.assertEqual(r['confidence'], 0.88)

    def test_dial_and_missing_confidence(self):
        with patch.object(ocr, '_get_ocr_engine', return_value=lambda _: ([[[], '12345.6']], 0)):
            r = ocr.parse_meter_image(PNG, 'x.png')
        self.assertTrue(r['recognized'])
        self.assertEqual(r['reading_value'], 12345.6)
        self.assertEqual(r['confidence'], 0)
        self.assertIsNone(r['total_cost_rub'])
