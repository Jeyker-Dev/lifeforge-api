# ADR-005: Tokens personales de API para clientes MCP

- **Date:** 2026-11-26
- **Status:** Accepted

## Context

La API se amplía con un servidor MCP en `/mcp` para operar sobre áreas, metas y planes desde clientes externos (como Claude Code, Antigravity u otros asistentes) sin instalar la app móvil. Estos clientes envían una cabecera `Authorization: Bearer <token>` estática en su configuración y no ejecutan pantallas de login ni flujos interactivos de renovación de JWT. El flujo existente de contraseña + JWT de vida corta + refresh token rotativo ([ADR-002](ADR-002-jwt-refresh-token-rotation.md)) sigue sirviendo a la app móvil y no debe modificarse.

## Decision

1. Los clientes MCP se autentican mediante tokens personales de API con formato `lfk_` seguido de 32 bytes aleatorios codificados en base64 URL-safe (`secrets.token_urlsafe(32)`), reutilizando el generador y el helper SHA-256 de `src/app/auth/tokens.py`.
2. Solo se almacena el hash SHA-256 en la tabla `api_tokens` (columna `token_hash` única) junto con un prefijo visible (`prefix`, primeros 12 caracteres) para identificar cada token en listados. El valor completo en claro se muestra una sola vez al crearlo.
3. Los tokens no tienen fecha de vencimiento; su ciclo de vida se controla mediante revocación manual (`revoked_at`) y registro de último uso (`last_used_at`). Cada token pertenece a un usuario (`user_id` con `ON DELETE CASCADE`) y se rechaza si el token fue revocado o si su usuario ya no existe o está inactivo.
4. La verificación devuelve el mismo resultado nulo tanto para tokens desconocidos como para tokens revocados o malformados, y nunca registra el token en logs.
5. En esta fase no hay endpoints HTTP ni interfaz en la app para gestionar estos tokens: la creación, el listado y la revocación se realizan desde el servidor con `scripts/api_tokens.py` (siguiendo el estilo de `scripts/create_user.py`).

## Alternatives considered

- **Reutilizar el flujo de contraseña y refresh tokens de ADR-002**: obligaría al cliente MCP a guardar la contraseña del usuario o a rotar refresh tokens en cada renovación; cualquier reenvío de un token viejo dispararía la detección de reúso y revocaría la sesión.
- **OAuth 2.1 completo para MCP**: añade endpoints de autorización, registro de clientes y consentimiento web para un servidor personal de uno o muy pocos usuarios administrados por CLI; es innecesario en esta etapa y se puede sumar más adelante sin romper la tabla `api_tokens`.
- **Token JWT de larga duración sin estado**: no permite revocar un token comprometido por dispositivo ni registrar `last_used_at` sin consultar igualmente una lista en base de datos.

## Consequences

- Los clientes MCP solo configuran un token `lfk_...` en sus cabeceras y quedan aislados por usuario sin exponer la contraseña principal.
- Si un token se filtra, sigue vigente hasta que se revoque a mano con `scripts/api_tokens.py revoke`; el campo `last_used_at` y `prefix` facilitan auditar qué token corresponde a cada cliente.
- La tabla `api_tokens` no crece con rotaciones automáticas y su esquema admite agregar vencimiento o endpoints de gestión en una fase posterior sin migrar el formato del token.
