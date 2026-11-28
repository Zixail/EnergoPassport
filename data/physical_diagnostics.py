"""Reproducible internal consistency report; not validation against real data."""
import calendar
import collections
import sys
import math
import statistics
from data.generate_seed import generate_dataset, group_equipment_by_office
from data.consumption_model import calculate_month


def corr(pairs):
    x, y = zip(*pairs)
    mx, my = statistics.mean(x), statistics.mean(y)
    numerator = sum((a-mx)*(b-my) for a,b in pairs)
    denominator = math.sqrt(sum((a-mx)**2 for a in x)*sum((b-my)**2 for b in y))
    return numerator / denominator if denominator else float('nan')


def report(n, months):
    d = generate_dataset(42, office_count=n, months=months, consumption_model='physical')
    offices = {o['id']: o for o in d['post_offices']}
    equipment = group_equipment_by_office(d['office_equipment'])
    regions = {r['id']: r for r in d['regions']}
    resources = collections.defaultdict(list)
    seasonal = collections.defaultdict(list)
    regional = collections.defaultdict(list)
    series = collections.defaultdict(list)
    for row in d['meter_readings']:
        code = row['resource_code']; value = row['consumption']; period = row['period']
        resources[code].append(value)
        seasonal[(code, period[5:])].append(value)
        regional[(row['resource_code'], offices[row['office_id']]['region_id'])].append(value)
        series[(row['office_id'], code)].append(value)
    print(f'\n## {n} × {months}\n')
    print('| Ресурс | N | min | max | mean | median | σ | P5 | P95 |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|')
    for code, values in sorted(resources.items()):
        x = sorted(values)
        print('| %s | %d | %s |' % (code, len(x), ' | '.join(f'{v:.3f}' for v in (x[0], x[-1], statistics.mean(x), statistics.median(x), statistics.pstdev(x), x[int((len(x)-1)*.05)], x[int((len(x)-1)*.95)]))))
    pairs = collections.defaultdict(list)
    # Diagnostics are paired within the same office/month, controlling fixed office
    # properties for temperature and input components for their causal comparison.
    for office in offices.values():
        oid = office['id']; reg = regions[office['region_id']]
        available = ['electricity', 'cold_water']
        if office['heating_source'] == 'central_tso': available += ['heat', 'hot_water']
        elif office['heating_source'] == 'own_gas_boiler': available += ['gas']
        for period in d['periods']:
            a = calculate_month(42, office, equipment[oid], period, reg['monthly_temps_c'][period], available)
            light_capacity = sum(e['quantity']*e['power_kw']*min(office['work_hours_per_week']/6,e['avg_hours_per_day']) for e in equipment[oid] if e['category']=='lighting') * a['workdays']
            pairs['lighting capacity-hours vs lighting'].append((light_capacity, a['electricity_components']['lighting']))
            pairs['HDD × area vs gross heat'].append((office['area_sqm']*max(0,18-a['outdoor_temp_c'])*calendar.monthrange(*map(int,period.split('-')))[1],a['gross_heat_kwh']))
            pairs['visitor count vs visitor water'].append((a['visitors'],a['water_liters']['visitors']))
            pairs['staff × workdays vs staff water'].append((office['staff_count']*a['workdays'],a['water_liters']['staff']))
    print('\nУсловные связи компонентов (Pearson; факторы, использованные в формуле):')
    for name,p in pairs.items(): print(f'- {name}: {corr(p):.3f}')
    print('\nСреднее за январь / июль по ресурсу:')
    for code in sorted(resources): print(f'- {code}: {statistics.mean(seasonal[(code,"01")]):.3f} / {statistics.mean(seasonal[(code,"07")]):.3f}')
    print('\nСредняя температура января 2025 / 2026 по регионам:')
    for region in d['regions']:
        print(f'- {region["code"]}: {region["monthly_temps_c"]["2025-01"]:.2f} / {region["monthly_temps_c"]["2026-01"]:.2f} °C')
    print('\nСреднее тепло по регионам:', ', '.join(f'{r}: {statistics.mean(vals):.3f}' for (code,r),vals in sorted(regional.items()) if code=='heat'))
    for code in sorted(resources):
        rows=[tuple(v) for (oid,c),v in series.items() if c==code]
        print(f'- {code}: одинаковых рядов сверх первого {len(rows)-len(set(rows))} из {len(rows)}')

if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    print('# Проверка внутренней согласованности синтетической модели\n\nSeed 42; σ — генеральное стандартное отклонение; процентили — ближайший нижний индекс. Нулевые показания включены. Корреляции компонентов не являются независимой валидацией.')
    report(100,24)
    report(500,36)
