# Правила модулей `ml/` и `data/`

- Все модули в `ml/` и `data/` реализуются как изолированные Python-файлы на стандартных структурах `dict` / `list` без зависимости от `FastAPI` или `SQLAlchemy` (контракты в `../docs/ml-spec.md` и `INTEGRATION_CONTRACT.md`).
- **Критическое методологическое требование:** статистический детектор (`ml/statistical_detector.py`), ресурсный `IsolationForest` (`ml/isolation_forest_detector.py`) и физико-когортный бенчмарк (`ml/passport_benchmark.py`) **не используют скрытую разметку и коэффициенты генератора синтетики** (`truth`, `anomaly_case`). Оценка строится исключительно по наблюдаемым признакам паспорта, погодной нормализации ГСОП (единая база `20 °C`) и каузальной истории показаний.
- Не передавать файлы `.env` и секреты во внешние контексты.

## Реализованный контур `ml/` и `data/`

- [x] Параметрический генератор синтетической сети ОПС (`data/generate_seed.py`), физическая теплотехническая модель (`data/consumption_model.py`), контролируемая инъекция аномалий `A01–A09` (`data/anomaly_injection.py`), стресс-порча качества `Q01–Q12` (`data/quality_corruption.py`) и генератор образцов квитанций для OCR (`data/generate_receipt_images.py` → `data/sample_receipts/`).
- [x] Контроль качества данных (`ml/data_quality.py`), каузальный расчёт признаков без утечки из будущего (`ml/feature_engineering.py`), 4-канальный робастный статистический детектор (`ml/statistical_detector.py`) и ресурсный `Isolation Forest` (`ml/isolation_forest_detector.py`).
- [x] Сценарная и многоресурсная экономика (`ml/economic_data.py`, `ml/resource_savings.py`, `ml/multi_resource_economics.py`), матрица применимости и каталог инженерных рекомендаций `R01–R12` (`ml/measure_applicability.py`, `ml/recommendation_engine.py`), симулятор «Что если» (`ml/what_if_simulator.py`).
- [x] Единый read-only конвейер (`ml/integration_pipeline.py`) и профили представлений `summary` / `office` (`ml/result_views.py`), локальный кириллический `RapidOCR` (`ml/receipt_ocr.py`) и пакет из **`184` модульных автотестов** (`python -m unittest discover -s ml/tests`).
