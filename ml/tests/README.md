# Модульные и регрессионные тесты `ml/` и `data/`

Пакет `ml/tests/` содержит **22 тестовых модуля (`184` теста)** на базе стандартного `unittest`, проверяющих все изолированные слои генерации данных, аналитики, ML-детекции, экономики и локального OCR без обращения к сети и СУБД.

## Запуск тестов

Из корня репозитория (локально):

```bash
python -B -m unittest discover -s ml/tests -p "test_*.py" -v
```

Внутри Docker-образа бэкенда (с предустановленными `numpy`, `scikit-learn`, `Pillow`, `rapidocr-onnxruntime` и кириллической моделью `eslav_PP-OCRv5_rec_mobile.onnx`):

```bash
docker run --rm -w /app postcode-backend python -B -m unittest discover -s ml/tests -p "test_*.py"
```

## Покрываемые подсистемы

- **Генерация и эталонные снэпшоты (`data/`):** `test_seed_generator.py`, `test_parametric_seed.py`, `test_consumption_model.py`, `test_anomaly_injection.py` — проверка детерминизма `seed=42`, контрольных отпечатков `SHA-256` базового набора `30×12`, физической модели теплового баланса и инъекции событий `A01–A09` без утечки меток в рабочие данные.
- **Качество данных и признаки (`ml/`):** `test_data_quality.py`, `test_feature_engineering.py` — проверка всех кодов карантина/предупреждений, стресс-порчи `Q01–Q12`, дедупликации и строгой каузальности скользящих окон без заглядывания в будущее.
- **Детекторы и протокол валидации:** `test_passport_benchmark.py`, `test_statistical_detector.py`, `test_isolation_forest_detector.py`, `test_evaluation.py`, `test_stabilization.py` — проверка когортного скоринга, 4-канального робастного детектора, ресурсного `Isolation Forest` (`raw` и `directional`), сериализации доверенного bundle и калибровки порогов (включая проверку graceful-fallback при принудительно отключённых ML-зависимостях).
- **Экономика и рекомендации `R01–R12`:** `test_economic_data.py`, `test_resource_savings.py`, `test_multi_resource_economics.py`, `test_measure_applicability.py`, `test_recommendation_engine.py`, `test_what_if_simulator.py`.
- **Единый конвейер, профили выдачи и OCR:** `test_integration_readiness.py`, `test_integration_pipeline.py`, `test_result_views.py`, `test_receipt_ocr.py`, `test_known_defects.py`.

## Особенности отдельных проверок

1. **Два документированных `expectedFailure` (`test_known_defects.py`):** фиксируют известные архитектурные границы старого сокращённого контракта `passport_benchmark` / `what_if_simulator` при полностью отсутствующих данных, которые в новом конвейере `ml/integration_pipeline.py` обрабатываются через явные `nullable`-поля и статус `insufficient_data`.
2. **Тестирование OCR (`test_receipt_ocr.py` + `backend/tests/test_smoke.py`):** модульные тесты в `ml/tests/test_receipt_ocr.py` изолированно проверяют сигнатуры форматов, парсер кириллических подписей, отклонение неоднозначных чисел и честный возврат `recognized=False` (`reading_value=0.0`, `total_cost_rub=None`) при отсутствии движка или пустом кадре, а сквозные тесты `pytest` в `backend/tests/` проверяют реальное распознавание изображений движком `RapidOCR` (`eslav_PP-OCRv5_rec_mobile.onnx`) на образцах из `data/sample_receipts/`.
