# Arquitectura

## Stack

- Python 3.13, gestionado con uv (`uv python pin 3.13`).
- FastAPI y Uvicorn.
- Servidor MCP integrado en `/mcp` con el SDK oficial de Python (`mcp`, Streamable HTTP sin estado con respuestas JSON).
- PostgreSQL 17, con SQLAlchemy 2.0 async (driver asyncpg) y Alembic para las migraciones. Ver [ADR-001](decisions/ADR-001-postgresql-sqlalchemy-async.md).
- Autenticación: PyJWT (access token) y pwdlib con Argon2 (contraseñas). Ver [ADR-002](decisions/ADR-002-jwt-refresh-token-rotation.md).
- Configuración: pydantic-settings, leída de variables de entorno.
- Calidad: ruff, mypy `--strict` y pytest (con pytest-asyncio y httpx para los tests de la API).
- Docker: `Dockerfile` multi-stage con uv y `docker-compose.yml` con los servicios `api` y `db`.

## Capas y responsabilidades

Código organizado por dominio y no por rol técnico. Ver [ADR-003](decisions/ADR-003-domain-folders-and-layers.md).

```
pyproject.toml
uv.lock
alembic.ini
migrations/                  Alembic: env.py async y versions/
src/app/
├── main.py                  create_app(): routers, manejadores de errores, ciclo de vida
├── config.py                Settings (pydantic-settings), cargadas una vez al arrancar
├── db.py                    Engine async, fábrica de sesiones y Base declarativa
├── errors.py                BusinessRuleError, la base de todos los errores de negocio
├── clock.py                 Protocolo Clock y SystemClock (la hora se inyecta)
├── sync.py                  Regla compartida de sincronización (should_apply, ADR-002)
├── areas/
│   ├── domain.py            Area, AreaEdit y el puerto AreaRepository
│   ├── errors.py            AreaNotFound
│   ├── models.py            AreaModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyAreaRepository
│   ├── service.py           Casos de uso de sincronización de áreas
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /areas, PUT /areas/{area_id}
├── goals/
│   ├── domain.py            Goal, GoalEdit, GoalStatus y puertos GoalRepository / AreaLookup
│   ├── errors.py            GoalNotFound, GoalAreaNotFound
│   ├── models.py            GoalModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyGoalRepository
│   ├── service.py           Casos de uso de sincronización de metas
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /goals, PUT /goals/{goal_id}
├── goal_actions/
│   ├── domain.py            GoalAction, GoalActionEdit, GoalActionKind y puertos GoalActionRepository / GoalLookup
│   ├── errors.py            GoalActionNotFound, ActionGoalNotFound
│   ├── models.py            GoalActionModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyGoalActionRepository
│   ├── service.py           Casos de uso de sincronización de acciones de metas
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /goal-actions, PUT /goal-actions/{action_id}
├── time_blocks/
│   ├── domain.py            TimeBlock, TimeBlockEdit, TimeBlockKind, ProtectedBlockKind y puertos
│   ├── errors.py            TimeBlockNotFound, TimeBlockGoalNotFound, TimeBlockGoalActionNotFound, TimeBlockGoalActionMismatch, TimeBlockOverlap, InvalidTimeBlockData
│   ├── models.py            TimeBlockModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyTimeBlockRepository
│   ├── service.py           Casos de uso de sincronización y validación de bloques de tiempo
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /time-blocks, PUT /time-blocks/{block_id}
├── time_entries/
│   ├── domain.py            TimeEntry, TimeEntryWriteData, matches_immutable_fields y puertos
│   ├── errors.py            TimeEntryNotFound, TimeEntryGoalNotFound, TimeEntryBlockNotFound, TimeEntryImmutable, InvalidTimeEntryData
│   ├── models.py            TimeEntryModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyTimeEntryRepository
│   ├── service.py           Casos de uso de sincronización de registros de tiempo inmutables
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /time-entries, PUT /time-entries/{entry_id}
├── habits/
│   ├── domain.py            Habit, HabitEdit, HabitStatus y puertos HabitRepository / GoalLookup
│   ├── errors.py            HabitNotFound, HabitGoalNotFound, InvalidHabitData
│   ├── models.py            HabitModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyHabitRepository
│   ├── service.py           Casos de uso de sincronización de hábitos
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /habits, PUT /habits/{habit_id}
├── habit_checks/
│   ├── domain.py            HabitCheck, HabitCheckEdit y puertos HabitCheckRepository / HabitLookup
│   ├── errors.py            HabitCheckNotFound, HabitCheckHabitNotFound, HabitCheckAlreadyExists
│   ├── models.py            HabitCheckModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyHabitCheckRepository
│   ├── service.py           Casos de uso de sincronización de check-ins diarios
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /habit-checks, PUT /habit-checks/{check_id}
├── weekly_reviews/
│   ├── domain.py            WeeklyReview, WeeklyReviewEdit, NeglectedArea y el puerto WeeklyReviewRepository
│   ├── errors.py            WeeklyReviewNotFound, WeeklyReviewAlreadyExists
│   ├── models.py            WeeklyReviewModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyWeeklyReviewRepository
│   ├── service.py           Casos de uso de sincronización de revisiones semanales
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /weekly-reviews, PUT /weekly-reviews/{review_id}
├── users/
│   ├── domain.py            User (dataclass congelada) y el puerto UserRepository
│   ├── errors.py            EmailAlreadyRegistered, PasswordTooShort
│   ├── models.py            UserModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyUserRepository
│   ├── service.py           Casos de uso: crear usuario, obtener por id
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: GET /users/me
├── auth/
│   ├── domain.py            TokenPair, RefreshToken y el puerto RefreshTokenRepository
│   ├── errors.py            InvalidCredentials, InvalidRefreshToken, RefreshTokenReused
│   ├── passwords.py         PasswordHasher (pwdlib, Argon2)
│   ├── tokens.py            AccessTokenIssuer (PyJWT) y generación/hash SHA-256 de tokens opacos
│   ├── models.py            RefreshTokenModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyRefreshTokenRepository
│   ├── service.py           Casos de uso: login, refresh, logout
│   ├── dependencies.py      get_current_user para proteger endpoints
│   ├── schemas.py           Esquemas Pydantic de entrada y salida HTTP
│   └── api.py               Router: /auth/token, /auth/refresh, /auth/logout
├── api_tokens/
│   ├── domain.py            ApiToken, ApiTokenSummary, CreatedApiToken y puerto ApiTokenRepository
│   ├── errors.py            ApiTokenNotFound, ApiTokenUserNotFound, InvalidApiTokenName
│   ├── models.py            ApiTokenModel (SQLAlchemy)
│   ├── repository.py        SqlAlchemyApiTokenRepository
│   └── service.py           Casos de uso: create, list, revoke, verify (sin borde HTTP)
├── mcp/
│   ├── auth.py              ApiTokenVerifier (TokenVerifier sobre ApiTokenService.verify)
│   └── server.py            MCPServer y herramientas de áreas, metas y acciones de meta
└── health/
    └── api.py               Router: GET /health
scripts/
├── create_user.py           Alta de usuario por línea de comandos
└── api_tokens.py            Alta, listado y revocación de tokens personales de API
tests/
├── unit/app/                Espeja src/app/; sin base de datos ni red
└── integration/             API completa contra PostgreSQL real
Dockerfile
docker-compose.yml
.env.example
```

Reglas entre capas:

1. `domain.py` es Python puro: no importa FastAPI, SQLAlchemy ni Pydantic.
2. `service.py` depende de los puertos de `domain.py` (protocolos), nunca de una implementación concreta. Los colaboradores se inyectan por `__init__`.
3. `repository.py` y `models.py` implementan los puertos con SQLAlchemy. Los modelos no salen de esa capa: el repositorio devuelve dataclasses de dominio.
4. `api.py` y `schemas.py` son el borde HTTP: traducen Pydantic a dominio, llaman al servicio y traducen los errores de negocio a respuestas HTTP.
5. Un dominio puede usar el `service.py` de otro (por ejemplo, `auth` usa `users`), nunca sus modelos ni su repositorio.

## Convenciones críticas

- Los montos de dinero, cuando una app los agregue, se guardan como `NUMERIC` y se manejan con `Decimal`. Nunca `float`.
- Toda fecha y hora se guarda en UTC (`TIMESTAMP WITH TIME ZONE`) y se obtiene del `Clock` inyectado, nunca de `datetime.now()` directo en el dominio o los servicios.
- Los ids son UUID generados por la aplicación.
- Cada cambio de esquema es una migración de Alembic versionada; nunca `create_all()` fuera de los tests.
- Los errores de negocio heredan de `BusinessRuleError`, uno por regla. Solo el borde HTTP los convierte en códigos de estado.
- Los secretos solo vienen del entorno. `.env.example` lista todas las variables con valores vacíos y `.env` nunca se versiona.
- Los textos que devuelve la API (`detail` de los errores) van en inglés.

## Mapa de rutas

| Método | Ruta | Autenticación | Qué hace |
|---|---|---|---|
| GET | `/health` | No | Confirma que la API y la base responden |
| POST | `/auth/token` | No | Login con email y contraseña; devuelve el par de tokens |
| POST | `/auth/refresh` | No (usa el refresh token) | Rota el refresh token y devuelve un par nuevo |
| POST | `/auth/logout` | No (usa el refresh token) | Revoca la sesión del refresh token |
| GET | `/users/me` | Bearer | Devuelve el usuario autenticado |
| GET | `/areas` | Bearer | Devuelve las áreas modificadas desde `since` (incluyendo borradas) |
| PUT | `/areas/{area_id}` | Bearer | Crea o edita un área aplicando la regla de última edición |
| GET | `/goals` | Bearer | Devuelve las metas modificadas desde `since` (incluyendo borradas) |
| PUT | `/goals/{goal_id}` | Bearer | Crea o edita una meta aplicando la regla de última edición |
| GET | `/goal-actions` | Bearer | Devuelve las acciones de meta modificadas desde `since` (incluyendo borradas) |
| PUT | `/goal-actions/{action_id}` | Bearer | Crea o edita una acción de meta aplicando la regla de última edición |
| GET | `/time-blocks` | Bearer | Devuelve los bloques de tiempo modificados desde `since` (incluyendo borrados) |
| PUT | `/time-blocks/{block_id}` | Bearer | Crea o edita un bloque de tiempo validando meta, acción y no solapamiento |
| GET | `/time-entries` | Bearer | Devuelve los registros de tiempo modificados desde `since` (incluyendo borrados) |
| PUT | `/time-entries/{entry_id}` | Bearer | Crea un registro de tiempo inmutable, lo borra lógicamente o responde idempotente |
| GET | `/habits` | Bearer | Devuelve los hábitos modificados desde `since` (incluyendo borrados) |
| PUT | `/habits/{habit_id}` | Bearer | Crea o edita un hábito aplicando la regla de última edición |
| GET | `/habit-checks` | Bearer | Devuelve los check-ins modificados desde `since` (incluyendo borrados) |
| PUT | `/habit-checks/{check_id}` | Bearer | Crea o edita un check-in diario aplicando la regla de última edición |
| GET | `/weekly-reviews` | Bearer | Devuelve las revisiones semanales modificadas desde `since` (incluyendo borradas) |
| PUT | `/weekly-reviews/{review_id}` | Bearer | Crea o edita la revisión de una semana aplicando la regla de última edición |
| GET / POST / DELETE | `/mcp` | Bearer (`lfk_...`) | Endpoint Streamable HTTP del servidor MCP (áreas, metas y acciones) |

El detalle de cada ruta y sus reglas está en [areas/auth.md](areas/auth.md), [areas/areas.md](areas/areas.md), [areas/goals.md](areas/goals.md), [areas/goal-actions.md](areas/goal-actions.md), [areas/time-blocks.md](areas/time-blocks.md), [areas/time-entries.md](areas/time-entries.md), [areas/habits.md](areas/habits.md), [areas/habit-checks.md](areas/habit-checks.md), [areas/weekly-reviews.md](areas/weekly-reviews.md) y [areas/mcp.md](areas/mcp.md).

## Decisiones

- [ADR-001](decisions/ADR-001-postgresql-sqlalchemy-async.md): PostgreSQL con SQLAlchemy 2.0 async y Alembic.
- [ADR-002](decisions/ADR-002-jwt-refresh-token-rotation.md): JWT de vida corta y refresh token rotativo con detección de reúso.
- [ADR-003](decisions/ADR-003-domain-folders-and-layers.md): carpetas por dominio y capas con puertos.
- [ADR-004](decisions/ADR-004-template-copied-per-app.md): plantilla que se copia por app en lugar de una API compartida.
- [ADR-005](decisions/ADR-005-personal-api-tokens.md): tokens personales de API para clientes MCP con hash SHA-256 y revocación manual.
