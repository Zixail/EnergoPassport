import copy
import json
import unittest

from data.generate_seed import generate_dataset
from ml.economic_estimation import equipment_savings, estimate, sequential_savings
from ml.recommendation_engine import generate_recommendations
from ml.what_if_simulator import simulate_measures


class RecommendationTests(unittest.TestCase):
    def test_led_and_payback(self):
        physical=equipment_savings(10,.1,.04,2000)
        result=estimate(physical,6,capex=18000,opex=0)
        self.assertAlmostEqual(physical,1200)
        self.assertAlmostEqual(result['annual_gross_savings_rub'],7200)
        self.assertAlmostEqual(result['payback_months'],30)

    def test_missing_zero_negative_and_night(self):
        self.assertEqual(estimate(0,6,capex=10000,opex=0)['payback_status'],'no_payback')
        self.assertEqual(estimate(1,6,capex=10000,opex=7)['payback_status'],'no_payback')
        self.assertIsNone(estimate(1,None,capex=10,opex=0)['annual_gross_savings_rub'])
        self.assertIsNone(estimate(1,6,capex=None,opex=0)['payback_months'])
        self.assertEqual(estimate(1,6,capex=0,opex=0)['payback_months'],0)
        self.assertEqual(estimate(100,6,night_tariff=2,night_share=.25,opex=0)['annual_gross_savings_rub'],500)

    def test_sequential(self):
        result=sequential_savings(1000,[.2,.3])
        self.assertAlmostEqual(result['savings'],440)
        self.assertAlmostEqual(result['remaining'],560)

    def test_recommendations_are_nullable_deterministic_and_do_not_mutate(self):
        data=generate_dataset(office_count=2); original=copy.deepcopy(data)
        a=generate_recommendations(data,statistical_predictions=[],if_predictions=[])
        self.assertEqual(a,generate_recommendations(data,statistical_predictions=[],if_predictions=[]))
        self.assertEqual(data,original)
        json.dumps(a,allow_nan=False,ensure_ascii=False)
        for r in a:
            if r['recommendation_type']=='diagnostic':
                self.assertIsNone(r['estimated_capex_rub'])
                self.assertIsNone(r['estimated_annual_savings_rub'])
                self.assertEqual(r['payback_status'],'not_applicable')

    def test_what_if_compatibility(self):
        result=simulate_measures([{'id':1,'area_sqm':100}],['led_upgrade'],scale_to_network_size=None)
        self.assertIn('annual_saving_rub',result)

    def test_scenarios_and_hidden_labels(self):
        data=generate_dataset(office_count=1)
        cfg={'scenarios':{'R01':{'base':{'quantity':10,'old_power_kw':.1,'new_power_kw':.04,
             'annual_hours':2000,'tariff':6,'capex':18000,'opex':0}}}}
        first=generate_recommendations(data,statistical_predictions=[],config=cfg)
        changed=copy.deepcopy(data)
        changed['post_offices'][0]['anomaly_case']='different hidden label'
        second=generate_recommendations(changed,statistical_predictions=[],config=cfg)
        self.assertEqual(first,second)
        led=next(r for r in first if r['catalog_id']=='R01')
        self.assertEqual(led['applicability_status'],'requires_verification')
        self.assertAlmostEqual(led['payback_months'],30)

    def test_no_invented_lighting_or_boiler(self):
        data=generate_dataset(office_count=1)
        data['office_equipment']=[]
        data['post_offices'][0]['heating_source']=None
        rows=generate_recommendations(data,statistical_predictions=[])
        for code in ('R01','R12'):
            row=next(r for r in rows if r['catalog_id']==code)
            self.assertEqual(row['applicability_status'],'insufficient_data')
            self.assertIsNone(row['estimated_savings'])

if __name__=='__main__': unittest.main()
