import unittest
from unittest.mock import patch
from ml import passport_benchmark as benchmark
from ml import receipt_ocr as ocr
from ml.what_if_simulator import simulate_measures


class KnownDefects(unittest.TestCase):
    # DEFECT-01: повреждённые байты помечаются распознанными.
    def test_corrupt_bytes_not_recognized(self):
        with patch.object(ocr, '_get_ocr_engine', return_value=None):
            self.assertFalse(ocr.parse_meter_image(b'not an image', 'photo.jpg')['recognized'])

    # DEFECT-02: число в имени файла превращается в показание без OCR.
    def test_filename_is_not_recognition(self):
        with patch.object(ocr, '_get_ocr_engine', return_value=None):
            result = ocr.parse_meter_image(b'\x89PNG\r\n\x1a\ninvalid', 'meter_12345.png')
            self.assertNotEqual(result['reading_value'], 12345)
            self.assertFalse(result['recognized'])

    # DEFECT-03: отсутствие движка выдаёт вымышленный успешный результат.
    def test_missing_engine_not_recognized(self):
        with patch.object(ocr, 'RapidOCR', None), patch.object(ocr, '_OCR_INSTANCE', None):
            self.assertFalse(ocr.parse_meter_image(b'\x89PNG\r\n\x1a\nimage', 'photo.png')['recognized'])

    # DEFECT-04: расходы за 13 месяцев суммируются как годовые.
    def test_annual_cost_excludes_old_month(self):
        office = [{'id': 1}]
        readings = [{'office_id': 1, 'resource_code': 'electricity', 'period': f'{y}-{m:02d}', 'consumption': 1, 'cost_rub': 100} for y, m in [(2025, 12)] + [(2026, i) for i in range(1, 13)]]
        result = benchmark.analyze_network(office, readings, [])
        self.assertEqual(result['office_ratings'][0]['annual_cost_rub'], 1200)

    # DEFECT-05: отсутствие электрических показаний даёт нулевое потребление и рейтинг.
    @unittest.expectedFailure
    def test_missing_reading_not_zero(self):
        missing = benchmark.analyze_network([{'id': 1}], [], [])['office_ratings'][0]
        zero = benchmark.analyze_network([{'id': 1}], [{'office_id': 1, 'resource_code': 'electricity', 'period': '2026-11', 'consumption': 0}], [])['office_ratings'][0]
        self.assertNotEqual((missing['specific_kwh_per_sqm'], missing['efficiency_class'], missing['efficiency_score']), (zero['specific_kwh_per_sqm'], zero['efficiency_class'], zero['efficiency_score']))
        # The public representation must also distinguish missing from a measured zero.
        self.assertIsNone(missing['specific_kwh_per_sqm'])
        self.assertIsNone(missing['efficiency_class'])

    # DEFECT-06: при нулевой экономии срок окупаемости отображается как ноль.
    @unittest.expectedFailure
    def test_zero_saving_not_instant_payback(self):
        r = simulate_measures([{'id': 1, 'area_sqm': 100}], {1: {'electricity': 0}}, ['led_upgrade'], 1)
        self.assertGreater(r['total_capex_rub'], 0)
        self.assertEqual(r['annual_saving_rub'], 0)
        self.assertNotEqual(r['payback_months'], 0)
