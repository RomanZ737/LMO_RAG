# LMO_RAG

**LMO_RAG** — платформа для интеллектуальной работы с документацией, построенная на современных технологиях Retrieval-Augmented Generation (RAG), локальных LLM и векторных баз данных. Поддерживает управление **пространствами документов** (Workspaces) и масштабируется от одного пользователя до корпоративной системы.

> 🛩️ **Назначение**: автоматизация поиска, анализа и контроля качества документации в авиации, юриспруденции, медицине и других регулируемых отраслях.

---

## 🌟 Ключевые возможности

### 🔍 1. Семантический поиск
- Поиск по смыслу: «Что делать при отказе двигателя после V1?».
- Гибридный поиск: векторная + ключевая сортировка.
- Фильтрация по:
  - пространству (Workspace),
  - типу документа,
  - ревизии,
  - самолёту/региону.

### 💬 2. RAG Chat с документами
- Интерактивный чат, отвечающий на вопросы о конкретных документах.
- Каждый ответ снабжён **прямой ссылкой на источник**: `FCOM Rev.53, page 245` → клик открывает PDF в нужной строке.
- Подсветка фрагментов (в будущем).

### 🧩 3. Управление пространствами документов (Workspaces)
**Новая функция!**
- Создавайте, редактируйте и удаляйте **пространства документов**:
  - `A320 Operations` — для одной авиакомпании,
  - `FAA Regulations` — для нормативного анализа,
  - `Finnish Aviation Law` — для юридической практики.
- Каждое пространство может иметь свой тип: `AVIATION`, `LEGAL`, `TECHNICAL`, `MEDICAL`, `CUSTOM`.
- **Прямой доступ к LLM**, embedding’ам и анализу *ограничен текущим пространством* — без смешивания данных.

### 👥 4. Совместная работа с RBAC
**Новая функция!**
Ролевая модель доступа (Role-Based Access Control):
| Роль | Права |
|------|-------|
| **OWNER** | Управление пространством, документами, пользователями; передача владения |
| **EDITOR** | Загрузка/удаление документов, запуск анализа и сравнения |
| **VIEWER** | Поиск, чат, просмотр результатов (без загрузки) |

- Создатель пространства — автоматически OWNER.
- Возможность публикации (`is_public = true`) → доступ для всех без приглашения.

### 📄 5. Управление документами и ревизиями
- Загрузка (PDF → извлечение текста + структуры).
- Хранение метаданных: семейство, версия, дата вступления.
- История изменений: отслеживание «что изменилось между Rev.52 и Rev.53».

### 🆚 6. Сравнение ревизий
- Парное сравнение документов (например, `FCOM Rev.52` ↔ `Rev.53`):
  - новые/удалённые разделы,
  - изменённые процедуры и ограничения.
- Автоматический отчёт:  
  > *«Изменено 12 процедур. Критически: Engine Start, CAT III Ops»*

### 📊 7. Change Impact Analysis
- Анализ влияния изменений: «Как Rev.53 затрагивает Engine Start?».
- Показывает: какие разделы и условия больше неактуальны.

### ⚖️ 8. Compliance Analysis
Проверка документа на соответствие:
- ФАП, ICAO Annexes, FAA / EASA / IATA,
- **в рамках одного или нескольких пространств** (например: `A320 Operations` + `FAA Regulations` → проверка соответствия).

### 🧪 9. Document Quality Analysis
Автоматический анализ:
| Проверка | Пример |
|---------|--------|
| Орфография | `chek` → `check` |
| Грамматика | согласование времён и чисел |
| Синтаксис | битые списки, незакрытые скобки |
| Терминология | `Captain`, `Commander`, `PIC` — выявление несогласованности |
| Корпоративный стиль | проверка `MUST`/`SHALL` |

### 📡 10. Межпространственный анализ (Cross-Space Analysis)
**Новая функция!**
- Запуск анализа на пересечении пространств:
  > *«Соответствует ли OM-A требованиям FAA Part 91?»*
- Идеально для аудита: проверка соответствия внутренних документов международным нормам.

---

## 🧠 Технический стек

### Основные компоненты
Docker (инфраструктура)
├── PostgreSQL 17      ← основная БД (пользователи, workspaces, документы, метаданные)
├── Qdrant             ← векторная БД для RAG + фильтрация по workspace_id
└── Redis              ← кэш и очереди задач

Backend
├── FastAPI            ← асинхронный REST API (с автоматической документацией /docs)
│   └── /health        ← проверка состояния всех сервисов

Frontend (planned)
└── Django UI          ← веб-интерфейс пользователя

AI Layer
└── LM Studio          ← локальные LLM и embeddings (без облака, приватно)


### 🔒 Принципы безопасности и приватности
- **Все AI-вызовы — локально**: данные не покидают вашу инфраструктуру.
- LM Studio запускается вне Docker (доступ к GPU), остальные сервисы — в контейнерах.
- Пароли и ключи хранятся через `.env` (не в коде).
- **RBAC на уровне пространств**: пользователь видит только те данные, к которым имеет доступ.

---

## 🚀 Установка и запуск

### Требования
- Docker + Docker Compose  
- Python ≥ 3.10  
- LM Studio (сервер на `http://localhost:1234`)

### Шаги

#### 1. Клонировать проект
```bash
git clone https://github.com/your-org/lmo_rag.git
cd lmo_rag/backend
2. Создать .env
Скопируйте backend/.env.example в backend/.env:

PROJECT_NAME=LMO_RAG
VERSION=0.1.0

POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=lmo_rag
POSTGRES_USER=lmo_user
POSTGRES_PASSWORD=your_secure_password

QDRANT_HOST=localhost
QDRANT_PORT=6333

REDIS_HOST=localhost
REDIS_PORT=6379

LMSTUDIO_URL=http://localhost:1234/v1
3. Поднять инфраструктуру
cd ..
docker compose up -d postgres qdrant redis
⚠️ Убедитесь, что порты 5432, 6333, 6379 свободны.

4. Установить Python-зависимости
cd backend
pip install -r requirements.txt
5. Запустить миграции (первый запуск)
alembic upgrade head
→ создаются таблицы: users, workspaces, workspace_members, documents, document_revisions, document_chunks.

6. Запустить FastAPI сервер
uvicorn app.main:app --reload
Доступно:
API: http://localhost:8000
Интерактивная документация: http://localhost:8000/docs
Проверка состояния: http://localhost:8000/health
📚 Архитектура данных
🧩 Основные сущности (ER-диаграмма в словах)
users
│
├── owns → workspaces (1:N)
│       │
│       ├── has_members → workspace_members (N:M + role: OWNER/EDITOR/VIEWER)
│       │   └── access → documents, chats, reports
│       │
│       └── contains → documents (1:N)
│                 │
│                 └── has_revisions → document_revisions (1:N)
│                           │
│                           └── generates_chunks → qdrant (с payload: workspace_id + document_id + revision_id)
🔑 Ключевые таблицы PostgreSQL
Таблица	Назначение
workspaces	Пространства документов (авиация, юриспруденция и др.)
workspace_members	Участники + роль в пространстве
documents	Метаданные документа (принадлежит workspace)
document_revisions	Версии документа (файл, чек-сумма, версия)
document_chunks	Фрагменты с payload’ом для Qdrant (workspace_id, document_id, revision_id)
🗺️ Структура payload в Qdrant
{
  "text": "...",
  "page": 42,
  "section_title": "Engine Start Procedure",
  "chunk_index": 3,

  // — обязательные метаданные для фильтрации и безопасности —
  "workspace_id": 15,   // ID workspace
  "document_id": 87,    // ID документа
  "revision_id": 3,     // ID ревизии
}
✅ Позволяет:

фильтровать поиск по одному или нескольким пространствам,
предотвращает утечку данных между workspace’ами.
🛠️ Разработка
Локальный запуск
cd backend
uvicorn app.main:app --reload
Проверка состояния
curl http://localhost:8000/health
Пример ответа:

{
  "status": "ok",
  "services": {
    "postgresql": {"ok": true, "latency_ms": 5},
    "qdrant":     {"ok": true, "latency_ms": 12},
    "redis":      {"ok": true, "latency_ms": 1},
    "lm_studio":  {"ok": false, "error": "Connection refused"}
  }
}
Добавление нового эндпоинта
Создайте backend/app/api/routes/new_feature.py
Подключите в app/api/router.py:
from app.api.routes.new_feature import router as new_router

api_router.include_router(new_router, tags=["NewFeature"])
Перезапустите сервер → эндпоинт появится в /docs.
📈 План развития
Версия	Что включено
v0.1	Каркас FastAPI, инфраструктура (PostgreSQL, Qdrant, Redis)
v0.2	PostgreSQL + Alembic, модель User, пространства (workspaces, workspace_members)
v0.3	Загрузка документов → чанкинг → векторизация в Qdrant с workspace_id
v1.0	RAG-поиск, чат, сравнение версий, RBAC
v1.5	Compliance Analysis + межпространственный анализ
v2.0	Django UI, совместная работа (шаринг), аудит действий
📂 Структура проекта
backend/app/
app/
├── api/
│   ├── routes/
│   │   ├── health.py        # /health
│   │   ├── workspaces.py    # CRUD workspace + members
│   │   ├── documents.py     # загрузка, сравнение, анализ
│   │   └── search.py        # semantic search + chat
│   └── deps.py              # зависимости (get_workspace_or_error, check_permission)
│
├── core/
│   ├── config.py            # pydantic Settings
│   ├── logging.py           # настройка логов
│   └── permissions.py       # RBAC-логика (Owner/Editor/Viewer)
│
├── db/
│   ├── models/
│   │   ├── user.py
│   │   ├── workspace.py         # Workspace + WorkspaceType
│   │   ├── workspace_member.py  # MemberRole: OWNER, EDITOR, VIEWER
│   │   ├── document.py
│   │   ├── document_revision.py
│   │   └── document_chunk.py
│   ├── session.py
│   └── base.py
│
├── repositories/
│   ├── workspace_repo.py
│   ├── document_repo.py
│   └── chunk_repo.py          # поиск в Qdrant с фильтрацией по workspace_id
│
└── services/
    ├── authz_service.py       # проверка прав (RBAC)
    ├── document_service.py    # загрузка → чанки → индексация
    └── search_service.py      # RAG + фильтры
📜 Лицензия
MIT License — см. файл LICENSE.

💬 Поддержка и развитие
Проект находится на стадии активной разработки.

Ожидаемые сценарии использования:
Авиакомпании → контроль качества документации (FCOM, OM-A/B, SOP).
Пилоты/инженеры → мгновенный поиск по справочникам.
Регуляторы → аудит соответствия нормам (ICAO/EASA/FAR).
Юристы → сравнение законодательных актов в разных юрисдикциях.
🌐 LMO_RAG — не просто RAG, а платформа управления знаниями с поддержкой workspace RBAC и межпространственного анализа.