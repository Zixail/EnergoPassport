# Конвейер признаков потребления

`build_features(dataset, *, config=None, quality_report=None)` из `ml.feature_engineering` возвращает `rows`, `excluded`, `feature_schema`, `summary`, недоступные проверки качества и время этапов. В `rows` ключ `office_id`, `resource_code`, `period` отделён от словаря `features` и `metadata`; ни идентификаторы, ни разметка не являются признаками. Возвращаются только разрешённые имена. Не передавайте truth в конвейер. Результат JSON-совместим; импутация и обучение модели не выполняются.

Если отчёт качества не передан, вызывается `validate_dataset(..., config={'deduplicate_identical': True})`. Внешний отчёт должен относиться к тому же объекту **и точному порядку** записей: текущий отчёт DQ не содержит криптографического отпечатка, поэтому равное количество записей не доказывает соответствия. Семантически идентичные повторы дополнительно дедуплицируются внутри конвейера. ERROR-показания из карантина не используются, WARNING не исключаются. Ошибочная площадь или штат делают недоступными только зависимые признаки; ошибка оборудования — паспортную мощность и связанную оценку, но не достоверное абсолютное потребление. Признак стоимости требует действительного проверяемого тарифа; отсутствие тарифа не исключает расход. Вход не меняется.

## Единица наблюдения и полнота

Ключ — отделение, ресурс и календарный месяц. Показания разных счётчиков одного ресурса суммируются через `math.fsum`; количество ожидаемых счётчиков берётся из переданного реестра с датой установки не позднее месяца. Если ожидаемое показание отсутствует или в карантине, агрегат присутствует со статусом `incomplete`, а его расход и зависимые признаки равны `None`. Если все показания ключа непригодны, ключ приводится в `excluded`. Для неактивных счётчиков и отсутствующих дат установки граница исторической применимости неизвестна: сумма имеет статус `unknown`. Дат снятия/замены и истории состава счётчиков в текущем контракте нет; активный реестр на дату выгрузки считается полным и применимым с даты установки — это предположение следует подтверждать на интеграции.

Без реестра счётчиков полнота `unknown`, расход не выдаётся как полный. `config={'assume_single_meter': True}` разрешает единственное показание без `meter_id` при явно подтверждённом контракте одного счётчика; статус будет `assumed_single_meter`. Несколько показаний без идентификаторов этим режимом не разрешаются. Отсутствие ресурса не превращается в нулевое измерение. Доля ГВС доступна только при полных ХВС и ГВС за один месяц и положительной сумме.

`excluded_items` считает элементы описания исключений: часть — отдельные строки с невалидным ключом, часть — ключи без пригодных показаний; поэтому не является числом уникальных наблюдений. Неполные агрегаты остаются в `rows`, но не входят в полноценное потребление. В эталонной разметке синтетических сценариев (`data/anomaly_injection.py`) на уровне нескольких счётчиков положительное событие для ключа отделение/ресурс/месяц диагностически сводится логическим OR; сумма булевых меток не используется. Эталон сопоставляется только после построения признаков.

## Доступность и время

| Вход | Полный синтетический набор | Сокращённый payload `run_anomaly_detection` |
|---|---|---|
| Период, расход, стоимость, температура, отделение и ресурс | Да | Да, но полнота расхода не подтверждается без реестра счётчиков |
| Паспорт: площадь, штат, месячная оценка посетителей, часы/неделю, регион, тип, отопление | Да | Да, если поле не пропущено |
| Ежемесячная оценка посетителей в показании | Да | Нет; используется паспортная оценка |
| Реестр счётчиков, дата установки, ресурс, накопительное значение, единица | Да | Нет |
| Оборудование, мощность, количество и часы | Да | Нет; `equipment_heat_kw` не заменяет эти поля |
| Ночная цена и дата начала тарифа | Да | Нет; стоимость нельзя надёжно проверить |
| Рабочие дни в неделю | Нет | Нет |
| Скрытые параметры нагрузки/изоляции, компоненты симулятора, truth | Не используются | Отсутствуют |

Площадь, штат, оборудование, посетители и график в паспорте — снимок на момент выгрузки, а не гарантированная история характеристик. `operating_hours = work_hours_per_week × calendar_days / 7`, `working_days = workdays_per_week × calendar_days / 7` при наличии поля: это оценки по расписанию, не фактически отработанное время. Паспортная энергия оборудования — сумма `quantity × power_kw × avg_hours_per_day × calendar_days`; она не учитывает скрытые загрузки и неполноту реестра и не доказывает неисправность. `metadata.visitor_source` различает поле показания и паспортную оценку; ни одно не утверждается как подтверждённый фактический поток.

HDD = `max(0, heating_base_c − outdoor_temperature_c) × days`; CDD = `max(0, outdoor_temperature_c − cooling_base_c) × days`. Значения по умолчанию при автономном вызове `build_features` — `18` и `22 °C` (в продуктовом конвейере `ml/integration_pipeline.py` и `analytics_engine.py` передаётся единая нормативная база отопления ОПС `heating_base_c=20.0 °C`). Гкал переводится в кВт·ч множителем `1162.22`; деление на нулевой HDD не выполняется. Электричество не преобразуется в полезное тепло. Температура нескольких счётчиков берётся только если все доступные значения совпадают.

Лаги относятся ровно к календарным месяцам T−1, T−3 и T−12. Среднее, медиана и MAD окон используют только периоды до T, а не текущий месяц; минимум три доступных значения в окне, настраивается `min_history` от 1 до 3. Пропуски не сдвигают месяцы и не заполняются. Для `robust_z` используется медиана и MAD последних шести календарных месяцев: `(current − median)/(1.4826 × MAD)`; при нулевом MAD — `None` и `zero_mad=True`. Храним и знаковое, и абсолютное отклонение. Нет порога классификации.

Peer-группа индексируется по тому же месяцу и ресурсу, региону, диапазону площади (границы 50/100/200/500/1000 м²), типу отделения, 12-часовому диапазону недельного расписания и источнику отопления. Отсутствующий тип/график/источник образует отдельную группу с отсутствующим значением; регион и положительная площадь обязательны. Текущий объект исключён; по умолчанию нужно не менее двух других отделений. Медиана и MAD считаются по расходу на площадь. Это пакетное сравнение закрытого месяца: в онлайн-режиме результат меняется, когда поступают данные соседей за тот же месяц. Будущие месяцы не используются; ни эталоны, ни предсказания не фильтруют соседей. Расчёт медианы и MAD использует отсортированные группы и бисекцию, не формируя матрицу всех пар.

Каждое поле `features` принимает число/boolean или `None`. `missing_reasons` содержит причины только отсутствующих значений: `not_applicable`, `missing_input`, `unreliable_input`, `incomplete_meters`, `unverified_meter_completeness`, `unverified_tariff_or_missing_cost`, `zero_denominator`, `zero_variability`, `insufficient_history`, `insufficient_peers_or_missing_inputs` и другие уточняющие состояния. Фактическое нулевое потребление остаётся нулём; бесконечные результаты вычислений заменяются на `None` с причиной `non_finite_result`.

## Реестр признаков

Все поля реестра имеют правило отсутствующих значений: `None` и причина в `missing_reasons`; `resources` — применимость, остальные коды неприменимы. `backend` означает доступность в сокращённом контракте, не гарантию полноты и качества. `snapshot` отмечает риск использования текущего паспорта как прошлой истории; `snapshot_or_same_month_peers` — также зависимость от состава сверстников текущего месяца; `tariff` — связь стоимости с региональным тарифом. `default_model_input=False` у стоимости и стоимостных интенсивностей: они оставлены для экономического анализа, а не автоматически предлагаются детектору расхода.

| Имя | Группа | Единица | Ресурсы | Входы | Расчёт | Backend | Риск | Вход модели |
|---|---|---|---|---|---|---|---|---|
| consumption | base | единица ресурса | electricity, heat, cold_water, hot_water, gas | полный набор показаний счётчиков | Сумма полных достоверных показаний ресурса за месяц. | partial | none_known | True |
| cost_rub | base | руб. | electricity, heat, cold_water, hot_water, gas | полные показания, тарифы и параметры ночной доли | Сумма стоимостей только при проверяемом действующем тарифе. | unavailable | tariff | False |
| calendar_days | base | дни | electricity, heat, cold_water, hot_water, gas | period | Календарная или паспортная характеристика наблюдения. | available_if_present | none_known | True |
| meter_count | base | шт. | electricity, heat, cold_water, hot_water, gas | реестр счётчиков, даты установки | Число ожидаемых счётчиков в полном реестре. | unavailable | none_known | True |
| area_m2 | base | м² | electricity, heat, cold_water, hot_water, gas | office.area_sqm | Паспортная площадь, не историческая реконструкция. | available_if_present | snapshot | True |
| staff_count | base | чел. | electricity, heat, cold_water, hot_water, gas | office.staff_count | Паспортный штат на момент выгрузки. | available_if_present | snapshot | True |
| visitor_count | base | посещений/мес. | electricity, heat, cold_water, hot_water, gas | reading.monthly_visitors либо office.monthly_visitors | Месячная оценка показания, иначе паспортная оценка; не подтверждение фактического потока. | available_if_present | snapshot | True |
| operating_hours | base | ч/мес. | electricity, heat, cold_water, hot_water, gas | office.work_hours_per_week, period | Паспортные часы в неделю × календарные дни / 7. | available_if_present | snapshot | True |
| working_days | base | дней/мес. | electricity, heat, cold_water, hot_water, gas | office.workdays_per_week, period | Паспортные рабочие дни в неделю × календарные дни / 7, только при наличии поля. | unavailable | snapshot | True |
| installed_power_kw | base | кВт | electricity, heat, cold_water, hot_water, gas | equipment.quantity, equipment.power_kw | Сумма количества × паспортной мощности, кВт. | unavailable | snapshot | True |
| consumption_per_m2 | intensity | ед. ресурса/м² | electricity, heat, cold_water, hot_water, gas | consumption, area_m2 | Расход / соответствующий положительный знаменатель. | partial | none_known | True |
| consumption_per_staff | intensity | ед. ресурса/чел. | electricity, heat, cold_water, hot_water, gas | consumption, staff_count | Расход / соответствующий положительный знаменатель. | partial | none_known | True |
| consumption_per_visitor | intensity | ед. ресурса/посещение | electricity, heat, cold_water, hot_water, gas | consumption, visitor_count | Расход / соответствующий положительный знаменатель. | partial | none_known | True |
| consumption_per_calendar_day | intensity | ед. ресурса/день | electricity, heat, cold_water, hot_water, gas | consumption, calendar_days | Расход / соответствующий положительный знаменатель. | partial | none_known | True |
| consumption_per_working_day | intensity | ед. ресурса/рабочий день | electricity, heat, cold_water, hot_water, gas | consumption, working_days | Расход / соответствующий положительный знаменатель. | unavailable | none_known | True |
| consumption_per_operating_hour | intensity | ед. ресурса/час | electricity, heat, cold_water, hot_water, gas | consumption, operating_hours | Расход / соответствующий положительный знаменатель. | partial | none_known | True |
| cost_per_m2 | intensity | руб./м² | electricity, heat, cold_water, hot_water, gas | cost_rub, area_m2 | Стоимость / соответствующий положительный знаменатель. | unavailable | tariff | False |
| cost_per_visitor | intensity | руб./посещение | electricity, heat, cold_water, hot_water, gas | cost_rub, visitor_count | Стоимость / соответствующий положительный знаменатель. | unavailable | tariff | False |
| equipment_nominal_kwh | electricity | кВт·ч | electricity | equipment.quantity, equipment.power_kw, equipment.avg_hours_per_day, calendar_days | Сумма количества × кВт × средние часы в сутки × календарные дни; паспортная оценка. | unavailable | snapshot | True |
| average_power_kw | electricity | кВт | electricity | consumption, calendar_days | Электроэнергия / (24 × календарные дни). | partial | none_known | True |
| consumption_per_installed_kw | electricity | кВт·ч/кВт | electricity | consumption, installed_power_kw | Электроэнергия / установленная мощность. | unavailable | none_known | True |
| consumption_to_nominal | electricity | доля | electricity | consumption, equipment_nominal_kwh | Электроэнергия / паспортная оценка. | unavailable | none_known | True |
| outdoor_temperature_c | climate | °C | electricity, heat, cold_water, hot_water, gas | reading.outdoor_temp_c | Совпадающая измеренная температура показаний, иначе отсутствует. | partial | none_known | True |
| heating_degree_days | climate | °C·дни | electricity, heat, cold_water, hot_water, gas | outdoor_temperature_c, calendar_days, heating_base_c | max(0, heating_base − температура) × дни. | partial | none_known | True |
| cooling_degree_days | climate | °C·дни | electricity, heat, cold_water, hot_water, gas | outdoor_temperature_c, calendar_days, cooling_base_c | max(0, температура − cooling_base) × дни. | partial | none_known | True |
| heat_kwh_per_m2 | climate | кВт·ч/м² | heat | consumption, area_m2 | Тепло в Гкал × 1162.22 / м². | partial | none_known | True |
| heat_kwh_per_hdd | climate | кВт·ч/(°C·день) | heat | consumption, heating_degree_days | Тепло в Гкал × 1162.22 / HDD. | partial | none_known | True |
| heat_kwh_per_m2_hdd | climate | кВт·ч/(м²·°C·день) | heat | consumption, area_m2, heating_degree_days | Тепло в Гкал × 1162.22 / (м² × HDD). | partial | none_known | True |
| water_liters_per_staff | water | л/чел. | cold_water, hot_water | consumption, staff_count | Вода в м³ × 1000 / соответствующий положительный знаменатель. | partial | none_known | True |
| water_liters_per_visitor | water | л/посещение | cold_water, hot_water | consumption, visitor_count | Вода в м³ × 1000 / соответствующий положительный знаменатель. | partial | none_known | True |
| water_liters_per_staff_workday | water | л/(чел.·день) | cold_water, hot_water | consumption, staff_count, working_days | Вода в м³ × 1000 / соответствующий положительный знаменатель. | unavailable | none_known | True |
| water_m3_per_m2 | water | м³/м² | cold_water, hot_water | consumption, area_m2 | Календарная или паспортная характеристика наблюдения. | partial | none_known | True |
| hot_water_fraction | water | доля | hot_water | полные показания ХВС и ГВС за один месяц | ГВС / (ХВС + ГВС), только оба полных показания. | partial | none_known | True |
| month | calendar | месяц | electricity, heat, cold_water, hot_water, gas | period | Календарная или паспортная характеристика наблюдения. | available_if_present | none_known | True |
| month_sin | calendar | безразмерная | electricity, heat, cold_water, hot_water, gas | period | sin(2π(month−1)/12). | available_if_present | none_known | True |
| month_cos | calendar | безразмерная | electricity, heat, cold_water, hot_water, gas | period | cos(2π(month−1)/12). | available_if_present | none_known | True |
| lag_1 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Значение ровно за указанное число календарных месяцев до текущего. | partial | none_known | True |
| lag_3 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Значение ровно за указанное число календарных месяцев до текущего. | partial | none_known | True |
| lag_12 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Значение ровно за указанное число календарных месяцев до текущего. | partial | none_known | True |
| change_1 | history | доля | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | (текущее − календарный лаг) / ненулевой лаг. | partial | none_known | True |
| change_12 | history | доля | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | (текущее − календарный лаг) / ненулевой лаг. | partial | none_known | True |
| rolling_mean_3 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Статистика предыдущих календарных месяцев окна; минимум 3 доступных значения. | partial | none_known | True |
| rolling_median_3 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Статистика предыдущих календарных месяцев окна; минимум 3 доступных значения. | partial | none_known | True |
| rolling_median_6 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Статистика предыдущих календарных месяцев окна; минимум 3 доступных значения. | partial | none_known | True |
| rolling_median_12 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Статистика предыдущих календарных месяцев окна; минимум 3 доступных значения. | partial | none_known | True |
| rolling_mad_6 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Статистика предыдущих календарных месяцев окна; минимум 3 доступных значения. | partial | none_known | True |
| rolling_mad_12 | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Статистика предыдущих календарных месяцев окна; минимум 3 доступных значения. | partial | none_known | True |
| history_count | history | мес. | electricity, heat, cold_water, hot_water, gas | предыдущие полные наблюдения ряда | Число доступных полных предыдущих месяцев ряда. | partial | none_known | True |
| historical_median_deviation | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Отклонение от медианы предшествующих 6 месяцев; минимум 3 значения. | partial | none_known | True |
| historical_absolute_deviation | history | единица ресурса | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Отклонение от медианы предшествующих 6 месяцев; минимум 3 значения. | partial | none_known | True |
| historical_median_relative_deviation | history | доля | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Отклонение от медианы предшествующих 6 месяцев; минимум 3 значения. | partial | none_known | True |
| robust_z | history | безразмерная | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | (расход − прошлая медиана 6 месяцев) / (1.4826 × MAD), при MAD > 0. | partial | none_known | True |
| zero_mad | history | флаг | electricity, heat, cold_water, hot_water, gas | текущий расход и предшествующие наблюдения полного ряда до месяца | Исторический MAD за 6 месяцев равен нулю. | partial | none_known | True |
| peer_count | peer | отделений | electricity, heat, cold_water, hot_water, gas | отделения сети по месяцу, региону, площади, типу, расписанию и отоплению | Количество сопоставимых отделений за тот же закрытый месяц, без текущего. | partial | snapshot_or_same_month_peers | True |
| peer_median_per_m2 | peer | ед. ресурса/м² | electricity, heat, cold_water, hot_water, gas | peer_count, consumption_per_m2 других отделений | Медиана расхода/м² других сопоставимых отделений. | partial | snapshot_or_same_month_peers | True |
| peer_mad_per_m2 | peer | ед. ресурса/м² | electricity, heat, cold_water, hot_water, gas | peer_count, consumption_per_m2 других отделений | Медианное абсолютное отклонение расхода/м² других отделений. | partial | snapshot_or_same_month_peers | True |
| peer_deviation_per_m2 | peer | ед. ресурса/м² | electricity, heat, cold_water, hot_water, gas | consumption_per_m2, peer_median_per_m2 | Расход/м² минус медиана других отделений. | partial | snapshot_or_same_month_peers | True |
| peer_absolute_deviation_per_m2 | peer | ед. ресурса/м² | electricity, heat, cold_water, hot_water, gas | peer_deviation_per_m2 | Календарная или паспортная характеристика наблюдения. | partial | snapshot_or_same_month_peers | True |
| peer_relative_deviation | peer | доля | electricity, heat, cold_water, hot_water, gas | peer_deviation_per_m2, peer_median_per_m2 | Отклонение / ненулевая медиана других отделений. | partial | snapshot_or_same_month_peers | True |

## Диагностика и дальнейшая оценка

```python
from ml.feature_engineering import build_features
result = build_features(dataset, config={'heating_base_c': 18, 'cooling_base_c': 22})
```

```sh
python -B -m ml.feature_diagnostics --output ml/FEATURE_DIAGNOSTICS.json
python -B -m ml.feature_diagnostics --include-1000
```

Диагностика создаёт наборы в памяти, без сохранения полного датасета. Полный компактный статистический аудит сохраняется только при явном `--output`: по применимым ресурсам число доступных и отсутствующих значений, min/max/медиана/P5/P95/уникальные значения; постоянные, почти постоянные и полностью отсутствующие признаки, совпадения и сильные корреляции. Совпадения и корреляции оцениваются на детерминированной подвыборке до 512 строк на ресурс, а не на эталонных метках. Указание совпадения на подвыборке не доказывает идентичность на всём наборе. Не удаляйте признаки автоматически из-за корреляции.

Для следующего статистического этапа предлагаются расход на площадь и день, температура/HDD для применимых ресурсов, точные лаги, медианы и MAD, отклонения и peer-метрики при достаточной истории и группе. Для Isolation Forest — отдельные проверенные подмножества по ресурсу: абсолютный и удельный расход, календарные и климатические признаки, лаги и устойчивые исторические характеристики, когда есть история. Стоимость, текущее состояние реестров и сильно коррелирующие преобразования следует рассматривать отдельно. Преобразование пропусков, масштабирование и выбор признаков выполняются только внутри обучающей части соответствующего разбиения; здесь они не обучаются.

Будущая оценка должна включать временное разбиение, удержание целых отделений, независимые seed симуляции и отдельный анализ редких сценариев. Строки одного отделения и события зависимы; случайное разбиение отдельных строк не является достаточным единственным протоколом. Число сохранённых положительных эталонных ключей — охват подготовки, а не метрика детектора.

В `backend/app/services/analytics_engine.py` поддерживаются оба контура: облегчённый вызов `run_anomaly_detection` для оперативной витрины аномалий и полный срез БД для `GET /api/v1/analytics/ml-diagnostics` (`meters` с `installed_at`, `office_equipment`, двухзонные `tariffs` с `valid_from` и полные `meter_readings`), передаваемый в `ml.integration_pipeline.analyze_dataset` с `heating_base_c=20.0`.
