# Физические модели экономии ресурсов

`ml.resource_savings` содержит явные физические функции расчёта сценарной экономии ресурсов (не заменяющие инструментальные замеры на объекте). Сами физические функции изолированы от тарифов и проверки применимости; для расчёта денежного эффекта, `CAPEX/OPEX` и срока окупаемости внутри `generate_recommendations` они подключаются через `ml.multi_resource_economics.estimate_resource_scenario` (см. [`ECONOMIC_MODEL.md`](ECONOMIC_MODEL.md)).

Каждая функция возвращает словарь: `status` (`ok`, `partial`, `insufficient_data`, `invalid_input`), `physical_savings`, `resource`, `unit`, `parameters`, `formula`, `assumptions`, `limitations`, `reasons` и `effects`. Недоступное значение равно `None`. Для многоресурсных результатов компоненты указаны отдельно в `effects`; отрицательная экономия означает увеличение потребления. Некорректные числовые входы (включая bool, NaN и бесконечность), отрицательная нагрузка, нарушенные диапазоны, несовместимые единицы или экономия выше указанной применимой нагрузки дают `invalid_input`, без скрытого ограничения значения.

| Мероприятие / функция | Явные параметры и формула | Пример и ограничения |
|---|---|---|
| R04 `weather_automation(eligible_annual_heat, reduction_fraction, *, unit="Gcal")` | Применимая нагрузка в Gcal или kWh и доля 0..1; произведение нагрузки на долю. | 100 Гкал × 0,1 = 10 Гкал. Неполный сезон не экстраполируется; вся нагрузка не считается регулируемой автоматически. |
| R06 `envelope_insulation(u_old, u_new, surface_area_m2, hdd, *, eligible_heat_kwh=None, unit="kWh")` | U в Вт/(м²·К), площадь модернизируемой конструкции в м², HDD в К·сут; (U_old − U_new) × площадь × HDD × 24 / 1000. | 1,2 → 0,4; 200 м²; 4000 К·сут = 15 360 кВт·ч. Не учтены тепловые мосты, притоки и инфильтрация; площадь пола не подставляется. |
| R07 `window_replacement(u_old, u_new, window_area_m2, hdd, *, eligible_heat_kwh=None, unit="kWh")` | Та же формула для известной площади окон. | 2,8 → 1,2; 30 м²; 4000 К·сут = 4608 кВт·ч. Инфильтрация не учтена; результат нельзя автоматически складывать с R06. |
| R08 `thermal_curtain(eligible_infiltration_heat_kwh, reduction_fraction, power_kw, annual_operating_hours, *, unit="kWh")` | Предотвращённое тепло = нагрузка × доля; дополнительное электричество = кВт × часы. | 10 000 × 0,3 = 3000 кВт·ч тепла и 2 × 200 = 400 кВт·ч дополнительного электричества. Ресурсы не складываются. При неизвестной мощности/часах доступное тепло сохраняется со статусом partial. |
| R09 `leakage_repair(leakage_l_hour, leakage_hours_per_year, *, resource, eligible_water_m3=None, unit="m3")` | Литры/час × часы/год / 1000; ресурс явно cold_water или hot_water. | 2 × 8760 / 1000 = 17,52 м³. Месячное отклонение не подтверждает интенсивность и длительность утечки; диагностика сама по себе экономии не даёт. |
| R10 `water_saving_fixtures(quantity, old_flow_l_min, new_flow_l_min, usage_minutes_per_year, *, resource, cold_fraction=None, hot_fraction=None, eligible_water_m3=None, unit="m3")` | Целое количество × разность л/мин × минуты **на один прибор** / 1000. | 5 × (10 − 6) × 6000 / 1000 = 120 м³. Для mixed обязательно задать обе доли с суммой 1; без них общий физический объём доступен, но распределение неизвестно и статус partial. |
| R11 `hvac_fraction(eligible_hvac_consumption_kwh, reduction_fraction, *, unit="kWh")` | Известная нагрузка HVAC × доля. | 5000 × 0,15 = 750 кВт·ч. Всё летнее потребление не считается нагрузкой HVAC. |
| R11 `hvac_power(old_average_power_kw, new_average_power_kw, annual_operating_hours, *, eligible_hvac_consumption_kwh=None, unit="kWh")` | Разность средних мощностей кВт × часы за год. | (2 − 1) × 750 = 750 кВт·ч. Сезонное отклонение не подтверждает неисправность. |
| R12 `boiler_efficiency(baseline_gas_m3, old_efficiency, new_efficiency, *, unit="m3")` | Применимая база м³ × (1 − старый КПД / новый КПД); КПД > 0 и ≤ 1. | 1000 × (1 − 0,8/0,9) ≈ 111,111 м³. Полезная тепловая нагрузка и база теплоты сгорания постоянны; наличие газового счётчика не подтверждает котельную. |

Часы ограничены 8784 часами в год, минуты на прибор — 527040. При переданной применимой нагрузке экономия выше неё отклоняется; отрицательная экономия не обрезается. При U_new > U_old или снижении КПД результат отрицателен. Коэффициенты долей — 0..1; физические коэффициенты теплоотдачи и площади не выдумываются.

## Тепловые единицы и покупаемый ресурс

`gcal_to_kwh(value)` и `kwh_to_gcal(value)` используют константу `data.consumption_model.KWH_PER_GCAL = 1162.22`; допустимы отрицательные значения как изменение экономии. Например, 1 Гкал ≈ 1162,22 кВт·ч.

`convert_useful_heat(useful_heat_kwh, *, heating_source=None, efficiency=None, cop=None, gas_heating_value_kwh_m3=None, eligible_useful_heat_kwh=None, unit="kWh")` сохраняет полезное тепло отдельным эффектом. Для electricity требуется один явно заданный КПД (0..1] либо положительный COP: 3000 / COP 3 = 1000 кВт·ч. Для gas требуется КПД (0..1] и положительная теплота сгорания кВт·ч/м³: 900 / (0,9 × 10) = 100 м³. Для district_heat полезное тепло переводится в Гкал без дополнительных потерь. Если источник неизвестен, полезное тепло сохраняется, покупаемый ресурс остаётся неизвестным и статус равен partial. Значения разных единиц напрямую не складываются.

```python
from ml.resource_savings import thermal_curtain, convert_useful_heat

effects = thermal_curtain(10000, .3, 2, 200)
purchase = convert_useful_heat(3000, heating_source="electricity", cop=3)
assert effects["effects"][0]["value"] == 3000
assert effects["effects"][1]["value"] == 400
assert purchase["effects"][1]["value"] == 1000
```

## Связь с тарифной экономикой и каталогом `R01–R12`

Перевод физических эффектов `ml.resource_savings` в денежную оценку (`annual_gross_savings_rub`, `additional_energy_costs_rub`, `annual_net_savings_rub`, `payback_months`) с учётом региональных/двухзонных тарифов `tariff_for_period`, коэффициентов преобразования источника тепла (`district_heat`, `electricity`, `gas`) и режима `load_source="scenario" | "history"` реализован в `ml.multi_resource_economics.estimate_resource_scenario`. Полная спецификация входного словаря `scenario` и правил обработки неполных компонент приведена в [`ECONOMIC_MODEL.md`](ECONOMIC_MODEL.md#многоресурсные-инженерные-сценарии).
