# Visión

## Qué es

`lifeforge-api` es el backend de LifeForge: la fuente de verdad de las áreas de vida, metas, planes y registros de tiempo que la app móvil sincroniza.

La visión del producto, el roadmap y el diseño viven en el repositorio de la app: `lifeforge/docs/` (ver `00-vision.md`, `roadmap.md` y la decisión `ADR-001` sobre tener API desde el MVP).

## Origen

Nació como copia de `fastapi-starter-kit` (ver [ADR-004](decisions/ADR-004-template-copied-per-app.md)): auth con JWT y refresh token rotativo, PostgreSQL, Alembic, Docker y tooling de calidad ya resueltos.

## Alcance

- Auth de un solo usuario (alta por CLI).
- Recursos sincronizables desde la app móvil, empezando por `areas` (Fase 0).

## Fuera de alcance

- Interfaz web propia.
- Multiusuario o colaboración.
