# LifeForge API

Backend for LifeForge, the personal app for managing daily time around life goals. Built from the personal FastAPI starter kit with PostgreSQL 17, async SQLAlchemy 2.0, Alembic migrations, JWT authentication with rotating refresh tokens, Docker Compose, and strict quality tooling.

## What's Included

- **Stack**: Python 3.13 (`uv`), FastAPI, Uvicorn, PostgreSQL 17, SQLAlchemy 2.0 async (`asyncpg`), Alembic, PyJWT (`HS256`), `pwdlib` (Argon2), `pydantic-settings`, `ruff`, `mypy --strict`, `pytest` (`pytest-asyncio`, `httpx`), and multi-stage Docker.
- **Endpoints**:
  - `GET /health` — checks API and PostgreSQL connectivity (`200 ok` / `503 unavailable`).
  - `POST /auth/token` — OAuth2 password login returning an access JWT and an opaque refresh token.
  - `POST /auth/refresh` — rotates the refresh token within its family and detects reuse.
  - `POST /auth/logout` — idempotently revokes the refresh token's session family (`204`).
  - `GET /users/me` — returns the authenticated user profile (`Bearer` token).
  - `GET/PUT /areas`, `GET/PUT /goals`, `GET/PUT /goal-actions` — sync endpoints (`Bearer` JWT).
  - `/mcp` — stateless Streamable HTTP MCP server for areas, goals, and action plans (`Bearer lfk_...` personal API token).
- **Token flow**: short-lived `HS256` access JWTs (`15` minutes by default) paired with opaque refresh tokens (`30` days by default) stored only as SHA-256 hashes, rotated per use with family-wide revocation on reuse. Users are created via CLI rather than public signup. See [docs/areas/auth.md](docs/areas/auth.md) for the full auth specification and rules.
- **MCP transport security (`MCP_ALLOWED_HOSTS`)**: DNS-rebinding protection checks the `Host` header on `/mcp`. By default only localhost hosts (`localhost`, `localhost:*`, `127.0.0.1`, `127.0.0.1:*`, `[::1]`, `[::1]:*`) are allowed; in production `.env`, set `MCP_ALLOWED_HOSTS=lifeforge-api.duckdns.org`. See [docs/areas/mcp.md](docs/areas/mcp.md).

## Running with Docker Compose

1. Start PostgreSQL and the API (Compose waits for `db` to pass its health check and runs `alembic upgrade head` automatically before starting Uvicorn):

   ```bash
   docker compose up -d --wait
   ```

2. Create your first active user (prompts twice for the password, minimum 12 characters):

   ```bash
   docker compose exec api python scripts/create_user.py --email admin@example.com
   ```

3. Verify login and `GET /users/me`:

   ```bash
   curl -sS -X POST http://localhost:8000/auth/token \
     --data-urlencode "username=admin@example.com" \
     --data-urlencode "password=your-strong-password"
   ```

   Take `access_token` from the JSON response and query `/users/me`:

   ```bash
   curl -sS http://localhost:8000/users/me \
     -H "Authorization: Bearer <access_token>"
   ```

4. Manage personal API tokens for MCP clients (`lfk_...`, shown once at creation, manually revocable):

   ```bash
   docker compose exec api python scripts/api_tokens.py create --email admin@example.com --name "Claude Code"
   docker compose exec api python scripts/api_tokens.py list --email admin@example.com
   docker compose exec api python scripts/api_tokens.py revoke --email admin@example.com --id <token-uuid>
   ```

## Local Development

Install Python dependencies (including dev tools) with `uv`:

```bash
uv sync
```

Integration tests run against a separate `app_test` database created automatically inside the `db` Compose service (make sure `.env` exists and `db` is running first):

```bash
docker compose up -d db --wait
```

Run the four quality checks before every commit:

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
```

## Adding a New Domain

Organize every new feature as a domain folder under `src/app/` by copying the layout of `src/app/users/`:

- `domain.py` — pure Python frozen dataclasses and `Protocol` ports (no FastAPI, Pydantic, or SQLAlchemy imports).
- `errors.py` — domain exceptions inheriting from `BusinessRuleError` (`src/app/errors.py`).
- `models.py` — typed SQLAlchemy 2.0 ORM models (`Mapped[...]` / `mapped_column`).
- `repository.py` — SQLAlchemy repository implementing the domain port and converting models to domain entities.
- `service.py` — application use cases taking ports and `Clock` via `__init__`.
- `schemas.py` — Pydantic request/response models for the HTTP edge.
- `api.py` — `APIRouter` translating HTTP requests/errors to and from the service.

See [docs/01-architecture.md](docs/01-architecture.md) for layer boundaries and project conventions.

After creating a domain:

1. **Register the SQLAlchemy model** in `migrations/env.py` (import it and include it in `_MODELS`) so Alembic sees the table.
2. **Generate and apply the migration** (with `db` running):

   ```bash
   DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/app \
     uv run alembic revision --autogenerate -m "create <domain>"
   # Review the generated file in migrations/versions/ before applying
   DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/app \
     uv run alembic upgrade head
   ```

3. **Mount the router** (and register any domain error handlers) inside `create_app()` in `src/app/main.py`.

## Production Deploy

The API runs on the VPS behind a shared Caddy edge proxy (`~/proxy`), which owns ports 80/443 and TLS for every app on that host. The proxy reaches the API through the external `edge` network at `lifeforge-api:8000` and serves it at `https://lifeforge-api.duckdns.org`.

```bash
LIFEFORGE_DEPLOY_HOST=funwork scripts/deploy.sh
```

The script runs ruff, mypy and the unit tests locally, then on the VPS it builds the image from `origin/main`, backs up PostgreSQL, runs the migrations and restarts `compose.prod.yml`. It also installs a daily `pg_dump` cron job (03:15 UTC) that keeps the 14 newest dumps in `~/lifeforge-api/backups`. See the header of `scripts/deploy.sh` for the one-time VPS setup.
