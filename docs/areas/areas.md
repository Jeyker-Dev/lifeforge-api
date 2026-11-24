# Áreas de vida

Primer recurso sincronizable (Fase 0). Sigue la regla de conflictos de `lifeforge/docs/decisions/ADR-002-sync-conflict-rule.md`.

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `PUT` | `/areas/{id}` | Crea o edita un área con el `id` (UUID) generado en la app. Si el servidor ya tiene una edición con `updated_at` igual o más nuevo, no cambia nada y devuelve la versión guardada. |
| `GET` | `/areas?since=<cursor>` | Devuelve las áreas guardadas después de `since` (borradas incluidas) y el `cursor` para la próxima llamada. Sin `since`, devuelve todas. |

Los dos requieren `Authorization: Bearer <access_token>`.

## Cuerpo de `PUT`

| Campo | Regla |
|---|---|
| `name` | 1 a 60 caracteres, sin contar espacios al inicio o al final |
| `color` | Hex `#RRGGBB` |
| `position` | Entero ≥ 0 |
| `updated_at` | Fecha con zona horaria: momento de la edición en el cliente |
| `deleted_at` | Fecha con zona horaria o `null`; un borrado es una edición más |

## Reglas

- Gana la última edición según `updated_at`; un empate conserva la versión guardada.
- `server_updated_at` lo pone el servidor con su reloj y es lo que avanza el cursor de `GET`.
- Un área de otro usuario responde `404` con `{"detail": "Area not found"}` y no se modifica.
- Un cuerpo inválido responde `422` y no escribe nada.

## Límites conocidos

- Dos `PUT` simultáneos que crean la misma área nueva pueden chocar en la clave primaria y uno responde `500`; el reintento de la cola de sincronización lo resuelve.
