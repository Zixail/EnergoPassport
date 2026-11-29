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

Строгий режим `passport_benchmark.analyze_network(..., strict_data=True)` внутри конвейера намеренно возвращает `unavailable` (во избежание неявной импутации пропусков), тогда как рабочая доменная витрина рейтингов `0..100` и договоров ТСО рассчитывается штатным режимом `passport_benchmark` с отключённым дублирующим легаси-лесом (`enable_legacy_isolation_forest=False`).

## Интеграция в `backend/` и кеширование по `SHA-256`

В `backend/app/services/analytics_engine.py` реализован промышленный цикл работы с конвейером:
- при старте приложения функция `warmup_ml_pipeline(db)` собирает полный датасет из СУБД (`meters`, `office_equipment`, `tariffs`, `meter_readings` с `nullable`-температурами), обучает ресурсный ансамбль `fit_isolation_forest` в памяти и прогревает результат;
- конвейер вызывается с единой нормативной базой ГСОП `config={"feature_engineering": {"heating_base_c": 20.0}, "isolation_forest": {"mode": "directional"}}`;
- результат `analyze_dataset` кешируется в памяти по полному каноническому дайджесту `SHA-256` сериализованного входного датасета — любое изменение показаний, паспортов, оборудования, счётчиков или тарифов мгновенно инвалидирует кеш;
- предсказания ML не записываются в БД как безусловные аварии, а подаются через `GET /api/v1/analytics/ml-diagnostics` (профили `summary` и `office`) и обогащают карточки открытых аномалий скорами подтверждения.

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

Измерения синтетических данных приведены в [`INTEGRATION_DIAGNOSTICS.md`](INTEGRATION_DIAGNOSTICS.md): например, на наборе `Physical 100×24` без IF медиана составляет ~`1,115 с` (`full` JSON — `10,6 МБ`, `summary` — `3,3 КБ`, `office` — `122 КБ`). Это замеры конкретной машины, а не SLA для 30 000 объектов; в `backend/` поверх конвейера работает `SHA-256` кеш входного датасета и компактные профили `summary` / `office`.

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
