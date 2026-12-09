# Servidor MCP (`/mcp`)

Servidor MCP (Model Context Protocol) montado dentro de la API FastAPI usando el SDK oficial de Python (`mcp==2.3.0`, `MCPServer` sobre Streamable HTTP sin estado con respuestas JSON en `/mcp`). Permite consultar y editar áreas, metas y acciones del plan desde clientes MCP externos sin instalar la app móvil (Fase 1b, specs S2, S4, S5).

## Autenticación y seguridad de transporte

- **Autenticación**: solo acepta tokens personales de API (`Authorization: Bearer lfk_...`), verificados por `ApiTokenVerifier` mediante `ApiTokenService.verify`. Los JWT de acceso de `/auth/token`, tokens revocados, desconocidos o ausentes responden HTTP `401`.
- **Aislamiento por usuario**: ninguna herramienta recibe `user_id`; todas resuelven al dueño desde el token verificado. Un ID inexistente o de otro usuario responde un error de herramienta `"not found"` sin revelar su existencia ni trazas.
- **Protección contra DNS rebinding**: el SDK valida la cabecera `Host` contra `MCP_ALLOWED_HOSTS` (`localhost`, `localhost:*`, `127.0.0.1`, `127.0.0.1:*`, `[::1]`, `[::1]:*` por defecto; en producción `lifeforge-api.duckdns.org`). Las cabeceras `Host` no permitidas se rechazan con HTTP `421`.

## Cómo conectar un cliente MCP

1. Crear un token personal de API en el servidor:

```bash
docker compose exec api python scripts/api_tokens.py create --email admin@example.com --name "Claude Code"
```

2. Registrar el servidor en el cliente MCP (por ejemplo Claude Code):

```bash
claude mcp add --transport http lifeforge https://lifeforge-api.duckdns.org/mcp \
  --header "Authorization: Bearer <token>"
```

En desarrollo local (`http://localhost:8000/mcp`):

```bash
claude mcp add --transport http lifeforge-local http://localhost:8000/mcp \
  --header "Authorization: Bearer <token>"
```

## Herramientas disponibles

Cada llamada abre su propia sesión de base de datos, reutiliza `AreaService`, `GoalService`, `GoalActionService` y `TimeBlockService` con sus validaciones y estampa `updated_at` y `server_updated_at` con el reloj del servidor para que los cambios bajen a la app móvil en el próximo pull (`GET /areas?since=`, `GET /goals?since=`, `GET /goal-actions?since=`, `GET /time-blocks?since=`).

| Herramienta | Parámetros | Qué hace |
|---|---|---|
| `list_areas` | — | Lista las áreas activas del usuario ordenadas por `position` |
| `create_area` | `name`, `color` | Crea un área activa al final (`position = max + 1` o `0`) con UUID generado por el servidor; sugiere la paleta de Forja cálida (`#E07A5F`, `#D4A373`, `#81B29A`, `#D98C9B`, `#A88BD9`) y acepta cualquier hex `#RRGGBB` |
| `update_area` | `area_id`, `name?`, `color?` | Actualización parcial de un área activa: conserva los campos omitidos |
| `list_goals` | `area_id?`, `status?` | Lista las metas activas del usuario filtradas por área o estado (`active` \| `completed`) |
| `get_goal` | `goal_id` | Devuelve una meta activa junto con sus acciones activas ordenadas por `position` |
| `create_goal` | `area_id`, `title`, `weekly_hours_target`, `why?`, `target_date?`, `metric_current?`, `metric_target?`, `metric_unit?` | Crea una meta activa con UUID generado por el servidor (la métrica es opcional) |
| `update_goal` | `goal_id`, `area_id?`, `title?`, `why?`, `target_date?`, `metric_current?`, `metric_target?`, `metric_unit?`, `weekly_hours_target?` | Actualización parcial: conserva los campos omitidos (la métrica es opcional) |
| `record_progress` | `goal_id`, `metric_current` | Actualiza el avance métrico actual de una meta; falla si la meta no tiene métrica |
| `set_goal_status` | `goal_id`, `status` | Cambia el estado de una meta a `active` o `completed` |
| `delete_goal` | `goal_id` | Borra lógicamente la meta, todas sus acciones activas y sus bloques de tiempo futuros (`start_at > deleted_at`, hora del servidor) en una misma transacción; conserva bloques pasados, todas las entradas de tiempo, los hábitos y sus check-ins |
| `add_action` | `goal_id`, `title`, `kind` | Agrega una acción (`task` \| `milestone`) al final del plan de la meta |
| `update_action` | `action_id`, `title?`, `kind?`, `done?` | Actualización parcial de una acción activa |
| `reorder_actions` | `goal_id`, `ordered_ids` | Reordena todas las acciones activas de la meta según `ordered_ids` |
| `delete_action` | `action_id` | Borra lógicamente una acción activa |
