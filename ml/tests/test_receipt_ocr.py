import inspect
import unittest
from unittest.mock import patch
from ml import receipt_ocr as ocr


class OCRTests(unittest.TestCase):
    def test_public_signature(self):
        self.assertTrue(callable(ocr.parse_meter_image))
        self.assertEqual(list(inspect.signature(ocr.parse_meter_image).parameters), ['file_bytes', 'filename'])

    def test_empty_file(self):
        r = ocr.parse_meter_image(b'', 'empty.jpg')
        self.assertFalse(r['recognized'])
        self.assertEqual(r['confidence'], 0)
        self.assertTrue(r['raw_text'])

    def test_structure_for_corrupt_file_and_missing_engine(self):
        with patch.object(ocr, '_get_ocr_engine', return_value=None):
            r = ocr.parse_meter_image(b'not an image', 'photo.jpg')
        self.assertEqual(set(r), {'recognized', 'confidence', 'resource_code', 'serial_number', 'period', 'reading_value', 'total_cost_rub', 'raw_text'})
        self.assertIsInstance(r['recognized'], bool)
        self.assertGreaterEqual(r['confidence'], 0)
        self.assertLessEqual(r['confidence'], 1)
