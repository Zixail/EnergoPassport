import copy
import json
import unittest
from data.generate_seed import generate_dataset
from ml.economic_data import prepare_economic_data, annual_baseline, tariff_for_period
from ml.economic_estimation import estimate


def fixture(months=12):
    d=generate_dataset(42,office_count=1,months=months,end_period='2026-11',consumption_model='physical')
    for meter in d['meters']:
        if meter['resource_code']=='electricity':
            seq=[r for r in d['meter_readings'] if r['meter_id']==meter['id']]
            for i,r in enumerate(seq): r.update(consumption=100,reading_value=(i+1)*100,night_share_pct=0,cost_rub=500)
    for t in d['tariffs']:
        if t['region_id']==d['post_offices'][0]['region_id'] and t['resource_code']=='electricity':
            t.update(price_per_unit_rub=5,night_price_rub=None,valid_from='2020-01-01')
    return d


class EconomicDataTests(unittest.TestCase):
    def base(self,d): return annual_baseline(prepare_economic_data(d),d['post_offices'][0]['id'],'electricity',as_of_period='2026-11')
    def test_complete_incomplete_multiyear(self):
        self.assertEqual(self.base(fixture())['baseline_consumption'],1200)
        d=fixture(); d['meter_readings']=[r for r in d['meter_readings'] if not (r['resource_code']=='electricity' and r['period']=='2026-01')]
        b=self.base(d); self.assertEqual(b['available_consumption'],1100); self.assertIsNone(b['baseline_consumption']); self.assertIn('2026-01',b['missing_months'])
        self.assertEqual(self.base(fixture(13))['baseline_consumption'],1200)

    def test_quarantine_and_resource_independence(self):
        d=fixture(); r=next(x for x in d['meter_readings'] if x['resource_code']=='electricity' and x['period']=='2026-01'); r['consumption']=-1
        self.assertIsNone(self.base(d)['baseline_consumption'])
        d=fixture(); next(x for x in d['meter_readings'] if x['resource_code']=='cold_water')['consumption']=-1
        self.assertEqual(self.base(d)['baseline_consumption'],1200)

    def test_tariff_history_and_zone(self):
        d=fixture(); t=next(t for t in d['tariffs'] if t['region_id']==d['post_offices'][0]['region_id'] and t['resource_code']=='electricity')
        other=copy.deepcopy(t); other.update(id=99999,valid_from='2026-06-01',price_per_unit_rub=7); d['tariffs'].append(other)
        self.assertEqual(self.base(d)['historical_cost_rub'],7200)
        self.assertEqual(estimate(300,6,night_tariff=3,night_share=2/3)['annual_gross_savings_rub'],1200)
        self.assertIsNone(estimate(300,6,night_tariff=3)['annual_gross_savings_rub'])
        self.assertIsNone(estimate(300,None)['annual_gross_savings_rub'])

    def test_conflict_and_no_mutation(self):
        d=fixture(); old=copy.deepcopy(d); t=next(t for t in d['tariffs'] if t['region_id']==d['post_offices'][0]['region_id'] and t['resource_code']=='electricity')
        d['tariffs'].append(dict(t,id=99999,price_per_unit_rub=7)); snapshot=copy.deepcopy(d)
        ctx=prepare_economic_data(d); self.assertEqual(tariff_for_period(ctx,d['post_offices'][0]['id'],'electricity','2026-11')['tariff_status'],'conflict')
        json.dumps(self.base(d),allow_nan=False); self.assertEqual(d,snapshot); self.assertNotEqual(d,old)

    def test_multiple_meters_and_duplicates(self):
        d=fixture(); m=next(m for m in d['meters'] if m['resource_code']=='electricity'); d['meters'].append(dict(m,id=999999))
        self.assertIsNone(self.base(d)['baseline_consumption'])

    def test_region_period_zero_and_invalid_tariff(self):
        d=fixture(); t=next(t for t in d['tariffs'] if t['region_id']==d['post_offices'][0]['region_id'] and t['resource_code']=='electricity')
        t['valid_from']='2027-01-01'
        self.assertEqual(tariff_for_period(prepare_economic_data(d),d['post_offices'][0]['id'],'electricity','2026-11')['tariff_status'],'missing')
        t['valid_from']='2020-01-01'; t['price_per_unit_rub']=-1
        self.assertEqual(tariff_for_period(prepare_economic_data(d),d['post_offices'][0]['id'],'electricity','2026-11')['tariff_status'],'invalid')
        d=fixture()
        for r in d['meter_readings']:
            if r['resource_code']=='electricity': r['consumption']=0; r['reading_value']=0; r['cost_rub']=0
        self.assertEqual(self.base(d)['baseline_consumption'],0)
        d=fixture(); r=next(r for r in d['meter_readings'] if r['resource_code']=='electricity'); d['meter_readings'].append(dict(r,id=999999))
        self.assertEqual(self.base(d)['baseline_consumption'],1200)
        d['meter_readings'][-1]['consumption']=101
        self.assertIsNone(self.base(d)['baseline_consumption'])

if __name__=='__main__': unittest.main()
