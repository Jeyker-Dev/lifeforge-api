# Changelog

## 2026-12-29

- Recurso sincronizable `weekly_reviews` (Fase 4 T1, S2, S4, S5, S8, `src/app/weekly_reviews/`, migración `migrations/versions/86c3a3b6eeeb_create_weekly_reviews.py`): `PUT/GET /weekly-reviews` con regla de última edición (ADR-002), una revisión por usuario y semana (restricción única sobre `(user_id, week_start)`; un duplicado con distinto `id` responde `409`), motivos por área descuidada (`no_time`, `forgot`, `unrealistic_plan`, `other`), lección semanal opcional y cursor de servidor incluyendo borrados lógicos. Documentado en `docs/areas/weekly-reviews.md`; tests en `tests/integration/migrations_test.py`, `tests/unit/app/weekly_reviews/service_test.py` y `tests/integration/weekly_reviews_sync_test.py`.

## 2026-12-09

- Conservación de hábitos al borrar lógicamente una meta (Fase 3 T2, S7): ni `PUT /goals/{id}` con `deleted_at` ni MCP `delete_goal` borran los hábitos ni check-ins asociados; `GET /habits` y `GET /habit-checks` los siguen devolviendo con sus datos intactos y `PUT /habits/{id}` continúa aceptando ediciones para metas borradas del mismo usuario. Documentado en `docs/areas/habits.md` y `docs/areas/mcp.md`; tests en `tests/integration/habits_sync_test.py` y `tests/integration/mcp_test.py`.
- Recursos sincronizables `habits` y `habit_checks` (Fase 3 T1, S2, S3, S6, `src/app/habits/`, `src/app/habit_checks/`, migración `migrations/versions/596014cb147d_create_habits_and_habit_checks.py`): `PUT/GET /habits` con regla de última edición (ADR-002), frecuencia semanal (1 a 7), `reminder_time` opcional en formato `HH:mm`, estado `active`/`paused` y validación de pertenencia de `goal_id`; `PUT/GET /habit-checks` con regla de última edición, restricción única sobre `(habit_id, date)` (rechaza duplicados con distinto `id` con `409`) y cursor de servidor incluyendo borrados lógicos. Documentado en `docs/areas/habits.md` y `docs/areas/habit-checks.md`; tests en `tests/integration/migrations_test.py`, `tests/unit/app/habits/service_test.py`, `tests/unit/app/habit_checks/service_test.py`, `tests/integration/habits_sync_test.py` y `tests/integration/habit_checks_sync_test.py`.

## 2026-12-01

- Métrica opcional en metas (Fase 1 T8, `src/app/goals/`, `src/app/mcp/server.py`, migración `migrations/versions/79ab9c24d8d9_make_goal_metric_columns_nullable.py`): `metric_current`, `metric_target` y `metric_unit` pasan a ser opcionales/nullable en el dominio, modelo, servicio, endpoints de sincronización `PUT/GET /goals` y herramientas MCP `create_goal` y `update_goal`; `record_progress` rechaza metas sin métrica. Documentado en `docs/areas/goals.md` y `docs/areas/mcp.md`; tests en `tests/integration/migrations_test.py`, `tests/unit/app/goals/service_test.py`, `tests/integration/goals_sync_test.py` y `tests/integration/mcp_test.py`.

## 2026-11-28

- Cascada de bloques futuros en MCP `delete_goal` (`src/app/mcp/server.py`, `src/app/main.py`, `src/app/time_blocks/`): al borrar una meta desde `/mcp`, la misma transacción borra lógicamente sus bloques activos con `start_at` posterior a la hora del servidor (`deleted_blocks_count`), conservando bloques pasados/en curso y todas las entradas de tiempo. Documentado en `docs/areas/mcp.md` y `docs/areas/time-blocks.md`; tests en `tests/unit/app/time_blocks/service_test.py` y `tests/integration/mcp_test.py`.
- Recursos sincronizables `time_blocks` y `time_entries` (`src/app/time_blocks/`, `src/app/time_entries/`, migración `migrations/versions/b094dcc89286_create_time_blocks_and_time_entries.py`, lookup `get_goal_id_for_user` en `src/app/goal_actions/`): `PUT/GET /time-blocks` con regla de última edición (ADR-002), validación de meta activa del mismo usuario para bloques `goal`, pertenencia de `goal_action_id` a la misma meta y rechazo de solapamientos en la misma fecha (`409`); `PUT/GET /time-entries` inmutables salvo borrado lógico (`deleted_at`), reenvío idempotente, rechazo de ediciones (`409`) y solapamientos permitidos. Documentado en `docs/areas/time-blocks.md` y `docs/areas/time-entries.md`; tests unitarios y de integración en `tests/unit/app/time_blocks/`, `tests/unit/app/time_entries/`, `tests/integration/time_blocks_sync_test.py` y `tests/integration/time_entries_sync_test.py`.

## 2026-11-27

- Herramientas MCP `create_area` y `update_area` (`src/app/mcp/server.py`, `src/app/areas/domain.py`, `src/app/areas/errors.py`, `src/app/areas/schemas.py`, `src/app/areas/service.py`): creación de áreas con UUID generado por el servidor al final de la lista (`position = max + 1` o `0`) y edición parcial de `name` y `color`, reutilizando `AreaService` con las mismas reglas de validación (`MAX_AREA_NAME_LENGTH`, `HEX_COLOR_PATTERN`) compartidas con los esquemas REST sin cambiar los endpoints existentes, paleta sugerida en las descripciones y marcas `updated_at`/`server_updated_at` del reloj del servidor. Documentado en `docs/areas/mcp.md` y tests en `tests/unit/app/areas/service_test.py` y `tests/integration/mcp_test.py`.

## 2026-11-26

- Servidor MCP en `/mcp` (`src/app/mcp/`, `src/app/main.py`, `src/app/config.py`, `mcp==2.3.0`): `MCPServer` sobre Streamable HTTP sin estado con respuestas JSON montado en FastAPI, verificación de tokens personales `lfk_...` con `ApiTokenVerifier` (rechaza JWTs, tokens revocados o ausentes con `401`), protección DNS rebinding configurable vía `MCP_ALLOWED_HOSTS`, 12 herramientas de áreas, metas y acciones reutilizando `AreaService`, `GoalService` y `GoalActionService` (borrado en cascada al eliminar una meta, actualizaciones parciales y marcas `updated_at`/`server_updated_at` con reloj del servidor). Documentado en `docs/areas/mcp.md` y tests en `tests/integration/mcp_test.py` y `tests/unit/app/mcp/auth_test.py`.
- Tokens personales de API (`src/app/api_tokens/`, migración `migrations/versions/7b920e9432a3_create_api_tokens.py`, script `scripts/api_tokens.py` y [ADR-005](decisions/ADR-005-personal-api-tokens.md)): tokens `lfk_...` sin vencimiento almacenados solo como hash SHA-256 reutilizando `src/app/auth/tokens.py`, servicio con `create`, `list`, `revoke` y `verify` (actualiza `last_used_at`, rechaza revocados, desconocidos, malformados o sin usuario activo de forma uniforme sin loguear el token), CLI con subcomandos `create`, `list` y `revoke`, sin endpoints HTTP ni cambios en el flujo JWT. Tests unitarios en `tests/unit/app/api_tokens/` y de integración en `tests/integration/api_tokens_test.py` y `tests/integration/api_tokens_script_test.py`.

## 2026-11-25

- Recurso sincronizable `goal_actions` (`src/app/goal_actions/`, migración `migrations/versions/b46c91c94921_create_goal_actions.py`, verificación de pertenencia `exists_for_user` en `src/app/goals/`): `PUT /goal-actions/{id}` con regla de última edición (ADR-002) y validación de pertenencia de `goal_id` (422 si la meta no existe o es de otro usuario), `GET /goal-actions?since=` con cursor de servidor incluyendo borrados lógicos. Tests unitarios en `tests/unit/app/goal_actions/` y de integración en `tests/integration/goal_actions_sync_test.py`.
- Recurso sincronizable `goals` (`src/app/goals/`, migración `migrations/versions/d24f154a0f77_create_goals.py`, regla compartida en `src/app/sync.py`): `PUT /goals/{id}` con regla de última edición (ADR-002) y validación de pertenencia de `area_id` (422 si el área no existe o es de otro usuario), `GET /goals?since=` con cursor de servidor incluyendo borrados lógicos. Tests unitarios en `tests/unit/app/goals/` y de integración en `tests/integration/goals_sync_test.py`.

## 2026-11-17

- Guía de uso en `README.md` (creación desde plantilla, Docker Compose, primer usuario, desarrollo local y creación de un dominio copiando `users/`) verificada desde cero en un clon limpio.
- Logout en `POST /auth/logout` (`src/app/auth/api.py`): revoca la familia del refresh token y responde siempre 204. Tests en `tests/integration/auth_logout_test.py`.
- Detección de reúso en `POST /auth/refresh`: un token ya revocado revoca toda su familia, responde 401 y registra un `warning` con el `family_id`. `migrations/env.py` ya no apaga los loggers de la app. Tests en `tests/integration/auth_refresh_reuse_test.py`.
- Refresh con rotación en `POST /auth/refresh` (`src/app/auth/api.py`): revoca el token usado y emite otro de la misma familia en una sola transacción, con 401 `Invalid refresh token`. Tests en `tests/integration/auth_refresh_test.py`.
- Usuario actual en `GET /users/me` (`src/app/users/api.py`) y dependencia `get_current_user` en `src/app/auth/dependencies.py`; el vencimiento del access token se valida con el `Clock` inyectado. Tests en `tests/integration/users_me_test.py`.
- Login en `POST /auth/token` (`src/app/auth/api.py`): access token JWT y refresh token opaco guardado como hash SHA-256, con 401 uniforme para credenciales inválidas. Tests en `tests/unit/app/auth/` y `tests/integration/auth_token_test.py`.

## 2026-11-16

- Hasher Argon2 con `pwdlib` en `src/app/auth/passwords.py`, script `scripts/create_user.py`, copia de `scripts/` en `Dockerfile` y tests en `tests/unit/app/auth/passwords_test.py` y `tests/integration/create_user_script_test.py`.
- Base de errores `BusinessRuleError` (`src/app/errors.py`), `Clock`/`SystemClock` (`src/app/clock.py`), dominio, errores, servicio y repositorio de usuarios (`src/app/users/`) con tests unitarios en `tests/unit/app/`.
- Modelos `UserModel` (`src/app/users/models.py`) y `RefreshTokenModel` (`src/app/auth/models.py`), migración inicial en `migrations/versions/2e215cbe92c7_create_users_and_refresh_tokens.py` y tests en `tests/integration/migrations_test.py`.
- Movidas las tareas de Fase 1 desde `docs/tasks/backlog.md` a `docs/tasks/sprint-actual.md`.
- Endpoint `GET /health` en `src/app/health/api.py`, dependencia `get_session` en `src/app/db.py`, registro en `src/app/main.py`, `httpx` en dependencias de desarrollo y tests de integración en `tests/integration/health_test.py`.
- `Dockerfile` multi-stage con usuario no root, `.dockerignore`, `docker-compose.yml` (`db` PostgreSQL 17 y `api`), dependencia `uvicorn`, `src/app/main.py` (`create_app` y ciclo de vida) y tests en `tests/unit/app/main_test.py`.
- Conexión async con SQLAlchemy 2.0 en `src/app/db.py`, configuración async de Alembic en `alembic.ini` y `migrations/env.py`, y tests unitarios en `tests/unit/app/db_test.py`.
- Configuración con `pydantic-settings` en `src/app/config.py`, plantilla de variables `.env.example` y tests unitarios en `tests/unit/app/config_test.py`.
- Inicialización del proyecto con `uv` (`src/app/`), Python 3.13 en `.python-version`, configuración de `ruff`, `mypy --strict` y `pytest` en `pyproject.toml`, `.gitignore` y test mínimo en `tests/unit/app/init_test.py`.
- Documentación inicial de la plantilla: visión, arquitectura, roadmap, áreas de autenticación, base de datos e infraestructura, ADR-001 a ADR-004, tareas de la Fase 0 en el sprint y prompt para construir la plantilla con Antigravity.
