---
paths:
  - "api/**"
  - "shared/dto/**"
  - "mcp_server/**"
---

# API y contratos

- **Operación nueva**: `scripts/check_api_surface.py` la rechaza hasta que entra
  en su lista `NUEVAS` con el motivo: qué superficie existente se miró y por qué
  no alcanza. A la línea base, `api/superficie_congelada.txt`, no se le añade
  nada.
- **DTO**: junto a su ruta si solo lo usa ella; en el submódulo de su dominio de
  `shared/dto/`, re-exportado desde `shared/dto/__init__.py`, si lo comparten
  varias. `dict[str, Any]` obliga al frontend a duplicar la forma a mano: la
  allowlist de `scripts/check_openapi_contract.py` no admite entradas.
- **Un campo que cambia de significado o de unidad cambia de nombre.** Quitar un
  campo o cambiar la semántica del contrato público requiere RFC (AGENTS.md §5).
- **Capa**: CRUD simple, `db.*` directo desde la ruta; regla de negocio o
  transformación, en `services/`
  ([ADR-024](../../docs/adr/ADR-024-services-biblioteca-no-frontera.md)).
- **Async**: `db/` es síncrono y producción corre un solo proceso, así que
  cualquier E/S síncrona dentro de un handler o middleware `async` para todas las
  peticiones. Va a un hilo con el helper de `api/concurrency.py` que le toque:
  `run_db`, `run_publico` (la base, desde una ruta sin sesión), `run_io` (SMTP y
  HTTP saliente), `run_llm` (IA síncrona), `run_cpu` (pandas), `run_pdf` (un PDF
  subido), `run_ml` o `run_kdf` (contraseñas). Cada uno tiene su límite: pandas en
  `run_db` agota el pool y tumba la API entera.
- Auth: sesión o API key, `Depends(require_any_auth)`
  (`api/routes/dual_auth.py`); solo API key, `Depends(require_api_key)` o
  `require_scope("…")` (`api/auth.py`). Errores nuevos, con su
  handler en `api/errors.py`. Rate limit: `services/rate_limiting.py` o
  `services/rate_limit_redis.py`.
- `make fuzz-api` exige que ninguna operación devuelva 5xx (necesita una BD
  sembrada).

El recorrido completo está en
[AGENT_PLAYBOOK.md](../../docs/AGENT_PLAYBOOK.md) §3.1.
