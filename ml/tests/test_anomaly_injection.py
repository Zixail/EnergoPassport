import calendar
import hashlib
import json
import math
import subprocess
import sys
import unittest

from data.anomaly_injection import TYPES, event_for_period, generate_research_dataset, plan_events
from data.consumption_model import BOILER_EFFICIENCY, GAS_KWH_PER_M3, calculate_month
from data.generate_seed import generate_dataset, group_equipment_by_office


class InjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = generate_dataset(42, office_count=30, months=12, consumption_model='physical')
        cls.eq = group_equipment_by_office(cls.baseline['office_equipment'])
        cls.office = cls.baseline['post_offices'][0]
        cls.resources = ['electricity', 'cold_water', 'heat', 'hot_water']

    def calc(self, event=None, office=None, period='2026-01', temperature=-10):
        office = office or self.office
        available = ['electricity', 'cold_water'] + (['heat', 'hot_water'] if office['heating_source']=='central_tso' else ['gas'] if office['heating_source']=='own_gas_boiler' else [])
        return calculate_month(42, office, self.eq[office['id']], period, temperature, available, event)

    def test_physical_and_legacy_snapshot_and_zero(self):
        raw = lambda d: hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
        self.assertEqual(raw(generate_dataset()), '08847129b0bc5e38640acaf3b39e4d806754eeac1b6da9a5032d20828c4e64a4')
        self.assertEqual(raw(self.baseline), '1483e903ae13a2fd73eeafc8117b3e180fdacb15560a1d4e712a51f7cc60ed09')
        ds, truth = generate_research_dataset(42, anomaly_office_fraction=0)
        self.assertEqual(ds, self.baseline)
        self.assertFalse(truth['events'])
        self.assertTrue(all(not r['event_active'] and not r['is_anomaly'] for r in truth['observations']))

    def test_independent_seeds(self):
        a, x = generate_research_dataset(42, office_count=60, months=12, anomaly_seed=4, anomaly_office_fraction=.5)
        b, y = generate_research_dataset(42, office_count=60, months=12, anomaly_seed=4, anomaly_office_fraction=.5)
        c, z = generate_research_dataset(42, office_count=60, months=12, anomaly_seed=5, anomaly_office_fraction=.5)
        self.assertEqual((a,x),(b,y))
        self.assertNotEqual(x['events'],z['events'])
        self.assertEqual([r['baseline_consumption'] for r in x['observations']], [r['baseline_consumption'] for r in z['observations']])

    def test_event_mechanics(self):
        base = self.calc()
        cases = [
            ('unauthorized_electrical_load', {'extra_power_kw': 1., 'hours_per_day': 12., 'night_fraction': .5}),
            ('equipment_no_sleep', {'extra_hours_per_day': 4.}),
            ('inefficient_lighting', {'power_increase_fraction': .5}),
            ('envelope_heat_loss', {'loss_increase_fraction': .5}),
            ('overheating', {'temperature_increase_c': 2.}),
            ('water_leak', {'target_resource_code':'cold_water', 'leak_liters_per_hour': 3., 'hours_per_day':24.}),
            ('consumption_spike', {'target_resource_code':'cold_water','increase_fraction':.5}),
        ]
        for kind, params in cases:
            with self.subTest(kind=kind):
                changed = self.calc({'anomaly_type':kind,'strength':1,**params})
                code = 'heat' if kind in ('envelope_heat_loss','overheating') else 'cold_water' if kind in ('water_leak','consumption_spike') else 'electricity'
                self.assertGreater(changed['resources'][code], base['resources'][code])
                if kind == 'unauthorized_electrical_load':
                    self.assertAlmostEqual(changed['resources'][code] - base['resources'][code], 372)
                    self.assertLess(changed['resources']['heat'], base['resources']['heat'])
                if kind == 'equipment_no_sleep':
                    server = next(e for e in self.eq[self.office['id']] if e['category']=='it_server')
                    efficiency = base['electricity_components']['it'] / (server['quantity']*server['power_kw']*31*server['avg_hours_per_day']*.75)
                    cash_power = sum(e['quantity']*e['power_kw'] for e in self.eq[self.office['id']] if e['category']=='cash_desk')
                    expected = cash_power * base['workdays'] * 4 * .7 * efficiency
                    self.assertAlmostEqual(changed['resources'][code] - base['resources'][code], expected)
                if kind == 'inefficient_lighting':
                    variation = base['resources']['electricity'] / sum(base['electricity_components'].values())
                    self.assertAlmostEqual(changed['resources'][code]-base['resources'][code], base['electricity_components']['lighting']*.5*variation)
                if kind == 'overheating':
                    self.assertAlmostEqual(changed['gross_heat_kwh'] / base['gross_heat_kwh'], (20-base['outdoor_temp_c'])/(18-base['outdoor_temp_c']))
                if kind == 'water_leak': self.assertAlmostEqual(changed['resources'][code] - base['resources'][code], 3*24*31/1000)
                if kind == 'consumption_spike': self.assertAlmostEqual(changed['resources'][code],base['resources'][code]*1.5)
                if kind == 'envelope_heat_loss': self.assertAlmostEqual(changed['gross_heat_kwh'], base['gross_heat_kwh'] * 1.5)
                if kind == 'inefficient_lighting':
                    self.assertGreater(changed['electricity_components']['lighting'],base['electricity_components']['lighting'])
                    self.assertEqual(changed['electricity_components']['it'],base['electricity_components']['it'])
                    self.assertLess(changed['resources']['heat'],base['resources']['heat'])
        gas_office=next(o for o in self.baseline['post_offices'] if o['heating_source']=='own_gas_boiler')
        gasbase=self.calc(office=gas_office)
        gas=self.calc({'anomaly_type':'boiler_efficiency_degradation','strength':1,'efficiency_reduction_fraction':.2}, office=gas_office)
        self.assertAlmostEqual(gas['net_heat_kwh'], gasbase['net_heat_kwh'])
        self.assertAlmostEqual(gas['resources']['gas'], gas['net_heat_kwh']/(GAS_KWH_PER_M3*BOILER_EFFICIENCY*.8))
        hvac_office=next(o for o in self.baseline['post_offices'] if any(e['category']=='hvac' for e in self.eq[o['id']]))
        hot=self.calc(office=hvac_office,period='2026-07',temperature=30)
        inefficient=self.calc({'anomaly_type':'inefficient_cooling','strength':1,'cooling_increase_fraction':.5},office=hvac_office,period='2026-07',temperature=30)
        self.assertGreater(inefficient['resources']['electricity'],hot['resources']['electricity'])
        variation = hot['resources']['electricity'] / sum(hot['electricity_components'].values())
        self.assertAlmostEqual(inefficient['resources']['electricity']-hot['resources']['electricity'], hot['electricity_components']['cooling']*.5*variation)
        cold=self.calc({'anomaly_type':'inefficient_cooling','strength':1,'cooling_increase_fraction':.5},office=hvac_office)
        coldbase=self.calc(office=hvac_office)
        self.assertEqual(cold['resources'],coldbase['resources'])
        warm = self.calc({'anomaly_type':'overheating','strength':1,'temperature_increase_c':4.},period='2026-07',temperature=30)
        self.assertEqual(warm['resources']['heat'], 0.0)
        no_sleep = {'anomaly_type':'equipment_no_sleep','strength':1,'extra_hours_per_day':1000.0}
        capped = {'anomaly_type':'equipment_no_sleep','strength':1,'extra_hours_per_day':24.0}
        self.assertEqual(self.calc(no_sleep)['resources'], self.calc(capped)['resources'])

    def test_profiles_and_applicability(self):
        event={'start_period':'2026-01','end_period':'2026-03','duration_months':3,'profile':'gradual','anomaly_type':'water_leak','injection_parameters':{}}
        self.assertIsNone(event_for_period(event,'2025-12'))
        self.assertAlmostEqual(event_for_period(event,'2026-01')['strength'],1/3)
        self.assertEqual(event_for_period(event,'2026-03')['strength'],1)
        self.assertIsNone(event_for_period(event,'2026-04'))
        for kind in TYPES:
            with self.subTest(kind=kind):
                events=plan_events(self.baseline,allowed_anomaly_types=[kind],anomaly_office_fraction=.1)
                for item in events:
                    office=self.baseline['post_offices'][item['office_id']-1]
                    if kind=='boiler_efficiency_degradation': self.assertEqual(office['heating_source'],'own_gas_boiler')
                    if kind=='inefficient_cooling': self.assertTrue(any(e['category']=='hvac' for e in self.eq[office['id']]))
                    self.assertIn(item['start_period'],self.baseline['periods'])
                    self.assertIn(item['end_period'],self.baseline['periods'])

    def test_labels_costs_readings_and_leakage(self):
        ds, truth = generate_research_dataset(42,office_count=30,months=12,anomaly_office_fraction=.8)
        json.dumps((ds,truth),allow_nan=False)
        self.assertEqual(len(ds['meter_readings']),len(truth['observations']))
        original = {(r['office_id'], r['resource_code'], r['period']): r for r in self.baseline['meter_readings']}
        tariffs={(t['region_id'],t['resource_code']):t for t in ds['tariffs']}
        offices={o['id']:o for o in ds['post_offices']}
        prev={}
        for r,l in zip(ds['meter_readings'],truth['observations']):
            with self.subTest(id=r['id']):
                self.assertEqual((r['office_id'],r['meter_id'],r['period'],r['resource_code']), (l['office_id'],l['meter_id'],l['period'],l['resource_code']))
                self.assertEqual(r['consumption'],l['observed_consumption'])
                self.assertEqual(l['baseline_consumption'], original[(r['office_id'],r['resource_code'],r['period'])]['consumption'])
                self.assertEqual(l['baseline_cost_rub'], original[(r['office_id'],r['resource_code'],r['period'])]['cost_rub'])
                self.assertEqual(l['excess_consumption'],round(l['observed_consumption']-l['baseline_consumption'],2))
                self.assertEqual(l['is_anomaly'],l['excess_consumption']>0)
                self.assertEqual(l['excess_cost_rub'],round(l['observed_cost_rub']-l['baseline_cost_rub'],2))
                self.assertTrue(math.isfinite(r['consumption']) and r['consumption']>=0)
                if l['baseline_consumption']==0: self.assertIsNone(l['relative_excess'])
                if r['meter_id'] in prev: self.assertAlmostEqual(r['reading_value']-prev[r['meter_id']],r['consumption'],places=2)
                prev[r['meter_id']]=r['reading_value']
                t=tariffs[(offices[r['office_id']]['region_id'],r['resource_code'])]; price=t['price_per_unit_rub']
                if r['resource_code']=='electricity': price=price*(1-r['night_share_pct']/100)+t['night_price_rub']*r['night_share_pct']/100
                self.assertAlmostEqual(r['cost_rub'],round(r['consumption']*price,2))
        for m in ds['meters']: self.assertEqual(m['last_reading_value'],prev[m['id']])
        forbidden={'event_id','event_active','is_anomaly','anomaly_type','injection_parameters','baseline_consumption','excess_consumption','excess_cost_rub'}
        for records in ds.values():
            for record in records:
                if isinstance(record,dict): self.assertFalse(forbidden.intersection(record))

    def test_invalid_and_cli(self):
        for kwargs in ({'anomaly_office_fraction':-1},{'anomaly_office_fraction':float('nan')},{'allowed_anomaly_types':['bad']},{'duration_range':(0,3)},{'duration_range':(13,14)},{'severity_distribution':{'weak':1}}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises((TypeError,ValueError)): generate_research_dataset(**kwargs)
        ds, truth=generate_research_dataset(office_count=1, months=1, anomaly_office_fraction=1)
        self.assertEqual(len(ds['post_offices']),1)
        out=subprocess.run([sys.executable,'-B','-m','data.anomaly_injection','--offices','3','--months','2','--summary-only'],capture_output=True,encoding='utf-8')
        self.assertEqual(out.returncode,0,out.stderr)
        self.assertEqual(json.loads(out.stdout)['offices'],3)
