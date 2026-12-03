# Почта.ЭнергоПаспорт

[English](README.md) | **Русский**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![scikit-learn](https://img.shields.io/badge/ML-scikit--learn-F7931E?logo=scikitlearn&logoColor=white)](https://scikit-learn.org/)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![Tests](https://img.shields.io/badge/Tests-499%20passed-22C55E)](#тестирование-и-качество)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Full-stack веб-платформа цифровой паспортизации объектов недвижимости, управления энергоэффективностью (**261-ФЗ / ГОСТ Р ИСО 50001**) и эксплуатационного контроля распределённой сети отделений почтовой связи (масштаб **30 000+ объектов**).

> Проект разработан командой **Buut.** в рамках всероссийского хакатона **PostCode Challenge 2.0** (Почтатех × Университет Иннополис) — **Топ-17% (14 место из 84 команд)**.

---

## Ключевые возможности

1. **Цифровая паспортизация и контроль полноты данных (`Data Completeness`):**
   - 4-уровневая иерархия сети (`РФ → Макрорегион → УФПС → ОПС`), учёт типа владения (`собственное здание` vs `аренда / МКД`), конструктива, оборудования с расчётом внутренних теплопритоков и автоматическая маркировка филиалов с полнотой паспортов `< 90%`.
2. **Честное сравнение с погодной нормализацией (ГСОП):**
   - Теплоснабжение выделено в главный контур; электроэнергия (включая климатический учёт `electric_heating`), ХВС, ГВС и газ оцениваются раздельно.
   - Нормализация по градусо-суткам отопительного периода (**ГСОП**, база `20 °C`) и подбор когорты «отделений-близнецов» обеспечивают справедливое сравнение объектов из разных климатических зон (от Мурманска до Сочи) по шкале **`0–100`** и классам **`A–E`**.
3. **Независимый ML-конвейер и экономика мер (`R01–R12` + «Что если»):**
   - Стадийный конвейер: контроль качества рядов (`Data Quality`), каузальная инженерия признаков, 4-канальный статистический детектор, ресурсный `Isolation Forest` (`directional`) и матрица применимости инженерных мер `R01–R12` (`GET /api/v1/analytics/ml-diagnostics`) с предпрогревом и кешированием по `SHA-256`.
   - Симулятор окупаемости («Что если») для расчёта ROI погодозависимой автоматики (**ПЗА ≤ 12 мес.**) и беззатратных организационных мер (`CAPEX = 0 ₽`) с масштабированием эффекта на 30 000 ОПС.
4. **Интеграция с 1С:Предприятие 8.3 и печатные Акты по ГОСТу:**
   - Двусторонний обмен с **1С**: нативный **XML `EnterpriseData 1.16`** (`<Документ.ПоступлениеТоваровУслуг>`, коды ОКЕИ `245`/`233`/`113`, детерминированные `UUIDv5`), 3-листовой **Excel** (`.xlsx`) и **CSV** (`UTF-8 BOM` / автодекодирование `Windows-1251` и русских заголовков 1С) с защитой от CSV/Excel Formula Injection и XXE.
   - Автоматическая генерация строгих чёрно-белых печатных **Актов осмотра / претензий в ТСО и УК** формата **A4 по ГОСТ Р 7.0.97-2016** (`HTML` с предпросмотром в модальном окне + `XLSX`).
5. **ИИ-консультант, кириллический OCR и контур ИБ:**
   - ИИ-ассистент энергоменеджера с опорой на фактические данные БД (`GigaChat`, `Ollama / Qwen2.5`, `DeepSeek` или автономный `local_fallback`) и защитой от prompt-injection.
   - Локальное распознавание фото счётчиков и квитанций на CPU (`RapidOCR` + `eslav_PP-OCRv5`; готовые образцы в `data/sample_receipts/`).
   - 5 ролей RBAC (`JWT`), антифрод-правила **AF-1 / AF-2** (корректировки задним числом и фиктивное закрытие заявок), rate-limiting и неизменяемый журнал аудита ИБ.

---

## Скриншоты интерфейса

| Паспорт ОПС и 4-уровневый рейтинг (0–100) | ML-диагностика (Data Quality + Isolation Forest) |
| :---: | :---: |
| ![Паспорт объекта и рейтинг](docs/screenshots/passport_overview.png) | ![ML-диагностика по ресурсам](docs/screenshots/ml_diagnostics.png) |
| **Печатный Акт А4 (ГОСТ Р 7.0.97-2016)** | **ИИ-помощник энергоменеджера (GigaChat)** |
| ![Печатный Акт ГОСТ А4](docs/screenshots/gost_act_a4.png) | ![ИИ-помощник энергоменеджера](docs/screenshots/ai_assistant.png) |

---

## Технологический стек

| Слой | Технологии |
| :--- | :--- |
| **Frontend** | `React 18`, `TypeScript 5`, `Vite 5`, `Tailwind CSS`, `Recharts`, `@tanstack/react-query`, `Lucide Icons` |
| **Backend** | `Python 3.12`, `FastAPI`, `SQLAlchemy 2.0`, `Pydantic v2`, `PostgreSQL 16`, `OpenPyXL`, `JWT / bcrypt` |
| **ML & OCR** | `scikit-learn` (`IsolationForest`), `NumPy`, `RapidOCR` (`ONNX Runtime`, `eslav_PP-OCRv5`), `Pillow` |
| **Интеграции** | `1С EnterpriseData 1.16 XML`, `Excel / CSV`, `ГОСТ Р 7.0.97-2016 HTML`, `GigaChat` / `Ollama` / `DeepSeek` |
| **Инфраструктура и QA** | `Docker Compose`, `Nginx`, `Caddy` (HTTPS), `OpenAPI 3.1`, `pytest` (`314` тестов), `unittest` (`185` тестов) |

---

## Быстрый запуск (Docker Compose)

```bash
cp .env.example .env
docker compose up --build
```

- **Веб-интерфейс:** `http://localhost:3000`
- **REST API (Swagger / OpenAPI 3.1):** `http://localhost:8000/docs`
- **Healthcheck:** `http://localhost:8000/api/v1/health`

При первом старте база автоматически наполняется синтетическим демо-набором (`60 ОПС × 18 мес.`, `4 158` показаний, 4 макрорегиона/УФПС, паспорта с полнотой ~`85%`, приборы учёта, тарифы и эталонные инциденты). Все ФИО, адреса и реквизиты синтетические.

> **Демо-режим:** при `DEMO_MODE=true` в шапке доступны быстрый переключатель 5 ролей и кнопка **«Сброс демо»** (`30×12`, `60×18` или `100×24` ОПС). Без ключей внешних LLM ассистент штатно работает в автономном режиме `local_fallback`.

### Ролевая модель (RBAC)

| Роль | Код роли | Демо-логин | Полномочия |
| :--- | :--- | :--- | :--- |
| **Сотрудник ОПС** | `office_staff` | `operator_190013` | Просмотр сводки и паспортов, ввод показаний, фото-OCR счётчиков, закрытие работ |
| **Руководитель АХО/АХД** | `office_manager` | `head_190013` | Редактирование паспортов и оборудования, импорт/экспорт `1С`, планирование работ и поверок |
| **Служба эксплуатации / СБ / ИТ** | `maintenance_service` | `eng_service` | Разбор аномалий и антифрода, смена статусов, печатные Акты в ТСО/УК, журнал аудита ИБ |
| **Региональный менеджер (УФПС)** | `regional_manager` | `reg_director_nw` | Многоуровневые рейтинги `0–100`, контроль полноты паспортов, «Что если» (ПЗА ≤ 12 мес.) |
| **Администратор системы** | `admin` | `sys_admin` | Управление тарифами, справочниками, пользовательскими полями, сброс демо и полный аудит |

---

## Тестирование и качество

В репозитории поддерживаются **`499` автотестов** (`314` интеграционных и E2E-тестов `pytest` + `185` модульных тестов `ml/` и `data/`):

```bash
# Модульные тесты ML-ядра, Data Quality, Isolation Forest, экономики и OCR (185 тестов)
python -B -m unittest discover -s ml/tests -p "test_*.py"

# Полный прогон Backend API, RBAC, 1С XML/CSV/XLSX, ИБ (AF-1/AF-2, JWT, Prompt-Injection) и OpenAPI (314 тестов)
DEMO_DEFAULT_PASSWORD=test-demo-pwd pytest backend/tests -q
```

Инструкция по локальному запуску без Docker приведена в [`frontend/README.md`](frontend/README.md) и разделе 2.3 [`docs/technical_documentation.md`](docs/technical_documentation.md).

---

## Структура репозитория и документация

- **`frontend/`** — клиентское приложение (`React 18`, `TypeScript`, `Vite`, `Tailwind CSS`, `Recharts`) · [Руководство](frontend/README.md)
- **`backend/`** — серверное API (`FastAPI`, `SQLAlchemy 2.0`, `PostgreSQL 16`, `pytest`) · [Чек-лист модуля](backend/AGENTS.md)
- **`ml/`** — ML-конвейер детекции аномалий, экономики мер `R01–R12` и локальный OCR · [Интеграционный контракт](ml/INTEGRATION_CONTRACT.md) · [Отчёт валидации](ml/EVALUATION_REPORT.md)
- **`data/`** — генераторы синтетической сети ОПС и тестовых квитанций OCR · [Документация генераторов](data/README.md)
- **`docs/`** — системная документация:
  - [Архитектура, схема БД и RBAC](docs/architecture.md)
  - [Полная техническая документация](docs/technical_documentation.md)
  - [Спецификация REST API (OpenAPI 3.1)](docs/openapi.yaml)
  - [Спецификация ML и синтетических данных](docs/ml-spec.md)

<details>
<summary>Схема архитектуры системы</summary>

```mermaid
flowchart LR
    UI["React 18 + TypeScript SPA\n(Vite, Tailwind CSS, Recharts)"]
    API["FastAPI REST API\nRBAC / JWT / Audit / Rate-Limit"]
    DB[("PostgreSQL 16\n(SQLAlchemy 2.0)")]
    ML["ML-конвейер (ml/)\nData Quality → Features →\n4-ch Stat + Isolation Forest → R01–R12"]
    OCR["Локальный OCR (CPU)\nRapidOCR + eslav_PP-OCRv5"]
    EXT["Интеграции\n1С EnterpriseData 1.16 XML / XLSX / CSV\nАкты ГОСТ Р 7.0.97-2016 · GigaChat / Ollama"]

    UI <-->|"REST / OpenAPI 3.1"| API
    API <--> DB
    API --> ML
    API --> OCR
    API <--> EXT
```

</details>

## Команда Buut.

| Участник | Роль | Вклад в проект |
| :--- | :--- | :--- |
| [@Zixail](https://github.com/Zixail) | **Team Lead / Architect & DevOps** | Руководство командой, архитектура, БД и API-контракт, интеграции (`1С`, Акты ГОСТ, ИИ-ассистент), ИБ и инфраструктура |
| [@g0d-damn](https://github.com/g0d-damn) | **Backend Engineer** | Аналитическое ядро, 4-уровневый рейтинг, жизненный цикл аномалий, тарифы, мониторинг поверок и автотесты `pytest` |
| [@GlebUsalt](https://github.com/GlebUsalt) | **Frontend Engineer** | Интерфейс на `React + TypeScript`: дашборд сети, паспорта ОПС, графики аналитики, разбор аномалий и ролевой доступ |
| [@avlf](https://github.com/avlf) | **ML & Data Engineer** | ML-конвейер (`Isolation Forest` + стат. детектор), генератор синтетики, симулятор «Что если», локальный OCR и тесты `ml/` |

## Лицензия

Проект распространяется под лицензией [MIT](LICENSE).
