import copy
import json
import unittest
from unittest.mock import patch
from ml.economic_data import prepare_economic_data, annual_baseline
from ml.multi_resource_economics import estimate_resource_scenario as calc
from ml.tests.test_economic_data import fixture
from ml.integration_pipeline import analyze_dataset
from ml.result_views import build_result_view
from ml import resource_savings


def tariff(resource, price, night=None):
    return {'day_price':price,'night_price':night,'unit':{'heat':'Гкал','electricity':'кВт·ч','gas':'м³','cold_water':'м³','hot_water':'м³'}[resource]}


class MultiResourceEconomicsTests(unittest.TestCase):
    def setUp(self):
        self.data=fixture()
        self.ctx=prepare_economic_data(self.data)
        self.oid=self.data['post_offices'][0]['id']

    def calc(self, mid, physical, **extra):
        return calc(mid,{'physical':physical, **extra},economic_context=self.ctx,office_id=self.oid,as_of_period='2026-11')

    def test_A_weather(self):
        r=self.calc('R04',{'eligible_annual_heat':100,'reduction_fraction':.1},heating_source='district_heat',
                    tariffs={'heat':tariff('heat',2500)},capex=50000,opex=0)
        self.assertAlmostEqual(r['annual_gross_savings_rub'],25000)
        self.assertAlmostEqual(r['payback_months'],24)
        self.assertAlmostEqual(r['effects'][1]['physical_value'],10)

    def curtain(self, gcal, electricity, **extra):
        return self.calc('R08',{'eligible_infiltration_heat_kwh':gcal*1162.22,'reduction_fraction':1,
                               'power_kw':electricity,'annual_operating_hours':1},
                         heating_source='district_heat',**extra)

    def test_B_and_I_curtain(self):
        tariffs={'heat':tariff('heat',2500),'electricity':tariff('electricity',6)}
        a=self.curtain(3,400,tariffs=tariffs,capex=10200,opex=0)
        self.assertAlmostEqual(a['annual_gross_savings_rub'],7500)
        self.assertEqual(a['additional_energy_costs_rub'],2400)
        self.assertAlmostEqual(a['annual_net_savings_rub'],5100)
        self.assertAlmostEqual(a['payback_months'],24)
        b=self.curtain(1,1000,tariffs=tariffs,capex=10000,opex=0)
        self.assertAlmostEqual(b['annual_net_savings_rub'],-3500)
        self.assertIsNone(b['payback_months'])
        self.assertEqual(b['payback_status'],'no_payback')

    def test_C_and_D_water(self):
        p={'quantity':5,'old_flow_l_min':10,'new_flow_l_min':6,'usage_minutes_per_year':6000}
        a=self.calc('R10',{**p,'resource':'cold_water'},tariffs={'cold_water':tariff('cold_water',50)},opex=0)
        self.assertEqual(a['annual_gross_savings_rub'],6000)
        b=self.calc('R10',{**p,'resource':'mixed','cold_fraction':.75,'hot_fraction':.25},
                    tariffs={'cold_water':tariff('cold_water',50),'hot_water':tariff('hot_water',150)},opex=0)
        self.assertEqual([x['physical_value'] for x in b['effects']],[90,30])
        self.assertEqual(b['annual_gross_savings_rub'],9000)

    def test_E_hvac_and_F_gas(self):
        a=self.calc('R11',{'model':'fraction','eligible_hvac_consumption_kwh':5000,'reduction_fraction':.15},
                    tariffs={'electricity':tariff('electricity',6)},opex=500,capex=8000)
        self.assertEqual(a['annual_gross_savings_rub'],4500)
        self.assertEqual(a['annual_net_savings_rub'],4000)
        self.assertEqual(a['payback_months'],24)
        b=self.calc('R12',{'baseline_gas_m3':1000,'old_efficiency':.8,'new_efficiency':.9},
                    tariffs={'gas':tariff('gas',10)},opex=0)
        self.assertAlmostEqual(b['annual_gross_savings_rub'],1000*(1-.8/.9)*10)

    def test_G_missing_tariff_and_H_unknown_additional(self):
        self.ctx['tariffs'].clear()
        a=self.calc('R11',{'model':'fraction','eligible_hvac_consumption_kwh':5000,'reduction_fraction':.15},opex=0,capex=8000)
        self.assertEqual(a['effects'][0]['physical_value'],750)
        self.assertIsNone(a['annual_gross_savings_rub'])
        self.assertIsNone(a['payback_months'])
        b=self.curtain(3,400,tariffs={'heat':tariff('heat',2500)},capex=10200,opex=0)
        self.assertEqual(b['known_gross_savings_rub'],7500)
        self.assertIsNone(b['annual_net_savings_rub'])
        self.assertIsNone(b['payback_months'])

    def test_J_opex_K_unknown_source_L_zero_capex_M_night(self):
        p={'model':'fraction','eligible_hvac_consumption_kwh':5000,'reduction_fraction':.15}
        a=self.calc('R11',p,tariffs={'electricity':tariff('electricity',6)},capex=10)
        self.assertEqual(a['annual_gross_savings_rub'],4500)
        self.assertIsNone(a['annual_net_savings_rub'])
        b=self.calc('R04',{'eligible_annual_heat':100,'reduction_fraction':.1},opex=0)
        self.assertAlmostEqual(b['effects'][0]['physical_value'],10)
        self.assertIsNone(b['annual_net_savings_rub'])
        c=self.calc('R11',p,tariffs={'electricity':tariff('electricity',6)},capex=0,opex=0)
        self.assertEqual(c['payback_months'],0)
        d=self.calc('R11',p,tariffs={'electricity':tariff('electricity',6,3)},capex=10,opex=0)
        self.assertIsNone(d['annual_gross_savings_rub'])
        e=self.calc('R11',p,tariffs={'electricity':tariff('electricity',6,3)},night_shares={'electricity':.5},opex=0)
        self.assertEqual(e['annual_gross_savings_rub'],3375)

    def test_N_history_and_independent(self):
        self.data['meter_readings']=[r for r in self.data['meter_readings'] if not (r['resource_code']=='heat' and r['period']=='2026-01')]
        self.ctx=prepare_economic_data(self.data)
        p={'eligible_annual_heat':1,'reduction_fraction':.1}
        a=self.calc('R04',p,heating_source='district_heat',load_source='history',opex=0)
        self.assertEqual(a['estimation_status'],'unavailable')
        b=self.calc('R04',p,heating_source='district_heat',tariffs={'heat':tariff('heat',2500)},opex=0)
        self.assertEqual(b['estimation_status'],'estimated')

    def test_heat_conversion_no_double_count_and_nullable(self):
        a=self.calc('R06',{'u_old':1.2,'u_new':.4,'surface_area_m2':200,'hdd':4000},
                    heating_source='electricity',heating_conversion={'cop':3},
                    tariffs={'electricity':tariff('electricity',6)},opex=-10)
        self.assertAlmostEqual(a['annual_gross_savings_rub'],15360/3*6)
        self.assertAlmostEqual(a['annual_net_savings_rub'],15360/3*6+10)
        self.assertIsNone(a['effects'][0]['monetary_effect_rub'])
        self.assertIsNone(a['payback_months'])
        json.dumps(a,allow_nan=False)

    def test_catalogue_and_profiles_no_mutation(self):
        data=copy.deepcopy(self.data); before=copy.deepcopy(data)
        cfg={'recommendations':{'include_applicability_matrix':True,'scenarios':{
            'R04':{'base':{'physical':{'eligible_annual_heat':100,'reduction_fraction':.1},
                          'heating_source':'district_heat','tariffs':{'heat':tariff('heat',2500)},
                          'capex':50000,'opex':0}}}}}
        with patch.object(resource_savings, 'weather_automation', wraps=resource_savings.weather_automation):
            result=analyze_dataset(data,config=cfg)
        self.assertEqual(data,before)
        row=next(r for r in result['recommendations'] if r['catalog_id']=='R04')
        self.assertAlmostEqual(row['estimated_annual_savings_rub'],25000)
        self.assertEqual(build_result_view(result,profile='full'),result)
        office=build_result_view(result,profile='office',office_id=self.oid)
        self.assertTrue(any(r['catalog_id']=='R04' for r in office['recommendations']))
        self.assertGreater(build_result_view(result)['economic_estimate_count'],0)
        json.dumps(result,allow_nan=False)

    def test_invalid_and_no_repair_fabrication(self):
        with self.assertRaises(ValueError):
            self.calc('R09',{'leakage_l_hour':2,'leakage_hours_per_year':8760,'resource':'cold_water'})
        r=self.calc('R09',{'leakage_l_hour':2,'leakage_hours_per_year':8760,'resource':'cold_water'},action='leak_repair',tariffs={'cold_water':tariff('cold_water',50)},opex=0)
        self.assertEqual(r['annual_gross_savings_rub'],876)
        with self.assertRaises(ValueError):
            self.calc('R11',{'model':'fraction','eligible_hvac_consumption_kwh':5000,'reduction_fraction':.15},tariffs={'electricity':tariff('heat',6)},opex=0)

    def test_history_tariffs_and_quarantine(self):
        tariff_row=next(t for t in self.data['tariffs'] if t['region_id']==self.data['post_offices'][0]['region_id'] and t['resource_code']=='electricity')
        changed=copy.deepcopy(tariff_row)
        changed.update(id=99999,valid_from='2026-06-01',price_per_unit_rub=7,night_price_rub=None)
        self.data['tariffs'].append(changed)
        self.ctx=prepare_economic_data(self.data)
        p={'model':'fraction','eligible_hvac_consumption_kwh':5000,'reduction_fraction':.15}
        scenario={'physical':p,'opex':0}
        old=calc('R11',scenario,economic_context=self.ctx,office_id=self.oid,as_of_period='2026-03')
        new=calc('R11',scenario,economic_context=self.ctx,office_id=self.oid,as_of_period='2026-11')
        self.assertEqual(old['annual_gross_savings_rub'],3750)
        self.assertEqual(new['annual_gross_savings_rub'],5250)
        self.assertEqual(new['effects'][0]['tariff']['tariff_source'],'dataset')
        reading=next(r for r in self.data['meter_readings'] if r['resource_code']=='electricity' and r['period']=='2026-01')
        reading['consumption']=-1
        self.ctx=prepare_economic_data(self.data)
        partial=self.calc('R11',{'model':'fraction','eligible_hvac_consumption_kwh':100,'reduction_fraction':.15},
                          load_source='history',opex=0)
        self.assertEqual(partial['estimation_status'],'unavailable')
        self.assertIsNone(partial['annual_net_savings_rub'])

    def test_missing_curtain_energy_and_invalid_nonfinite(self):
        self.ctx['tariffs'].clear()
        result=self.calc('R08',{'eligible_infiltration_heat_kwh':1162.22,'reduction_fraction':1},
                         heating_source='district_heat',tariffs={'heat':tariff('heat',2500)},capex=50,opex=0)
        self.assertAlmostEqual(result['known_gross_savings_rub'],2500)
        self.assertIsNone(result['annual_net_savings_rub'])
        self.assertIsNone(result['payback_months'])
        with self.assertRaises(ValueError):
            self.calc('R11',{'model':'fraction','eligible_hvac_consumption_kwh':5000,'reduction_fraction':.15},
                      capex=float('nan'))
        invalid=self.calc('R04',{'eligible_annual_heat':100,'reduction_fraction':.1},
                          heating_source='electricity',heating_conversion={'cop':0},opex=0)
        self.assertIsNone(invalid['annual_net_savings_rub'])
        json.dumps(invalid,allow_nan=False)

    def test_personalization_and_one_preparation(self):
        import ml.integration_pipeline as pipeline
        import ml.economic_data as economic
        from ml.recommendation_engine import generate_recommendations
        data=copy.deepcopy(self.data); original=copy.deepcopy(data)
        data['office_equipment']=[]
        scenario={'physical':{'quantity':5,'old_flow_l_min':10,'new_flow_l_min':6,'usage_minutes_per_year':6000,
                              'resource':'cold_water'},
                  'tariffs':{'cold_water':tariff('cold_water',50)},'opex':0}
        normal=generate_recommendations(data,statistical_predictions=[],config={'scenarios':{'R10':{'base':scenario}}})
        self.assertFalse(any(r['catalog_id']=='R10' for r in normal))
        with patch.object(pipeline,'validate_dataset',wraps=pipeline.validate_dataset) as q, \
             patch.object(pipeline,'build_features',wraps=pipeline.build_features) as f, \
             patch.object(economic,'validate_dataset',side_effect=AssertionError('quality repeated')), \
             patch.object(economic,'build_features',side_effect=AssertionError('features repeated')):
            result=pipeline.analyze_dataset(data,config={'recommendations':{'include_applicability_matrix':True,
                                              'scenarios':{'R10':{'base':scenario}}}})
            self.assertEqual(q.call_count,1)
            self.assertEqual(f.call_count,1)
        row=next(r for r in result['recommendations'] if r['catalog_id']=='R10')
        self.assertEqual(row['applicability_status'],'insufficient_data')
        self.assertEqual(row['estimated_annual_savings_rub'],6000)
        other=copy.deepcopy(data); other['truth']=[{'label':'secret'}]
        for office in other['post_offices']: office['anomaly_case']='different'
        self.assertEqual(result,pipeline.analyze_dataset(other,config={'recommendations':{'include_applicability_matrix':True,
                                                               'scenarios':{'R10':{'base':scenario}}}}))
        self.assertEqual(original['meter_readings'],data['meter_readings'])
        json.dumps(result,allow_nan=False)

    def test_all_catalog_scenarios_in_matrix(self):
        scenarios={
            'R04': {'physical':{'eligible_annual_heat':10,'reduction_fraction':.1},'heating_source':'district_heat','tariffs':{'heat':tariff('heat',2500)},'opex':0},
            'R06': {'physical':{'u_old':1.2,'u_new':.4,'surface_area_m2':200,'hdd':4000},'heating_source':'district_heat','tariffs':{'heat':tariff('heat',2500)},'opex':0},
            'R07': {'physical':{'u_old':2.8,'u_new':1.2,'window_area_m2':30,'hdd':4000},'heating_source':'district_heat','tariffs':{'heat':tariff('heat',2500)},'opex':0},
            'R08': {'physical':{'eligible_infiltration_heat_kwh':1162.22,'reduction_fraction':1,'power_kw':2,'annual_operating_hours':200},'heating_source':'district_heat','tariffs':{'heat':tariff('heat',2500),'electricity':tariff('electricity',6)},'opex':0},
            'R09': {'physical':{'leakage_l_hour':2,'leakage_hours_per_year':8760,'resource':'cold_water'},'action':'leak_repair','tariffs':{'cold_water':tariff('cold_water',50)},'opex':0},
            'R10': {'physical':{'quantity':5,'old_flow_l_min':10,'new_flow_l_min':6,'usage_minutes_per_year':6000,'resource':'cold_water'},'tariffs':{'cold_water':tariff('cold_water',50)},'opex':0},
            'R11': {'physical':{'model':'fraction','eligible_hvac_consumption_kwh':5000,'reduction_fraction':.15},'tariffs':{'electricity':tariff('electricity',6)},'opex':0},
            'R12': {'physical':{'baseline_gas_m3':1000,'old_efficiency':.8,'new_efficiency':.9},'tariffs':{'gas':tariff('gas',10)},'opex':0},
        }
        self.data['post_offices'][0]['has_weather_automation']=False
        config={'recommendations':{'include_applicability_matrix':True,
                'scenarios':{k:{'base':v} for k,v in scenarios.items()}}}
        result=analyze_dataset(self.data,config=config)
        rows={r['catalog_id']:r for r in result['recommendations'] if r['catalog_id']}
        self.assertTrue(set(scenarios).issubset(rows))
        for code in scenarios:
            self.assertIsNotNone(rows[code]['estimated_savings'],code)
            self.assertIsNotNone(rows[code]['estimated_annual_savings_rub'],code)
        self.assertNotIn('base',rows['R03']['estimated_savings'] or {})
        self.assertNotIn('base',rows['R05']['estimated_savings'] or {})
        self.assertEqual(rows['R10']['applicability_status'],'insufficient_data')
        json.dumps(result,allow_nan=False)

    def test_confirmed_history_for_electric_heat_and_hvac_power(self):
        electric=self.calc('R04',{'eligible_annual_heat':3000,'reduction_fraction':.1,'unit':'kWh'},
            heating_source='electricity',heating_conversion={'cop':3},load_source='history',
            tariffs={'electricity':tariff('electricity',6)},opex=0)
        self.assertEqual(electric['estimation_status'],'estimated')
        self.assertAlmostEqual(electric['annual_gross_savings_rub'],600)
        power=self.calc('R11',{'model':'power','old_average_power_kw':1,'new_average_power_kw':.9,
                               'annual_operating_hours':1000,'eligible_hvac_consumption_kwh':1000},
                        load_source='history',tariffs={'electricity':tariff('electricity',6)},opex=0)
        self.assertAlmostEqual(power['annual_gross_savings_rub'],600)
        with self.assertRaises(ValueError):
            self.calc('R11',{'model':'power','old_average_power_kw':1,'new_average_power_kw':.9,
                             'annual_operating_hours':1000,'eligible_hvac_consumption_kwh':2000},
                      load_source='history',opex=0)


if __name__=='__main__':
    unittest.main()
