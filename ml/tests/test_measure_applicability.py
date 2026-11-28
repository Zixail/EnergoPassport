import copy
import json
import unittest
from data.generate_seed import generate_dataset
from ml.measure_applicability import assess_measure
from ml.measure_catalog import CATALOG
from ml.recommendation_engine import generate_recommendations
from ml.integration_pipeline import analyze_dataset
from ml.result_views import build_result_view


def equip(category, **fields):
    return dict(id=1, office_id=1, category=category, quantity=1, condition_status='ok', **fields)


class ApplicabilityTests(unittest.TestCase):
    def assess(self, code, office=None, equipment=None, predictions=None, readings=None):
        return assess_measure(code, office or {'id': 1}, equipment or [], predictions or [], readings or [])

    def test_lighting(self):
        old = equip('lighting', technology='fluorescent', replacement_possible=True)
        self.assertEqual(self.assess('R01', equipment=[old])['applicability_status'], 'applicable')
        self.assertEqual(self.assess('R01', equipment=[equip('lighting', technology='led')])['applicability_status'], 'not_applicable')
        self.assertEqual(self.assess('R01', equipment=[equip('lighting')])['applicability_status'], 'insufficient_data')

    def test_it_and_hvac(self):
        off = equip('it', energy_saving_enabled=False, sleep_allowed=True)
        self.assertEqual(self.assess('R02', equipment=[off])['applicability_status'], 'applicable')
        on = equip('it', energy_saving_enabled=True)
        self.assertEqual(self.assess('R02', equipment=[on])['applicability_status'], 'not_applicable')
        self.assertEqual(self.assess('R11', {'id':1, 'has_hvac':False})['applicability_status'], 'not_applicable')
        self.assertEqual(self.assess('R11', equipment=[equip('hvac')])['applicability_status'], 'insufficient_data')

    def test_boiler_and_automation(self):
        self.assertEqual(self.assess('R12', {'id':1,'heating_source':'own_gas_boiler'})['applicability_status'], 'requires_verification')
        self.assertEqual(self.assess('R12', {'id':1})['applicability_status'], 'insufficient_data')
        self.assertEqual(self.assess('R04', {'id':1,'heating_source':'central_tso','has_weather_automation':False})['applicability_status'], 'requires_verification')

    def test_water_and_monthly_evidence(self):
        predictions=[{'office_id':1,'resource_code':'cold_water','period':'2026-01',
                      'prediction_available':True,'status':'anomaly','estimated_excess_consumption':10}]
        result=self.assess('R09', predictions=predictions)
        self.assertEqual(result['applicability_status'], 'requires_verification')
        self.assertEqual(result['evidence'][0]['source'], 'statistical_estimate')
        self.assertIn('не подтверждает', result['required_checks'][0])

    def test_all_rules_and_four_statuses(self):
        statuses=set()
        for code in CATALOG:
            result=self.assess(code)
            self.assertEqual(result['catalog_id'],code)
            self.assertTrue(result['required_checks'])
            statuses.add(result['applicability_status'])
        statuses.add(self.assess('R01',equipment=[equip('lighting',technology='led')])['applicability_status'])
        statuses.add(self.assess('R01',equipment=[equip('lighting',technology='fluorescent',replacement_possible=True)])['applicability_status'])
        statuses.add(self.assess('R04',{'id':1,'heating_source':'central_tso','has_weather_automation':False})['applicability_status'])
        self.assertEqual(statuses,{'applicable','requires_verification','not_applicable','insufficient_data'})

    def test_scenario_without_infrastructure_and_matrix(self):
        data=generate_dataset(office_count=1)
        data['office_equipment']=[]
        cfg={'scenarios':{'R01':{'base':{'quantity':10,'old_power_kw':.1,'new_power_kw':.04,'annual_hours':2000,'tariff':6,'capex':18000,'opex':0}}}}
        before=copy.deepcopy(data)
        result=generate_recommendations(data, statistical_predictions=[], config=cfg)
        self.assertFalse(any(x['catalog_id']=='R01' for x in result))
        self.assertEqual(sum(x['measure_code']=='passport_clarification' for x in result),1)
        matrix=generate_recommendations(data, statistical_predictions=[], config={'include_applicability_matrix':True})
        self.assertEqual(len([x for x in matrix if x['catalog_id'] in CATALOG]),12)
        self.assertEqual(data,before)
        json.dumps(result,allow_nan=False)

    def test_remaining_measure_evidence(self):
        power={'office_id':1,'resource_code':'electricity','period':'2026-01','prediction_available':True,
               'status':'suspicious','estimated_excess_consumption':20}
        heat={'office_id':1,'resource_code':'heat','period':'2026-01','prediction_available':True,
              'status':'anomaly','estimated_excess_consumption':2,
              'evidence':{'climate':{'relative_deviation':.2}}}
        night={'resource_code':'electricity','period':'2026-01','night_share_pct':22}
        temperature={'resource_code':'heat','period':'2026-01','indoor_temp_c':21}
        office={'id':1,'work_hours_per_week':40,'wall_material':'brick','area_sqm':100}
        self.assertEqual(self.assess('R03',office,predictions=[power],readings=[night])['applicability_status'],'requires_verification')
        self.assertEqual(self.assess('R05',office,predictions=[heat],readings=[temperature])['applicability_status'],'requires_verification')
        self.assertEqual(self.assess('R06',office,predictions=[heat])['applicability_status'],'requires_verification')
        self.assertEqual(self.assess('R07',{'id':1,'window_type':'wood_old'})['applicability_status'],'requires_verification')
        self.assertEqual(self.assess('R08',{'id':1,'has_entrance_zone':True,'has_cold_extension':True})['applicability_status'],'requires_verification')
        plumbing=equip('plumbing'); plumbing['condition_status']='wear'
        self.assertEqual(self.assess('R10',equipment=[plumbing])['applicability_status'],'requires_verification')
        hvac=equip('hvac'); hvac['condition_status']='wear'
        self.assertEqual(self.assess('R11',equipment=[hvac])['applicability_status'],'requires_verification')

    def test_erroneous_passport_and_quality_grouping(self):
        data=generate_dataset(office_count=1)
        data['post_offices'][0]['area_sqm']=-1
        rows=generate_recommendations(data,statistical_predictions=[])
        self.assertTrue(any(r['measure_code']=='data_quality_check' for r in rows))
        self.assertFalse(any(r['catalog_id']=='R06' for r in rows))

    def test_repeated_months_have_one_recommendation(self):
        data=generate_dataset(office_count=1)
        office=data['post_offices'][0]['id']
        water=[r for r in data['meter_readings'] if r['resource_code']=='cold_water'][:3]
        predictions=[{'office_id':office,'resource_code':'cold_water','period':r['period'],
                      'prediction_available':True,'status':'anomaly','estimated_excess_consumption':10}
                     for r in water]
        rows=generate_recommendations(data,statistical_predictions=predictions)
        leak=[r for r in rows if r['catalog_id']=='R09']
        self.assertEqual(len(leak),1)
        self.assertEqual(len([e for e in leak[0]['evidence'] if e['source']=='statistical_estimate']),3)

    def test_absent_detectors_are_not_faults(self):
        data=generate_dataset(office_count=1)
        rows=generate_recommendations(data,statistical_predictions=[],if_predictions=[])
        self.assertFalse(any(r['catalog_id']=='R09' for r in rows))

    def test_pipeline_views_and_no_truth(self):
        data=generate_dataset(office_count=2)
        result=analyze_dataset(data)
        other=copy.deepcopy(data)
        other['truth']=[{'label':'hidden'}]
        for office in other['post_offices']: office['anomaly_case']='changed'
        self.assertEqual(result,analyze_dataset(other))
        self.assertEqual(build_result_view(result)['profile'],'summary')
        office=build_result_view(result,profile='office',office_id=data['post_offices'][0]['id'])
        self.assertTrue(all(r['office_id']==office['office_id'] for r in office['recommendations']))
        self.assertEqual(len({r['recommendation_id'] for r in result['recommendations']}),len(result['recommendations']))
        json.dumps(result,allow_nan=False)


if __name__=='__main__':
    unittest.main()
