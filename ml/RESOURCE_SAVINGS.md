# Физические модели экономии ресурсов

`ml.resource_savings` содержит упрощённые инженерные сценарии, не подтверждённую измерениями экономию. Они не проверяют применимость, не используют тарифы, не рассчитывают окупаемость и не подключены к Recommendation Engine.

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

## Многоресурсные инженерные сценарии PATCH 06D.2

`estimate_resource_scenario(measure_id, scenario, *, economic_context, office_id, as_of_period=None)` в `ml.multi_resource_economics` связывает физические функции с существующими `tariff_for_period`, `estimate` и `payback`. В `generate_recommendations` сценарии передаются через прежний `config["scenarios"][код][conservative|base|optimistic]`; для pipeline — внутри `config["recommendations"]`. Сценарии представляют пользовательские допущения, а не измеренную экономию или доверительные интервалы.

```python
scenario = {
    "physical": {"eligible_annual_heat": 100, "reduction_fraction": 0.1},
    "heating_source": "district_heat",
    "tariffs": {"heat": {"day_price": 2500, "night_price": None, "unit": "Гкал"}},
    "capex": 50000,
    "opex": 0,
}
config = {"scenarios": {"R04": {"base": scenario}}}
```

`physical` — аргументы соответствующей функции из `resource_savings`; для R11 требуется `model="fraction"` или `"power"`, для R09 — явное `action="leak_repair"`, поскольку диагностика утечки сама по себе экономии не создаёт. R03 и R05 остаются диагностическими без сценарной экономии. R01 и R02 используют прежнюю логику.

Для R04/R06/R07/R08 явно передайте `heating_source`: `district_heat` / `central_tso`, `electricity` / `electric_heating`, `gas` / `own_gas_boiler` или неизвестное значение. `heating_conversion` содержит явные `cop` или `efficiency`, а для газа также `gas_heating_value_kwh_m3`. Неизвестный источник или коэффициент сохраняет полезное тепло и оставляет денежную оценку неизвестной. Полезное тепло не оценивается повторно вместе с приобретённым ресурсом.

Каждый элемент `effects` содержит `resource_code`, `physical_value`, `unit`, `direction`, `parameter_source`, `tariff`, `tariff_status`, `monetary_effect_rub` и `limitations`. Дополнительное потребление имеет отрицательный физический и денежный знак. Отдельно возвращаются известные частичные значения `known_gross_savings_rub` и `known_additional_energy_costs_rub`, полные `annual_gross_savings_rub`, `additional_energy_costs_rub`, `annual_net_savings_rub`, OPEX, CAPEX, окупаемость, причины и параметры. Если существенный компонент не оценён, полные итоги и окупаемость равны null. Не суммируйте эффекты разных мер, которые могут перекрываться.

Для каждого ресурса разрешён явный сценарный тариф `tariffs[resource]` с `day_price`, необязательным `night_price` и единицей: `Гкал`, `кВт·ч`, `м³`. Иначе выбирается тариф региона и периода через PATCH 06B; его сохранение на будущий год является предположением, не прогнозом. Различающиеся дневной и ночной тарифы требуют явную `night_shares[resource]` долю эффекта; доля потребления из показаний не подставляется. Цена ГВС может включать нагрев и повторно не добавляется. OPEX — дополнительные неэнергетические расходы, не должен повторять энергозатраты ресурсных эффектов; отрицательный OPEX может отражать их снижение. Неизвестные OPEX или CAPEX не заменяются нулём.

По умолчанию `load_source="scenario"`: применимая нагрузка явно задана пользователем и не подтверждена историей. `load_source="history"` требует полной базы 12 календарных месяцев и явно заданной применимой нагрузки не выше базы; сейчас поддерживаются R04 с явным источником отопления, обе модели R11 и R12. Другие исторические сценарии явно недоступны. Карантин и несколько счётчиков обрабатываются существующим economic_context, экстраполяции нет.

Сценарий не меняет статус применимости; основной список по-прежнему исключает `not_applicable` и отдельные `insufficient_data`. Для гипотетического недостаточно подтверждённого мероприятия используйте `include_applicability_matrix=true`. Изменение внутренних теплопоступлений при LED и IT sleep может повлиять на отопление; вторичный эффект не рассчитан.
