# PreLoop

**English** | [简体中文](README.zh-CN.md)

[![Python](https://img.shields.io/badge/Python-3.12--3.13-3776AB?logo=python&logoColor=white)](backend/pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](backend/app/entry/main.py)
[![Vue 3](https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vuedotjs&logoColor=white)](frontend/portal/package.json)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)](package.json)
[![MySQL](https://img.shields.io/badge/MySQL-8.4-4479A1?logo=mysql&logoColor=white)](docker/local/compose.yaml)
[![Redis](https://img.shields.io/badge/Redis-7.4-DC382D?logo=redis&logoColor=white)](docker/local/compose.yaml)
[![MinIO](https://img.shields.io/badge/MinIO-Object_Storage-C72E49?logo=minio&logoColor=white)](docker/local/compose.yaml)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](docker/prod/compose.yaml)

An AI-powered technical interview preparation platform that closes the loop from structured learning routes and practice drills to bank-grounded adaptive mock interviews and diagnostic reports.

## What This Does

Technical interview prep is usually scattered across video playlists, static question lists, and generic AI chatbots that invent unrealistic prompts. **PreLoop** unifies the entire preparation cycle into a single full-stack platform with two dedicated Vue 3 web apps backed by a modular FastAPI service:

`Learning Routes -> Question Practice -> Mistake Notebook -> AI Mock Interview -> Diagnostic Report -> Targeted Review`

| Application | Target Users | Core Capabilities |
|---|---|---|
| **Student Portal** (`frontend/portal`) | Learners & job seekers | Public home & live platform metrics, student registration/auth & onboarding, subject learning routes with cross-route episode progress tracking, question bank & sequential/random practice (instant objective grading + OpenAI-compatible LLM short-answer grading), tiered mistake notebook (3-consecutive-correct mastery), and end-to-end AI mock interviews (voice/text session, 1–2 adaptive follow-ups, unified post-interview scoring, 6-dimension report, PDF download, and history). |
| **Admin Console** (`frontend/admin`) | Content curators & operators | Operations dashboard (KPI cards, 7/30/90-day user growth, subject distribution, real-time student & admin activity feeds), subject & stage management with recycle-bin recovery, Bilibili course library (Excel preview & import), learning route builder, question bank review workflow & deduplicated Excel import, interview bank PDF parsing & keyword search, student management (CSV export & one-time temporary passwords), 9-group RBAC users/roles, audit logs, and platform settings. |

## System Architecture

```mermaid
flowchart TB
    subgraph Clients["Frontend Apps (npm workspaces)"]
        Portal["Student Portal - Vue 3 + TypeScript (:5173)"]
        Admin["Admin Console - Vue 3 + TypeScript (:5174)"]
        Shared["@yunshu/shared - Shared Types & Utilities"]
        Portal --> Shared
        Admin --> Shared
    end

    subgraph API["FastAPI Modular Monolith (backend :8000)"]
        PortalMod["Portal, Learning & Practice Modules"]
        InterviewMod["AI Interview Agent & PyMuPDF Report Engine"]
        AdminMod["Content, Dashboard, Students & System Modules"]
        Security["Argon2id Auth, Dual Session Cookies, CSRF & Rate Limiter"]
    end

    subgraph Infra["Infrastructure & External Services"]
        MySQL[("MySQL 8.4 - 34 Tables / Alembic 0001-0010")]
        Redis[("Redis 7.4 - Optional Cache")]
        MinIO[("MinIO - Private Bucket yszx-files")]
        LLM["OpenAI-Compatible LLM API (DeepSeek / Qwen / OpenAI / Ollama)"]
    end

    Portal -->|"/api proxy"| PortalMod
    Portal -->|"/api proxy"| InterviewMod
    Admin -->|"/api proxy"| AdminMod
    PortalMod --> Security
    InterviewMod --> Security
    AdminMod --> Security

    PortalMod --> MySQL
    PortalMod --> Redis
    PortalMod --> LLM
    InterviewMod --> MySQL
    InterviewMod --> LLM
    AdminMod --> MySQL
    AdminMod --> MinIO
    Security --> MySQL
```

In local development, both Vite dev servers proxy `/api` to FastAPI on `127.0.0.1:8000`. In production (`docker/prod/compose.yaml`), a single Nginx container serves the built Student Portal (`/`), Admin Console (`/admin/`), and reverse-proxies `/api/` to the backend container.

## Tech Stack

| Layer | Technology | Role / Design Choice |
|---|---|---|
| **Backend** | Python 3.13 (`>=3.12,<3.14`), FastAPI, Uvicorn, Pydantic Settings | Typed modular monolith managed with `uv` (`uv.lock`) for reproducible builds. |
| **Database & Migrations** | MySQL 8.4, SQLAlchemy 2.0 Core, Alembic | 34 relational tables across 10 explicit migrations (`0001`–`0010`), using logical relations without physical FK locks and zero startup auto-DDL. |
| **Cache & Object Storage** | Redis 7.4, MinIO | Ephemeral cache layer (`Redis`) paired with S3-compatible private bucket storage (`yszx-files`) for logos, avatars, and uploaded assets. |
| **AI & Document Engine** | OpenAI-compatible HTTP client, PyMuPDF (`pymupdf`), Web Speech API | Provider-agnostic LLM integration (DeepSeek, Qwen, Zhipu, OpenAI, or local Ollama), PDF interview question parsing, in-memory A4 PDF report generation, and browser STT/TTS. |
| **Frontend** | Vue 3.5 (`<script setup>`), TypeScript 5.9, Vite 7, Pinia, Vue Router, Element Plus | npm monorepo cleanly separating `@yunshu/portal`, `@yunshu/admin`, and `@yunshu/shared`. |
| **Auth & Security** | Argon2id (`argon2-cffi`), SHA-256 session digests, MySQL rate limits | Separate `HttpOnly` / `SameSite=Strict` cookies for students and admins, Origin + `X-Requested-With` CSRF checks, and atomic MySQL IP rate limiting. |
| **Quality & DevOps** | Ruff, pytest, httpx, `vue-tsc`, Makefile, Docker Compose | Single-command lint, format, unit test, typecheck, and dual production build via `make check`. |

## Project Structure

```text
AI-Interview/
├── backend/
│   ├── app/
│   │   ├── common/                 # Shared schemas, error types, responses, Excel helpers
│   │   ├── entry/                  # FastAPI app factory (main.py), settings, setup CLI
│   │   ├── infrastructure/         # DB/Redis/MinIO connections & 34-table SQLAlchemy metadata
│   │   └── modules/                # Feature modules:
│   │       ├── admin_auth/         # Admin Argon2id login, session cookies & IP rate limiting
│   │       ├── courses/            # Bilibili course library & Excel preview import
│   │       ├── dashboard/          # Operations KPIs, growth charts & activity feeds
│   │       ├── interviews/         # Admin interview question bank & PDF parsing
│   │       ├── portal/             # Student auth, home, learning routes, practice, LLM grading & AI interviews
│   │       ├── questions/          # Objective & short-answer question bank moderation
│   │       ├── routes/             # Learning route curation & ordering
│   │       ├── students/           # Student lifecycle, stats, CSV export & temp passwords
│   │       ├── subjects/           # Subjects, stages & soft-delete recycle bin
│   │       └── system/             # RBAC users/roles, audit logs & platform settings
│   ├── migrations/versions/        # Alembic migrations 0001_initial through 0010_interview_dynamic_followups
│   ├── tests/                      # 21 unit & isolated MySQL integration test modules
│   ├── .env.example                # Backend environment template
│   └── pyproject.toml              # Python dependencies & Ruff/pytest configuration
├── frontend/
│   ├── portal/                     # Student Portal SPA (Vue 3 + TypeScript, port 5173)
│   ├── admin/                      # Admin Console SPA (Vue 3 + TypeScript, port 5174)
│   └── shared/                     # Shared frontend package (@yunshu/shared)
├── docker/
│   ├── local/                      # Local MySQL 8.4, Redis 7.4 & MinIO Compose stack
│   └── prod/                       # Production Nginx + FastAPI + MySQL + Redis + MinIO Compose stack
├── scripts/                        # Schema exporter, content/route importers & SQL snapshots
├── docs/                           # Requirements, architecture design, module dev notes & Docker deployment guide
├── prototype/                      # Static HTML UI prototypes (portal & admin)
├── Makefile                        # Unified install, configure, migrate, dev server & check targets
└── package.json                    # Root npm workspaces configuration
```

## Getting Started

### Prerequisites

- **Docker Desktop** (for local MySQL 8.4, Redis 7.4, and MinIO)
- **Python 3.12–3.13** and **[uv](https://docs.astral.sh/uv/)**
- **Node.js `>= 22.12`** and **npm**
- **GNU Make**

### 1. Clone and Start Local Infrastructure

```bash
git clone https://github.com/FishInSydney-ops/AI-Interview.git
cd AI-Interview

cd docker/local
cp .env.example .env
# Edit docker/local/.env to set MYSQL_ROOT_PASSWORD, MYSQL_PASSWORD, and MINIO_ROOT_PASSWORD
docker compose up -d --build
```

Once MinIO is running, open the MinIO Console at `http://127.0.0.1:9001` (using `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` from `docker/local/.env`) and create a private bucket named **`yszx-files`**. The backend verifies bucket existence on readiness checks and never auto-creates buckets or alters bucket policies.

### 2. Install Dependencies, Configure, and Migrate

Return to the repository root and run:

```bash
make install      # Installs locked Python (uv.lock) and npm workspace (package-lock.json) dependencies
make configure    # Generates chmod 600 backend/.env from docker/local/.env (never overwrites existing .env)
make migrate      # Applies Alembic migrations 0001–0010 to MySQL
make init-admin   # Interactively creates the initial super admin (no hardcoded default password)
```

### 3. Configure an LLM Provider (Optional)

Core learning routes, objective practice, and admin management work without an LLM key. To enable **short-answer AI grading** and **AI mock interviews**, add your OpenAI-compatible provider settings to `backend/.env` (see [backend/.env.example](backend/.env.example)):

```dotenv
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_API_KEY=your_api_key_here
LLM_MODEL=deepseek-chat
LLM_TIMEOUT_SECONDS=30
```

> Compatible with DeepSeek, Qwen, Zhipu, OpenAI, or local Ollama (leave `LLM_API_KEY` blank for local Ollama). Never commit `backend/.env`.

### 4. Start the Dev Servers

Open three terminals at the repository root:

```bash
make api      # FastAPI backend on http://127.0.0.1:8000
make portal   # Student Portal on http://127.0.0.1:5173/
make admin    # Admin Console on http://127.0.0.1:5174/admin/
```

| Service | Local URL |
|---|---|
| Student Portal | http://127.0.0.1:5173/ |
| Admin Console | http://127.0.0.1:5174/admin/ |
| OpenAPI Docs (dev only) | http://127.0.0.1:8000/api/docs |
| Liveness Check | http://127.0.0.1:8000/api/v1/health |
| Readiness Check (MySQL/Redis/MinIO) | http://127.0.0.1:8000/api/v1/ready |

For containerized production deployment (Nginx + FastAPI + MySQL + Redis + MinIO), see `docker/prod/compose.yaml` and the [Docker Deployment Guide](docs/deployment/Docker部署方案.md).

## How It Works & Engineering Highlights

- **Bank-Grounded Adaptive AI Interviews**: Every interview starts with a fixed self-introduction warm-up. Rather than letting an LLM hallucinate questions, the backend pre-ranks up to 40 unseen published questions from `interview_question` by target difficulty and context keywords, asks the LLM to pick the best `question_id` (falling back deterministically if the model returns an invalid ID), conducts 1–2 adaptive follow-ups per question, then runs unified post-interview batch scoring (up to 5 questions per batch), generates a 6-dimension evaluation report, and exports a clean A4 PDF in memory via PyMuPDF.
- **Transaction-Safe Two-Phase LLM Calls**: All external LLM calls run outside MySQL transaction locks. If a final scoring call times out, all answers remain persisted in an `in_progress` session so the learner can safely retry report generation without losing work.
- **Versioned Practice & Mistake Mastery Engine**: Practice rounds issue server-tracked question lists with content fingerprints. Republishing a question after a substantive stem/option/answer edit resets learner mastery streaks while preserving historical attempts, whereas minor explanation edits do not. Mistakes are automatically categorized by error count and marked mastered after 3 consecutive correct answers.
- **Hardened Dual-Session Auth & RBAC**: Passwords use Argon2id; MySQL stores only SHA-256 digests of random session tokens. Student (`yszx_student_session`) and admin (`yszx_admin_session`) cookies are strictly scoped (`HttpOnly`, `SameSite=Strict`), admin mutating requests require exact Origin allowlisting plus `X-Requested-With: XMLHttpRequest`, and admin login enforces an atomic MySQL fixed-window rate limit (10 attempts per IP per 5-minute UTC window).
- **Controlled Schema Evolution**: All 34 tables live in `backend/app/infrastructure/models.py` with logical foreign keys and soft-delete semantics; Alembic owns every schema transition (`0001`–`0010`), and `APP_ENV=production` automatically disables Swagger/OpenAPI endpoints.

## Verification & Testing

Run static checks, unit tests, TypeScript checks, and production builds for both frontends:

```bash
make check
```

To run the MySQL integration test suite against an isolated test database (never point this at your development database):

```bash
cd backend
MYSQL_TEST_DATABASE=yunshu_test_local uv run pytest -q
```

To regenerate the current schema snapshot (`scripts/sql/schema.sql`) directly from SQLAlchemy metadata without touching a live database:

```bash
backend/.venv/bin/python scripts/export_schema.py
```

## Documentation

Detailed design specifications, module engineering notes, and deployment runbooks live under `docs/` (currently written in Chinese):

- [Foundation & Architecture Setup](docs/development/基础工程搭建.md)
- [Student AI Mock Interview](docs/development/学员端AI面试.md)
- [Student Question Bank & Practice](docs/development/学员端题库与刷题.md)
- [Student Learning Routes](docs/development/学员端学习路线.md)
- [Admin Operations Dashboard](docs/development/数据看板.md)
- [Admin Auth & RBAC System Module](docs/development/系统管理模块.md)
- [Docker Production Deployment Guide](docs/deployment/Docker部署方案.md)
- [Chinese README Archive](README.zh-CN.md)

---

*Last reviewed: 2026-12-28*
