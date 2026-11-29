# Техническая документация проекта «Почта.ЭнергоПаспорт»

> **Слот сдачи:** Задача 5 — Техническая документация (MVP / конкурсная и рабочая версия)  
> **Назначение системы:** цифровая паспортизация, энергоменеджмент (261-ФЗ, ГОСТ Р ИСО 50001), когортный бенчмаркинг «близнецов», антифрод-мониторинг и эксплуатационный учёт сети отделений почтовой связи (ОПС).  
> **Источник истины:** фактический код репозитория (`backend/`, `frontend/`, `ml/`, `data/`, `docker-compose.yml`, `.env.example`) и контракт `docs/openapi.yaml` (OpenAPI `3.1.0`).

---

## Содержание

1. [Архитектура системы](#1-архитектура-системы)
2. [Инструкция запуска и конфигурации](#2-инструкция-запуска-и-конфигурации)
3. [Роли, права доступа и контур безопасности](#3-роли-права-доступа-и-контур-безопасности)
4. [Структура синтетических данных и лицензионная чистота](#4-структура-синтетических-данных-и-лицензионная-чистота)
5. [Формулы расчётов и обработки аномалий](#5-формулы-расчётов-и-обработки-аномалий)
6. [Описание REST API, экспорта 1С и ограничений MVP](#6-описание-rest-api-экспорта-1с-и-ограничений-mvp)

---

## 1. Архитектура системы

### 1.1. Технологический стек и контейнерная топология

Платформа построена как модульный монорепозиторий с разделением веб-интерфейса, серверного REST API, СУБД и изолированных Python-модулей аналитики/синтетики.

| Слой | Технологии и версии | Контейнер (`docker-compose.yml`) | Назначение |
|---|---|---|---|
| **База данных** | `PostgreSQL 16` (`postgres:16-alpine`) в Docker; `SQLite` (`sqlite:///./energopassport.db`) для локального запуска и `pytest` | `postcode-db` (порт `5432:5432`, том `pgdata`) | Хранение паспортов ОПС, показаний, аномалий, задач ТО, справочников, пользователей и аудит-лога |
| **Backend API** | `Python 3.12`, `FastAPI >= 0.111.0`, `SQLAlchemy >= 2.0.29`, `Pydantic v2 >= 2.7.0`, `Uvicorn`, `OpenPyXL` | `postcode-backend` (порт `8000:8000`, нерутовый пользователь `appuser`) | REST API `/api/v1/*`, JWT/RBAC, антифрод, rate-limit, аудит-лог, импорт/экспорт 1С, оркестрация ИИ-чата |
| **Аналитика и ML** | Изолированные Python-пакеты `ml/` и `data/` (`numpy`, `scikit-learn`, `Pillow`, `rapidocr-onnxruntime` + кириллическая модель `eslav_PP-OCRv5`) | Внутри `postcode-backend` (`PYTHONPATH=/app:/app/backend`) | Физика теплопритоков, ГСОП (`20 °C`), когорты `k=5`, конвейер `Data Quality` + `Statistical` + `IsolationForest` + `R01..R12` с `SHA-256` кешем, симулятор «Что если», CPU OCR, параметрический сидер |
| **Frontend + Proxy** | `React 18.3`, `TypeScript 5.6`, `Vite 5.4`, `Tailwind CSS 3.4`, `Recharts 2.13`, `Lucide React`, `Nginx Alpine` | `postcode-frontend` (порт `3000:80`) | Одностраничное веб-приложение (6 экранов + панель ИИ-помощника) и reverse proxy к бэкенду |

**Сетевое взаимодействие и Nginx Proxy (`frontend/nginx.conf`):**
- Клиент обращается к `http://localhost:3000`.
- `Nginx` раздаёт статику React SPA (`try_files $uri $uri/ /index.html;`, `gzip on;`) и проксирует все запросы `/api/` на `http://backend:8000/api/`.
- Для загрузки сканов квитанций и таблиц на уровне Nginx задан лимит `client_max_body_size 20M;` (приложение дополнительно ограничивает размер файла значением `MAX_UPLOAD_SIZE_MB = 10` МБ) и таймаут `proxy_read_timeout 120s;` (для ответов ИИ-консультанта и OCR).

```mermaid
flowchart LR
    U["Пользователь / Браузер"] -->|HTTP :3000| NG["postcode-frontend (Nginx + React 18 / Recharts)"]
    NG -->|"/api/* -> http://backend:8000/api/"| API["postcode-backend (FastAPI + RBAC + RateLimit)"]
    API -->|SQLAlchemy 2.0| DB[("postcode-db (PostgreSQL 16 / SQLite)")]
    API -->|"dict/list вызовы"| ML["ml/ (passport_benchmark, what_if_simulator, receipt_ocr)"]
    API -->|"автосидинг при пустой БД"| DATA["data/generate_seed.py"]
    API -->|"HTTPS / HTTP (allowlist РФ и локальные OSS)"| LLM["ИИ-провайдер: local_fallback / Ollama / GigaChat / DeepSeek"]
```

### 1.2. Схема базы данных (`backend/app/models.py`)

В ORM описаны **13 таблиц** (`SQLAlchemy 2.0`).

> **Особенности кросс-СУБД реализации (`PostgreSQL 16` + `SQLite`):**
> 1. Для переносимости между `PostgreSQL 16` и `SQLite` поля `floor_plan_json`, `custom_fields`, `meta_json` и `diff_json` объявлены как универсальный тип `SQLAlchemy JSON`.
> 2. В `meter_readings` хранятся как энергетические величины и доля ночного расхода (`night_share_pct`), так и параметры теплоносителя ТСО (`supply_temp_c`, `return_temp_c`) и флаг `anomaly_detected`.
> 3. В `maintenance_tasks` ведётся метка `created_at` (`DateTime(timezone=True)`) для расчёта времени до закрытия заявки в правиле антифрода **AF-2** (`_ensure_maintenance_created_at_column` в `seed_loader.py` автоматически выполняет миграцию `ALTER TABLE` на существующих БД).
> 4. В `audit_logs` фиксируются **22** типа событий `action`.

| № | Таблица | Назначение и ключевые поля | Связи и примечания |
|---|---|---|---|
| 1 | `regions` | Климатические регионы (`id`, `code` unique, `name`, `climate_zone`, `base_indoor_temp_c=20.0`, `heating_season_days=205`) | 4 региона в демо-сиде |
| 2 | `post_offices` | Цифровой паспорт ОПС (24 поля: `postal_code` unique, `name`, `region_id`, `office_type`, `address`, `lat`, `lon`, `area_sqm`, `ceiling_height_m`, `floors_total`, `floor_num`, `wall_material`, `window_type`, `has_cold_extension`, `heating_source`, `has_weather_automation`, `work_hours_per_week`, `staff_count`, `monthly_visitors`, `responsible_name`, `responsible_phone`, `photo_url`, `floor_plan_json`, `custom_fields`) | `FK -> regions.id`; каскадное удаление оборудования, приборов, показаний, аномалий и задач ТО |
| 3 | `office_equipment` | Инженерное оборудование ОПС (`office_id`, `category`, `name`, `quantity`, `power_kw`, `avg_hours_per_day`, `heat_emission_ratio`, `condition_status`, `custom_fields`) | `FK -> post_offices.id`; используется при расчёте внутренних теплопритоков $Q_{\text{equip}}$ |
| 4 | `resource_types` | Справочник энергоресурсов (`code` unique, `name`, `unit`, `is_custom`) | 5 базовых: `electricity`, `heat`, `cold_water`, `hot_water`, `gas` + No-Code расширение |
| 5 | `tariffs` | Региональные тарифы (`region_id`, `resource_type_id`, `price_per_unit_rub`, `night_price_rub` nullable, `valid_from`) | Дневная и ночная ставка (для ЭЭ) |
| 6 | `meters` | Приборы учёта (`office_id`, `resource_type_id`, `serial_number`, `install_location`, `installed_at`, `next_verification_date`, `is_active`) | При `POST /offices` автосоздаются 3 базовых прибора (`ЭЭ`, `ТЭ`, `ХВ`); при сидировании для `own_gas_boiler` также `ГЗ` |
| 7 | `meter_readings` | Помесячные показания (18 полей: `meter_id`, `office_id`, `resource_type_id`, `period` `YYYY-MM`, `reading_value`, `consumption`, `night_share_pct`, `outdoor_temp_c`, `indoor_temp_c`, `supply_temp_c`, `return_temp_c`, `cost_rub`, `source`, `anomaly_detected`, `created_by`, `created_at`) | Входная схема `MeterReadingCreate` дополнительно принимает флаг `is_meter_replacement` (разрешает сброс/замену счётчика без срабатывания AF-1) |
| 8 | `anomalies` | Выявленные отклонения и ИБ-инциденты (18 полей: `office_id`, `resource_type_id`, `period`, `severity`, `target_department`, `anomaly_code`, `actual_value`, `expected_twin_value`, `overconsumption_pct`, `potential_saving_rub_month`, `potential_saving_rub_year`, `explanation_ru`, `recommended_action_ru`, `est_capex_rub`, `payback_months`, `status`) | Службы: `maintenance`, `security`, `it`, `hr`; статусы: `open`, `in_progress`, `resolved`, `false_positive` |
| 9 | `maintenance_tasks` | График уборок, ТО, поверок и ремонтов (13 полей: `office_id`, `task_type`, `title`, `contractor_name`, `scheduled_date`, `completed_date`, `status`, `cost_rub`, `linked_anomaly_id`, `notes`, `custom_fields`, `created_at`) | `created_at` обязателен для антифрода AF-2 |
| 10 | `dictionaries` | Универсальные No-Code справочники (`dict_group`, `code`, `label`, `meta_json`, `is_system`) | Группы: `office_type`, `wall_material`, `equipment_category`, `work_type` |
| 11 | `custom_field_defs` | Определения пользовательских полей (`entity_type`, `field_key`, `field_label`, `field_type`, `is_required`) | Типы полей: `text`, `number`, `date`, `boolean`; сущности: `post_office`, `equipment`, `maintenance_task`, `resource_type` |
| 12 | `users` | Учётные записи для JWT и ролевой привязки (`username` unique, `full_name`, `role`, `region_id`, `office_id`, `password_hash`) | Хранит хеш `PBKDF2-SHA256` или `"demo-disabled"` при пустом `DEMO_DEFAULT_PASSWORD` |
| 13 | `audit_logs` | Неизменяемый журнал ИБ и изменений (`timestamp`, `user_role`, `username`, `action`, `entity_type`, `entity_id`, `diff_json`, `ip_masked`) | Фиксирует 22 типа действий (см. ниже) |

**Полный перечень 22 фактических значений `AuditLog.action` в коде:**
`seed_initialized`, `demo_stand_reset`, `auth_login_success`, `auth_login_failed`, `office_created`, `office_updated`, `equipment_added`, `reading_created`, `reading_updated`, `readings_batch_import`, `antifraud_reading_tampering`, `anomaly_status_updated`, `maintenance_task_created`, `maintenance_task_updated`, `verification_reminder_created`, `verification_reminder_overdue`, `antifraud_fast_closure`, `tariff_created`, `tariff_changed`, `resource_type_added`, `dictionary_item_added`, `custom_field_added`.

### 1.3. Взаимодействие модулей и маршрутизация ИИ-провайдеров

#### Изоляция аналитики и данных
При старте FastAPI (`backend/app/main.py`) через `lifespan` создаёт таблицы БД и вызывает `seed_if_empty(db)`. Модуль `backend/app/services/analytics_engine.py` является связующим слоем между ORM-моделями БД и изолированными Python-модулями `ml/passport_benchmark.py`, `ml/what_if_simulator.py` и `ml/receipt_ocr.py`, которые оперируют исключительно стандартными структурами `dict` / `list`.

#### Архитектура ИИ-консультанта (`backend/app/services/llm_assistant.py`)

1. **Сборка аналитического JSON-контекста (`build_energy_context`):**
   Перед обращением к модели бэкенд формирует компактный срез данных из БД (без персональных данных `responsible_name` и `responsible_phone`!):
   - Верхний уровень: `scope_region`, `offices_count`, `total_cost_month_rub`, `active_anomalies_count`, `potential_saving_year_rub`, `scaled_30k_saving_year_rub` (с коэффициентом `0.65`), `overdue_tasks_count`, `top_anomalies` (до 6 записей), `saving_measures_rub`.
   - Блок `focus_office` (выбирается по явному `office_id` из запроса либо по 6-значному почтовому индексу `POSTAL_CODE_RE` из текста вопроса):
     - паспорт ОПС (тип, площадь, стены, окна, пристройка, источник тепла, ПЗА, штат, посещаемость, `internal_heat_gain_kw`);
     - ключевые метрики (`efficiency_class`, `specific_kwh_per_sqm`, `specific_gcal_per_sqm_hdd`, `total_cost_month_rub`);
     - `twin_benchmark` (`cohort_description`, `metrics_comparison`, `peers`, `weather_normalized_trend`);
     - `latest_readings`, `anomalies`, `maintenance_tasks` (до 5 задач);
     - `saving_measures_rub` (меры по аномалиям + пакет 5 мер What-If с CAPEX, годовой экономией в ₽, сроком окупаемости и фильтром `fast_payback_under_12m`).

2. **Допустимые провайдеры и маршрутизация (`LLM_PROVIDER`):**
   Неизвестное значение `LLM_PROVIDER` в `config.py` принудительно приводится к `local_fallback`.

   | Значение `LLM_PROVIDER` | Механизм выполнения | Возвращаемый `provider` в ответе | Поведение при ошибке / отсутствии ключа |
   |---|---|---|---|
   | `local_fallback` | Детерминированный аналитический генератор `generate_local_analytics_reply` | `local_analytics_fallback` | Штатная работа без внешних запросов |
   | `ollama` | Локальный HTTP `POST {OLLAMA_BASE_URL}/api/chat` (по умолчанию `qwen2.5:7b`) | `ollama/{OLLAMA_MODEL}` | Перехват исключения и бесшовный fallback на `local_analytics_fallback` (HTTP `200`, без `500`) |
   | `gigachat` | OAuth2 токен (`GIGACHAT_OAUTH_URL`) + `POST {GIGACHAT_API_URL}` | `gigachat/{GIGACHAT_MODEL}` | При пустом `GIGACHAT_AUTH_KEY` или сбое сети — `local_analytics_fallback` |
   | `deepseek` / `openai_compatible` | `POST {OPENAI_COMPAT_BASE_URL}/chat/completions` (для разрешённых РФ/локальных endpoint, напр. DeepSeek / Qwen) | `{provider}/{OPENAI_COMPAT_MODEL}` | При пустом `OPENAI_COMPAT_API_KEY` или сбое — `local_analytics_fallback` |

3. **Thread-safe кэширование OAuth-токена GigaChat (`_GigaChatTokenCache`):**
   - Кэш защищён `threading.Lock()`.
   - Токен обновляется досрочно за **60 секунд** до истечения (`expires_at - 60.0`) при наличии `expires_at` из ответа OAuth.
   - При получении `HTTP 401` от GigaChat API кэш немедленно сбрасывается (`invalidate`) и выполняется однократная повторная попытка с новым токеном; при повторной ошибке включается `local_analytics_fallback`.

4. **Блокировка запрещённых зарубежных облачных хостов (`_validate_provider_url`):**
   - Проверяются URL всех внешних провайдеров (`OLLAMA_BASE_URL`, `GIGACHAT_OAUTH_URL`, `GIGACHAT_API_URL`, `OPENAI_COMPAT_BASE_URL`).
   - Разрешены только схемы `http` / `https` без управляющих символов и пробелов.
   - Жёстко блокируются точные домены `FORBIDDEN_LLM_HOSTS` (`api.openai.com`, `openai.com`, `api.anthropic.com`, `anthropic.com`, `generativelanguage.googleapis.com`, `aiplatform.googleapis.com`, `googleapis.com`, `cohere.com`, `api.cohere.com`, `cohere.ai`, `api.mistral.ai`, `mistral.ai`, `api.groq.com`, `groq.com`) и суффиксы `FORBIDDEN_LLM_DOMAIN_SUFFIXES` (`.openai.com`, `.anthropic.com`, `.googleapis.com`, `.openai.azure.com`, `.cohere.com`, `.cohere.ai`, `.mistral.ai`, `.groq.com`). При попытке обращения запрос не уходит вовне, а сервис безопасно возвращает `local_analytics_fallback`.

---

## 2. Инструкция запуска и конфигурации

### 2.1. Запуск через Docker Compose (одной командой)

**Предусловия:** установлен Docker Engine и Docker Compose v2; порт-конфликты на `3000`, `8000`, `5432` отсутствуют.

```bash
cp .env.example .env
docker compose up --build
```

**Проверка после старта:**
- Веб-интерфейс (Nginx + React): `http://localhost:3000`
- Интерактивная спецификация Swagger UI: `http://localhost:8000/docs`
- Healthcheck API: `http://localhost:8000/api/v1/health` (ожидаемый ответ `200 OK`: `{"status": "ok", "db": "connected", "llm_provider": "local_fallback", "demo_mode": true}`)
- PostgreSQL 16 (изнутри сети или с хоста): `localhost:5432`, БД `energopassport`, пользователь `postcode`.

При первом старте `postcode-backend` ждёт прохождения `healthcheck` контейнера `postcode-db` (`pg_isready`, интервал 5 с, 10 попыток), автоматически создаёт все 13 таблиц и заполняет БД синтетическим набором данных.

### 2.2. Полная таблица переменных окружения

Источники: `.env.example`, `docker-compose.yml`, `backend/app/config.py`.

| Переменная | Значение в `.env.example` / `docker-compose.yml` | Значение по умолчанию в `config.py` | Назначение и поведение |
|---|---|---|---|
| `POSTGRES_USER` | `postcode` | — (используется контейнером `db`) | Пользователь PostgreSQL 16 |
| `POSTGRES_PASSWORD` | `postcode_dev_password` | — (используется контейнером `db`) | Пароль PostgreSQL 16 (в `.env` для продакшена заменить) |
| `POSTGRES_DB` | `energopassport` | — (используется контейнером `db`) | Имя базы данных PostgreSQL 16 |
| `DATABASE_URL` | `postgresql+psycopg://postcode:postcode_dev_password@db:5432/energopassport` | `sqlite:///./energopassport.db` | Строка подключения SQLAlchemy; пустая строка автоматически переключает на SQLite |
| `APP_ENV` | `development` | `development` | Среда выполнения приложения |
| `DEMO_MODE` | `true` | `True` | `true`: разрешён `X-Demo-Role` и дефолт `admin` (при приоритете JWT); `false`: строго Bearer JWT |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000` | `http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000,http://127.0.0.1:5173` | Разрешённые origin для CORS (через запятую) |
| `LLM_PROVIDER` | `local_fallback` | `local_fallback` | Активный ИИ-провайдер (`local_fallback`, `ollama`, `gigachat`, `deepseek`, `openai_compatible`) |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | `http://host.docker.internal:11434` | URL локального сервера Ollama |
| `OLLAMA_MODEL` | `qwen2.5:7b` | `qwen2.5:7b` | Имя open-source модели в Ollama |
| `GIGACHAT_AUTH_KEY` | *(пусто)* | `""` | Base64 Authorization key для OAuth GigaChat |
| `GIGACHAT_SCOPE` | `GIGACHAT_API_PERS` | `GIGACHAT_API_PERS` | Область доступа GigaChat API |
| `GIGACHAT_MODEL` | *(не задано)* | `GigaChat` | Имя модели GigaChat |
| `GIGACHAT_VERIFY_SSL` | *(не задано)* | `False` | Проверка TLS-сертификата для GigaChat (`False` для локальной совместимости без корневого сертификата Минцифры) |
| `GIGACHAT_OAUTH_URL` | *(не задано)* | `https://ngw.devices.sberbank.ru:9443/api/v2/oauth` | URL получения OAuth-токена GigaChat |
| `GIGACHAT_API_URL` | *(не задано)* | `https://gigachat.devices.sberbank.ru/api/v1/chat/completions` | Endpoint чата GigaChat |
| `OPENAI_COMPAT_BASE_URL` | `https://api.deepseek.com/v1` | `https://api.deepseek.com/v1` | Базовый URL для `deepseek` / разрешённого `openai_compatible` API |
| `OPENAI_COMPAT_API_KEY` | *(пусто)* | `""` | Ключ доступа для `deepseek` / `openai_compatible` |
| `OPENAI_COMPAT_MODEL` | `deepseek-chat` | `deepseek-chat` | Идентификатор модели для `deepseek` / `openai_compatible` |
| `MAX_UPLOAD_SIZE_MB` | *(не задано)* | `10` | Максимальный размер загружаемого файла для `/readings/import` и `/readings/ocr` (МБ) |
| `LLM_TIMEOUT_SECONDS` | *(не задано)* | `20.0` | Таймаут HTTP-запроса к внешнему LLM-провайдеру, с |
| `JWT_SECRET_KEY` | *(пусто)* | `""` | Секрет подписи JWT HS256; если пуст — генерируется эфемерный `secrets.token_urlsafe(32)` на процесс |
| `JWT_ALGORITHM` | `HS256` | `HS256` | Алгоритм подписи JWT (разрешён только `HS256`) |
| `JWT_EXPIRE_MINUTES` | `480` | `480` | Время жизни access-токена в минутах (8 часов) |
| `DEMO_DEFAULT_PASSWORD` | *(пусто)* | `""` | Пароль для 5 демо-пользователей при сидировании; пустое значение отключает парольный вход через `/auth/login` |
| `ANTIFRAUD_CONSUMPTION_DROP_PCT` | `30.0` | `30.0` | Порог AF-1: снижение расхода в том же периоде при правке (`%`) |
| `ANTIFRAUD_MEDIAN_UNDERSTATEMENT_RATIO` | `0.35` | `0.35` | Порог AF-1: доля от исторической медианы при правке/заднем числе (`35%`) |
| `ANTIFRAUD_MIN_REPAIR_MINUTES` | `15` | `15` | Порог AF-2: минимальное время жизни аварийной/ремонтной заявки до закрытия (мин) |
| `RATE_LIMIT_AI_CHAT_REQUESTS` | `20` | `20` | Лимит запросов на `POST /api/v1/ai/chat` в окне |
| `RATE_LIMIT_OCR_REQUESTS` | `10` | `10` | Лимит запросов на `POST /api/v1/readings/ocr` в окне |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | `60` | Размер скользящего окна rate-limit, с |
| `SEED_OFFICE_COUNT` | `60` | `30` | Число синтетических ОПС при первичной загрузке пустой БД (`10..150`) |
| `SEED_MONTHS` | `18` | `12` | Глубина истории в месяцах при первичной загрузке пустой БД (`12..24`) |

### 2.3. Локальный запуск (без Docker) и команды тестирования

**1. Backend (SQLite `energopassport.db`):**
Из корня репозитория необходимо добавить в `PYTHONPATH` и корень проекта (для импортов `ml.*` и `data.*`), и каталог `backend/` (для `app.*`).

PowerShell (Windows):
```powershell
$env:PYTHONPATH = ".;.\backend"
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Bash (Linux / macOS):
```bash
PYTHONPATH=".:./backend" uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**2. Frontend (Vite dev-сервер на `:5173` с прокси на `:8000`):**
```bash
cd frontend
npm install
npm run dev        # запуск dev-сервера (порт 5173, proxy /api -> http://localhost:8000)
npm run typecheck  # проверка типов TypeScript (tsc --noEmit)
npm run build      # проверка типов + production-сборка (dist/)
```

**3. Прогон синтетического генератора (без изменения БД):**
```bash
python -m data.generate_seed
```

**4. Запуск автотестов:**
```bash
# Базовый + ИИ-консультант + контур безопасности (smoke, AI, RBAC/JWT/AF-1/AF-2/429/OpenAPI)
python -m pytest backend/tests/test_smoke.py backend/tests/test_ai_assistant.py backend/tests/test_security.py -q

# Сквозные E2E-тесты требований (opaque-box)
python -m pytest backend/tests/e2e -v
```

---

## 3. Роли, права доступа и контур безопасности

### 3.1. Ролевая модель (5 ролей) и матрица доступа

В `backend/app/rbac.py` (`ROLE_DEFINITIONS`) определены **5 ролей**. Ключевой архитектурный принцип: **аналитические дашборды, карта РФ («светофор»), рейтинги `0..100` и сравнение периодов открыты на чтение всем авторизованным ролям**, а ограничения RBAC применяются к мутирующим действиям, пакетному импорту/экспорту, управлению тарифами и просмотру журнала аудита ИБ. Роль `office_manager` в предметной модели соответствует **руководителю АХО/АХД**, курирующему куст объектов недвижимости.

| Код роли | Наименование в UI | Разрешения в `ROLE_DEFINITIONS` |
|---|---|---|
| `office_staff` | Сотрудник отделения (ОПС) | `offices:read`, `readings:read`, `readings:create`, `readings:ocr`, `maintenance:read`, `maintenance:complete`, `analytics:basic`, `ai:chat` |
| `office_manager` | Руководитель АХО/АХД (куст ОПС) | `offices:read`, `offices:edit`, `equipment:manage`, `readings:read`, `readings:create`, `readings:ocr`, `readings:import`, `readings:export`, `maintenance:read`, `maintenance:manage`, `analytics:cohort`, `ai:chat` |
| `maintenance_service` | Служба эксплуатации / СБ / ИТ | `offices:read`, `offices:edit`, `equipment:manage`, `readings:read`, `readings:export`, `maintenance:read`, `maintenance:manage`, `analytics:anomalies`, `dictionaries:read`, `audit:read`, `ai:chat` |
| `regional_manager` | Региональный менеджер (УФПС) | `offices:read`, `offices:create`, `offices:edit`, `equipment:manage`, `readings:read`, `readings:create`, `readings:import`, `readings:export`, `maintenance:read`, `maintenance:manage`, `analytics:network`, `analytics:anomalies`, `analytics:what_if`, `dictionaries:read`, `tariffs:read`, `ai:chat` |
| `admin` | Администратор системы | `offices:read`, `offices:create`, `offices:edit`, `equipment:manage`, `readings:read`, `readings:create`, `readings:ocr`, `readings:import`, `readings:export`, `maintenance:read`, `maintenance:manage`, `analytics:network`, `analytics:anomalies`, `analytics:what_if`, `dictionaries:manage`, `tariffs:manage`, `custom_fields:manage`, `audit:read`, `ai:chat` |

#### Фактическая матрица доступа по эндпоинтам (проверено по роутерам FastAPI)

| Группа эндпоинтов | `office_staff` | `office_manager` | `maintenance_service` | `regional_manager` | `admin` |
|---|---|---|---|---|---|
| `GET /health`, `POST /auth/login` | Публично | Публично | Публично | Публично | Публично |
| `GET /auth/me`, `/auth/roles`, `/regions`, `/offices`, `/offices/{id}`, `/readings`, `/analytics/overview`, `/analytics/benchmark/{id}`, `/analytics/anomalies`, `/maintenance`, `/dictionaries`, `POST /ai/chat` | Да | Да | Да | Да | Да |
| `POST /offices` | Нет (`403`) | Нет (`403`) | Нет (`403`) | Да | Да |
| `PATCH /offices/{id}`, `POST /offices/{id}/equipment` | Нет (`403`) | Да | Да | Да | Да |
| `POST /readings`, `POST /readings/ocr` | Да | Да | Нет (`403`) | Да | Да |
| `POST /readings/import` | Нет (`403`) | Да | **Да** *(см. примечание)* | Да | Да |
| `GET /export/readings` | Нет (`403`) | Да | Да | Да | Да |
| `POST /maintenance` | Нет (`403`) | Да | Да | Да | Да |
| `PATCH /maintenance/{task_id}` | Да | Да | Да | Да | Да |
| `POST /analytics/what-if` | **Да** *(см. примечание)* | **Да** *(см. примечание)* | **Да** *(см. примечание)* | Да | Да |
| `POST /dictionaries`, `POST /custom-fields` | Нет (`403`) | Нет (`403`) | Нет (`403`) | Нет (`403`) | Да |
| `GET /audit-logs` | Нет (`403`) | Нет (`403`) | Да | Нет (`403`) | Да |

> **Честные нюансы реализации RBAC в коде:**
> - `POST /api/v1/analytics/what-if` (`backend/app/routers/analytics.py:173`) защищён зависимостью `Depends(get_current_actor)` и в текущей реализации доступен любой авторизованной роли (хотя в `docs/openapi.yaml` документирован ответ `403`, а в `rbac.py` право `"analytics:what_if"` указано только у `regional_manager` и `admin`).
> - `POST /api/v1/readings/import` (`backend/app/routers/readings.py:450`) в списке `require_roles(...)` разрешён ролям `office_manager`, `maintenance_service`, `regional_manager`, `admin` (хотя в `ROLE_DEFINITIONS` строка `"readings:import"` отсутствует у `maintenance_service`).

### 3.2. Демо-аккаунты и переключение `DEMO_MODE`

При инициализации в таблицу `users` загружаются **5 демо-пользователей** (пароль задаётся только через переменную `DEMO_DEFAULT_PASSWORD`):

| Логин (`username`) | Роль (`role`) | ФИО (синтетические данные) | Регион | ОПС |
|---|---|---|---|---|
| `operator_190013` | `office_staff` | Смирнова А.В. (синтетические данные) | `RU-SPE` (`id=2`) | `190013` |
| `head_190013` | `office_manager` | Волкова Н.И. (синтетические данные) | `RU-SPE` (`id=2`) | `190013` |
| `eng_service` | `maintenance_service` | Соколов Д.А. (синтетические данные) | вся сеть (`None`) | `None` |
| `reg_director_nw` | `regional_manager` | Кузнецова Е.П. (синтетические данные) | `RU-SPE` (`id=2`) | `None` |
| `sys_admin` | `admin` | Орлов К.М. (синтетические данные) | вся сеть (`None`) | `None` |

**Эндпоинты аутентификации:**
- `POST /api/v1/auth/login` — принимает `{"username": "...", "password": "..."}`, сверяет хеш в БД, пишет в `audit_logs` событие `auth_login_success` или `auth_login_failed`, возвращает `TokenResponse` (`access_token`, `token_type="bearer"`, `expires_in`, `user`).
- `GET /api/v1/auth/me` — возвращает профиль текущего пользователя `UserProfile` (`id`, `username`, `full_name`, `role`, `region_id`, `office_id`, `auth_mode`).
- `GET /api/v1/auth/roles` — возвращает список 5 ролей и текущую активную роль (`RolesResponse`).

**Алгоритм `get_current_actor` (`DEMO_MODE=true` vs `DEMO_MODE=false`):**
1. Если передан заголовок `Authorization: Bearer <token>` — выполняется строгая проверка JWT **в обоих режимах** (`DEMO_MODE=true` и `DEMO_MODE=false`); невалидный или просроченный токен всегда отклоняется с `HTTP 401` (`auth_mode="jwt"`).
2. Если заголовок `Authorization` имеет неверную схему (не `Bearer`) — `HTTP 401`.
3. Если заголовок `Authorization` отсутствует и `DEMO_MODE=true`:
   - при наличии `X-Demo-Role` проверяется валидность кода роли (`400` для неизвестной роли, иначе `auth_mode="demo_header"`);
   - без `X-Demo-Role` используется роль `admin` (`auth_mode="demo_default"`).
4. Если заголовок `Authorization` отсутствует и `DEMO_MODE=false` — запрос (в том числе с заголовком `X-Demo-Role`) немедленно отклоняется с `HTTP 401 Unauthorized`.

### 3.3. Криптография и защита от хардкода секретов

- **Подпись JWT (`rbac.py`):** поддерживается исключительно `HS256` (явная проверка заголовка токена `alg == "HS256"` и `typ == "JWT"`, защита от `alg: none`). Полезная нагрузка включает `sub`, `uid`, `role`, `full_name`, `region_id`, `office_id`, `iat`, `exp` (`now + JWT_EXPIRE_MINUTES * 60`), `jti` (`secrets.token_hex(8)`). Подпись проверяется через `hmac.compare_digest`.
- **Хеширование паролей (`rbac.py`):** `PBKDF2-SHA256`, **`200 000` итераций**, случайная 16-байтная соль (`os.urandom(16)`), формат хранения `pbkdf2_sha256$200000$<salt_b64>$<dk_b64>`, константное сравнение `hmac.compare_digest`. Поддерживается также проверка bcrypt-хешей (`$2a$`, `$2b$`, `$2y$`) при наличии пакета.
- **Отсутствие секретов в коде и `.env.example`:**
  - Если `JWT_SECRET_KEY` не задан или пуст, `Settings.effective_jwt_secret` генерирует случайный ключ процесса через `secrets.token_urlsafe(32)` — захардкоженных ключей в коде нет.
  - Если `DEMO_DEFAULT_PASSWORD` не задан или пуст, демо-пользователям при сидировании ставится `password_hash = "demo-disabled"`, и парольный вход через `/auth/login` для них заблокирован (`verify_password` всегда возвращает `False`).

### 3.4. Антифрод-правила AF-1 и AF-2

Антифрод-контур интегрирован с неизменяемым журналом `audit_logs` и автоматически создаёт ИБ-аномалии для Службы безопасности (`target_department="security"`).

#### Правило AF-1: Манипуляция показаниями / правка задним числом / занижение расхода (`antifraud_reading_tampering`)
Выполняется в `_create_or_update_reading_core` (`backend/app/routers/readings.py`) при `POST /api/v1/readings` и `POST /api/v1/readings/import`. Срабатывает при выполнении **любого из 5 условий**:
1. **`backdated_period_edit`**: перезапись показания за период `payload.period`, который строго меньше максимального уже существующего периода по данному счётчику (`payload.period < max_existing_period`).
2. **`backdated_period_insert`**: вставка нового показания в закрытый исторический период (`payload.period < max_existing_period`).
3. **`reading_value_rollback`**: уменьшение абсолютного показания счётчика в том же периоде (`payload.reading_value < old_reading_value`) при `is_meter_replacement = False`.
4. **`consumption_drop_over_30pct`**: снижение расхода в том же периоде при правке на величину `>= ANTIFRAUD_CONSUMPTION_DROP_PCT` (по умолчанию **`30.0%`**) при `old_consumption > 0`.
5. **`consumption_below_median_threshold`**: при правке существующего или вводе задним числом расход опустился до `<= hist_med * ANTIFRAUD_MEDIAN_UNDERSTATEMENT_RATIO` (по умолчанию **`0.35`**, т.е. `<= 35%` от исторической медианы по этому прибору при `hist_med > 0`).

**Реакция системы на AF-1:**
- Запись `AuditLog(action="antifraud_reading_tampering", entity_type="meter_reading", ...)` с причинами `antifraud_reasons`, старыми/новыми значениями и замаскированным IP.
- Создание записи `Anomaly(anomaly_code="antifraud_reading_tampering", severity="critical", target_department="security", status="open")` (дедуплицируется в рамках `(office_id, resource_type_id, period)`, если уже есть открытая AF-1 аномалия).

#### Правило AF-2: Подозрительно быстрое закрытие аварийной / ремонтной заявки (`antifraud_fast_closure`)
Выполняется в `PATCH /api/v1/maintenance/{task_id}` (`backend/app/routers/maintenance.py`):
- **Условия срабатывания:** перевод задачи в `status="done"` (из статуса `!= "done"`), при условии что это ремонт/авария (`task_type == "repair"` или `linked_anomaly_id is not None`), и время от создания задачи `task.created_at` до текущего момента меньше **`ANTIFRAUD_MIN_REPAIR_MINUTES * 60`** (по умолчанию **`15` минут = `900` с**).
- **Реакция системы на AF-2:**
  - Запись `AuditLog(action="antifraud_fast_closure", entity_type="maintenance_task", ...)` с фактическим временем `elapsed_minutes` и порогом `threshold_minutes = 15`.
  - Создание записи `Anomaly(anomaly_code="antifraud_fast_closure", severity="high", target_department="security", status="open", actual_value=elapsed_min, expected_twin_value=15.0)`.

### 3.5. Rate Limiting, защита от Prompt-Injection и маскирование данных

1. **Ограничение частоты запросов (`backend/app/rate_limit.py`):**
   - Потокобезопасный `SlidingWindowRateLimiter` (`threading.Lock` + `collections.deque` на `time.monotonic()`).
   - Ключ сегментации: `{route_key}:{actor.username}:{actor.role}:{client_ip}`.
   - Проверки аутентификации и RBAC выполняются **до** rate-limit, поэтому запросы с ошибками `401` / `403` не расходуют квоту.
   - Лимиты по умолчанию (`RATE_LIMIT_WINDOW_SECONDS = 60`):
     - `POST /api/v1/ai/chat`: **`20` запросов за `60` с** (`RATE_LIMIT_AI_CHAT_REQUESTS = 20`);
     - `POST /api/v1/readings/ocr`: **`10` запросов за `60` с** (`RATE_LIMIT_OCR_REQUESTS = 10`).
   - При превышении лимита возвращается **`HTTP 429 Too Many Requests`**, заголовок `Retry-After` (целое число секунд `>= 1`) и JSON `{"detail": "..."}`.

2. **Защита от Prompt-Injection (`backend/app/services/llm_assistant.py`):**
   - Ограничение длины анализируемого текста `MAX_MESSAGE_CHARS = 1200` (Pydantic принимает `1..2000`, обрезка перед санитизацией).
   - Очистка от C0 управляющих символов, Unicode-символов категории `Cf` и `U+034F`, нормализация `NFKC`, дополнительная проверка варианта с заменой `Cf` на пробел (перехват Unicode tag-инъекций `U+E0020`) и кириллически-латинской гомоглиф-свёртки (`_CYRILLIC_TO_LATIN_HOMOGLYPHS`).
   - Блокировка по словарям `COMMON_INJECTION_PATTERNS` (теги `<system>`, `[INST]`, `<|im_start|>`, `<user_question>`, утечка `.env`/ключей, SQLi, Python `eval`/`exec`/`subprocess`), `ENGLISH_INJECTION_PATTERNS` и `RUSSIAN_INJECTION_PATTERNS`.
   - При срабатывании внешний LLM **не вызывается** (0 HTTP-запросов) — возвращается безопасный отказ с `provider="local_analytics_fallback"`.
   - В системных сообщениях для внешних моделей символы `<` и `>` экранируются в `&lt;` / `&gt;`, а вопрос пользователя оборачивается в `<user_question>...</user_question>`.

3. **Маскирование чувствительных полей в `audit_logs` (`backend/app/rbac.py`):**
   - `mask_ip`: для IPv4 скрывает последний октет (`a.b.c.***`), для IPv6 оставляет 3 хекстета (`a:b:c:***`), для пустого/невалидного адреса — `0.0.0.***` / `127.0.0.***`.
   - `sanitize_diff_payload`: рекурсивно заменяет значения всех ключей из `SENSITIVE_DIFF_KEYS` (`password`, `password_hash`, `password_plain`, `token`, `access_token`, `refresh_token`, `jwt`, `authorization`, `secret`, `secret_key`, `api_key`) на `"***"`, а `responsible_phone` маскирует как `+7 (***) ***-XX`.

---

## 4. Структура синтетических данных и лицензионная чистота

### 4.1. Объёмы и структура демо-датасета (`data/generate_seed.py`)

Генератор использует детерминированный `seed = 42` и поддерживает масштабируемые пресеты:
- **Базовый снэпшот CLI / модульных тестов:** `30 ОПС × 12 мес.` (`1 380` показаний, контрольная сумма SHA-256 зафиксирована в `ml/tests/test_parametric_seed.py`);
- **Стандарт Docker Compose (`SEED_OFFICE_COUNT=60`, `SEED_MONTHS=18`):** `60 ОПС × 18 мес.` (`4 158` показаний, доступно сравнение `YoY`, дополнительные ОПС `31..N` получают подлинные региональные индексы `1831xx` / `1911xx` / `1051xx` / `3501xx` и русскоязычные наименования);
- **Расширенный пресет в UI «Сброс демо»:** `100 ОПС × 24 мес.` (`9 240` показаний);
- **Полнота паспортов после импорта из `1С`:** ~`85,3%` по сети (`84,2%–85,9%` по филиалам УФПС, флаг `low_data_reliability: true` при `< 90%`).

Структура базового ядра `30 ОПС × 12 мес.` (`python -m data.generate_seed`):

| Сущность | Количество | Детализация |
|---|---|---|
| **Климатические регионы** | **4** | `RU-MUR` (Мурманская обл., `north`, `250` дней отопления, `-17.8..+14.3 °C`), `RU-SPE` (СПб и ЛО, `temperate`, `210` дн., `-7.8..+19.4 °C`), `RU-MOW` (Москва и МО, `continental`, `205` дн., `-9.4..+20.6 °C`), `RU-KDA` (Краснодарский край / Сочи, `south`, `115` дн., `+6.1..+27.1 °C`) |
| **Периоды истории** | **12** | `2025-12` .. `2026-11` (12 полных месяцев) |
| **Отделения связи (ОПС)** | **30** | По регионам: `RU-MUR` (7), `RU-SPE` (8), `RU-MOW` (8), `RU-KDA` (7). По типам: `mkd_builtin` (12), `urban_standard` (10), `rural` (4), `standalone` (2), `sorting_hub` (2). Площади: от `52.0 м²` (`184010`) до `760.0 м²` (`102960`), ядро «близнецов» `127–136 м²`. Стены: `brick` (20), `monolith` (5), `panel` (4), `wood` (1). Окна: `pvc_single` (16), `pvc_energy` (12), `wood_old` (2). Отопление: `central_tso` (26), `own_gas_boiler` (3), `electric_heating` (1) |
| **Тарифы (`tariffs`)** | **18** | Для 4 регионов: ЭЭ `(день, ночь)` `6.90/4.40` (`RU-MUR`), `8.20/5.10` (`RU-SPE`), `8.75/5.45` (`RU-MOW`), `9.10/5.80` (`RU-KDA`); тепло `2580–3420 ₽/Гкал`; ХВС `48.5–61.0 ₽/м³`; ГВС `218–256 ₽/м³`; газ `8.40–9.80 ₽/м³` |
| **Единицы оборудования** | **109** | Светильники (ЛПО 4x18 `0.076 кВт` / LED ДВО `0.036 кВт`), АРМ/кассы (`0.24 кВт`), серверные шкафы+ИБП (`0.36` / `0.78` / `0.95 кВт` 24/7), сплит-системы, конвекторы (`1.50 кВт`) и тепловые завесы (`3.0 кВт`) |
| **Приборы учёта (`meters`)** | **115** | Электроэнергия, ХВС, тепло/ГВС (при `central_tso`) или газ (при `own_gas_boiler`); у 3 ОПС (`183038`, `190013`, `101002`) задана просроченная поверка `2026-11-15` |
| **Показания (`meter_readings`)** | **1 380** | `115 × 12`; периоды `< 2026-10` с `source="excel_import"`, `2026-10..2026-11` с `source="manual"` |
| **Задачи ТО (`maintenance_tasks`)** | **46** | `done` — 30 (уборки `2026-11-20`), `planned` — 13 (10 плановых ТО + 3 ремонта), `overdue` — 3 (просроченные поверки `2026-11-15`) |
| **Демо-пользователи (`users`)** | **5** | `operator_190013`, `head_190013`, `eng_service`, `reg_director_nw`, `sys_admin` |
| **Совокупный оборот ЖКХ** | **`9 408 737,33 ₽/год`** | В том числе за последний месяц `2026-11`: **`902 687,18 ₽/мес`** |

### 4.2. Заложенные аномалии: БД-пайплайн vs автономный модуль ML

В синтетическом датасете заложены **7 эталонных кейсов аномалий**:

| ОПС | Регион | Код аномалии | Служба | Severity | Факт vs Эталон | Экономия ₽/год (ML) | CAPEX ₽ | Окупаемость (мес.) | Попадает в БД при автосиде? |
|---|---|---|---|---|---|---:|---:|---:|---|
| `190013` | `RU-SPE` | `illegal_tap_mining` | `security` | `critical` | ЭЭ `3370.6` vs `1609.1` (`+109.5%`, ночь `62%`) | `173 328` | `0` | `0.0` | **Да** |
| `354003` | `RU-KDA` | `it_no_sleep` | `it` | `medium` | ЭЭ `2328.8` vs `1627.2` (`+43.1%`, ночь `44.5%`) | `65 124` | `12 500` | `2.3` | **Да** |
| `183038` | `RU-MUR` | `envelope_heat_loss` | `maintenance` | `high` | Тепло `5.66` vs `4.07` (`+39.0%`) | `36 924` | `215 000` | `39.6` | **Да** |
| `190025` | `RU-SPE` | `water_leak` | `maintenance` | `high` | ХВС `40.6` vs `11.83` (`+243.2%`, ночь `48.5%`) | `29 868` | `6 500` | `2.6` | **Да** |
| `101002` | `RU-MOW` | `overheat_open_windows` | `maintenance` | `high` | Тепло `3.32` vs `2.32` (`+43.0%`, `t_in=26.5 °C`) | `19 071` | `185 000` | `63.1` | **Да** |
| `184010` | `RU-MUR` | `staff_microclimate_risk` | `hr` | `medium` | ЭЭ `2038.6` vs `1753.2` (`t_in=16.8 °C`) | `16 800` | `38 000` | `15.8` | **Да** |
| `101004` | `RU-MOW` | `warm_winter_trap` | `maintenance` | `medium` | Тепло `2.64` vs `2.36` (`+12.0%`, оттепель `+15.2%` к ГСОП) | `5 388` | `9 500` | `11.5` | **Да** |

> **Синхронизация доменного детектора и ML-конвейера:**
> При инициализации БД `run_anomaly_detection` передаёт в `ml.passport_benchmark.analyze_network` полные паспорта, `equipment_by_office`, показания и действующие тарифы на период, обнаруживая все **7 эталонных аномалий** (`346 503 ₽/год` на базовом сиде 30 ОПС; при консервативном коэффициенте `× 0.65` поле `scaled_30k_saving_year_rub` составляет **`225 226 950 ₽/год`**). Дополнительно каждая карточка открытой аномалии обогащается подтверждениями статистического детектора и направленного `Isolation Forest` из `ml/integration_pipeline.py` (на единой нормативной базе ГСОП `20.0 °C`).

### 4.3. Маркеры синтетики и лицензионная чистота

- **Защита от утечки ПДн:** все ФИО содержат явный маркер `"(синтетические данные)"` (или `"(синтетика)"` в резервном мини-сиде `seed_loader.py`), все адреса — `"(учебный адрес)"`, все телефоны имеют синтетический формат `+7 (900) 000-XX-YY`, а запись `AuditLog(action="seed_initialized")` фиксирует `{"synthetic_only": True}`.
- **Лицензии зависимостей:**
  - Корневая лицензия репозитория: `MIT` (`LICENSE`).
  - `backend/requirements.txt`: `fastapi` (MIT), `uvicorn` (BSD-3-Clause), `sqlalchemy` (MIT), `pydantic` (MIT), `pydantic-settings` (MIT), `python-multipart` (Apache-2.0), `httpx` (BSD-3-Clause), `openpyxl` (MIT), `pyyaml` (MIT), `pytest` (MIT). **Оговорка:** пакет `psycopg[binary]` (используется только как драйвер PostgreSQL в Docker) распространяется под upstream-лицензией `LGPL-3.0`.
  - `ml/requirements.txt`: `numpy` (BSD-3-Clause), `scikit-learn` (BSD-3-Clause), `Pillow` (MIT-CMU), `rapidocr-onnxruntime` и модель `eslav_PP-OCRv5_rec_mobile.onnx` (Apache-2.0).
  - `frontend/package.json`: `react` / `react-dom` (MIT), `recharts` (MIT), `lucide-react` (ISC), `vite` / `tailwindcss` / `postcss` / `autoprefixer` (MIT), `typescript` (Apache-2.0).

---

## 5. Формулы расчётов и обработки аномалий

### 5.1. Внутренние теплопритоки и погодная нормализация (ГСОП / HDD)

1. **Тепловыделение от оборудования** (`ml/passport_benchmark.py:57-70`, `analytics_engine.py:105-113`):
   $$Q_{\text{equip}} = \sum_{e \in \text{equipment},\ \text{status} \neq \text{disabled}} q_e \cdot P_e \cdot \frac{\operatorname{clamp}(h_e, 0, 24)}{24} \cdot \operatorname{clamp}(\eta_e, 0, 1)$$
   где $q_e$ — количество единиц, $P_e$ — мощность (кВт), $h_e$ — часов работы в сутки, $\eta_e$ — доля теплоотдачи (`heat_emission_ratio`).

2. **Теплопритоки от персонала и посетителей** (`ml/passport_benchmark.py:72-75`, `analytics_engine.py:114-116`):
   $$Q_{\text{people}} = N_{\text{staff}} \cdot 0.12 + \left(\frac{N_{\text{visitors}} \cdot 0.25}{720}\right) \cdot 0.12$$
   где `0.12 кВт` (120 Вт) — средняя теплоотдача человека, `0.25 ч` — среднее время визита клиента, `720 ч` — часов в месяце.  
   Итог: $Q_{\text{int}} = Q_{\text{equip}} + Q_{\text{people}}$ (округляется до 3 знаков в `ml/`, до 2 знаков в `analytics_engine.py`).

3. **Градусо-сутки отопительного периода (ГСОП / HDD) и нормализация:**
   $$\text{HDD}_{\text{month}} = \max\left(1.0,\ T_{\text{base}} - T_{\text{out}}\right) \cdot 30.0$$
   (по умолчанию $T_{\text{base}} = 20.0\ ^\circ\text{C}$; в `analytics_engine.py` при `outdoor_temp_c is None` подставляется $2.0\ ^\circ\text{C}$).
   - Удельный расход тепла на 1 м² и 1 градусо-сутки:
     $$\text{heat\_per\_sqm\_hdd} = \frac{\text{consumption}_{\text{gcal}} \cdot 1000.0}{\text{area\_sqm} \cdot \text{HDD}_{\text{month}}}$$
   - Приведение фактического расхода тепла к эталонному зимнему месяцу ($\text{HDD}_{\text{ref}} = 600.0$, что соответствует $\Delta T = 20\ ^\circ\text{C} \times 30$ сут):
     $$Q_{\text{norm}} = Q_{\text{raw}} \cdot \frac{600.0}{\text{HDD}_{\text{month}}}$$

### 5.2. Подбор когорты «близнецов» (`k = 5`) и классы энергоэффективности `A–E`

В репозитории действуют два согласованных механизма (автономный сетевой ML и пообъектная быстрая сводка БД):

| Задача | Реализация в `ml/passport_benchmark.py` (сетевой анализ) | Реализация в `backend/app/services/analytics_engine.py` (API карточки / реестра) |
|---|---|---|
| **Дистанция «близнецов» ($k = 5$)** | Взвешенная дистанция по 7 признакам: `area_dist = \|A_a - A_b\| / max(A_a, A_b, 40) * 4.5`; `type_dist` (`0.0` / `0.18` для пары `mkd_builtin`–`urban_standard` / `2.0`); `hs_dist` (`0.0` / `1.8` по `heating_source`); `reg_dist` (`0.0` / `0.75` по региону); `hours_dist = \|H_a - H_b\| / 60`; `q_dist = \|Q_a - Q_b\| / 4`; `wall_dist` (`0.0` / `0.15`). Из топ-5 выбираются соседи с `dist < 1.9` (если их $\ge 2$), иначе топ-3 | Упрощённая дистанция (`find_cohort_peers`): `\|A_other - A\| / max(30, A) + 0.5 * \|H_other - H\| / 60 + (0 если type совпал else 0.35) + (0 если wall совпал else 0.2) + (0 если heating_source совпал else 0.25)`. Всегда возвращает до `k = 5` ближайших ОПС |
| **Класс энергоэффективности `A–E`** | Когортный `composite_ratio`: среднее от `elec_per_sqm / peer_elec_med` и (при наличии тепла) `heat_per_sqm_hdd / peer_heat_med`; при активных аномалиях добавляется штрафной элемент `max(ratios) * 1.12`. Пороги: `<= 0.93 → A`, `<= 1.06 → B`, `<= 1.22 → C`, `<= 1.45 → D`, `> 1.45 → E`. На 30 ОПС сида: `A:8, B:13, C:4, D:3, E:2` | Балльная оценка (`build_office_summary`, без загрузки всей когорты на каждый запрос реестра): кВт·ч/м² (`<=9.5: +2`, `<=14: +1`, `>22: -2`), Гкал/м²·ГСОП (`<=0.045: +2`, `<=0.068: +1`, `>0.095: -2`), ПЗА (`+1`), активные аномалии (`critical: -3`, `high: -2`, `прочие: -1`). На 30 ОПС сида: `A:21, B:4, C:4, D:1` |

### 5.3. Пороги, статистика и экономика всех аномалий

В `ml/passport_benchmark.py` дополнительно рассчитывается робастный **MAD Z-score** ($\text{scale} = 1.4826 \cdot \text{MAD}$, $Z = (x - \text{med}) / \text{scale}$) и опционально `IsolationForest(n_estimators=100, contamination=0.20, random_state=42)` (если установлен `scikit-learn`).

Общие формулы экономики в `ml/passport_benchmark.py`:
- $\text{overconsumption\_pct} = \frac{\text{actual} - \text{expected}}{\max(\text{expected}, 10^{-6})} \cdot 100\%$
- $\text{saving\_m} = \operatorname{round}(\max(500.0,\ \text{saving\_month\_rub}), 0)$, $\text{saving\_y} = \text{saving\_m} \cdot \text{months\_per\_year}$
- $\text{payback\_months} = \operatorname{round}(\text{CAPEX} / \text{saving\_m}, 1)$ (при $\text{CAPEX} > 0$, иначе `0.0`).

**Полная сводка правил детекции:**

| Код аномалии | Источник | Точный триггер / пороги | Служба / Severity | Формула экономии ₽/мес, месяцев/год и CAPEX ₽ |
|---|---|---|---|---|
| `illegal_tap_mining` | `ml/passport_benchmark.py` | `ratio_elec >= 1.75` и `night_share_pct >= 52.0` | `security` / `critical` | `(actual_kwh - expected_kwh) * price_elec`; `12.0` мес./год; CAPEX `0` |
| `it_no_sleep` | `ml/passport_benchmark.py` | `ratio_elec >= 1.30`, `night_share_pct >= 36.0` и наличие 24/7 ИТ/ОВиК (`category in ("it_server", "hvac")`, `avg_hours_per_day >= 22.0`, `power_kw >= 0.6`) | `it` / `medium` | `(actual_kwh - expected_kwh) * 0.85 * price_elec`; `12.0` мес./год; CAPEX `12 500` |
| `overheat_open_windows` | `ml/passport_benchmark.py` | `indoor_temp_c >= 24.8` и `ratio_heat >= 1.25` | `maintenance` / `high` | `(actual_gcal - expected_gcal) * price_heat`; `6.5` мес./год; CAPEX `185 000` |
| `envelope_heat_loss` | `ml/passport_benchmark.py` | `ratio_heat >= 1.25`, `indoor_temp_c < 24.0` и (`window_type == "wood_old"` или `has_cold_extension == True`) | `maintenance` / `high` | `(actual_gcal - expected_gcal) * price_heat`; `max(4.0, heating_season_days / 30)` мес./год; CAPEX `215 000` |
| `warm_winter_trap` | `ml/passport_benchmark.py` | Снижение в Гкал к пред. месяцу `<= -6.0%`, рост нормированного к ГСОП расхода `>= +10.0%` и `ratio_heat >= 1.10` | `maintenance` / `medium` | `(actual_gcal - expected_gcal) * price_heat`; `6.5` мес./год; CAPEX `9 500` |
| `water_leak` | `ml/passport_benchmark.py` | `ratio_water >= 2.2` (норма на `people_equiv = max(1, staff_count + monthly_visitors / 1200)`) | `maintenance` / `high` | `excess_m3 * (price_water + 38.0)` (учёт водоотведения `38 ₽/м³`); `12.0` мес./год; CAPEX `6 500` |
| `staff_microclimate_risk` | `ml/passport_benchmark.py` | `indoor_temp_c <= 17.5` и других аномалий по ОПС ещё не найдено | `hr` / `medium` | `max(2400.0, actual_e * 0.14 * price_elec)`; `7.0` мес./год; CAPEX `38 000` |
| `overconsumption_spike` / `illegal_tap_mining` *(реактивный)* | `routers/readings.py` (при `POST /readings` и `/import`) | ЭЭ `night_share_pct >= 50.0` и `consumption > 300`; ИЛИ тепло `indoor_temp_c >= 25.0`; ИЛИ `consumption >= hist_med * 1.65` | `security` (`critical`) или `maintenance` (`high`) | `max(0, consumption - baseline) * day_price`; `12.0` мес./год; CAPEX `0` |
| `antifraud_reading_tampering` | `routers/readings.py` (**AF-1**) | Правка/вставка задним числом; откат показания без `is_meter_replacement`; падение расхода `>= 30%`; расход `<= 0.35 * hist_med` при правке/заднем числе | `security` / `critical` | `max(0, baseline - consumption) * day_price`; `12.0` мес./год; CAPEX `0` |
| `antifraud_fast_closure` | `routers/maintenance.py` (**AF-2**) | Закрытие (`done`) ремонтной/связанной с аномалией задачи быстрее `15` минут от `created_at` | `security` / `high` | `potential_saving_rub_month = potential_saving_rub_year = task.cost_rub`; CAPEX `0` |

### 5.4. Стоимость электроэнергии и симулятор «Что если»

**Расчёт стоимости электроэнергии (день/ночь):**
- В `routers/readings.py` и `seed_loader.py` при наличии `night_price_rub` для ресурса `electricity`:
  $$n_f = \frac{\operatorname{clamp}(\text{night\_share\_pct}, 0, 100)}{100.0}, \qquad \text{cost\_rub} = \operatorname{round}\left(\text{consumption} \cdot \left((1 - n_f) \cdot P_{\text{day}} + n_f \cdot P_{\text{night}}\right),\ 2\right)$$
- *Уточнение:* в генераторе `data/generate_seed.py` предрасчитанный `cost_rub` вычисляется по дневному тарифу `consumption * unit_price`, а `seed_loader.py` загружает его напрямую; двухзонная формула применяется при вводе и пакетном импорте показаний через API.

**Симулятор «Что если» (`ml/what_if_simulator.py`):**
Поддерживает 5 мероприятий для выбранного набора ОПС:
1. `led_upgrade` — замена освещения на LED (экономия ЭЭ `16.5%` при старом освещении / `5.5%` иначе; CAPEX `410` или `160 ₽/м²`);
2. `weather_automation` — установка ПЗА (если нет ПЗА и не электроотопление: экономия тепла `19.5%` для `central_tso` или `15.5%` для `own_gas_boiler`; CAPEX `155 000 + 240 * area_sqm`);
3. `window_replacement` — замена окон (для `wood_old`: `16.5%` / `12%` электро, CAPEX `1350 * area_sqm`; для `pvc_single` в `RU-MUR`: `7%`, CAPEX `920 * area_sqm`);
4. `thermal_curtain` — тепловая завеса тамбура (при наличии тамбура или `>= 3200` посетителей/мес: `11.5%` или `7.5%`, для электро `× 0.65`; CAPEX `64 000` при `area > 300`, иначе `46 000`);
5. `night_power_policy` — регламент ночного отключения (экономия ЭЭ `12.5%` при `area >= 110`, иначе `8.5%`; CAPEX `14 500` при `area <= 300`, иначе `26 000`).

**Мультипликативная комбинация мер по ресурсу:**
$$F_{\text{combined}} = 1 - \prod_{i} \left(1 - \min(0.65,\ f_i)\right), \qquad S_{\text{resource}} = C_{\text{base}} \cdot F_{\text{combined}}$$
где вклад каждой меры $i$ распределяется пропорционально $f_i / \sum_j f_j$ (исключает двойной счёт экономии свыше 100%).

**Масштабирование на 30 000 ОПС и верифицированные цифры пакета из 5 мер:**
- Прямой масштаб в `ml/what_if_simulator.py`: $\text{scaled} = \text{annual\_saving} \cdot \frac{30000}{N_{\text{selected}}}$.
  - При передаче полных паспортов и реальных затрат из сида: **`CAPEX = 6 768 460 ₽`**, экономия **`1 746 047 ₽/год`**, окупаемость **`46.5 мес.`**, масштаб на 30 000 ОПС = **`1 746 047 000 ₽/год`**.
  - Через текущий API-эндпоинт `POST /api/v1/analytics/what-if` (`analytics_engine.py:783-795` передаёт урезанный словарь ОПС без `heating_source`, `region_id`, `monthly_visitors` и `annual_costs_by_resource`): **`CAPEX = 5 267 340 ₽`**, экономия **`1 771 924 ₽/год`**, окупаемость **`35.7 мес.`**, масштаб на 30 000 ОПС = **`1 771 924 000 ₽/год`**.
  - В обоих вариантах самая быстрая мера — `night_power_policy` (окупаемость **`7.7–8.2 мес.`**).
- Консервативный коэффициент `× 0.65` используется в `GET /api/v1/analytics/overview` (`scaled_30k_saving_year_rub`) и в контексте ИИ-консультанта.

### 5.5. Алгоритм OCR квитанций и фото счётчиков (`ml/receipt_ocr.py`, `routers/readings.py`)

1. Вход: файл до **10 МБ** (`HTTP 413` при превышении), допустимые расширения `{.png, .jpg, .jpeg, .webp, .bmp, .tif, .tiff, .pdf, .txt}` (`HTTP 400` при другом расширении), лимит **`10 req / 60s`**.
2. Для бинарных изображений (`PNG`, `JPEG`, `BMP`, `WEBP`, `TIFF`) вызывается `parse_meter_image` из `ml/receipt_ocr.py` на базе локального движка `rapidocr-onnxruntime` с кириллической моделью `eslav_PP-OCRv5_rec_mobile.onnx` (CPU).
3. Если на изображении отсутствуют читаемые показания или число неоднозначно, эндпоинт честно возвращает `recognized=false` (`reading_value = 0.0`) без генерации вымышленных чисел; в интерфейсе отображается предупреждение без кнопки подстановки.
4. Для текстовых ведомостей (`.txt`) выполняется строгий regex-разбор фактических полей (`_extract_fields_from_text`), а при наличии почтового индекса ОПС в распознанном тексте автоматически подтягивается серийный номер прибора учёта из таблицы `meters`. Набор готовых образцов для ручной и автоматической проверки формируется скриптом `data/generate_receipt_images.py` в `data/sample_receipts/`.

---

## 6. Описание REST API, экспорта 1С и ограничений MVP

### 6.1. Полный реестр маршрутов REST API (`docs/openapi.yaml` v3.1.0)

Все маршруты `/api/v1/*` и корневой `GET /` синхронизированы между FastAPI-роутерами и `docs/openapi.yaml` (проверяется автотестом `test_openapi_yaml_sync_with_app_openapi`, общий пакет автотестов — **`309 passed` backend/E2E + `184` ML-теста = `493` теста**).

| № | Метод и путь | Назначение | Доступ (факт кода) | Rate Limit | Коды ответа (`openapi.yaml`) |
|---|---|---|---|---|---|
| 0 | `GET /` | Метаданные сервиса (вне `/api/v1`) | Публично | — | `200` |
| 1 | `GET /api/v1/health` | Статус сервиса, БД, `llm_provider`, `demo_mode` | Публично | — | `200` |
| 1а | `POST /api/v1/system/demo-reset` | Сброс и перегенерация синтетического стенда (`office_count`, `months`) при `DEMO_MODE=true` | `admin` (только при `DEMO_MODE=true`) | — | `200`, `401`, `403`, `422` |
| 2 | `POST /api/v1/auth/login` | Вход по логину/паролю, выдача HS256 JWT | Публично | — | `200`, `401`, `422` |
| 3 | `GET /api/v1/auth/me` | Профиль текущего авторизованного пользователя | Любая роль | — | `200`, `401` |
| 4 | `GET /api/v1/auth/roles` | Список 5 ролей и активная роль | Любая роль | — | `200`, `401` |
| 5 | `GET /api/v1/regions` | Справочник климатических регионов / УФПС | Любая роль | — | `200`, `401` |
| 6 | `GET /api/v1/offices` | Реестр ОПС с фильтрами и классами `A–E` | Любая роль | — | `200`, `401` |
| 7 | `POST /api/v1/offices` | Создание ОПС + базовых счётчиков | `regional_manager`, `admin` | — | `201`, `401`, `403`, `409` |
| 8 | `GET /api/v1/offices/{office_id}` | Полный цифровой паспорт здания ОПС | Любая роль | — | `200`, `401`, `404` |
| 9 | `PATCH /api/v1/offices/{office_id}` | Обновление паспорта и `custom_fields` | `office_manager`, `maintenance_service`, `regional_manager`, `admin` | — | `200`, `401`, `403`, `404` |
| 10 | `POST /api/v1/offices/{office_id}/equipment` | Добавление оборудования (с теплоотдачей) | `office_manager`, `maintenance_service`, `regional_manager`, `admin` | — | `201`, `401`, `403`, `404` |
| 11 | `GET /api/v1/readings` | История показаний с фильтрацией (`office_id`, `postal_code`, `resource_code`, `period`, `limit`, `offset`) | Любая роль | — | `200`, `401` |
| 12 | `POST /api/v1/readings` | Ручной ввод показания + реактивный пересчёт аномалий + AF-1 | `office_staff`, `office_manager`, `regional_manager`, `admin` | — | `201`, `400`, `401`, `403`, `404` |
| 13 | `POST /api/v1/readings/import` | Пакетный импорт `.csv`/`.xlsx` + батч-пересчёт аномалий | `office_manager`, `maintenance_service`, `regional_manager`, `admin` | — | `200`, `400`, `401`, `403`, `413` |
| 14 | `GET /api/v1/readings/import/template` | Скачивание шаблона `.xlsx`/`.csv` с реальными ПУ из БД | `office_manager`, `maintenance_service`, `regional_manager`, `admin` | — | `200`, `401`, `403` |
| 15 | `POST /api/v1/readings/ocr` | OCR квитанции/ведомости (предпросмотр, до 10 МБ) | `office_staff`, `office_manager`, `regional_manager`, `admin` | `10 req / 60s` | `200`, `400`, `401`, `403`, `413`, `429` |
| 16 | `GET /api/v1/export/readings` | 3-листовая выгрузка XLSX / CSV (`UTF-8 BOM`) для `1С` | `office_manager`, `maintenance_service`, `regional_manager`, `admin` | — | `200`, `401`, `403` |
| 17 | `GET /api/v1/analytics/overview` | Сводные КПЭ сети/региона и срез по службам | Любая роль | — | `200`, `401` |
| 18 | `GET /api/v1/analytics/benchmark/{office_id}` | Когортное сравнение с `k=5` близнецами и ГСОП | Любая роль | — | `200`, `401`, `404` |
| 19 | `GET /api/v1/analytics/anomalies` | Реестр аномалий и рекомендаций в ₽ | Любая роль | — | `200`, `401` |
| 20 | `PATCH /api/v1/analytics/anomalies/{id}` | Смена статуса инцидента + автосоздание задачи ремонта | `maintenance_service`, `regional_manager`, `admin` | — | `200`, `400`, `401`, `403`, `404`, `409` |
| 20а | `GET /api/v1/analytics/anomalies/{id}/act` | Выгрузка печатного Акта осмотра / претензии в ТСО и УК (`format=html|xlsx`) | `maintenance_service`, `regional_manager`, `admin` | — | `200`, `401`, `403`, `404` |
| 21 | `GET /api/v1/analytics/period-comparison` | Сравнение периодов `YoY / MoM` с погодной дельтой ГСОП | Любая роль | — | `200`, `401`, `422` |
| 22 | `POST /api/v1/analytics/what-if` | Симулятор «Что если» (ПЗА ≤ 12 мес. и масштаб на 30 000 ОПС) | Любая роль | — | `200`, `401`, `403` |
| 22а | `GET /api/v1/analytics/ml-diagnostics` | Единый ML-конвейер (`summary` по сети и `office` по `office_id`) | Любая роль | — | `200`, `401`, `404` |
| 23 | `GET /api/v1/maintenance` | Журнал работ АХД и поверок ПУ | Любая роль | — | `200`, `401` |
| 24 | `POST /api/v1/maintenance` | Создание задачи ремонта / ТО / поверки | `office_manager`, `maintenance_service`, `regional_manager`, `admin` | — | `201`, `401`, `403`, `404` |
| 25 | `PATCH /api/v1/maintenance/{task_id}` | Смена статуса / закрытие задачи + проверка AF-2 | Любая роль | — | `200`, `401`, `404` |
| 26 | `POST /api/v1/maintenance/check-verifications` | Мониторинг истекающих сроков поверки счётчиков | `office_manager`, `maintenance_service`, `regional_manager`, `admin` | — | `200`, `401`, `403`, `422` |
| 27 | `GET /api/v1/tariffs` | Реестр региональных тарифов | `maintenance_service`, `regional_manager`, `admin` | — | `200`, `401`, `403` |
| 28 | `POST /api/v1/tariffs` | Добавление регионального тарифа с аудитом | `admin` | — | `201`, `401`, `403`, `404`, `409` |
| 29 | `PATCH /api/v1/tariffs/{tariff_id}` | Изменение тарифа с записью diff в `audit_logs` | `admin` | — | `200`, `401`, `403`, `404`, `409` |
| 30 | `GET /api/v1/dictionaries` | Справочники, виды ресурсов и кастомные поля | Любая роль | — | `200`, `401` |
| 31 | `POST /api/v1/dictionaries` | Добавление элемента справочника / ресурса | `admin` | — | `201`, `401`, `403`, `409` |
| 32 | `POST /api/v1/custom-fields` | Добавление определения пользовательского поля | `admin` | — | `201`, `401`, `403`, `409` |
| 33 | `POST /api/v1/ai/chat` | ИИ-консультант энергоменеджера | Любая роль | `20 req / 60s` | `200`, `401`, `429` |
| 34 | `GET /api/v1/audit-logs` | Журнал аудита и ИБ (`limit` 1..500, по умолчанию 100) | `maintenance_service`, `admin` | — | `200`, `401`, `403` |

### 6.2. Форматы интеграции с 1С и пакетного импорта

#### Экспорт для 1С (`GET /api/v1/export/readings?format=csv|xlsx|xml&region_id=...&period_from=...&period_to=...`)
Поддерживаются 3 формата промышленного и файлового обмена с **1С:Предприятие 8.3** (`1С:ERP`, `1С:Бухгалтерия 3.0`, `1С:Управление недвижимостью`):

- **Формат `xml` (`1С EnterpriseData 1.16`):** машинно-читаемый XDTO-пакет `energopassport_1c_enterprisedata.xml` (`xmlns="http://v8.1c.ru/edi/edi_stnd/EnterpriseData/1.16"`), формирующий документы `<Документ.ПоступлениеТоваровУслуг>` с детерминированным UUIDv5 `<Ссылка>` (идемпотентная повторная загрузка без дублей), реквизитами подразделения ОПС, контрагента и договора РСО/ТСО, кодами ОКЕИ (`245` кВт·ч, `233` Гкал, `113` м³), ценой/тарифом, суммой и дополнительными реквизитами приборов учёта.
- **Формат `csv`:** ведомость из **23 колонок** (включая `period_end_date`, `okei_code`, `tariff_rub`, `supplier_name`, `contract_number`), кодировка **`UTF-8` с BOM (`\ufeff`)**, разделитель **`;`**, имя файла `energopassport_readings.csv`.
- **Формат `xlsx`:** многостраничная книга `openpyxl.Workbook` из **3 листов**:
  1. `Readings_1C_Export` — детальная ведомость счётчиков, показаний, дат поверки, кодов ОКЕИ и договоров РСО/ТСО;
  2. `Regional_Summary` — сводка по регионам/УФПС по всем 5 ресурсам (`electricity`, `heat`, `cold_water`, `hot_water`, `gas`), затратам и потенциалу экономии;
  3. `Anomalies_And_Savings` — реестр выявленных инцидентов перерасхода, CAPEX и рекомендованных мер.

#### Пакетный импорт из 1С / Excel (`POST /api/v1/readings/import` + шаблон `GET /api/v1/readings/import/template`)
- Импорт принимает `.xml` (`1С EnterpriseData` и плоские XML-выгрузки с защитой от DTD/XXE), `.csv` (автодекодирование `Windows-1251` ANSI 1С, `UTF-16` и `UTF-8 BOM`) и `.xlsx` (до **10 МБ**, автопоиск строки шапки в отчётах 1С с заголовком над таблицей).
- Поддерживает как системные английские, так и русские заголовки колонок 1С (`Индекс ОПС`, `Заводской номер`, `Дата документа`, `Текущее показание`, `Номенклатура`, `Код ОКЕИ`), числа с неразрывными пробелами разрядов (`"21 500,45"`), даты `DD.MM.YYYY`, хронологическую сортировку многомесячных пакетов, антифрод **AF-1** и пакетный пересчёт аномалий `recalculate_anomalies_for_targets`.

### 6.3. Реализованный функциональный контур и направления масштабирования

1. **Полнота паспортизации (`Data Completeness`) и многоуровневый индекс `0..100`:** расчёт `passport_completeness_pct` по карточкам после первичной выгрузки из `1С` (~`85%` по филиалам УФПС, контроль порога `< 90%`), выделение **теплоснабжения** в отдельный главный контур скоринга и отображение шкалы `0..100` на 4 уровнях (`РФ → Макрорегион → УФПС → ОПС`).
2. **Контур договоров ТСО и печатные Акты:** учёт размещения в арендованных/жилых МКД vs собственных зданиях, контроль температурного графика ТСО ($T_{\text{подачи}} / T_{\text{обратки}}$) и формирование печатных **Актов осмотра / претензий в ТСО и УК** (`GET /api/v1/analytics/anomalies/{id}/act`).
3. **Единый конвейер `ml/` и `data/`:** проверка качества данных (`ml/data_quality.py`), каузальный расчёт признаков (`ml/feature_engineering.py`), 4-канальный статистический детектор, ресурсный `IsolationForest` (`directional`) и подбор инженерных мер `R01–R12` (`ml/recommendation_engine.py`, `ml/multi_resource_economics.py`).
4. **Лаконичный клиентский интерфейс (`frontend/`):** 5 ключевых управленческих экранов, фирменный стиль Почты России (`Golos Text`, `#1937FF`), печатный предпросмотр Актов и отсутствие визуального шума ежедневных обходов и бытового клининга.
