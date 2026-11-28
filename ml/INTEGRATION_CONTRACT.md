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

## Профили и эксплуатация

```python
from ml.integration_pipeline import analyze_dataset
from ml.result_views import build_result_view

result = analyze_dataset(dataset, isolation_forest_bundle=bundle,
                         config={"isolation_forest": {"mode": "directional"}})
summary = build_result_view(result, profile="summary")
office = build_result_view(result, profile="office", office_id=42)
full = build_result_view(result, profile="full")
```

Режим IF по умолчанию `raw`; допускается `directional`. В обоих режимах используются пороги bundle, без переобучения и без интерпретации score как вероятности. `summary` группирует статусы и считает доступные оценки, не суммируя потенциально пересекающуюся экономию. `office` содержит только связанные с указанным идентификатором записи; `unknown_or_unavailable` означает отсутствие подтверждения в результате, а не доказательство отсутствия отделения: pipeline не экспортирует полный реестр офисов. Профиль не выполняет авторизацию; backend обязан отдельно проверять права доступа. `full` выдаёт копию полного результата и предназначен для контролируемой диагностики, а не каждого frontend-запроса. Недоступные показатели остаются null, причины и предупреждения сохраняются.

Измерения синтетических данных в `INTEGRATION_DIAGNOSTICS.md` и подробные повторы в JSON: например, Physical 100×24, без IF — медиана около 1,115 с и полный JSON 10 608 657 байт, summary 3282 байта, office 122 044 байта. Это измерения конкретной машины, не SLA и не подтверждение производительности 30 000 объектов. Результат стоит рассчитывать периодически или по изменению входных данных и кешировать на backend с явной версией данных/модели и статусами; в данном патче задачи и кеш не реализованы. Измеренные размеры относятся к конкретному первому отделению и `json.dumps(ensure_ascii=False)`, а не ко всем офисам.

### Подготовка доверенного bundle

Зафиксированное диагностическое окружение: Windows, Python 3.12.10, NumPy 2.5.5, scikit-learn 1.9.1. Обучение выполнялось на physical seed 777, 30 отделений × 24 месяца до 2024-11; inference — на отдельно сгенерированном physical seed 42, 100 × 24 месяца до 2026-11. ID отделений могут совпадать; это синтетическая проверка исполнения, не внешняя проверка качества. Использовалась конфигурация `fit_isolation_forest` по умолчанию: 150 деревьев, max_samples=512, contamination=auto, random_state=42, n_jobs=1, min_train_samples=100. Для ресурсов с недостаточной историей модель не создаётся.

```python
from data.generate_seed import generate_dataset
from ml.data_quality import validate_dataset
from ml.feature_engineering import build_features
from ml.isolation_forest_detector import fit_isolation_forest, save_model_bundle, load_model_bundle
from ml.integration_pipeline import analyze_dataset

train = generate_dataset(777, office_count=30, months=24,
                         end_period="2024-11", consumption_model="physical")
quality = validate_dataset(train, config={"deduplicate_identical": True})
features = build_features(train, quality_report=quality)
bundle = fit_isolation_forest(features)
save_model_bundle(bundle, "trusted_model.pkl")  # новый файл вне Git
# Один раз при старте backend, только из доверенного хранилища:
bundle = load_model_bundle("trusted_model.pkl")
result = analyze_dataset(dataset, isolation_forest_bundle=bundle)
```

Измеренные подготовка признаков и обучение заняли около 0,342 с и 0,443 с; сериализованный bundle — 12 146 407 байт. Пиковый working set процесса полного сценария — 278 978 560 байт, включая обучение и оба inference, а не только память модели. Требования растут с набором; используйте результаты нагрузочных испытаний конкретной инфраструктуры. Загрузчик проверяет точное совпадение версии scikit-learn; зависимости и Python следует фиксировать и проверять при развёртывании. Pickle может исполнить произвольный код: никогда не загружайте недоверенные или неподписанные артефакты; ограничьте запись в хранилище и проверяйте происхождение. Бинарная модель в репозиторий не добавлена.
