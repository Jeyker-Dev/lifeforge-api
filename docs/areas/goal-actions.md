# Acciones del plan

Recurso sincronizable de acciones e hitos del plan de acción por meta (Fase 1). Sigue la regla de conflictos de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/goal-actions/{id}` | Crea o edita una acción con el `id` (UUID) generado en la app. Si el servidor ya tiene una edición con `updated_at` igual o más nuevo, no cambia nada y devuelve la versión guardada. |
| `GET` | `/goal-actions?since=<cursor>` | Devuelve las acciones guardadas después de `since` (borradas incluidas) y el `cursor` para la próxima llamada. Sin `since`, devuelve todas. |

Los dos requieren `Authorization: Bearer <access_token>`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `goal_id` | UUID de una meta existente del mismo usuario |
| `title` | 1 a 200 caracteres, sin contar espacios al inicio o al final |
| `kind` | `task` o `milestone` |
| `done` | Booleano (`false` por defecto) |
| `position` | Entero ≥ 0 (orden dentro de la meta) |
| `updated_at` | Fecha con zona horaria: momento de la edición en el cliente |
| `deleted_at` | Fecha con zona horaria o `null`; un borrado es una edición más |

## Reglas

- Gana la última edición según `updated_at`; un empate conserva la versión guardada.
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Una acción de otro usuario responde `404` con `{"detail": "Goal action not found"}` y no se modifica.
- Un `goal_id` inexistente o de otro usuario responde `422` con `{"detail": "Goal not found"}` y no escribe nada. Una meta con `deleted_at` sigue siendo válida para permitir sincronizar borrados en orden.
- La API no hace borrado en cascada desde `goals` hacia `goal_actions`: el cliente envía el borrado lógico de cada acción.
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- Dos `PUT` simultáneos que crean la misma acción nueva pueden chocar en la clave primaria y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
