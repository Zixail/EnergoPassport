import hashlib
import json
import subprocess
import sys
import unittest

from data.generate_seed import generate_dataset


class ParametricSeedTests(unittest.TestCase):
    def test_default_checksum(self):
        raw = json.dumps(generate_dataset(), sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        self.assertEqual(hashlib.sha256(raw.encode()).hexdigest(), '08847129b0bc5e38640acaf3b39e4d806754eeac1b6da9a5032d20828c4e64a4')

    def test_configuration_and_integrity(self):
        for offices, months in ((1, 1), (10, 6), (30, 13), (100, 24), (10, 36), (1, 60)):
            with self.subTest(offices=offices, months=months):
                d = generate_dataset(office_count=offices, months=months, end_period='2026-11')
                self.assertEqual(len(d['post_offices']), offices)
                self.assertEqual(len(d['periods']), months)
                self.assertEqual(d['periods'][-1], '2026-11')
                if months == 24:
                    self.assertEqual(d['periods'][0], '2024-12')
                for key, rows in d.items():
                    if key != 'periods':
                        ids = [r['id'] for r in rows]
                        self.assertEqual(len(ids), len(set(ids)), key)
                office_map = {o['id']: o for o in d['post_offices']}
                self.assertEqual(len({o['postal_code'] for o in office_map.values()}), offices)
                regions = {r['id'] for r in d['regions']}
                self.assertTrue(all(o['region_id'] in regions for o in office_map.values()))
                self.assertTrue(all(e['office_id'] in office_map for e in d['office_equipment']))
                self.assertTrue(all(u['office_id'] is None or u['office_id'] in office_map for u in d['demo_users']))
                meters = {m['id']: m for m in d['meters']}
                tariffs = {(t['region_id'], t['resource_code']): t for t in d['tariffs']}
                previous = {}
                seen = set()
                for r in d['meter_readings']:
                    m = meters[r['meter_id']]
                    self.assertEqual((r['office_id'], r['resource_code'], r['unit']), (m['office_id'], m['resource_code'], m['unit']))
                    key = (r['meter_id'], r['period'])
                    self.assertNotIn(key, seen)
                    seen.add(key)
                    self.assertGreaterEqual(r['consumption'], 0)
                    if m['id'] in previous:
                        self.assertAlmostEqual(r['reading_value'] - previous[m['id']], r['consumption'], delta=.011)
                    previous[m['id']] = r['reading_value']
                    t = tariffs[(office_map[m['office_id']]['region_id'], m['resource_code'])]
                    price = t['price_per_unit_rub']
                    if m['resource_code'] == 'electricity':
                        f = r['night_share_pct'] / 100
                        price = price * (1 - f) + t['night_price_rub'] * f
                    self.assertAlmostEqual(r['cost_rub'], r['consumption'] * price, delta=.011)
                self.assertEqual(len(seen), len(meters) * months)
                json.dumps(d, allow_nan=False)

    def test_reproducibility(self):
        a = generate_dataset(1, office_count=40, months=6)
        b = generate_dataset(2, office_count=40, months=6)
        self.assertNotEqual(a, b)
        self.assertNotEqual(a['post_offices'][30:], b['post_offices'][30:])
        self.assertEqual(a, generate_dataset(1, office_count=40, months=6))

    def test_invalid(self):
        for kwargs in ({'office_count': 0}, {'office_count': -1}, {'months': 0}, {'months': -1}, {'months': True}, {'seed': '42'}, {'end_period': '2026-13'}, {'end_period': '2026-1'}, {'end_period': 42}, {'end_period': '0001-01', 'months': 2}, {'office_count': 5001, 'months': 60}):
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, TypeError)):
                generate_dataset(**kwargs)

    def test_cli(self):
        result = subprocess.run([sys.executable, '-B', '-m', 'data.generate_seed', '--profile', 'research', '--offices', '1', '--months', '1', '--summary-only'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('2026-11 .. 2026-11', result.stdout)
        self.assertNotEqual(subprocess.run([sys.executable, '-B', '-m', 'data.generate_seed', '--months', '0'], capture_output=True).returncode, 0)


if __name__ == '__main__':
    unittest.main()
