"""Print reproducible research statistics; no detector thresholds or learning."""
from collections import Counter, defaultdict
import json
import statistics
import sys
from data.anomaly_injection import generate_research_dataset, summarize
from data.generate_seed import group_equipment_by_office, build_tariffs_lookup, compute_annual_costs_by_office
from ml.passport_benchmark import analyze_network
from ml.what_if_simulator import simulate_measures


def main():
    if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    for n, months, fraction in ((30,12,.15),(100,24,.15),(100,24,0),(100,24,.8),(500,36,.15)):
        d, truth = generate_research_dataset(42, office_count=n, months=months, end_period='2026-11', anomaly_seed=2026, anomaly_office_fraction=fraction)
        print('\nCONFIG', n, months, fraction)
        print(json.dumps(summarize(d,truth),ensure_ascii=False,sort_keys=True))
        if n == 100 and fraction == .15:
            equipment=group_equipment_by_office(d['office_equipment'])
            tariffs=build_tariffs_lookup(d['tariffs'])
            costs=compute_annual_costs_by_office(d['meter_readings'])
            analysis=analyze_network(d['post_offices'],equipment,d['meter_readings'],tariffs)
            simulation=simulate_measures(d['post_offices'],costs,['led_upgrade'])
            print('ANALYTICS',len(analysis['office_ratings']),len(analysis['detected_anomalies']),simulation['selected_offices_count'], 'annual_saving_rub', simulation['annual_saving_rub'])
        if n != 500: continue
        events={e['event_id']:e for e in truth['events']}
        print('DURATIONS',dict(sorted(Counter(e['duration_months'] for e in events.values()).items())))
        relative=[r['relative_excess'] for r in truth['observations'] if r['is_anomaly'] and r['relative_excess'] is not None]
        if relative:
            x=sorted(relative)
            print('RELATIVE',len(x),*[round(v,4) for v in (x[0], x[int(.05*(len(x)-1))], statistics.median(x), x[int(.95*(len(x)-1))], x[-1])])
        per_type=defaultdict(float)
        active_effect=defaultdict(float)
        samples={}
        for row in truth['observations']:
            if not row['event_active']: continue
            event=events[row['event_id']]
            per_type[event['anomaly_type']]+=row['excess_cost_rub']
            active_effect[(row['event_id'],row['period'])]+=abs(row['excess_consumption'])
            if row['is_anomaly'] and event['anomaly_type'] not in samples:
                samples[event['anomaly_type']]={k:row[k] for k in ('office_id','period','resource_code','baseline_consumption','observed_consumption','excess_consumption','baseline_cost_rub','observed_cost_rub')}
        print('FINANCIAL_BY_TYPE', {k:round(v,2) for k,v in sorted(per_type.items())})
        print('ACTIVE_EVENT_MONTHS_ZERO',sum(v==0 for v in active_effect.values()),'OF',len(active_effect))
        for code in sorted({r['resource_code'] for r in truth['observations']}):
            b=[r['baseline_consumption'] for r in truth['observations'] if r['resource_code']==code]
            o=[r['observed_consumption'] for r in truth['observations'] if r['resource_code']==code]
            print('DISTRIBUTION',code,'baseline mean/median',round(statistics.mean(b),3),round(statistics.median(b),3),'observed mean/median',round(statistics.mean(o),3),round(statistics.median(o),3))
        print('SAMPLES',json.dumps(samples,ensure_ascii=False,sort_keys=True))

if __name__=='__main__': main()
