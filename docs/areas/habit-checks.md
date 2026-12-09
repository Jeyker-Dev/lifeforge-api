# Check-ins de hábitos

Recurso sincronizable de cumplimiento diario por hábito (Fase 3). Sigue la regla de conflictos de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/habit-checks/{id}` | Crea o edita un check-in con el `id` (UUID) generado en la app. Si el servidor ya tiene una edición con `updated_at` igual o más nueva, no cambia nada y devuelve la versión guardada. |
| `GET` | `/habit-checks?since=<cursor>` | Devuelve los check-ins guardados después de `since` (borrados incluidos) y el `cursor` para la próxima llamada. Sin `since`, devuelve todos. |

Los dos requieren `Authorization: Bearer <access_token>`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `habit_id` | UUID de un hábito existente del mismo usuario |
| `date` | Fecha ISO (`YYYY-MM-DD`) del día cumplido |
| `updated_at` | Fecha con zona horaria: momento de la edición en el cliente |
| `deleted_at` | Fecha con zona horaria o `null`; un borrado es una edición más |

## Reglas

- Gana la última edición según `updated_at`; un empate conserva la versión guardada.
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Un hábito tiene como máximo un check-in por fecha (restricción única sobre `habit_id` y `date`). Un segundo check-in con distinto `id` para el mismo hábito y fecha responde `409` con `{"detail": "Habit check already exists for this date"}` y no escribe nada.
- Para desmarcar o volver a marcar una fecha sobre el mismo registro, el cliente actualiza `deleted_at` sobre el mismo `id` siguiendo la regla de última edición.
- Un check-in de otro usuario responde `404` con `{"detail": "Habit check not found"}` y no se modifica.
- Un `habit_id` inexistente o de otro usuario responde `422` con `{"detail": "Habit not found"}` y no escribe nada. Un hábito con `deleted_at` sigue siendo válido para permitir sincronizar borrados en orden.
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- Dos `PUT` simultáneos que crean el mismo check-in nuevo (o dos `id` distintos para el mismo hábito y fecha) pueden chocar en la clave primaria o única y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
