# Готовность ML к интеграции

`analyze_network(offices, equipment_by_office=None, readings=None, tariffs=None, *, enable_legacy_isolation_forest=True, strict_data=False)` сохраняет поведение старых вызовов. При `enable_legacy_isolation_forest=False` legacy IF не создаётся и не обучается; результат дополнен `metadata.legacy_isolation_forest = "disabled"`. Когортные сравнения и рейтинги обычного режима сохраняются. Новый resource-specific IF остаётся отдельным модулем и не вызывается benchmark.

`strict_data=True` сейчас явно возвращает `metadata.status = "unavailable"` и причину без рейтингов, тарифов или аномалий. Это намеренный отказ от всех расчётов benchmark: в нём подстановки отсутствующих показаний, температуры, тарифов и других полей распространяются на взаимозависимые результаты. Даже полный набор данных в этом режиме не рассчитывается; безопасное выделение независимых результатов требует отдельной переработки. Строгий режим сам по себе не различает нулевое и отсутствующее потребление, но и не подменяет ни одно другим. Экономическая годовая база сохраняет это различие.

`prepare_economic_data(dataset, *, quality_report=None, feature_result=None)` принимает ранее рассчитанные результаты. Отчёт Data Quality должен быть рассчитан с `deduplicate_identical=True`. При передаче обоих результатов ни одна из двух стадий не повторяется. Если передан только отчёт, признаки рассчитываются с ним; если не передан отчёт, он рассчитывается. Проверяются структура, количество показаний, индексы и сводка качества признаков. Эти проверки не доказывают идентичность: отчёты не содержат отпечатка исходных данных. Вызывающая сторона обязана передавать результаты от одного и того же dataset, не изменённого после расчёта, с той же конфигурацией и порядком записей.

`generate_recommendations(..., economic_context=None)` при переданном контексте не вызывает `prepare_economic_data`. Контекст должен ссылаться на тот же объект dataset; изменение содержимого этого объекта после подготовки не обнаруживается. Передайте также тот же `feature_result`, чтобы не пересчитывать признаки. Старые вызовы остаются совместимыми.

```python
from ml.data_quality import validate_dataset
from ml.feature_engineering import build_features
from ml.economic_data import prepare_economic_data
from ml.recommendation_engine import generate_recommendations
from ml.passport_benchmark import analyze_network

quality = validate_dataset(dataset, config={"deduplicate_identical": True})
features = build_features(dataset, quality_report=quality)
economics = prepare_economic_data(dataset, quality_report=quality, feature_result=features)
recommendations = generate_recommendations(dataset, feature_result=features,
                                           economic_context=economics)
benchmark = analyze_network(dataset["post_offices"], dataset.get("office_equipment"),
                            dataset.get("meter_readings"), dataset.get("tariffs"),
                            enable_legacy_isolation_forest=False)
strict_result = analyze_network(dataset["post_offices"], strict_data=True)
```

Обычный benchmark продолжает обслуживать доменную витрину рейтингов и ТСО; отключение `enable_legacy_isolation_forest=False` исключает дублирование с новым ресурсным `IsolationForest`. Единый промышленный оркестратор реализован в `ml/integration_pipeline.py` (`analyze_dataset` с поддержкой единой базы ГСОП `heating_base_c=20.0`), профили выдачи `summary` и `office` — в `ml/result_views.py`, а серверный REST-маршрут `GET /api/v1/analytics/ml-diagnostics` интегрирован с предпрогревом при старте и инвалидацией кеша по `SHA-256`.
