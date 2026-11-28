import calendar
import json
import math
import unittest
from data.consumption_model import equipment_energy, heat_balance, calculate_month, KWH_PER_GCAL, GAS_KWH_PER_M3, BOILER_EFFICIENCY
from data.generate_seed import generate_dataset


class PhysicalConsumptionTests(unittest.TestCase):
    def setUp(self):
        d = generate_dataset(office_count=1, months=1)
        self.office = d['post_offices'][0]
        self.equipment = d['office_equipment']
        self.resources = ['electricity', 'heat', 'cold_water', 'hot_water']

    def calc(self, **changes):
        office = dict(self.office, **changes)
        return calculate_month(42, office, self.equipment, '2024-02', -5, self.resources)

    def test_energy(self):
        self.assertEqual(equipment_energy(2, 1.5, 10), 30)
        self.assertGreater(equipment_energy(3, 1.5, 10), equipment_energy(2, 1.5, 10))
        self.assertGreater(equipment_energy(2, 1.5, 11), equipment_energy(2, 1.5, 10))

    def test_heat_balance(self):
        gross, net = heat_balance(100, .0015, 0, 30, 100)
        self.assertAlmostEqual(gross, 1944.0)
        self.assertEqual(net, gross - 100)
        self.assertGreater(heat_balance(100, .0015, -5, 30, 0)[0], gross)
        self.assertLess(heat_balance(100, .001, 0, 30, 0)[0], gross)
        self.assertGreater(heat_balance(200, .0015, 0, 30, 0)[0], gross)
        self.assertEqual(heat_balance(100, .0015, 0, 30, 99999)[1], 0)

    def test_sources_and_water(self):
        central = self.calc()
        self.assertAlmostEqual(central['resources']['heat'] * KWH_PER_GCAL, central['net_heat_kwh'])
        self.assertNotIn('gas', central['resources'])
        gas = calculate_month(42, dict(self.office, heating_source='own_gas_boiler'), self.equipment, '2024-02', -5, ['electricity', 'gas', 'cold_water'])
        self.assertAlmostEqual(gas['resources']['gas'] * GAS_KWH_PER_M3 * BOILER_EFFICIENCY, gas['net_heat_kwh'])
        self.assertNotIn('heat', gas['resources'])
        self.assertNotIn('hot_water', gas['resources'])
        self.assertGreater(self.calc(monthly_visitors=self.office['monthly_visitors'] * 2)['water_liters']['visitors'], central['water_liters']['visitors'])
        self.assertEqual(calendar.monthrange(2024, 2)[1], 29)
        self.assertEqual(calendar.monthrange(2023, 2)[1], 28)

    def test_equipment_and_operating_hours(self):
        baseline = self.calc()
        more = [dict(item) for item in self.equipment]
        light = next(item for item in more if item['category'] == 'lighting')
        light['quantity'] *= 2
        changed = calculate_month(42, self.office, more, '2024-02', -5, self.resources)
        self.assertAlmostEqual(changed['electricity_components']['lighting'], 2 * baseline['electricity_components']['lighting'])
        shorter = self.calc(work_hours_per_week=30)
        self.assertLess(shorter['work_hours'], baseline['work_hours'])
        self.assertLess(shorter['electricity_components']['lighting'], baseline['electricity_components']['lighting'])

    def test_calendar_and_workdays(self):
        leap = calculate_month(42, self.office, self.equipment, '2024-02', -5, self.resources)
        ordinary = calculate_month(42, self.office, self.equipment, '2023-02', -5, self.resources)
        self.assertAlmostEqual(leap['electricity_components']['it'] / ordinary['electricity_components']['it'], 29 / 28)
        self.assertGreater(leap['water_liters']['staff'], ordinary['water_liters']['staff'])
        self.assertLessEqual(leap['workdays'], 29)
        self.assertLessEqual(leap['work_hours'], leap['workdays'] * 24)

    def test_electric_heating_and_cooling_infrastructure(self):
        central = self.calc()
        electric = calculate_month(42, dict(self.office, heating_source='electric_heating'), self.equipment, '2024-02', -5, ['electricity', 'cold_water'])
        self.assertAlmostEqual(electric['resources']['electricity'] - central['resources']['electricity'], central['net_heat_kwh'])
        self.assertNotIn('heat', electric['resources'])
        self.assertNotIn('gas', electric['resources'])
        without_hvac = [e for e in self.equipment if e['category'] != 'hvac']
        summer = calculate_month(42, self.office, without_hvac, '2024-07', 30, self.resources)
        self.assertEqual(summer['electricity_components']['cooling'], 0)

    def test_climate_and_common_month_stability(self):
        short = generate_dataset(42, office_count=2, months=12, consumption_model='physical')
        long = generate_dataset(42, office_count=2, months=24, consumption_model='physical')
        for region1, region2 in zip(short['regions'], long['regions']):
            for month, temperature in region1['monthly_temps_c'].items():
                self.assertEqual(temperature, region2['monthly_temps_c'][month])
            self.assertNotEqual(region2['monthly_temps_c']['2025-01'], region2['monthly_temps_c']['2026-01'])
        a = {(r['office_id'], r['resource_code'], r['period']): r['consumption'] for r in short['meter_readings']}
        b = {(r['office_id'], r['resource_code'], r['period']): r['consumption'] for r in long['meter_readings']}
        self.assertTrue(all(v == b[k] for k, v in a.items()))

    def test_dataset(self):
        ds = generate_dataset(42, office_count=8, months=13, consumption_model='physical')
        self.assertEqual(ds, generate_dataset(42, office_count=8, months=13, consumption_model='physical'))
        self.assertNotEqual(ds, generate_dataset(43, office_count=8, months=13, consumption_model='physical'))
        json.dumps(ds, allow_nan=False)
        meters = {m['id']: m for m in ds['meters']}
        tariffs = {(t['region_id'], t['resource_code']): t for t in ds['tariffs']}
        offices = {o['id']: o for o in ds['post_offices']}
        previous = {}
        for row in ds['meter_readings']:
            self.assertTrue(math.isfinite(row['consumption']) and row['consumption'] >= 0)
            mid = row['meter_id']
            self.assertEqual(row['office_id'], meters[mid]['office_id'])
            if mid in previous:
                self.assertAlmostEqual(row['reading_value'] - previous[mid], row['consumption'], places=2)
            previous[mid] = row['reading_value']
            tariff = tariffs[(offices[row['office_id']]['region_id'], row['resource_code'])]
            price = tariff['price_per_unit_rub']
            if row['resource_code'] == 'electricity':
                f = row['night_share_pct'] / 100
                price = price * (1-f) + tariff['night_price_rub'] * f
            self.assertAlmostEqual(row['cost_rub'], round(row['consumption'] * price, 2))
        self.assertFalse(any(t['task_type'] == 'repair' for t in ds['maintenance_tasks']))

