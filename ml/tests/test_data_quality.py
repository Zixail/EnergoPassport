import copy
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.data_quality import validate_dataset


class DataQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=generate_dataset(42,office_count=10,months=12,consumption_model='physical')

    def modified(self, updates, remove=()):
        d=copy.deepcopy(self.data)
        row=d['meter_readings'][2]
        row.update(updates)
        for key in remove: row.pop(key,None)
        return d

    def test_clean_and_immutable(self):
        original=copy.deepcopy(self.data)
        r=validate_dataset(self.data)
        self.assertEqual(self.data,original)
        self.assertEqual(r['summary']['issues_by_severity']['ERROR'],0)
        self.assertEqual(r['summary']['quarantined_readings'],0)
        self.assertEqual(r['summary']['series_completeness'],1)
        json.dumps(r,allow_nan=False)

    def test_numeric_required_and_units(self):
        for updates,remove,code in [({},('consumption',),'MISSING_FIELD'),({'consumption':'12'},(),'INVALID_NUMBER'),({'consumption':True},(),'INVALID_NUMBER'),({'consumption':float('nan')},(),'INVALID_NUMBER'),({'consumption':float('inf')},(),'INVALID_NUMBER'),({'consumption':-1},(),'OUT_OF_RANGE'),({'unit':'GWh'},(),'INVALID_UNIT'),({'period':'2025-13'},(),'INVALID_PERIOD'),({'meter_id':999999},(),'UNKNOWN_METER'),({'resource_code':'gas'},(),'METER_RESOURCE_MISMATCH'),({'night_share_pct':101},(),'OUT_OF_RANGE')]:
            with self.subTest(updates=updates,remove=remove):
                r=validate_dataset(self.modified(updates,remove))
                self.assertIn(code,r['summary']['issues_by_code'])
                self.assertIn(2,r['quarantine_reading_indexes'])

    def test_zero_and_high_are_not_errors(self):
        d=copy.deepcopy(self.data)
        row=d['meter_readings'][0]; row['consumption']=0; row['cost_rub']=0
        report=validate_dataset(d)
        self.assertNotIn(0,report['quarantine_reading_indexes'])
        damaged,labels=corrupt_dataset(self.data,scenarios=['Q12'])
        report=validate_dataset(damaged)
        index=next(i for i,r in enumerate(damaged['meter_readings']) if r['id']==labels[0]['reading_id'])
        self.assertNotIn(index,report['quarantine_reading_indexes'])
        self.assertIn(index,report['warning_reading_indexes'])
        self.assertIn(index,report['safe_reading_indexes'])

    def test_duplicates_and_multiple_meters(self):
        d=copy.deepcopy(self.data)
        row=copy.deepcopy(d['meter_readings'][0]); row['id']=999999
        d['meter_readings'].append(row)
        result=validate_dataset(d)
        self.assertIn('IDENTICAL_DUPLICATE',result['summary']['issues_by_code'])
        self.assertFalse(result['quarantine_reading_indexes'])
        result=validate_dataset(d,config={'deduplicate_identical':True})
        self.assertNotIn(len(d['meter_readings'])-1,result['safe_reading_indexes'])
        row['consumption']+=2
        result=validate_dataset(d)
        self.assertIn('CONFLICTING_DUPLICATE',result['summary']['issues_by_code'])
        self.assertIn(0,result['quarantine_reading_indexes'])
        self.assertIn(len(d['meter_readings'])-1,result['quarantine_reading_indexes'])
        meter=copy.deepcopy(d['meters'][0]); meter['id']=99999; d['meters'].append(meter)
        row['meter_id']=meter['id']
        result=validate_dataset(d)
        self.assertNotIn('CONFLICTING_DUPLICATE',result['summary']['issues_by_code'])

    def test_foreign_keys_and_reference_consistency(self):
        cases=[('post_offices','region_id',99999,'UNKNOWN_REGION'),('office_equipment','office_id',99999,'UNKNOWN_OFFICE'),('meters','office_id',99999,'UNKNOWN_OFFICE'),('meters','resource_type_id',99999,'UNKNOWN_RESOURCE_ID'),('tariffs','region_id',99999,'UNKNOWN_REGION'),('tariffs','resource_type_id',5,'RESOURCE_ID_MISMATCH'),('meter_readings','resource_type_id',99999,'UNKNOWN_RESOURCE_ID')]
        for section,field,value,code in cases:
            with self.subTest(section=section,field=field):
                d=copy.deepcopy(self.data); d[section][0][field]=value
                self.assertIn(code,validate_dataset(d)['summary']['issues_by_code'])

    def test_series_and_reset(self):
        d=copy.deepcopy(self.data); removed=d['meter_readings'].pop(3)
        r=validate_dataset(d)
        self.assertTrue(any(i['issue_code']=='MISSING_MONTH' and i['meter_id']==removed['meter_id'] and i['period']==removed['period'] for i in r['issues']))
        r=validate_dataset(self.data,config={'min_history_months':13})
        self.assertIn('INCOMPLETE_HISTORY',r['summary']['issues_by_code'])
        d=self.modified({'reading_value':1})
        r=validate_dataset(d)
        self.assertIn('METER_RESET',r['summary']['issues_by_code'])
        self.assertNotIn(2,r['quarantine_reading_indexes'])
        d=self.modified({'reading_value':self.data['meter_readings'][2]['reading_value']+100})
        r=validate_dataset(d)
        self.assertIn('READING_DELTA_MISMATCH',r['summary']['issues_by_code'])
        self.assertIn(2,r['quarantine_reading_indexes'])

    def test_cost_and_tariff(self):
        d=self.modified({'cost_rub':999999})
        r=validate_dataset(d)
        self.assertIn('COST_MISMATCH',r['summary']['issues_by_code'])
        self.assertIn(2,r['quarantine_reading_indexes'])
        d=copy.deepcopy(self.data); d['tariffs']=[]
        r=validate_dataset(d)
        self.assertIn('MISSING_TARIFF',r['summary']['issues_by_code'])
        self.assertFalse(r['quarantine_reading_indexes'])
        d=copy.deepcopy(self.data); d['tariffs'][0]['price_per_unit_rub']=-1
        self.assertIn('OUT_OF_RANGE',validate_dataset(d)['summary']['issues_by_code'])

    def test_reduced_contract_and_absent_resource(self):
        office=self.data['post_offices'][0]
        row=self.data['meter_readings'][0]
        reduced={'post_offices':[{'id':office['id'],'region_id':office['region_id'],'area_sqm':office['area_sqm']}],
                 'meter_readings':[{k:row[k] for k in ('id','office_id','resource_type_id','resource_code','period','consumption','night_share_pct','cost_rub')}],
                 'tariffs':[{'region_id':t['region_id'],'resource_code':t['resource_code'],'price_per_unit_rub':t['price_per_unit_rub']} for t in self.data['tariffs']]}
        result=validate_dataset(reduced)
        self.assertEqual(result['summary']['issues_by_severity']['ERROR'],0)
        self.assertTrue(any('meter_id' in x for x in result['unavailable_checks']))
        self.assertTrue(any('night_tariff' in x for x in result['unavailable_checks']))
        self.assertNotIn('MISSING_MONTH',result['summary']['issues_by_code'])

    def test_corruption_scenarios_and_reproducibility(self):
        original=copy.deepcopy(self.data)
        d,labels=corrupt_dataset(self.data,corruption_seed=8)
        self.assertEqual((d,labels),corrupt_dataset(self.data,corruption_seed=8))
        self.assertEqual(self.data,original)
        r=validate_dataset(d)
        codes={'Q01':'MISSING_MONTH','Q02':'IDENTICAL_DUPLICATE','Q03':'CONFLICTING_DUPLICATE','Q04':'OUT_OF_RANGE','Q05':'INVALID_NUMBER','Q06':'INVALID_PERIOD','Q07':'UNKNOWN_METER','Q08':'METER_RESOURCE_MISMATCH','Q09':'READING_DELTA_MISMATCH','Q10':'COST_MISMATCH','Q11':'OUT_OF_RANGE','Q12':'CONSUMPTION_SPIKE'}
        for label in labels:
            with self.subTest(scenario=label['scenario']):
                if label['scenario']=='Q01':
                    matched=[i for i in r['issues'] if i['issue_code']==codes['Q01'] and i.get('meter_id')==label['meter_id'] and i.get('period')==label['period']]
                else:
                    matched=[i for i in r['issues'] if i['issue_code']==codes[label['scenario']] and i.get('entity_id')==label['reading_id']]
                self.assertTrue(matched,(label,r['summary']))
        self.assertFalse(any('scenario' in row for row in d['meter_readings']))
        self.assertEqual(len(r['quarantine_reading_indexes']),r['summary']['quarantined_readings'])
        self.assertEqual(len(set(r['quarantine_reading_indexes'])),r['summary']['quarantined_readings'])

    def test_research_energy_observations_not_quarantined(self):
        d,truth=generate_research_dataset(42,office_count=100,months=24,anomaly_office_fraction=.8)
        r=validate_dataset(d)
        energy={i for i,l in enumerate(truth['observations']) if l['is_anomaly']}
        self.assertFalse(energy.intersection(r['quarantine_reading_indexes']))

    def test_explicit_bounds_installation_and_empty_meter(self):
        d=copy.deepcopy(self.data)
        meter=d['meters'][0]
        d['meter_readings']=[r for r in d['meter_readings'] if r['meter_id'] != meter['id']]
        meter['installed_at']='2026-09-01'
        r=validate_dataset(d,config={'expected_periods':['2026-08','2026-09','2026-10','2026-11']})
        missing=[i['period'] for i in r['issues'] if i['issue_code']=='MISSING_MONTH' and i.get('meter_id')==meter['id']]
        self.assertEqual(missing,['2026-09','2026-10','2026-11'])
        self.assertIn('PERIOD_OUTSIDE_EXPECTED',r['summary']['issues_by_code'])
        d=copy.deepcopy(self.data); d['meters'][0]['installed_at']='2026-11-01'
        self.assertIn('READING_BEFORE_INSTALLATION',validate_dataset(d)['summary']['issues_by_code'])

    def test_dates_structure_and_integer_types(self):
        d=copy.deepcopy(self.data); d['meters'][0]['installed_at']='2026-02-30'
        d['post_offices'][0]['staff_count']=2.5
        d['office_equipment'][0]['power_kw']=False
        d['meter_readings'][0]['created_at']='invalid'
        d['periods']=['2026-01','2026-03']
        report=validate_dataset(d)
        for code in ('INVALID_DATE','INVALID_TYPE','INVALID_NUMBER','INVALID_PERIODS'):
            with self.subTest(code=code): self.assertIn(code,report['summary']['issues_by_code'])
        d=copy.deepcopy(self.data); d['resource_types'][0]['code']=[]
        json.dumps(validate_dataset(d),allow_nan=False)

    def test_cli_and_output_input_protection(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'input.json'; output=Path(folder)/'report.json'
            source.write_text(json.dumps(self.data,ensure_ascii=False),encoding='utf-8')
            before=source.read_bytes()
            result=subprocess.run([sys.executable,'-B','-m','ml.data_quality','--input',str(source),'--output',str(output)],capture_output=True,encoding='utf-8')
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(source.read_bytes(),before)
            self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['summary']['checked_readings'],len(self.data['meter_readings']))
            result=subprocess.run([sys.executable,'-B','-m','ml.data_quality','--input',str(source),'--output',str(source)],capture_output=True,encoding='utf-8')
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(source.read_bytes(),before)

    def test_validation_config(self):
        for cfg in ({'expected_periods':['2026-02','2026-04']},{'min_history_months':0},{'spike_ratio':1},{'deduplicate_identical':1},{'unknown':True}):
            with self.subTest(config=cfg), self.assertRaises(ValueError): validate_dataset(self.data,config=cfg)
