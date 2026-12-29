# Documentación de LifeForge API

## Mapa

| Archivo | Qué contiene |
|---|---|
| [00-vision.md](00-vision.md) | Qué es la API de LifeForge y qué cubre |
| [01-architecture.md](01-architecture.md) | Stack, estructura de carpetas, capas, convenciones y rutas |
| [roadmap.md](roadmap.md) | Fases y referencias externas |
| [areas/areas.md](areas/areas.md) | Sincronización de áreas de vida: endpoints, reglas y límites |
| [areas/goals.md](areas/goals.md) | Sincronización de metas por área: endpoints, reglas y límites |
| [areas/goal-actions.md](areas/goal-actions.md) | Sincronización de acciones e hitos por meta: endpoints, reglas y límites |
| [areas/time-blocks.md](areas/time-blocks.md) | Sincronización de bloques planificados del día: endpoints, reglas y límites |
| [areas/time-entries.md](areas/time-entries.md) | Sincronización de registros de tiempo real inmutables: endpoints, reglas y límites |
| [areas/habits.md](areas/habits.md) | Sincronización de hábitos recurrentes por meta: endpoints, reglas y límites |
| [areas/habit-checks.md](areas/habit-checks.md) | Sincronización de check-ins diarios de hábitos: endpoints, reglas y límites |
| [areas/weekly-reviews.md](areas/weekly-reviews.md) | Sincronización de revisiones semanales: endpoints, reglas y límites |
| [areas/auth.md](areas/auth.md) | Endpoints, reglas y errores de autenticación y usuarios |
| [areas/api-tokens.md](areas/api-tokens.md) | Tokens personales de API para clientes MCP: formato, reglas y CLI |
| [areas/mcp.md](areas/mcp.md) | Servidor MCP en `/mcp`: herramientas, autenticación `lfk_...` y conexión de clientes |
| [areas/database.md](areas/database.md) | Tablas, reglas de migraciones y riesgos |
| [areas/infrastructure.md](areas/infrastructure.md) | Variables de entorno, Docker, salud y comandos de calidad |
| [areas/antigravity-build-prompt.md](areas/antigravity-build-prompt.md) | Prompt para construir la plantilla con Antigravity |
| [decisions/](decisions/) | ADRs, numerados en orden |
| [tasks/sprint-actual.md](tasks/sprint-actual.md) | Tareas en curso y hechas |
| [tasks/backlog.md](tasks/backlog.md) | Tareas candidatas por fase |
| [changelog.md](changelog.md) | Qué se hizo y cuándo |

## Ciclo de trabajo

1. Antes de una tarea: leer `AGENTS.md`, `00-vision.md`, `01-architecture.md` y las áreas que toca. Tomar la tarea de `tasks/sprint-actual.md`; si solo está en el backlog, moverla al sprint.
2. Implementar con test primero cuando haya una regla verificable, y dejar `ruff`, `mypy` y `pytest` en verde.
3. Al terminar: marcar la tarea con `[x]` y el commit, agregar una entrada en `changelog.md`, actualizar el área si cambió una regla y escribir un ADR si se tomó una decisión de arquitectura.
