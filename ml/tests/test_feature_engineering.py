import copy
import json
import math
import random
import unittest
from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.data_quality import validate_dataset
from ml.feature_engineering import build_features, feature_schema, KWH_PER_GCAL


def reduced(months=16, offices=3, resource='electricity'):
    periods=[f'{2023+i//12:04d}-{i%12+1:02d}' for i in range(months)]
    office_rows=[{'id':oid,'region_id':1,'area_sqm':100.0,'staff_count':5,'monthly_visitors':1000,'work_hours_per_week':42.0,'office_type':'urban_standard','heating_source':'central_tso'} for oid in range(1,offices+1)]
    readings=[]
    for oid in range(1,offices+1):
        for index,period in enumerate(periods):
            readings.append({'id':len(readings)+1,'office_id':oid,'resource_code':resource,'period':period,'consumption':float(index+oid),'outdoor_temp_c':10.0})
    return {'post_offices':office_rows,'meter_readings':readings}


def by_key(result,oid=1,resource='electricity',period='2024-04'):
    return next(r for r in result['rows'] if (r['office_id'],r['resource_code'],r['period'])==(oid,resource,period))


class FeatureTests(unittest.TestCase):
    def test_causal_history_and_calendar(self):
        d=reduced()
        built=build_features(d,config={'assume_single_meter':True})
        row=by_key(built); f=row['features']
        self.assertEqual(len({(r['office_id'],r['resource_code'],r['period']) for r in built['rows']}),len(built['rows']))
        self.assertEqual(f['consumption'],16.0)
        self.assertEqual((f['lag_1'],f['lag_3'],f['lag_12']),(15.0,13.0,4.0))
        self.assertEqual(f['rolling_mean_3'],14.0)
        self.assertEqual(f['rolling_median_3'],14.0)
        self.assertEqual(f['rolling_median_6'],12.5)
        self.assertEqual(f['rolling_mad_6'],1.5)
        self.assertAlmostEqual(f['robust_z'],3.5/(1.4826*1.5))
        self.assertEqual(f['historical_absolute_deviation'],3.5)
        feb=by_key(built,period='2024-02')['features']
        self.assertEqual(feb['calendar_days'],29)
        self.assertAlmostEqual(feb['month_sin'],.5)
        self.assertAlmostEqual(feb['month_cos'],math.sqrt(3)/2)
        self.assertEqual(feb['heating_degree_days'],8*29)
        self.assertEqual(feb['cooling_degree_days'],0)
        original=copy.deepcopy(d)
        for r in d['meter_readings']:
            if r['period']=='2024-04': r['consumption']=1e6
        new=build_features(d,config={'assume_single_meter':True})
        for old in built['rows']:
            if old['period']<'2024-04':
                self.assertEqual(old['features'],by_key(new,old['office_id'],old['resource_code'],old['period'])['features'])
        self.assertNotEqual(d,original)
        truncated=copy.deepcopy(original); truncated['meter_readings']=[r for r in truncated['meter_readings'] if r['period']<'2024-04']
        older=build_features(truncated,config={'assume_single_meter':True})
        for row in older['rows']:
            self.assertEqual(row['features'],by_key(built,row['office_id'],row['resource_code'],row['period'])['features'])

    def test_missing_month_not_shifted_and_zero_mad(self):
        d=reduced(months=8,offices=1)
        d['meter_readings']=[r for r in d['meter_readings'] if r['period']!='2023-06']
        result=build_features(d,config={'assume_single_meter':True})
        r=by_key(result,period='2023-07')['features']
        self.assertIsNone(r['lag_1']); self.assertEqual(r['lag_3'],4.0)
        for row in d['meter_readings']: row['consumption']=5.0
        result=build_features(d,config={'assume_single_meter':True})
        row=by_key(result,period='2023-08'); f=row['features']
        self.assertEqual(f['rolling_mad_6'],0); self.assertTrue(f['zero_mad'])
        self.assertIsNone(f['robust_z']); self.assertEqual(row['missing_reasons']['robust_z'],'zero_variability')
        first=by_key(result,period='2023-01')
        self.assertIsNone(first['features']['rolling_median_3'])
        self.assertEqual(first['missing_reasons']['rolling_median_3'],'insufficient_history')

    def test_peers_exclude_self(self):
        d=reduced(months=1,offices=4)
        result=build_features(d,config={'assume_single_meter':True})
        first=by_key(result,period='2023-01')['features']
        self.assertEqual(first['peer_count'],3)
        self.assertAlmostEqual(first['peer_median_per_m2'],.03)
        self.assertAlmostEqual(first['peer_mad_per_m2'],.01,places=12)
        self.assertAlmostEqual(first['peer_deviation_per_m2'],-.02)
        self.assertAlmostEqual(first['peer_absolute_deviation_per_m2'],.02)
        single=build_features(reduced(months=1,offices=1),config={'assume_single_meter':True})
        f=by_key(single,period='2023-01')['features']
        self.assertEqual(f['peer_count'],0); self.assertIsNone(f['peer_median_per_m2'])

    def test_multiple_meters_duplicates_and_quarantine(self):
        d={'post_offices':[{'id':1,'region_id':1,'area_sqm':100,'staff_count':5}],
           'meters':[{'id':10,'office_id':1,'resource_code':'electricity','installed_at':'2020-01-01','is_active':True}, {'id':11,'office_id':1,'resource_code':'electricity','installed_at':'2020-01-01','is_active':True}],
           'meter_readings':[{'id':1,'meter_id':10,'office_id':1,'resource_code':'electricity','period':'2024-02','consumption':10.,'reading_value':110.,'cost_rub':30.}, {'id':2,'meter_id':11,'office_id':1,'resource_code':'electricity','period':'2024-02','consumption':20.,'reading_value':120.,'cost_rub':60.}]}
        original=copy.deepcopy(d)
        result=build_features(d); row=by_key(result,period='2024-02')
        self.assertEqual(row['features']['consumption'],30)
        self.assertEqual(row['features']['meter_count'],2)
        self.assertEqual(row['metadata']['completeness'],'complete')
        duplicate=copy.deepcopy(d['meter_readings'][0]); duplicate['id']=3; d['meter_readings'].append(duplicate)
        self.assertEqual(by_key(build_features(d),period='2024-02')['features']['consumption'],30)
        d['meter_readings'][1]['consumption']=-1
        partial=by_key(build_features(d),period='2024-02')
        self.assertEqual(partial['metadata']['completeness'],'incomplete')
        self.assertIsNone(partial['features']['consumption'])
        self.assertEqual(partial['missing_reasons']['consumption'],'incomplete_meters')
        self.assertEqual(original['meter_readings'][1]['consumption'],20)
        missing=copy.deepcopy(original); missing['meter_readings'].pop()
        self.assertIsNone(by_key(build_features(missing),period='2024-02')['features']['consumption'])

    def test_intensities_heat_and_water(self):
        d=reduced(months=2,offices=1,resource='heat')
        result=build_features(d,config={'assume_single_meter':True})
        f=by_key(result,resource='heat',period='2023-01')['features']
        self.assertAlmostEqual(f['heat_kwh_per_m2'],KWH_PER_GCAL/100)
        self.assertAlmostEqual(f['heat_kwh_per_hdd'],KWH_PER_GCAL/(8*31))
        d['meter_readings'][0]['outdoor_temp_c']=25.0
        f=by_key(build_features(d,config={'assume_single_meter':True}),resource='heat',period='2023-01')['features']
        self.assertEqual(f['heating_degree_days'],0); self.assertEqual(f['cooling_degree_days'],3*31)
        self.assertIsNone(f['heat_kwh_per_hdd'])
        d=reduced(months=1,offices=1,resource='cold_water')
        r=copy.deepcopy(d['meter_readings'][0]); r['id']=2; r['resource_code']='hot_water'; r['consumption']=.5; d['meter_readings'].append(r)
        built=build_features(d,config={'assume_single_meter':True})
        hot=by_key(built,resource='hot_water',period='2023-01')['features']
        self.assertAlmostEqual(hot['hot_water_fraction'],1/3)
        self.assertEqual(hot['water_liters_per_staff'],100)
        d['post_offices'][0]['staff_count']=0
        row=by_key(build_features(d,config={'assume_single_meter':True}),resource='hot_water',period='2023-01')
        self.assertIsNone(row['features']['water_liters_per_staff'])
        self.assertEqual(row['missing_reasons']['water_liters_per_staff'],'zero_denominator')

    def test_zero_and_missing_denominators(self):
        d=reduced(months=1,offices=1)
        d['meter_readings'][0]['consumption']=0
        row=by_key(build_features(d,config={'assume_single_meter':True}),period='2023-01')
        self.assertEqual(row['features']['consumption_per_m2'],0)
        self.assertEqual(row['features']['consumption_per_staff'],0)
        d['post_offices'][0].pop('staff_count')
        row=by_key(build_features(d,config={'assume_single_meter':True}),period='2023-01')
        self.assertIsNone(row['features']['consumption_per_staff'])
        self.assertEqual(row['missing_reasons']['consumption_per_staff'],'missing_input')

    def test_bad_passport_and_equipment(self):
        d=generate_dataset(42,office_count=2,months=3,consumption_model='physical')
        d['post_offices'][0]['area_sqm']=-1
        d['office_equipment'][0]['power_kw']=-1
        result=build_features(d)
        row=next(r for r in result['rows'] if r['office_id']==1 and r['resource_code']=='electricity')
        self.assertIsNotNone(row['features']['consumption'])
        self.assertIsNone(row['features']['area_m2']); self.assertIsNone(row['features']['installed_power_kw'])
        self.assertEqual(row['missing_reasons']['area_m2'],'unreliable_input')
        self.assertEqual(row['missing_reasons']['installed_power_kw'],'unreliable_input')

    def test_reduced_default_and_allowlist(self):
        d=reduced(months=4,offices=1)
        for r in d['meter_readings']:
            r.update(anomaly_case='x',event_id=100,baseline_consumption=123,excess_consumption=44,is_anomaly=True)
        original=copy.deepcopy(d)
        built=build_features(d)
        self.assertEqual(d,original)
        self.assertEqual(built['rows'][0]['metadata']['completeness'],'unknown')
        self.assertIsNone(built['rows'][0]['features']['consumption'])
        schema=feature_schema(); allowed={x['name'] for x in schema}
        self.assertEqual(len(allowed),len(schema))
        self.assertEqual(allowed,set(built['rows'][0]['features']))
        self.assertFalse(allowed.intersection({'anomaly_case','is_anomaly','event_id','baseline_consumption','excess_consumption','office_id','meter_id','period'}))
        for spec in schema:
            self.assertTrue(all(spec[k] for k in ('name','type','unit','resources','group','required_inputs','calculation','missing_policy','backend_availability','leakage_risk')))
        json.dumps(built,allow_nan=False)

    def test_order_warning_external_report_and_truth(self):
        d,truth=generate_research_dataset(42,office_count=30,months=12,anomaly_office_fraction=.8)
        original=copy.deepcopy(d); a=build_features(d)
        self.assertEqual(d,original)
        keys={(r['office_id'],r['resource_code'],r['period']) for r in a['rows']}
        positives={(r['office_id'],r['resource_code'],r['period']) for r in truth['observations'] if r['is_anomaly']}
        self.assertTrue(positives.issubset(keys))
        random.Random(8).shuffle(d['meter_readings']); b=build_features(d)
        amap={(r['office_id'],r['resource_code'],r['period']):r['features'] for r in a['rows']}
        bmap={(r['office_id'],r['resource_code'],r['period']):r['features'] for r in b['rows']}
        self.assertEqual(amap,bmap)
        self.assertEqual([(r['office_id'],r['resource_code'],r['period']) for r in a['rows']],[(r['office_id'],r['resource_code'],r['period']) for r in b['rows']])
        bad={'summary':{'checked_readings':0},'safe_reading_indexes':[],'quarantine_reading_indexes':[],'issues':[]}
        with self.assertRaises(ValueError): build_features(d,quality_report=bad)

    def test_warning_preserved_and_external_quality_report(self):
        base=generate_dataset(42,office_count=10,months=12,consumption_model='physical')
        damaged,labels=corrupt_dataset(base,corruption_seed=19,scenarios=['Q12'])
        label=labels[0]
        built=build_features(damaged)
        row=by_key(built,label['office_id'],label['resource_code'],label['period'])
        self.assertTrue(row['metadata']['quality_warning'])
        self.assertIsNotNone(row['features']['consumption'])
        duplicate=copy.deepcopy(base['meter_readings'][0]); duplicate['id']=999999
        duplicate['consumption']=int(duplicate['consumption']) if duplicate['consumption'].is_integer() else duplicate['consumption']
        base['meter_readings'].append(duplicate)
        quality=validate_dataset(base)
        result=build_features(base,quality_report=quality)
        row=by_key(result,duplicate['office_id'],duplicate['resource_code'],duplicate['period'])
        self.assertEqual(row['features']['consumption'],duplicate['consumption'])

    def test_label_fields_do_not_enter_features(self):
        clean=reduced(months=4,offices=2)
        polluted=copy.deepcopy(clean)
        for row in polluted['meter_readings']:
            row.update(event_id=1,is_anomaly=True,severity='critical',anomaly_type='x',baseline_consumption=999)
        a=build_features(clean,config={'assume_single_meter':True})
        b=build_features(polluted,config={'assume_single_meter':True})
        self.assertEqual([r['features'] for r in a['rows']],[r['features'] for r in b['rows']])

    def test_nonfinite_math(self):
        d=reduced(months=1,offices=1)
        d['meter_readings'][0]['consumption']=1e308
        d['post_offices'][0]['area_sqm']=1e-300
        result=build_features(d,config={'assume_single_meter':True})
        json.dumps(result,allow_nan=False)

if __name__=='__main__': unittest.main()
