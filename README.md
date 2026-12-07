# 📖 Книга семейных рецептов

Web-приложение для хранения семейных рецептов, расчёта КБЖУ через OpenAI и ведения семейного меню.

## Стек
- **Backend**: Python 3.12 + FastAPI + SQLAlchemy (async) + Alembic
- **Frontend**: React 18 + Vite + CSS
- **База данных**: PostgreSQL 16
- **Прокси**: Nginx
- **Контейнеризация**: Docker + Docker Compose

---

## 🚀 Быстрый запуск

### 1. Клонировать/распаковать проект

### 2. Создать `.env` из шаблона
```bash
cp .env.example .env
```

### 3. Отредактировать `.env`
```env
POSTGRES_PASSWORD=ваш_пароль_бд
SECRET_KEY=длинная_случайная_строка_минимум_32_символа
OPENAI_API_KEY=sk-...       # ключ OpenAI для расчёта КБЖУ
USER1_NAME=имя_первого      # логин первого пользователя
USER1_PASSWORD=пароль1
USER2_NAME=имя_второго
USER2_PASSWORD=пароль2
```

### 4. Запустить
```bash
docker compose up -d --build
```

### 5. Открыть в браузере
```
http://localhost
```

---

## ✅ Тесты

### Frontend
```bash
cd frontend
npm install
npm run test:run
```

- Vitest использует ESM-конфиг: `frontend/vitest.config.mjs`

### Backend
```bash
cd backend
python3 -m pip install -r requirements.txt
python3 -m pytest -q
```

Покрыты базовые unit-тесты для:
- авторизации и JWT на backend
- расчёта КБЖУ и fallback-логики
- правил меню, семейных назначений и истории КБЖУ
- API-клиента на frontend (JWT-заголовок, 401-обработка, поиск рецептов)
- логики входа, навигации и страницы меню

---

## 🤖 CI/CD

Workflow: `.github/workflows/deploy-vps.yml`

- При `push` в `main` (или вручную) запускает матричные тесты:
  - `backend`: `pytest -q tests`
  - `frontend`: `npm ci && npm run test:run`
- После успешных тестов выполняет deploy на VPS по SSH:
  - обновляет репозиторий до `origin/main`
  - `docker compose pull/build/up -d`
  - проверяет `http://localhost/api/health`
  - при провале health-check делает rollback на предыдущий commit

---

## 📦 Структура проекта
```
family-kitchen-recipes/
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI роутеры
│   │   │   ├── auth.py
│   │   │   ├── members.py
│   │   │   ├── menus.py
│   │   │   ├── recipes.py
│   │   │   └── directories.py # категории и способы приготовления
│   │   ├── services/     # КБЖУ через OpenAI
│   │   ├── models.py     # SQLAlchemy модели
│   │   ├── schemas.py    # Pydantic схемы
│   │   ├── auth.py       # JWT авторизация
│   │   ├── config.py     # Настройки из env
│   │   ├── database.py   # Подключение к БД
│   │   ├── init_db.py    # Инициализация пользователей
│   │   └── main.py       # FastAPI приложение
│   ├── alembic/          # Миграции БД
│   │   └── versions/
│   │       ├── 0001_initial.py
│   │       ├── 0002_add_dry_frying.py
│   │       ├── 0003_add_warehouse.py
│   │       ├── 0004_add_added_on_to_warehouse.py
│   │       ├── 0005_add_family_members.py
│   │       ├── 0006_member_birth_date.py
│   │       └── 0007_menu_meal_slots.py
│   ├── tests/
│   ├── Dockerfile
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/
│   ├── public/
│   │   └── favicon.svg
│   ├── src/              # React SPA
│   ├── index.html        # Vite entry
│   ├── tests/
│   ├── server.js         # Express для статики
│   ├── package.json
│   └── Dockerfile
├── nginx/
│   └── nginx.conf
├── docker-compose.yml
├── manage.sh
└── README.md
```

---

## ⚙️ Функции

### Рецепты
- Создание и редактирование рецептов
- Список ингредиентов для готовки + закупочный список
- Поддержка многословных ингредиентов в закупочном списке (`куриное филе`, `болгарский перец` и т.п.)
- Способы приготовления: варка, жарка, жарка без масла (`dry_frying`), тушение, аэрогриль, запекание, сырое
- Фото блюда
- Дополнительная заметка (не влияет на КБЖУ)
- Автоматический расчёт КБЖУ через OpenAI API (фон, до 3 попыток)

### Miveralta recipe integration v1

The service API is disabled unless `MIVERALTA_SERVICE_TOKEN` is configured.
Every request uses `Authorization: Bearer <service-token>` and explicit
`X-Miveralta-Family-ID` / `X-Miveralta-Member-ID` UUID headers. Provision each
Assistant member mapping explicitly, using an existing Kitchen user ID:

```bash
cd backend
.venv/bin/python scripts/provision_assistant_member.py \
  --family-id <assistant-family-uuid> \
  --member-id <assistant-member-uuid> \
  --kitchen-user-id <kitchen-user-id>
```

Mappings never use usernames or display names. An absent mapping rejects the
request. `private` recipes are owner-only; `family` recipes are readable by
mapped members of their family and editable only by the owner. Existing
unscoped recipes remain in the legacy shared catalog.

The v1 endpoints are `POST /api/integrations/miveralta/v1/recipes`,
`GET /api/integrations/miveralta/v1/recipes?q=&cursor=&limit=`,
`GET /api/integrations/miveralta/v1/recipes/{recipe_id}`,
`PATCH /api/integrations/miveralta/v1/recipes/{recipe_id}`, and
`DELETE /api/integrations/miveralta/v1/recipes/{recipe_id}`. Create requires a
UUID `Idempotency-Key`; edits and deletes require `If-Match` with the expected
integer version. Set `KITCHEN_PUBLIC_URL` if responses need absolute canonical
recipe URLs. Scoped images and PDFs are stored outside the legacy public static
directories and served only after recipe authorization.

### Меню
- Создание меню на 1–4 недели
- Добавление блюд по неделям
- Поддержка расписания по дням недели и слотам приёма пищи (`breakfast` / `lunch` / `dinner`)
- Назначение разных блюд разным членам семьи в одном слоте
- Отметка «приготовлено»
- Прогресс-бар выполнения
- Досрочное закрытие меню
- Только одно активное меню одновременно

### Удаление склада
Миграция `0020` удаляет остатки, заготовки, черновики чеков и синонимы склада.
Перед обновлением создайте резервную копию базы. Откат миграции восстановит
структуру таблиц, но не удалённые данные. Закупочные списки внутри рецептов сохраняются.
API приёма чеков удалён: отправка чеков из budget-site не будет работать до перехода на новый сервис.

### Члены семьи
- Профили членов семьи с параметрами для КБЖУ и цветовой маркировкой
- Предпочитаемые и нелюбимые рецепты
- Используются при назначениях блюд и в КБЖУ-аналитике меню

### История меню
- Все меню с прогрессом
- Просмотр состава любого меню
- КБЖУ по дням и по членам семьи

---

## 🔑 Смена паролей
Отредактируйте `.env` и перезапустите сервисы:
```bash
docker compose restart backend
```
Пароли обновляются автоматически при старте.

---

## 🛠 Обслуживание

```bash
# Логи
docker compose logs -f backend

# Перезапуск
docker compose restart

# Остановка
docker compose down

# Бэкап БД
docker exec recipes_db pg_dump -U recipes_user recipes > backup.sql
```
