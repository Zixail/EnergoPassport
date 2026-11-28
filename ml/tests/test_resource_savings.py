import copy
import json
import math
import unittest
from ml import resource_savings as s


class ResourceSavingsTests(unittest.TestCase):
    def assert_value(self, result, expected):
        self.assertEqual(result['status'], 'ok', result)
        self.assertAlmostEqual(result['physical_savings'], expected)
        json.dumps(result, allow_nan=False)

    def test_A_weather(self):
        self.assert_value(s.weather_automation(100, .1), 10)

    def test_B_envelope(self):
        self.assert_value(s.envelope_insulation(1.2, .4, 200, 4000), 15360)

    def test_C_windows(self):
        self.assert_value(s.window_replacement(2.8, 1.2, 30, 4000), 4608)

    def test_D_fixtures(self):
        self.assert_value(s.water_saving_fixtures(5, 10, 6, 6000, resource='cold_water'), 120)

    def test_E_leak(self):
        self.assert_value(s.leakage_repair(2, 8760, resource='cold_water'), 17.52)

    def test_F_hvac(self):
        self.assert_value(s.hvac_fraction(5000, .15), 750)
        self.assert_value(s.hvac_power(2, 1, 750), 750)

    def test_G_boiler(self):
        self.assert_value(s.boiler_efficiency(1000, .8, .9), 111.111111111111)

    def test_H_curtain(self):
        result=s.thermal_curtain(10000, .3, 2, 200)
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result['effects'][0]['value'],3000)
        self.assertEqual(result['effects'][1]['value'],400)
        self.assertEqual(result['effects'][1]['effect_type'],'additional_consumption')
        self.assertIsNone(result['physical_savings'])

    def test_I_electric_and_J_gas(self):
        a=s.convert_useful_heat(3000,heating_source='electricity',cop=3)
        b=s.convert_useful_heat(900,heating_source='gas',efficiency=.9,gas_heating_value_kwh_m3=10)
        self.assertEqual(a['status'],'ok')
        self.assertEqual(a['effects'][1]['value'],1000)
        self.assertEqual(b['effects'][1]['value'],100)

    def test_K_missing_area(self):
        result=s.window_replacement(2.8,1.2,None,4000)
        self.assertEqual(result['status'],'insufficient_data')
        self.assertIsNone(result['physical_savings'])
        self.assertIn('window_area_m2: missing',result['reasons'])

    def test_L_unknown_source(self):
        result=s.convert_useful_heat(3000)
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['physical_savings'],3000)
        self.assertIsNone(result['effects'][1]['value'])

    def test_M_negative_boiler(self):
        self.assertLess(s.boiler_efficiency(1000,.9,.8)['physical_savings'],0)

    def test_zero_and_negative(self):
        self.assert_value(s.weather_automation(100,0),0)
        self.assertLess(s.envelope_insulation(.4,1.2,200,4000)['physical_savings'],0)
        self.assertLess(s.hvac_power(1,2,100)['physical_savings'],0)
        self.assertLess(s.water_saving_fixtures(1,5,6,100,resource='hot_water')['physical_savings'],0)

    def test_invalid_numeric_values(self):
        for bad in (-1,float('nan'),float('inf'),True,'1',[],10**400):
            result=s.weather_automation(bad,.1)
            self.assertEqual(result['status'],'invalid_input')
            self.assertIsNone(result['physical_savings'])
            json.dumps(result,allow_nan=False)
        for bad in (-.1,1.1,float('nan'),True):
            self.assertEqual(s.weather_automation(100,bad)['status'],'invalid_input')
        self.assertEqual(s.leakage_repair(1,9000,resource='cold_water')['status'],'invalid_input')
        self.assertEqual(s.water_saving_fixtures(1.0,10,6,6000,resource='cold_water')['status'],'invalid_input')

    def test_invalid_efficiencies(self):
        for old,new in ((0,.9),(.8,0),(1.1,.9),(.8,1.1),(-.2,.8),(True,.8)):
            self.assertEqual(s.boiler_efficiency(1000,old,new)['status'],'invalid_input')
        self.assertEqual(s.convert_useful_heat(100,heating_source='gas',efficiency=0,gas_heating_value_kwh_m3=10)['status'],'invalid_input')
        self.assertEqual(s.convert_useful_heat(100,heating_source='electricity',cop=0)['status'],'invalid_input')

    def test_mixed_water(self):
        good=s.water_saving_fixtures(5,10,6,6000,resource='mixed',cold_fraction=.75,hot_fraction=.25)
        self.assert_value(good,120)
        self.assertEqual([e['value'] for e in good['effects']],[90,30])
        missing=s.water_saving_fixtures(5,10,6,6000,resource='mixed')
        self.assertEqual(missing['status'],'partial')
        self.assertEqual(missing['physical_savings'],120)
        self.assertTrue(all(e['value'] is None for e in missing['effects']))
        self.assertEqual(s.water_saving_fixtures(5,10,6,6000,resource='mixed',cold_fraction=.5,hot_fraction=.7)['status'],'invalid_input')
        self.assertEqual(s.water_saving_fixtures(5,10,6,6000,resource='cold_water',cold_fraction=.5)['status'],'invalid_input')

    def test_missing_units_and_resource(self):
        self.assertEqual(s.weather_automation(100,.1,unit='m3')['status'],'invalid_input')
        self.assertEqual(s.hvac_fraction(100,.2,unit='Gcal')['status'],'invalid_input')
        self.assertEqual(s.leakage_repair(2,100)['status'],'insufficient_data')
        self.assertEqual(s.leakage_repair(2,100,resource='gas')['status'],'invalid_input')
        self.assertEqual(s.window_replacement(1,2,3,4,unit='m3')['status'],'invalid_input')
        for value in (float('nan'), float('inf'), []):
            result=s.leakage_repair(2,100,resource=value)
            self.assertEqual(result['status'],'invalid_input')
            json.dumps(result,allow_nan=False)

    def test_load_conflicts(self):
        self.assertEqual(s.envelope_insulation(1.2,.4,200,4000,eligible_heat_kwh=100)['status'],'invalid_input')
        self.assertEqual(s.hvac_power(2,1,100,eligible_hvac_consumption_kwh=10)['status'],'invalid_input')
        self.assertEqual(s.water_saving_fixtures(5,10,6,6000,resource='cold_water',eligible_water_m3=100)['status'],'invalid_input')
        self.assertEqual(s.leakage_repair(2,8760,resource='cold_water',eligible_water_m3=10)['status'],'invalid_input')
        self.assertEqual(s.convert_useful_heat(100,heating_source='electricity',cop=3,eligible_useful_heat_kwh=20)['status'],'invalid_input')

    def test_partial_curtain(self):
        r=s.thermal_curtain(10000,.3,None,None)
        self.assertEqual(r['status'],'partial')
        self.assertEqual(r['effects'][0]['value'],3000)
        self.assertIsNone(r['effects'][1]['value'])

    def test_conversion_and_consistency(self):
        self.assertAlmostEqual(s.gcal_to_kwh(1)['physical_savings'],1162.22)
        self.assertAlmostEqual(s.kwh_to_gcal(1162.22)['physical_savings'],1)
        self.assertAlmostEqual(s.gcal_to_kwh(-1)['physical_savings'],-1162.22)
        self.assertEqual(s.convert_useful_heat(100,heating_source='electricity',efficiency=.9,cop=3)['status'],'invalid_input')
        self.assertEqual(s.convert_useful_heat(100,heating_source='gas',efficiency=.9)['status'],'partial')
        for source in ([], True, float('nan')):
            result=s.convert_useful_heat(100,heating_source=source)
            self.assertEqual(result['status'],'invalid_input')
            json.dumps(result,allow_nan=False)

    def test_no_mutation_and_json(self):
        args={'quantity':5,'old_flow_l_min':10,'new_flow_l_min':6,'usage_minutes_per_year':6000,'resource':'mixed',
              'cold_fraction':.6,'hot_fraction':.4}
        original=copy.deepcopy(args)
        result=s.water_saving_fixtures(**args)
        self.assertEqual(args,original)
        json.dumps(result,allow_nan=False)


if __name__=='__main__':
    unittest.main()
