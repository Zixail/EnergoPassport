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
        office=data['post_offices'][0]
        office['heating_source']=None
        lighting=next(e for e in data['office_equipment'] if e['category']=='lighting')
        lighting['condition_status']='ok'
        lighting['technology']=None
        data['office_equipment']=[lighting]

        gas=next(r for r in data['resource_types'] if r['code']=='gas')
        meter=dict(data['meters'][0], id=max(m['id'] for m in data['meters'])+1,
                   resource_code='gas', resource_type_id=gas['id'], unit=gas['unit'])
        data['meters'].append(meter)
        self.assertTrue(any(m['resource_code']=='gas' for m in data['meters']))

        rows=generate_recommendations(data,statistical_predictions=[])
        matrix=generate_recommendations(
            data,statistical_predictions=[],config={'include_applicability_matrix':True})
        checks=[]
        for code in ('R01','R12'):
            row=next(r for r in matrix if r['catalog_id']==code)
            self.assertEqual(row['applicability_status'],'insufficient_data')
            self.assertNotEqual(row['applicability_status'],'applicable')
            if code == 'R12':
                self.assertFalse(row['applicability_details']['infrastructure_confirmed'])
            self.assertFalse(any(r['catalog_id']==code for r in rows))
            for field in ('estimated_savings','estimated_annual_savings_rub',
                          'estimated_annual_net_savings_rub','estimated_capex_rub','payback_months'):
                self.assertIsNone(row[field])
            checks.extend(row['required_checks'])

        clarifications=[r for r in rows
                        if r['office_id']==office['id'] and r['measure_code']=='passport_clarification']
        self.assertEqual(len(clarifications),1)
        self.assertTrue(set(checks).issubset(clarifications[0]['required_checks']))
        for field in ('estimated_savings','estimated_annual_savings_rub',
                      'estimated_annual_net_savings_rub','estimated_capex_rub','payback_months'):
            self.assertIsNone(clarifications[0][field])

if __name__=='__main__': unittest.main()
