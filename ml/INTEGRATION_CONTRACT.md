# Контракт ML pipeline

`analyze_dataset(dataset, *, config=None, isolation_forest_bundle=None)` — точка входа в `ml.integration_pipeline`. Ошибочная структура входа или config вызывает `TypeError` / `ValueError`; исключения модулей отражаются отдельным статусом без traceback и текста исключения.

```python
from ml.integration_pipeline import analyze_dataset
result = analyze_dataset(dataset)
# Необязательные пользовательские сценарии R01/R02:
result = analyze_dataset(dataset, config={"recommendations": {"scenarios": {}}})
```

Вход — словарь коллекций `regions`, `resource_types`, `post_offices`, `office_equipment`, `meters`, `meter_readings`, `tariffs` и необязательных `periods`. Отсутствующие разделы проверяются как недоступные Data Quality; переданные разделы должны быть списками или null. Для полезного расчёта нужны связанные паспорта, счётчики и история показаний. Офис: `id`, `region_id`, площадь, тип, штат и часы при наличии; оборудование: `id`, `office_id`, категория, количество, мощность, часы; счётчик: `id`, `office_id`, `resource_code` / `resource_type_id`; показание: `id`, `meter_id`, `office_id`, ресурс, `period` YYYY-MM, `consumption`, `reading_value` и `unit`. Не заменяйте отсутствующие значения нулём. `meter_id` обязателен для надёжного разделения нескольких счётчиков и полноты месяца. Доступные температурные поля: `outdoor_temp_c`, `indoor_temp_c`, `supply_temp_c`, `return_temp_c`. Единицы Data Quality: электричество кВт·ч, тепло Гкал, вода и газ м³. Структура и правила полей приведены в `DATA_QUALITY.md` и `FEATURE_ENGINEERING.md`.

Передавайте всю историю тарифов: `id`, `region_id`, `resource_code`, `price_per_unit_rub`, `night_price_rub` при наличии, `valid_from` и необязательный `valid_to`. Текущий backend `Tariff` не содержит `valid_to`; его нельзя выдумывать. Историческая стоимость оценивается только при доступном тарифе на каждый полный месяц и, для двухзонной цены, известной ночной доле.

Выход содержит `schema_version`, `status`, `data_quality`, `feature_summary`, `office_ratings`, `twin_benchmarks` (словарь), `network_summary`, `statistical_predictions`, `isolation_forest_predictions`, `recommendations`, `economic_summary.baselines`, `module_status`, `warnings`, `limitations`. Недоступная сводка равна null, списки отсутствующих результатов пусты; причины находятся в `module_status`. Статусы: `ok`, `partial`, `unavailable`, `insufficient_data`, `error`, `skipped`. Общий статус `partial` при недоступном строгом benchmark; пустой вход даёт `insufficient_data`. Предсказания — кандидаты для проверки, не подтверждённые аварии, IF score не вероятность. Сценарные эффекты не суммируются и применимость не подтверждена.

Bundle передаётся как объект, заранее полученный обучением вне вызова или загруженный `load_model_bundle` только из доверенного источника (pickle исполняет код). Формат 1 и точная версия scikit-learn проверяются; inference использует `mode=raw` и пороги bundle, обучение не вызывается. При отсутствии bundle IF имеет `unavailable`. Для него нужны numpy и scikit-learn из `ml/requirements.txt`; другие стадии используют существующие зависимости модулей. Передача несовместимого bundle даёт `error` этого модуля. Оценку качества см. `EVALUATION_REPORT.md`.

Строгий `passport_benchmark.analyze_network` сейчас всегда возвращает unavailable; переключения на legacy нет. Рейтинг и сравнения близнецов не сформированы даже для полного входа.

Для backend необходимо отдельно: в `backend/app/services/analytics_engine.py:run_anomaly_detection` собрать dataset, передать `meter_id`, все тарифы и nullable-значения, вызвать pipeline и не сохранять predictions как подтверждённые аварии; в `backend/app/models.py:MeterReading` и соответствующих схемах определить представление отсутствующих значений, которые сегодня имеют non-null/default; в `backend/app/schemas.py` добавить согласованный контракт статусов и nullable-экономики; в `backend/app/services/analytics_engine.py:run_what_if_simulation` согласовать сценарные значения и не заменять неизвестную окупаемость нулём. Docker должен устанавливать необходимые ML-зависимости до подключения IF. Backend в этом патче не изменён.
