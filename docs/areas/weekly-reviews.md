# Revisiones semanales

Recurso sincronizable del ritual de revisión semanal (Fase 4). Sigue la regla de conflictos de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`. Una revisión por usuario y semana.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/weekly-reviews/{id}` | Crea o edita una revisión con el `id` (UUID) generado en la app. Si el servidor ya tiene una edición con `updated_at` igual o más nueva, no cambia nada y devuelve la versión guardada. |
| `GET` | `/weekly-reviews?since=<cursor>` | Devuelve las revisiones guardadas después de `since` (borradas incluidas) y el `cursor` para la próxima llamada. Sin `since`, devuelve todas. |

Los dos requieren `Authorization: Bearer <access_token>`. La respuesta de `GET` es `{"weekly_reviews": [...], "cursor": ...}`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `week_start` | Fecha ISO (`YYYY-MM-DD`) del inicio de la semana revisada |
| `neglected_areas` | Lista (puede ir vacía) de `{"area_id": UUID, "reason": ...}`, sin repetir `area_id` |
| `neglected_areas[].reason` | `no_time` (Falta de tiempo), `forgot` (Lo olvidé), `unrealistic_plan` (Plan poco realista) u `other` (Otro) |
| `lesson` | Texto libre de hasta 2000 caracteres (se recortan los espacios de los extremos) o `null` |
| `updated_at` | Fecha con zona horaria: momento de la edición en el cliente |
| `deleted_at` | Fecha con zona horaria o `null`; un borrado es una edición más |

## Reglas

- Gana la última edición según `updated_at`; un empate conserva la versión guardada.
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Un usuario tiene como máximo una revisión por semana (restricción única sobre `user_id` y `week_start`). Una segunda revisión con distinto `id` para la misma semana responde `409` con `{"detail": "Weekly review already exists for this week"}` y no escribe nada. La restricción incluye revisiones borradas lógicamente: para rehacer una semana, el cliente reutiliza el mismo `id` y limpia `deleted_at`.
- Una revisión de otro usuario responde `404` con `{"detail": "Weekly review not found"}` y no se modifica. Dos usuarios pueden tener revisión de la misma semana.
- Todas las consultas filtran por el usuario autenticado.
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- `area_id` dentro de `neglected_areas` no se valida contra la tabla de áreas (vive en un campo JSON, sin clave foránea); la app es la fuente de esos ids. Es intencional: validarlo devolvería 422 si el área se borró o aún no llegó al servidor, y según ADR-002 un 4xx descarta la entrada de la cola, así que la revisión se perdería. Si el área no existe, la app muestra "Área" en el paso 3.
- `week_start` debe ser lunes: la API lo valida (`_monday_only` en `schemas.py`) y responde 422 si no lo es.
- Dos `PUT` simultáneos que crean la misma revisión nueva pueden chocar en la clave primaria o única y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
