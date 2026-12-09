# Registros de tiempo

Recurso sincronizable de tiempo real registrado (Fase 2). Sigue la regla de inmutabilidad de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/time-entries/{id}` | Crea una entrada completa con el `id` (UUID) generado en la app, la marca como borrada (`deleted_at`), o responde de forma idempotente si se reenvía sin cambios. |
| `GET` | `/time-entries?since=<cursor>` | Devuelve las entradas guardadas después de `since` (borradas incluidas) y el `cursor` para la próxima llamada. Sin `since`, devuelve todas. |

Los dos requieren `Authorization: Bearer <access_token>`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `started_at` | Instante UTC con zona horaria (`TIMESTAMPTZ`) |
| `ended_at` | Instante UTC con zona horaria (`TIMESTAMPTZ`), estrictamente mayor que `started_at` |
| `goal_id` | UUID opcional de una meta existente del mismo usuario, o `null` |
| `block_id` | UUID opcional de un bloque existente del mismo usuario, o `null` |
| `updated_at` | Fecha con zona horaria: momento de la creación o del borrado en el cliente |
| `deleted_at` | Fecha con zona horaria o `null` |

## Reglas

- Las entradas son **inmutables**: una vez creada, la API rechaza cualquier cambio a `started_at`, `ended_at`, `goal_id`, `block_id` o intento de deshacer/alterar `deleted_at` con `409` y `{"detail": "Time entries are immutable and can only be soft-deleted"}`. Para corregir un registro mal hecho, el cliente lo borra lógicamente y crea uno nuevo.
- Marcar `deleted_at` sobre una entrada activa existente con los campos inmutables intactos se acepta (`200`) y avanza `server_updated_at`.
- Reenviar exactamente la misma entrada sin cambios (activa o ya borrada con el mismo `deleted_at`) es idempotente: responde `200` con la versión guardada sin modificar `server_updated_at`.
- Las entradas de tiempo pueden solaparse entre sí (el registro real nunca se bloquea).
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Una entrada de otro usuario responde `404` con `{"detail": "Time entry not found"}` y no se modifica.
- Un `goal_id` inexistente o de otro usuario responde `422` con `{"detail": "Goal not found"}`; un `block_id` inexistente o de otro usuario responde `422` con `{"detail": "Time block not found"}`. Metas y bloques con `deleted_at` siguen siendo válidos para conservar entradas históricas y respetar el orden de sincronización.
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- Dos `PUT` simultáneos que crean la misma entrada nueva pueden chocar en la clave primaria y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
