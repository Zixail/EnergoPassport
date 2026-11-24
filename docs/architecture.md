# Архитектура веб-сервиса «Почта.ЭнергоПаспорт»

> Единая система цифровой паспортизации, энергоменеджмента (261-ФЗ / ГОСТ Р ИСО 50001) и управления эксплуатацией сети отделений почтовой связи (ОПС).

---

## 1. Ключевые архитектурные принципы

1. **Цифровая паспортизация сети объектов (масштаб 30 000+ ОПС):** карточка отделения хранит технический паспорт здания (климатическая зона и ГСОП региона, материал стен, окна, пристройки, тип теплоснабжения, штат, посещаемость и состав оборудования с его **теплоотдачей в помещение**).
2. **Когортное сравнение «близнецов» и погодная нормализация:**
   - Система формирует **когорты сопоставимых отделений** (схожая площадь, конструктив, оборудование и график) и нормирует потребление по **градусо-суткам отопительного периода (ГСОП)** и внутренним теплопритокам от техники и людей.
   - Это исключает ложные выводы о «случайной экономии» на фоне тёплой погоды при оценке эффекта ремонтов и автоматики.
3. **Аналитика в разрезе профильных служб:**
   - **Эксплуатация (АХД):** выявление перетопов, теплопотерь ограждающих конструкций, утечек ХВС/ГВС, взаимодействие с УК/ТСО, календарь ТО и поверок счётчиков.
   - **Безопасность (СБ / ИБ):** детекция несанкционированных подключений к электросети ОПС, аномального ночного энергопотребления после закрытия отделения и неизменяемый `AuditLog` правок данных.
   - **ИТ-служба:** контроль энергопотребления и тепловыделения серверных шкафов, ИБП и кассовых терминалов.
   - **HR и сеть ОПС:** мониторинг микроклимата, графика уборок и удельных показателей на 1 посетителя.
4. **Гибкие справочники без программиста (No-Code):** настраиваемые справочники видов ресурсов, работ, типов зданий и оборудования + пользовательские поля (`custom_fields` в `JSONB` с валидацией типов `text | number | date | boolean`).
5. **Локальный и отечественный ИИ с автономным резервом:** объяснимая физико-статистическая модель + локальный OCR (`RapidOCR`) + чат-ассистент с поддержкой `Ollama` (`Qwen2.5`), `GigaChat` и `DeepSeek` и детерминированным локальным fallback-режимом.

---

## 2. Структура монорепозитория

```text
PostCode/
├── docker-compose.yml        # Запуск одной командой: db + backend + frontend
├── .env.example              # Шаблон переменных окружения
├── docs/
│   ├── architecture.md       # Архитектура, схема БД и ролевая модель
│   ├── openapi.yaml          # Спецификация REST API (OpenAPI 3.1)
│   └── ml-spec.md            # Контракты модулей аналитики, синтетики и OCR
├── backend/                  # FastAPI + SQLAlchemy 2.0 + PostgreSQL/SQLite + pytest
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py           # Точка входа FastAPI + CORS + Swagger (/docs)
│   │   ├── config.py         # Настройки окружения
│   │   ├── database.py       # Подключение к СУБД
│   │   ├── models.py         # ORM-модели БД
│   │   ├── schemas.py        # Pydantic v2 схемы
│   │   ├── rbac.py           # 5 ролей + аудит действий
│   │   ├── routers/          # REST-роутеры по доменам
│   │   └── services/         # Аналитический движок, ИИ-ассистент, импорт/экспорт
│   └── tests/                # Автотесты API
├── frontend/                 # React 18 + Vite + TypeScript + Tailwind + Recharts
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── src/
│       ├── api/              # Типизированный клиент REST API
│       ├── components/       # Общие UI-компоненты и панель ИИ-помощника
│       └── App.tsx           # Основное рабочее пространство
├── ml/                       # Автономные модули аналитики и распознавания
│   ├── passport_benchmark.py # Погодная нормализация ГСОП, поиск «близнецов» и аномалий
│   ├── what_if_simulator.py  # Сценарное моделирование («Что если») и окупаемость
│   └── receipt_ocr.py        # Распознавание фото счётчиков и квитанций в JSON
└── data/
    └── generate_seed.py      # Генератор синтетического набора данных сети ОПС
```

---

## 3. Схема базы данных (PostgreSQL 16 / SQLAlchemy 2.0)

### 3.1. Регионы и климат (`regions`)
| Поле | Тип | Описание |
| :--- | :--- | :--- |
| `id` | `SERIAL PK` | ID региона |
| `code` | `VARCHAR(16) UNIQUE` | Код субъекта/макрорегиона (`RU-MOW`, `RU-SPE`, `RU-MUR`, `RU-KDA`) |
| `name` | `VARCHAR(128)` | Название (`г. Санкт-Петербург и ЛО`, `Мурманская область`, `Краснодарский край / Сочи`) |
| `climate_zone` | `VARCHAR(64)` | Климатическая зона (`north`, `temperate`, `south`, `continental`) |
| `base_indoor_temp_c` | `FLOAT` | Нормативная температура внутри ОПС (обычно `20.0 °C`) |
| `heating_season_days` | `INT` | Длительность отопительного периода (сут/год) |

### 3.2. Реестр и цифровой паспорт отделений (`post_offices`)
| Поле | Тип | Описание |
| :--- | :--- | :--- |
| `id` | `SERIAL PK` | Внутренний ID объекта |
| `postal_code` | `VARCHAR(12) UNIQUE` | Индекс ОПС (`190000`, `183038`, `354000` и т.д.) |
| `name` | `VARCHAR(200)` | Наименование (`ОПС № 190000 Центральное`) |
| `region_id` | `INT FK -> regions.id` | Регион филиала |
| `office_type` | `VARCHAR(64)` | Код из справочника (`urban_standard`, `rural`, `sorting_hub`, `mkd_builtin`, `standalone`) |
| `address` | `VARCHAR(300)` | Полный адрес (синтетический/обезличенный) |
| `lat`, `lon` | `FLOAT` | Координаты для карты сети |
| `area_sqm` | `FLOAT` | Общая площадь, м² |
| `ceiling_height_m` | `FLOAT` | Высота потолков, м (объём отапливаемого воздуха) |
| `floors_total`, `floor_num` | `INT` | Этажность здания и этаж расположения ОПС |
| `wall_material` | `VARCHAR(64)` | Код материала стен (`brick`, `panel`, `wood`, `monolith`) |
| `window_type` | `VARCHAR(64)` | Тип окон (`wood_old`, `pvc_single`, `pvc_energy`) |
| `has_cold_extension` | `BOOLEAN` | Наличие холодной пристройки / неотапливаемого тамбура |
| `heating_source` | `VARCHAR(64)` | Теплоснабжение (`central_tso`, `own_gas_boiler`, `electric_heating`) |
| `has_weather_automation`| `BOOLEAN` | Установлена ли погодозависимая автоматика (ПЗА) |
| `work_hours_per_week` | `FLOAT` | Часов работы отделения в неделю |
| `staff_count` | `INT` | Численность смены сотрудников |
| `monthly_visitors` | `INT` | Среднемесячная посещаемость (чел/мес) |
| `responsible_name` | `VARCHAR(128)` | ФИО ответственного (вымышленное, с пометкой синтетики) |
| `responsible_phone` | `VARCHAR(32)` | Контактный телефон (синтетический) |
| `photo_url` | `VARCHAR(300)` | Фото объекта (заглушка/локальный ассет) |
| `floor_plan_json` | `JSONB` | Опциональная схема зон помещения (зал, серверная, склад, узел ввода) |
| `custom_fields` | `JSONB` | Значения динамических пользовательских полей без программиста |

### 3.3. Оборудование паспорта ОПС (`office_equipment`)
| Поле | Тип | Описание |
| :--- | :--- | :--- |
| `id` | `SERIAL PK` | ID записи оборудования |
| `office_id` | `INT FK -> post_offices.id`| Отделение |
| `category` | `VARCHAR(64)` | Категория из справочника (`lighting`, `it_server`, `hvac`, `thermal_curtain`, `cash_desk`, `heater`) |
| `name` | `VARCHAR(160)` | Модель/название (`Светильники ЛПО 4x18`, `Серверный шкаф ОПС`, `Тепловая завеса 6 кВт`) |
| `quantity` | `INT` | Количество единиц |
| `power_kw` | `FLOAT` | Номинальная мощность 1 ед., кВт |
| `avg_hours_per_day` | `FLOAT` | Среднее время работы в сутки, ч |
| `heat_emission_ratio` | `FLOAT` | Доля мощности, переходящая в нагрев помещения (`0.0`..`1.0`, обычно `0.7–0.95`) |
| `condition_status` | `VARCHAR(32)` | Состояние (`ok`, `wear`, `needs_replacement`) |
| `custom_fields` | `JSONB` | Пользовательские параметры оборудования |

### 3.4. Ресурсы, тарифы, счётчики и показания (`resource_types`, `tariffs`, `meters`, `meter_readings`)
- **`resource_types`**: `id`, `code` (`electricity`, `heat`, `cold_water`, `hot_water`, `gas` + любые добавленные пользователем), `name`, `unit` (`кВт·ч`, `Гкал`, `м³`), `is_custom`.
- **`tariffs`**: `id`, `region_id`, `resource_type_id`, `price_per_unit_rub`, `night_price_rub` (опц.), `valid_from`.
- **`meters`**: `id`, `office_id`, `resource_type_id`, `serial_number`, `install_location`, `installed_at`, `next_verification_date` (контроль сроков поверки!), `is_active`.
- **`meter_readings`**:
  - `id`, `meter_id`, `office_id`, `resource_type_id`, `period` (`YYYY-MM`, индексировано);
  - `reading_value` (абсолютное показание счётчика), `consumption` (расход за период `>= 0`), `night_Share_pct` (доля ночного расхода `0..100%` — для детекции майнинга/забытых обогревателей!);
  - `outdoor_temp_c` (средняя температура воздуха снаружи за этот месяц в регионе), `indoor_temp_c` (опц. средняя температура в зале — для детекции перетопа/недотопа);
  - `cost_rub` (рассчитанная стоимость по тарифу региона), `source` (`manual`, `excel_import`, `ocr`), `created_by`, `created_at`.

### 3.5. Аномалии и объяснимые рекомендации (`anomalies`)
| Поле | Тип | Описание |
| :--- | :--- | :--- |
| `id` | `SERIAL PK` | ID инцидента перерасхода |
| `office_id` | `INT FK -> post_offices.id`| Отделение |
| `resource_type_id` | `INT FK` | Ресурс (`electricity`, `heat`, `cold_water`...) |
| `period` | `VARCHAR(7)` | Период (`YYYY-MM`) |
| `severity` | `VARCHAR(16)` | `low`, `medium`, `high`, `critical` |
| `target_department` | `VARCHAR(32)` | Кому адресовано: `maintenance` (АХД), `security` (СБ/ИБ), `it` (ИТ), `hr` (HR) |
| `anomaly_code` | `VARCHAR(64)` | Тип (`illegal_tap_mining`, `overheat_open_windows`, `envelope_heat_loss`, `water_leak`, `it_no_sleep`) |
| `actual_value` | `FLOAT` | Фактический расход |
| `expected_twin_value` | `FLOAT` | Эталонный расход по когорте «близнецов» с погодной поправкой |
| `overconsumption_pct` | `FLOAT` | Превышение над эталоном, % |
| `potential_saving_rub_month` | `FLOAT` | Оценка потерь / экономии в месяц, ₽ |
| `potential_saving_rub_year` | `FLOAT` | Оценка эффекта в год, ₽ |
| `explanation_ru` | `TEXT` | Человекопонятное объяснение физики/причины отклонения |
| `recommended_action_ru` | `TEXT` | Конкретная рекомендация (претензия в УК, проверка сети СБ, ПЗА, замена окон и т.д.) |
| `est_capex_rub` | `FLOAT` | Оценка затрат на устранение, ₽ (`0` для организационных мер) |
| `payback_months` | `FLOAT` | Срок окупаемости меры, мес. |
| `status` | `VARCHAR(24)` | `open`, `in_progress`, `resolved`, `false_positive` |

### 3.6. Графики и журналы работ (`maintenance_tasks`)
- `id`, `office_id`, `task_type` (`cleaning` — уборка, `maintenance` — плановое ТО, `verification` — поверка счётчика, `repair` — ремонт), `title`, `contractor_name` (подрядчик / АХД), `scheduled_date`, `completed_date`, `status` (`planned`, `overdue`, `done`), `cost_rub`, `linked_anomaly_id` (опц.), `notes`, `custom_fields` (`JSONB`).

### 3.7. Гибкие справочники и кастомные поля без программиста (`dictionaries`, `custom_field_defs`)
- **`dictionaries`**: `id`, `dict_group` (`office_type`, `wall_material`, `equipment_category`, `work_type`), `code`, `label`, `meta_json`, `is_system`.
- **`custom_field_defs`**: `id`, `entity_type` (`post_office`, `equipment`, `maintenance_task`, `resource_type`), `field_key`, `field_label`, `field_type` (`text`, `number`, `date`, `boolean`), `is_required`.

### 3.8. Пользователи и неизменяемый аудит-лог (`users`, `audit_logs`)
- **`users`**: `id`, `username`, `full_name`, `role` (`office_staff`, `office_manager`, `maintenance_service`, `regional_manager`, `admin`), `region_id` (опц.), `office_id` (опц.), `password_hash`.
- **`audit_logs`**: `id`, `timestamp`, `user_role`, `username`, `action` (`reading_created`, `reading_updated`, `tariff_changed`, `custom_field_added`), `entity_type`, `entity_id`, `diff_json`, `ip_masked`.

---

## 4. Ролевая матрица доступа (RBAC)

| Возможность | Сотрудник ОПС (`office_staff`) | Руководитель ОПС (`office_manager`) | Служба эксплуатации / СБ / ИТ (`maintenance_service`) | Региональный менеджер (`regional_manager`) | Администратор (`admin`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Карточка и паспорт своего ОПС | Чтение | Чтение + Правка | Чтение + Оборудование | Все ОПС региона | Полный доступ |
| Ввод показаний / OCR фото квитанции | Своё ОПС | Своё ОПС | Чтение | Импорт/Экспорт региона | Полный доступ |
| Журналы уборок, ТО, поверок, ремонтов | Отметка выполнения | Планирование ОПС | Все объекты + Подрядчики | Контроль просрочек | Полный доступ |
| Когортная аналитика, «близнецы», «Что если» | Базовая сводка | Своё ОПС vs Эталон | Аномалии и причины | Вся сеть / Регионы / ₽ | Полный доступ |
| Справочники, пользовательские поля, Тарифы, Аудит | — | — | Чтение справочников | Чтение тарифов | Настройка No-Code + Аудит |

> **Демо-режим:** при `DEMO_MODE=true` в `.env` бэкенд дополнительно принимает заголовок `X-Demo-Role` для быстрого переключения активной роли из верхней панели интерфейса.
