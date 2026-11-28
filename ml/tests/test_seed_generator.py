import calendar
import unittest
from collections import defaultdict
from data.generate_seed import generate_dataset, compute_annual_costs_by_office


class SeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = generate_dataset()

    def test_snapshot(self):
        self.assertEqual({k: len(v) for k, v in self.d.items()}, {'periods': 12, 'regions': 4, 'resource_types': 5, 'tariffs': 20, 'dictionaries': 25, 'custom_field_defs': 4, 'post_offices': 30, 'office_equipment': 109, 'meters': 115, 'meter_readings': 1380, 'maintenance_tasks': 46, 'demo_users': 5})

    def test_seed(self):
        self.assertEqual(self.d, generate_dataset(42))
        self.assertNotEqual(self.d['meter_readings'], generate_dataset(43)['meter_readings'])

    def test_unique_ids(self):
        for name, rows in self.d.items():
            if name != 'periods':
                ids = [row['id'] for row in rows]
                self.assertEqual(len(ids), len(set(ids)), name)

    def test_links_units_tariffs(self):
        d = self.d
        regions = {r['id'] for r in d['regions']}
        resources = {r['id']: r for r in d['resource_types']}
        offices = {o['id']: o for o in d['post_offices']}
        meters = {m['id']: m for m in d['meters']}
        tariffs = {(t['region_id'], t['resource_type_id']): t for t in d['tariffs']}
        self.assertEqual(len(tariffs), len(regions) * len(resources))
        self.assertEqual({r['code']: r['unit'] for r in resources.values()}, {'electricity': 'кВт·ч', 'heat': 'Гкал', 'cold_water': 'м³', 'hot_water': 'м³', 'gas': 'м³'})
        for o in offices.values(): self.assertIn(o['region_id'], regions)
        for e in d['office_equipment']: self.assertIn(e['office_id'], offices)
        for t in d['tariffs']:
            self.assertIn(t['region_id'], regions)
            self.assertEqual(t['resource_code'], resources[t['resource_type_id']]['code'])
            self.assertGreaterEqual(t['price_per_unit_rub'], 0)
        for m in meters.values():
            self.assertIn(m['office_id'], offices)
            r = resources[m['resource_type_id']]
            self.assertEqual((m['resource_code'], m['unit']), (r['code'], r['unit']))
            self.assertIn((offices[m['office_id']]['region_id'], r['id']), tariffs)
        for r in d['meter_readings']:
            m = meters[r['meter_id']]
            self.assertEqual((r['office_id'], r['resource_type_id'], r['resource_code'], r['unit']), (m['office_id'], m['resource_type_id'], m['resource_code'], m['unit']))
            self.assertGreaterEqual(r['consumption'], 0)
            self.assertGreaterEqual(r['cost_rub'], 0)
            tariff = tariffs[(offices[m['office_id']]['region_id'], m['resource_type_id'])]
            price = tariff['price_per_unit_rub']
            if r['resource_code'] == 'electricity' and tariff['night_price_rub'] is not None:
                fraction = r['night_share_pct'] / 100
                price = price * (1 - fraction) + tariff['night_price_rub'] * fraction
            self.assertAlmostEqual(r['cost_rub'], r['consumption'] * price, delta=0.011)

    def test_periods_and_accumulation(self):
        periods = self.d['periods']
        for period in periods:
            y, m = map(int, period.split('-'))
            calendar.monthrange(y, m)
        self.assertEqual(len(periods), len(set(periods)))
        self.assertTrue(all((int(b[:4])*12+int(b[5:])) - (int(a[:4])*12+int(a[5:])) == 1 for a, b in zip(periods, periods[1:])))
        groups = defaultdict(list)
        for r in self.d['meter_readings']:
            self.assertIn(r['period'], periods)
            groups[r['meter_id']].append(r)
        for rows in groups.values():
            rows.sort(key=lambda r: r['period'])
            self.assertEqual(len(rows), len({r['period'] for r in rows}))
            for prev, curr in zip(rows, rows[1:]):
                self.assertGreaterEqual(curr['reading_value'], prev['reading_value'])
                self.assertAlmostEqual(curr['reading_value'] - prev['reading_value'], curr['consumption'], delta=0.011)

    def test_cost_totals(self):
        totals = compute_annual_costs_by_office(self.d['meter_readings'])
        self.assertAlmostEqual(sum(sum(v.values()) for v in totals.values()), sum(r['cost_rub'] for r in self.d['meter_readings']), delta=0.02)
