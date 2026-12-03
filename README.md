# Pochta.EnergoPassport

**English** | [Русский](README.ru.md)

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![scikit-learn](https://img.shields.io/badge/ML-scikit--learn-F7931E?logo=scikitlearn&logoColor=white)](https://scikit-learn.org/)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![Tests](https://img.shields.io/badge/Tests-499%20passed-22C55E)](#testing--quality)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Full-stack web platform for digital real estate passporting, energy efficiency management (**ISO 50001 / Russian Federal Law 261-FZ**), and operational monitoring across a distributed network of **30,000+ Russian Post offices**.

> Built by **Team Buut.** at the **PostCode Challenge 2.0** national hackathon (PochtaTech × Innopolis University) — **Top 17% (14th out of 84 teams)**.

---

## Key Features

1. **Digital Real Estate Passporting & Data Completeness:**
   - 4-tier network hierarchy (`Country → Macroregion → Regional Branch → Post Office`), ownership classification (`owned building` vs `rented / residential MKD`), building envelope and equipment registry with internal heat gain calculation, and automated flagging of branches below the `90%` data reliability threshold.
2. **Climate-Normalized Fair Benchmarking (HDD):**
   - Heating is modeled as the primary contour; electricity (including climate-adjusted `electric_heating`), cold water, hot water, and gas are tracked separately.
   - Normalization by Heating Degree Days (**HDD**, `20 °C` base) and peer "twin-office" cohorts enables fair `0–100` scoring (`A–E` classes) across drastically different climates (e.g., Murmansk vs Sochi) and building sizes.
3. **Standalone ML Pipeline & Measure Economics (`R01–R12` + What-If Simulator):**
   - Staged pipeline: time-series `Data Quality` checks, causal feature engineering, 4-channel statistical detector, directional per-resource `Isolation Forest`, and engineering measure applicability matrix `R01–R12` (`GET /api/v1/analytics/ml-diagnostics`) with `SHA-256` caching and startup warm-up.
   - Interactive ROI / What-If simulator for weather-compensated heating automation (**payback ≤ 12 months**) and zero-CAPEX operational measures, with network-wide scaling to 30,000 facilities.
4. **1C:Enterprise 8.3 Integration & Printable GOST A4 Acts:**
   - Bidirectional **1C** exchange: native **`EnterpriseData 1.16` XML** (`<Документ.ПоступлениеТоваровУслуг>`, OKEI unit codes `245`/`233`/`113`, deterministic `UUIDv5`), 3-sheet **Excel** (`.xlsx`), and **CSV** (`UTF-8 BOM` / auto-decoding `Windows-1251` and Russian 1C headers) with XXE and Formula Injection protection.
   - Automated generation of strict monochrome **A4 inspection & utility-claim Acts** compliant with **GOST R 7.0.97-2016** (in-app A4 preview modal + `XLSX` export).
5. **AI Energy Assistant, Local Cyrillic OCR & Security Contour:**
   - Data-grounded AI assistant (`GigaChat`, `Ollama / Qwen2.5`, `DeepSeek`, or offline `local_fallback`) with prompt-injection sanitization.
   - Local CPU-based OCR for meter photos and utility bills (`RapidOCR` + `eslav_PP-OCRv5`; sample fixtures in `data/sample_receipts/`).
   - 5-role RBAC (`JWT`), anti-fraud rules **AF-1 / AF-2** (retroactive tampering and fictitious ticket closures), rate limiting, and an immutable security audit log.

---

## Interface Screenshots

| Facility Passport & 4-Tier Score (0–100) | ML Diagnostics (Data Quality + Isolation Forest) |
| :---: | :---: |
| ![Facility Passport and Score](docs/screenshots/passport_overview.png) | ![ML Diagnostics per Resource](docs/screenshots/ml_diagnostics.png) |
| **Printable GOST R 7.0.97-2016 A4 Act** | **AI Energy Manager Assistant (GigaChat)** |
| ![Printable GOST A4 Act](docs/screenshots/gost_act_a4.png) | ![AI Energy Assistant](docs/screenshots/ai_assistant.png) |

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | `React 18`, `TypeScript 5`, `Vite 5`, `Tailwind CSS`, `Recharts`, `@tanstack/react-query`, `Lucide Icons` |
| **Backend** | `Python 3.12`, `FastAPI`, `SQLAlchemy 2.0`, `Pydantic v2`, `PostgreSQL 16`, `OpenPyXL`, `JWT / bcrypt` |
| **ML & OCR** | `scikit-learn` (`IsolationForest`), `NumPy`, `RapidOCR` (`ONNX Runtime`, `eslav_PP-OCRv5`), `Pillow` |
| **Integrations** | `1C EnterpriseData 1.16 XML`, `Excel / CSV`, `GOST R 7.0.97-2016 HTML`, `GigaChat` / `Ollama` / `DeepSeek` |
| **Infra & QA** | `Docker Compose`, `Nginx`, `Caddy` (HTTPS), `OpenAPI 3.1`, `pytest` (`314` tests), `unittest` (`185` tests) |

---

## Quick Start (Docker Compose)

```bash
cp .env.example .env
docker compose up --build
```

- **Web UI:** `http://localhost:3000`
- **REST API (Swagger / OpenAPI 3.1):** `http://localhost:8000/docs`
- **Healthcheck:** `http://localhost:8000/api/v1/health`

On first launch, the database is automatically seeded with a synthetic dataset (`60 offices × 18 months`, `4,158` meter readings, 4 macroregions/branches, ~`85%` passport completeness, meters, tariffs, and benchmark anomalies). All names, addresses, and contract numbers are synthetic.

> **Demo Mode:** With `DEMO_MODE=true`, the header exposes a 5-role switcher and a **Reset Demo** preset (`30×12`, `60×18`, or `100×24` offices). Without external LLM API keys, the assistant runs offline in `local_fallback` mode with zero 500 errors.

### Role-Based Access Control (RBAC)

| Role | Role Code | Demo Login | Permissions |
| :--- | :--- | :--- | :--- |
| **Post Office Staff** | `office_staff` | `operator_190013` | View network summary & passports, submit readings, meter OCR, close tasks |
| **Facility Manager** | `office_manager` | `head_190013` | Edit facility passports & equipment, 1C import/export, schedule maintenance & verifications |
| **Engineering / Security / IT** | `maintenance_service` | `eng_service` | Investigate anomalies & anti-fraud alerts, generate GOST Acts, view security audit log |
| **Regional Manager** | `regional_manager` | `reg_director_nw` | 4-tier `0–100` rankings, passport completeness tracking, What-If ROI simulator |
| **System Administrator** | `admin` | `sys_admin` | Manage regional tariffs, dictionaries, custom fields, demo reset, and full audit |

---

## Testing & Quality

The repository includes **`499` automated tests** (`314` backend integration/E2E `pytest` tests + `185` `ml/` & `data/` unit tests):

```bash
# Unit tests for ML pipeline, Data Quality, Isolation Forest, economics & OCR (185 tests)
python -B -m unittest discover -s ml/tests -p "test_*.py"

# Full Backend API, RBAC, 1C XML/CSV/XLSX, Security (AF-1/AF-2, JWT, Prompt-Injection) & OpenAPI suite (314 tests)
DEMO_DEFAULT_PASSWORD=test-demo-pwd pytest backend/tests -q
```

For local non-Docker development, see [`frontend/README.md`](frontend/README.md) and Section 2.3 of [`docs/technical_documentation.md`](docs/technical_documentation.md).

---

## Repository Structure & Documentation

- **`frontend/`** — Client SPA (`React 18`, `TypeScript`, `Vite`, `Tailwind CSS`, `Recharts`) · [Guide](frontend/README.md)
- **`backend/`** — REST API (`FastAPI`, `SQLAlchemy 2.0`, `PostgreSQL 16`, `pytest`) · [Module Checklist](backend/AGENTS.md)
- **`ml/`** — Anomaly detection pipeline, `R01–R12` measure economics, and local OCR · [Integration Contract](ml/INTEGRATION_CONTRACT.md) · [Evaluation Report](ml/EVALUATION_REPORT.md)
- **`data/`** — Synthetic office network & OCR test receipt generators · [Generator Docs](data/README.md)
- **`docs/`** — System documentation *(in Russian)*:
  - [Architecture, DB Schema & RBAC](docs/architecture.md)
  - [Full Technical Documentation](docs/technical_documentation.md)
  - [REST API Specification (OpenAPI 3.1)](docs/openapi.yaml)
  - [ML & Synthetic Data Specification](docs/ml-spec.md)

<details>
<summary>System Architecture Diagram</summary>

```mermaid
flowchart LR
    UI["React 18 + TypeScript SPA\n(Vite, Tailwind CSS, Recharts)"]
    API["FastAPI REST API\nRBAC / JWT / Audit / Rate-Limit"]
    DB[("PostgreSQL 16\n(SQLAlchemy 2.0)")]
    ML["ML Pipeline (ml/)\nData Quality → Features →\n4-ch Stat + Isolation Forest → R01–R12"]
    OCR["Local OCR (CPU)\nRapidOCR + eslav_PP-OCRv5"]
    EXT["Integrations\n1C EnterpriseData 1.16 XML / XLSX / CSV\nGOST R 7.0.97-2016 Acts · GigaChat / Ollama"]

    UI <-->|"REST / OpenAPI 3.1"| API
    API <--> DB
    API --> ML
    API --> OCR
    API <--> EXT
```

</details>

## Team Buut.

| Member | Role | Contributions |
| :--- | :--- | :--- |
| [@Zixail](https://github.com/Zixail) | **Team Lead / Architect & DevOps** | Team leadership, system architecture, DB & API contract, integrations (`1C`, GOST Acts, AI assistant), security & infra |
| [@g0d-damn](https://github.com/g0d-damn) | **Backend Engineer** | Analytics engine, 4-tier scoring, anomaly lifecycle, tariffs, meter verification monitoring, and `pytest` suites |
| [@GlebUsalt](https://github.com/GlebUsalt) | **Frontend Engineer** | `React + TypeScript` UI: network traffic-light dashboard, facility passports, analytics charts, anomaly triage & RBAC views |
| [@avlf](https://github.com/avlf) | **ML & Data Engineer** | ML pipeline (`Isolation Forest` + statistical detector), synthetic data generator, What-If simulator, local OCR & `ml/` tests |

## License

This project is licensed under the [MIT License](LICENSE).
