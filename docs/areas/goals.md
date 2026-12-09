# Metas

Recurso sincronizable de metas por área (Fase 1). Sigue la regla de conflictos de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/goals/{id}` | Crea o edita una meta con el `id` (UUID) generado en la app. Si el servidor ya tiene una edición con `updated_at` igual o más nuevo, no cambia nada y devuelve la versión guardada. |
| `GET` | `/goals?since=<cursor>` | Devuelve las metas guardadas después de `since` (borradas incluidas) y el `cursor` para la próxima llamada. Sin `since`, devuelve todas. |

Los dos requieren `Authorization: Bearer <access_token>`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `area_id` | UUID de un área existente del mismo usuario |
| `title` | 1 a 200 caracteres, sin contar espacios al inicio o al final |
| `why` | Texto opcional o `null` |
| `target_date` | Fecha ISO (`YYYY-MM-DD`) opcional o `null` |
| `metric_current` | Número ≥ 0, opcional o `null` |
| `metric_target` | Número > 0, opcional o `null` |
| `metric_unit` | 1 a 60 caracteres sin contar espacios al inicio o al final, opcional o `null` |
| `weekly_hours_target` | Número ≥ 0 |
| `status` | `active` o `completed` |
| `updated_at` | Fecha con zona horaria: momento de la edición en el cliente |
| `deleted_at` | Fecha con zona horaria o `null`; un borrado es una edición más |

## Reglas

- Gana la última edición según `updated_at`; un empate conserva la versión guardada.
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Una meta de otro usuario responde `404` con `{"detail": "Goal not found"}` y no se modifica.
- Un `area_id` inexistente o de otro usuario responde `422` con `{"detail": "Area not found"}` y no escribe nada.
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- Dos `PUT` simultáneos que crean la misma meta nueva pueden chocar en la clave primaria y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
