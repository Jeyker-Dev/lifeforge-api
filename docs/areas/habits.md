# Hábitos

Recurso sincronizable de hábitos recurrentes ligados a una meta (Fase 3). Sigue la regla de conflictos de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/habits/{id}` | Crea o edita un hábito con el `id` (UUID) generado en la app. Si el servidor ya tiene una edición con `updated_at` igual o más nueva, no cambia nada y devuelve la versión guardada. |
| `GET` | `/habits?since=<cursor>` | Devuelve los hábitos guardados después de `since` (borrados incluidos) y el `cursor` para la próxima llamada. Sin `since`, devuelve todos. |

Los dos requieren `Authorization: Bearer <access_token>`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `goal_id` | UUID de una meta existente del mismo usuario |
| `title` | 1 a 200 caracteres, sin contar espacios al inicio o al final |
| `frequency_per_week` | Entero de 1 a 7 |
| `reminder_time` | Hora en formato `HH:mm` (24 horas) opcional o `null` |
| `status` | `active` o `paused` |
| `updated_at` | Fecha con zona horaria: momento de la edición en el cliente |
| `deleted_at` | Fecha con zona horaria o `null`; un borrado es una edición más |

## Reglas

- Gana la última edición según `updated_at`; un empate conserva la versión guardada.
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Un hábito de otro usuario responde `404` con `{"detail": "Habit not found"}` y no se modifica.
- Un `goal_id` inexistente o de otro usuario responde `422` con `{"detail": "Goal not found"}` y no escribe nada. Una meta con `deleted_at` sigue siendo válida para conservar hábitos existentes y sincronizar ediciones o borrados en orden.
- Borrar lógicamente una meta (`deleted_at` vía `PUT /goals/{id}` o herramienta MCP `delete_goal`) nunca borra sus hábitos ni sus check-ins en la API: `GET /habits` y `GET /habit-checks` los siguen devolviendo con sus datos intactos (la app móvil los oculta localmente).
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- Dos `PUT` simultáneos que crean el mismo hábito nuevo pueden chocar en la clave primaria y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
