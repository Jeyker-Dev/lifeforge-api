# Tokens personales de API

Decisión de base: [ADR-005](../decisions/ADR-005-personal-api-tokens.md).

## Alcance

Los tokens personales autentican clientes MCP y procesos no interactivos sin modificar el flujo de login con contraseña y JWT ([ADR-002](../decisions/ADR-002-jwt-refresh-token-rotation.md)). En esta fase no tienen endpoints HTTP ni interfaz en la app móvil.

## Formato y ciclo de vida

- Formato: `lfk_` + `secrets.token_urlsafe(32)`, reutilizando los helpers de `src/app/auth/tokens.py`.
- En la base (`api_tokens`) solo se guarda el hash SHA-256 (`token_hash`, único) y el prefijo visible (`prefix`, primeros 12 caracteres). El valor en claro se entrega una única vez al crearlo.
- No tienen fecha de vencimiento; permanecen activos hasta que se revocan manualmente (`revoked_at`).
- Cada token pertenece a un usuario (`user_id`, FK a `users.id` con `ON DELETE CASCADE`).

## Servicio (`ApiTokenService`)

- `create(user_id, name)`: valida el nombre (1 a 100 caracteres tras recortar espacios) y que el usuario exista y esté activo; devuelve el token en claro una sola vez y guarda su hash.
- `list(user_id)`: devuelve los metadatos de los tokens del usuario (`id`, `name`, `prefix`, `created_at`, `last_used_at`, `revoked_at`), nunca `token_hash`.
- `revoke(user_id, token_id)`: revoca un token si pertenece al usuario; si pertenece a otro usuario o no existe, lanza `ApiTokenNotFound`. Es idempotente sobre tokens ya revocados del mismo dueño.
- `verify(plain) -> UUID | None`: valida el prefijo `lfk_` y la ausencia de espacios, busca por hash SHA-256, rechaza tokens inexistentes, revocados o cuyo usuario no exista o esté inactivo devolviendo `None` de forma uniforme, actualiza `last_used_at` con el `Clock` inyectado y nunca registra el token en los logs.

## Gestión por CLI (`scripts/api_tokens.py`)

```bash
uv run python scripts/api_tokens.py create --email <email> --name <nombre>
uv run python scripts/api_tokens.py list --email <email>
uv run python scripts/api_tokens.py revoke --email <email> --id <uuid>
```

Dentro de Docker:

```bash
docker compose exec api python scripts/api_tokens.py create --email <email> --name <nombre>
```

## Errores de dominio

Todos heredan de `BusinessRuleError` (`src/app/errors.py`):

| Error | Cuándo |
|---|---|
| `InvalidApiTokenName` | Nombre vacío o mayor a 100 caracteres |
| `ApiTokenUserNotFound` | Alta sobre un usuario inexistente o inactivo |
| `ApiTokenNotFound` | Revocación de un token inexistente o de otro usuario |
