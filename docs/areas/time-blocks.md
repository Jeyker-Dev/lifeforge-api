# Bloques de tiempo

Recurso sincronizable de bloques planificados del día (Fase 2). Sigue la regla de conflictos de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/time-blocks/{id}` | Crea o edita un bloque con el `id` (UUID) generado en la app. Si el servidor ya tiene una edición con `updated_at` igual o más nueva, no cambia nada y devuelve la versión guardada. |
| `GET` | `/time-blocks?since=<cursor>` | Devuelve los bloques guardados después de `since` (borrados incluidos) y el `cursor` para la próxima llamada. Sin `since`, devuelve todos. |

Los dos requieren `Authorization: Bearer <access_token>`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `date` | Fecha ISO (`YYYY-MM-DD`) del día al que pertenece el bloque (en la zona horaria del cliente; si cruza la medianoche, el día en que empieza) |
| `start_at` | Instante UTC con zona horaria (`TIMESTAMPTZ`) |
| `end_at` | Instante UTC con zona horaria (`TIMESTAMPTZ`), estrictamente mayor que `start_at` |
| `kind` | `goal` o `protected` |
| `goal_id` | UUID de una meta existente y no borrada del mismo usuario cuando `kind = goal`; `null` cuando `kind = protected` |
| `goal_action_id` | UUID opcional de una acción perteneciente al mismo `goal_id` y usuario cuando `kind = goal`; `null` cuando `kind = protected` |
| `protected_kind` | `rest`, `sleep` o `buffer` cuando `kind = protected`; `null` cuando `kind = goal` |
| `title` | 1 a 200 caracteres, sin contar espacios al inicio o al final |
| `note` | Texto opcional o `null` |
| `updated_at` | Fecha con zona horaria: momento de la edición en el cliente |
| `deleted_at` | Fecha con zona horaria o `null`; un borrado es una edición más |

## Reglas

- Gana la última edición según `updated_at`; un empate conserva la versión guardada.
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Un bloque de otro usuario responde `404` con `{"detail": "Time block not found"}` y no se modifica.
- Un bloque activo (`deleted_at = null`) con `kind = goal` exige una meta existente y no borrada del mismo usuario; en caso contrario responde `422` con `{"detail": "Goal not found"}`. Al sincronizar un borrado lógico (`deleted_at != null`) se admite que la meta ya tenga `deleted_at` para respetar el orden de sincronización `goals` → `time_blocks`.
- Si se indica `goal_action_id`, la acción debe existir para el mismo usuario (`422` con `{"detail": "Goal action not found"}`) y pertenecer al mismo `goal_id` (`422` con `{"detail": "Goal action does not belong to goal"}`).
- Dos bloques activos del mismo usuario y `date` no pueden solaparse (`start_at < other.end_at` y `end_at > other.start_at`); los bloques contiguos sí se permiten. Un solapamiento responde `409` con `{"detail": "Time block overlaps with an existing block"}` y no escribe nada.
- El endpoint de sincronización REST no hace borrado en cascada desde `goals` hacia `time_blocks`: el cliente marca los bloques futuros con `deleted_at` y los sincroniza. En cambio, la herramienta MCP `delete_goal` sí borra lógicamente los bloques futuros (`start_at > deleted_at`) de la meta en la misma transacción.
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- Dos `PUT` simultáneos que crean el mismo bloque nuevo pueden chocar en la clave primaria y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
- La verificación de solapamiento no usa una restricción de exclusión en PostgreSQL; dos `PUT` simultáneos de bloques distintos en la misma franja del mismo usuario podrían pasar la validación a la vez (riesgo aceptado para un solo usuario).
