# Agent Playbook

Guía operativa completa para agentes trabajando en TenderFlow (nombre histórico del paquete: `licitaciones-sap`, ver [ADR-015](adr/ADR-015-identidad-tenderflow.md)). Complementa [AGENTS.md](../AGENTS.md) (que es el doc breve siempre-en-contexto) y las reglas por área de `.claude/rules/` con detalle accionable: mapa de paquetes, workflows típicos, patterns por área y glosario del dominio.

---

## 1. Mapa detallado de paquetes

**Typing**: todo el código de producción pasa mypy strict (AGENTS.md §3.1). No hay
paquetes exentos — no reproduzcas aquí un estado por paquete, envejece mal.

| Paquete | Propósito | Entry / fachada | Docs relacionados |
|---|---|---|---|
| `config/` | Settings (pydantic-settings), keywords SAP, constantes PLACSP | `config/settings.py` (compone un mixin por dominio, `config/settings_<dominio>.py`) | [ADR-004](adr/ADR-004-sqlite-turso-vs-postgres.md) (histórico; superado por [ADR-016](adr/ADR-016-destino-persistencia-supabase.md)/[ADR-021](adr/ADR-021-retirada-sqlite.md)) |
| `shared/` | auth_core, dto, geo (NUTS3→CCAA), signing (JWKS), ssrf, csrf, types | `shared/dto/__init__.py` | [SECURITY.md](SECURITY.md) |
| `services/` | Biblioteca de dominio: licitaciones, normalization, classification, rate_limiting, subpaquetes `analytics/`, `competitive/`, `investigador/` (FTS Postgres `tsvector`), `ml/` (todo el ML: clasificadores SAP y de tecnología —`sap_classifier.py`, `tech_classifier.py`, `classifier_pipeline.py`, `classifier_training.py`— y los modelos de baja y retención), `rag/` | `services/licitaciones.py` | [ADR-007](adr/ADR-007-services-domain-layer.md), [ADR-024](adr/ADR-024-services-biblioteca-no-frontera.md) |
| `db/` | Postgres (motor único), upsert batcheado e idempotente, migraciones solo Alembic, repositorios | `db/database.py` (fachada) → `db/connection.py`, `db/schema.py`, `db/upsert.py`; repos en `db/repositories/` | [database-schema.md](database-schema.md), [ADR-001](adr/ADR-001-sql-crudo-vs-orm.md), [ADR-022](adr/ADR-022-frontera-de-persistencia.md), [ADR-016](adr/ADR-016-destino-persistencia-supabase.md), [ADR-021](adr/ADR-021-retirada-sqlite.md) |
| `api/` | FastAPI REST `/api/v1/*` con X-API-Key, ETag, rate limit, CORS, exception handlers | `api/app.py`; routers en `api/routes/` | [ADR-006](adr/ADR-006-etag-pdf-export-ratelimit-redis.md), [api-design.md](api-design.md) |
| `mcp_server/` | Servidor MCP interno de **solo lectura** (`python -m mcp_server`, servicio Render `tenderflow-mcp`): OAuth 2.1 propio con login de Google solo para admins (`auth/`), seis tools en español (`tools/`: esquema, `consultar_sql`, búsqueda, ficha) y el **catálogo de visibilidad** (`catalogo.py`) que decide qué tablas y columnas ve el rol `tenderflow_mcp`. Capa más alta: no importa de `api/` ni `scraper/`. Todo el SQL sigue en `db/` (`db/consulta_libre.py`, `db/mcp_oauth.py`, y `db/mcp_rol.py` para el SQL del rol que el catálogo genera); la auditoría pasa por un único helper (`mcp_server/auth/proveedor.py::auditar_oauth`) | `mcp_server/servidor.py` (`crear_app`); arranque en `mcp_server/__main__.py` | [ADR-036](adr/ADR-036-acceso-interno-por-mcp.md), [runbook](runbooks/mcp-interno.md), [diseño](superpowers/specs/2026-10-15-mcp-interno-design.md) |
| `web/` | Next.js 16 frontend: dashboard analítico, KPIs, búsqueda, administración | `web/src/app/` | [frontend-data-invariants.md](frontend-data-invariants.md) ([ADR-014](adr/ADR-014-integridad-analitica-frontend.md)) |
| `scraper/` | Pipeline multi-fuente (`connectors/`: PLACSP, PSCP, TACRC, TED): descarga ZIP/ATOM, parser CODICE/UBL, circuit breaker, filtros keywords, siembra de negativos (`seed_negatives.py`) | `scraper/pipeline.py`. Los clasificadores **no** viven aquí: están en `services/ml/` y la ingesta los importa de allí; `scraper/ml_classifier.py`, `tech_classifier.py` y `ml_pipeline.py` son alias de compatibilidad para los `.pkl` ya publicados, no puntos de entrada. Su SQL vive en `db/`: la whitelist de TID251 ya no le deja ninguna excepción | [ADR-009](adr/ADR-009-framework-conectores-multifuente.md); cobertura por fuente en [regional-source-coverage.md](regional-source-coverage.md) y [watched-company-awards-coverage.md](watched-company-awards-coverage.md) |
| `scheduler/` | Jobs cron: `run_update`, precomputes (`kpi_`, `aggregates_`), drift, alertas, DLQ retry, + `scheduler/jobs/` (daily_atom, recent_bulk, ml_predicciones, documentos_embeddings, retention_cleanup, watchlist_rules) | `scheduler/loop.py`, `scheduler/run_update.py` | [ADR-012](adr/ADR-012-plano-unico-orquestacion.md); inventario vigente y su plano: [STATUS.md](STATUS.md) |
| `llm/` | Cliente y providers LLM (opcional): OpenAI, Anthropic y NVIDIA NIM (vía API compatible OpenAI), presupuesto/circuit-breaker en `budget.py` | `llm/client.py`, `llm/providers/` | — |
| `observability/` | structlog config, Prometheus metrics, healthcheck, dashboards Grafana | `observability/logging.py` | [sli-slo.md](sli-slo.md), [ADR-019](adr/ADR-019-observabilidad-desplegada.md) |
| `tests/` | pytest con auto-marking; cada test recibe un schema Postgres aislado (`_pg_schema`) vía fixtures `tmp_db`/`api_db`; markers unit/integration/e2e/property/load | `tests/conftest.py` | [testing.md](testing.md), [ADR-018](adr/ADR-018-paridad-motor-tests-produccion.md), [ADR-021](adr/ADR-021-retirada-sqlite.md) |

---

## 2. Comandos y prerrequisitos

El [Makefile](../Makefile) es la fuente canónica. Targets habituales:

| Necesidad | Comando |
|---|---|
| Lint + typecheck + tests unitarios y de integración (sin `slow`), fail-fast | `make check` |
| Todos los gates y ratchets stdlib, con resumen y sin cortar en el primero | `make gates` (los que importan la app: `make gates-deps`) |
| Lint Python | `make lint` |
| Typecheck Python | `make typecheck` |
| Tests unitarios rápidos | `make test-unit` |
| Solo los tests unitarios que toca el cambio, para el bucle local (la 1.ª pasada los corre todos y crea `.testmondata`; no ve cambios en ficheros que no son `.py`, así que antes de subir sigue mandando `make test-unit`) | `make test-afectados` |
| Suite estándar | `make test` |
| Tests de integración | `make test-integration` |
| Validar customizaciones agénticas | `make check-agent-docs` |
| Cobertura de las líneas del diff, el gate de CI (80 %); por defecto con la suite unitaria | `make diff-cover` (`TESTS="tests/test_x.py"` para otros tests) |
| Los hooks de pre-commit sobre todo el árbol, como en CI | `make pre-commit` |
| Qué queda de cada ítem del backlog, antes de proponer mejoras (AGENTS.md §0) | `make backlog-estado` |
| Validar contrato API | `make check-api-contract` |
| Dirección de imports entre paquetes | `make check-layers` |
| `print()` fuera de un `__main__` en `scraper/`, `services/`, `scheduler/` | `make check-prints` |
| Usos de `Any` en producción (no suben; al tipar, bajá `LIMITE`) | `make check-any-count` |
| Operación nueva de la API con su motivo | `make check-api-surface` |
| Uso por espacio/vista (CSV de Vercel Analytics) y operaciones de la API sin llamadas en 30 días (Prometheus); sin datos imprime el catálogo con «pendiente de exportar» | `make inventario-uso` |
| Validar invariantes analíticos del frontend | `make check-frontend-invariants` |
| Lint / typecheck frontend | `make web-lint` / `make web-typecheck` |
| Tests unitarios frontend | `make web-test` (con umbrales: `make web-test-coverage`) |
| Un fichero de test del frontend | `cd web && npm run test -- <ruta>` |
| Solo los tests del frontend a los que llega lo que difiere de `origin/master` | `cd web && npm run test:changed` |
| Tests E2E frontend | `make web-test-e2e` |
| Paridad de variables de entorno | `make check-env-parity` |
| Arrancar API / frontend | `make api` / `make web-dev` |
| Regenerar estado calculado | `make status` |
| Verificar paridad de jobs | `make job-parity` |

`/check` no es un alias de `make check`: corre `make lint`, `make typecheck` y
`make test-unit` por separado para reportar los tres aunque uno falle, y no
ejecuta los tests de integración.

Los tests con BD usan Postgres y requieren `TEST_DATABASE_URL` (`make test-unit`
no la necesita). En local, levantá la
instancia de desarrollo con `docker compose up -d postgres`; cada test recibe un
schema aislado mediante las fixtures de `tests/conftest.py`.

| Control | Sin dependencias | Con dependencias, sin Postgres |
|---|---|---|
| `make gates` | disponible: stdlib + git | disponible |
| `make gates-deps` | requiere deps | disponible |
| `make check-agent-docs` | disponible: stdlib | disponible |
| `make backlog-estado` | disponible: stdlib | disponible |
| `make check-frontend-invariants` | disponible: stdlib | disponible |
| `make lint` | requiere ruff | disponible |
| `make typecheck` | requiere deps y mypy | disponible |
| `make status`, `make job-parity` | requiere deps | disponible |
| `make check-api-contract` | requiere deps | disponible tras `make openapi` |
| `make check-layers`, `make check-prints`, `make check-any-count` | disponible: stdlib + git | disponible |
| `make check-api-surface` | requiere deps | disponible |
| `make inventario-uso` | disponible: stdlib | disponible |
| `make test-unit`, `make test-afectados` | no disponible | disponible: no abre Postgres |
| `make diff-cover` | no disponible | disponible: diff-cover viene en `requirements-dev.txt` |
| `make pre-commit` | no disponible | disponible con red: la primera vez descarga los entornos de sus hooks |
| `make test`, `make check` | no disponible | no disponible sin `TEST_DATABASE_URL` |
| `make web-test`, `make web-test-coverage` | no disponible | requiere `web/node_modules` (`cd web && npm ci`) |
| `graphify *` | solo si el CLI está instalado | igual |
| `python scripts/code_map.py *` | disponible: stdlib + git | disponible |

Un control no ejecutado se reporta como tal; no cuenta como verde ni se
sustituye por otro motor. El catálogo completo sigue disponible con `make help`.

**Qué gate corre dónde.** `scripts/run_gates.py` es la lista: cada
`scripts/check_*.py` está en uno de tres grupos, y `tests/test_unit_run_gates.py`
falla ante uno sin clasificar o ante un gate del grupo stdlib que importe algo
de fuera. `make gates` y `make gates-deps` no
cortan en el primer fallo: corren el grupo entero y resumen al final. La tabla
sale de `python scripts/run_gates.py --list` y el mismo test exige que esta
copia coincida:

<!-- run_gates:inicio -->
| Grupo | Script | Qué comprueba |
|---|---|---|
| `make gates` | `check_layers.py` | imports hacia abajo entre capas (ratchet) |
| `make gates` | `check_prints.py` | ningún `print()` fuera de un `__main__` |
| `make gates` | `check_any_count.py` | usos de Any en producción (ratchet) |
| `make gates` | `check_user_key_ratchet.py` | identidad derivada del correo (ratchet, ADR-030) |
| `make gates` | `check_analytics_unbounded.py` | analítica sin cota (ADR-023) |
| `make gates` | `check_public_surface.py --strict` | superficie anónima sin NIF ni analítica |
| `make gates` | `check_frontend_invariants.py --strict` | integridad analítica (ADR-014) |
| `make gates` | `check_inline_styles.py` | estilos inline del frontend (ratchet) |
| `make gates` | `check_title_attrs.py` | title nativo en el frontend (ratchet) |
| `make gates` | `check_ortografia_ui.py` | tildes del copy de la UI |
| `make gates` | `check_casos_uso.py` | cada caso de uso tiene recorrido |
| `make gates` | `check_env_parity.py` | settings ↔ render.yaml ↔ .env.example |
| `make gates` | `check_requirements_sync.py` | requirements.txt cubre requirements.in |
| `make gates` | `check_backlog_freshness.py --strict` | Estado actual, frescura y tamaño del backlog (ratchet) |
| `make gates` | `check_pr.py` | ninguna migración integrada editada ni borrada (append-only) |
| `make gates` | `check_docs_codigo.py` | lo que docs y comentarios citan del código existe |
| `make gates` | `check_agent_docs.py` | instrucciones, skills, commands y hooks |
| `make gates-deps` | `check_job_parity.py` | todo job tiene plano (ADR-012) |
| `make gates-deps` | `check_api_surface.py` | operación nueva con motivo (AGENTS.md §0) |
| `make gates-deps` | `check_api_convencion.py` | paginación y errores (ratchet) |
| `make gates-deps` | `export_openapi.py {openapi}` | exporta el esquema de los dos siguientes |
| `make gates-deps` | `check_openapi_contract.py --spec {openapi}` | respuestas opacas (ratchet) |
| `make gates-deps` | `check_contract_fixtures.py --openapi {openapi}` | fixtures del frontend |
| fuera | `check_api_breaking.py` | compara el OpenAPI de la base con el de la PR (api-contract-compat) |
| fuera | `check_bundle_budget.py` | necesita el build de producción de web/ (job frontend) |
| fuera | `check_coverage_per_module.py` | necesita coverage.xml de la suite (job test) |
| fuera | `check_follows_paridad.py` | mide contra una base de datos real; es un informe, no un gate |
| fuera | `check_npm_audit.py` | necesita npm y la red (job audit) |
| fuera | `check_security_alerts.py` | consulta la API de GitHub; informe |
<!-- run_gates:fin -->

**El frontend usa Bun para lint, tipos, formato y tests; la cobertura, vitest.**
`make web-lint`, `make web-typecheck` y `make web-test` corren `bun lint` (lee
`web/oxlint.config.ts`) y `bun fmt --check`, `bun check` y `bun test` (configurado en
`web/bunfig.toml`). Los tests se lanzan con `npm run test`, no con `bun test` a
secas: sin `--parallel` los ficheros no se aíslan entre sí, eso no se puede fijar
en `bunfig.toml`, y salen cientos de fallos falsos. Con `--isolate=modules` cada
fichero estrena módulos, pero comparte los globales con los demás de su proceso:
lo que un test cambie en `window` o en un prototipo lo deshace él. CI ejecuta la
suite con `make web-test-coverage`, en vitest, porque Bun no mide ramas ni admite
umbrales por carpeta: un test nuevo tiene que pasar en los dos.

**CI, Vercel y Docker instalan `web/` con `npm run instalar`**: es `bun install
--frozen-lockfile` con la versión de Bun de `web/package.json`. Lee el
`package-lock.json` y no escribe `bun.lock`; el lockfile sigue siendo el de npm
porque Dependabot no hace actualizaciones de seguridad para Bun. Las dependencias
se añaden con `npm install`. Bun no lee `allowScripts`: qué paquetes ejecutan
scripts al instalarse lo dice `trustedDependencies`, y las dos listas van a la par.
En local también sirve, con dos diferencias frente a `npm ci`: no borra lo que
sobra en `node_modules` y no funciona en Windows sin una shell POSIX.

**`make web-test-coverage` no es `vitest run` a pelo.** Pasa por
`web/scripts/run-vitest.mjs`, que además del exit code comprueba cuántos
ficheros de test se ejecutaron de verdad (ratchet `MIN_TEST_FILES`) y busca
errores de arranque del pool. Motivo: vitest sale con **exit 0** cuando no
consigue levantar sus workers (`[vitest-pool]: Failed to start forks worker`) y
reporta `Test Files no tests` — un verde que no probó nada, en local y en CI. Si
ves el mensaje «LA SUITE DE TESTS DEL FRONTEND NO SE EJECUTÓ», tus tests no
fallaron: no llegaron a correr; reintentá con `npm run test:coverage --
--pool=threads --no-file-parallelism`. `npm run test:raw` es la vía sin gate, solo para
depuración manual; nunca en CI.

---

### 2.1 Graphify en el día a día

`graphify` es un CLI local y opcional, no un target del Makefile (no hay
`make graphify-*`); el orden de consulta está en AGENTS.md §1. Se invoca
directo:

```bash
graphify query "donde se calcula la calidad de datos"
graphify path "api.app" "services.licitaciones"
graphify explain "scheduler.loop"
graphify update .            # incremental: ediciones sin renames ni moves
graphify update . --force    # renames, moves, borrados o refactor estructural
```

En Claude Code, `/graph-refresh` envuelve el `update` con verificación de mtime
y borra el flag `.graph_stale`. `graphify-out/` es una caché local y no se
versiona (AGENTS.md §1). Sin el CLI (CI, sesiones remotas), el equivalente es
`scripts/code_map.py`, que solo necesita Python:

```bash
python scripts/code_map.py simbolo classify_licitacion   # definición y usos
python scripts/code_map.py importadores db.upsert        # quién importa el módulo
python scripts/code_map.py paquete services/rag          # módulos y API pública
python scripts/code_map.py fichero api/routes/ask.py     # esquema e imports del repo
python scripts/code_map.py tests db.upsert               # tests que llegan al módulo
```

Omití el `update` del post-flight y decilo en el PR.

**MCP en VS Code.** `.vscode/mcp.json` ejecuta `graphify-mcp` sobre
`graphify-out/graph.json` y presupone que está en el `PATH`. Para usarlo,
instalá el extra MCP (`uv tool install "graphifyy[mcp]"`) y generá el grafo
(`graphify extract . --code-only`, que excluye la documentación y lo que no
reconoce como código). El MCP consulta ese archivo; no lo construye ni lo
actualiza.

### 2.2 Entorno local: worktrees y Windows

Al arrancar, el hook `session_start_contexto.py` dice qué le falta al checkout
y qué PR y ramas hay vivos. Lo que sigue es el porqué de cada aviso, para quien
no lo recibe (un subagente) o quiere entenderlo.

**Un worktree nuevo no trae nada instalado.** Ni `.venv`, ni `.env`, ni
`web/node_modules`: los tres están fuera de git.

- **Python.** Se usa el `.venv` del checkout principal por ruta absoluta. Su
  `pip install -e` apunta a ese checkout, así que `python scripts/x.py` desde
  el worktree importa **el código del principal** sin avisar: prefijá
  `PYTHONPATH="$PWD"`. pytest no lo necesita (fija su rootdir).
- **`ENV=dev`.** Sin `.env`, `config.settings` arranca en `prod` y aborta
  pidiendo `SIGNING_KEY`. Es el mismo valor que usa el job de tests de CI.
- **`PYTHONUTF8=1`** en Windows: varios scripts imprimen tildes y símbolos y la
  consola (cp1252) los rechaza con `UnicodeEncodeError`.
- **Frontend.** `npm ci` en `web/` del worktree. No enlaces el `node_modules`
  de otro checkout: si va por detrás del lockfile, los resultados son de otra
  versión de vitest o de Next. `npm run build` falla en Windows por un script
  POSIX de codegen; `npx next build` hace lo mismo sin él.

Con eso, el equivalente de `make check` sin `make` (Git Bash no lo trae):

```bash
PY="<checkout principal>/.venv/Scripts/python.exe"
export ENV=dev PYTHONPATH="$PWD" PYTHONUTF8=1
"$PY" -m ruff check . && "$PY" -m mypy . && "$PY" -m pytest tests/ -m "unit and not slow" -q
```

**Un rojo en un módulo que no tocaste suele ser el entorno, no tu cambio.** Un
`.venv` instalado hace semanas va por detrás de `requirements-dev.txt` (un
`mypy` que protesta por una librería sin anotar, un test que pide un paquete
que el lock añadió después). Antes de diagnosticarlo, corré lo mismo sobre `master`: si falla
igual, es de base y se dice así en el PR.

**Los tests con BD no corren en el host Windows.** No basta con un Postgres
accesible: las fixtures `tmp_db`/`api_db` lanzan `pg_dump` como subproceso, así
que hace falta el cliente de Postgres en el PATH, y `config.settings` rechaza
un host de BD que no sea `localhost` sin `sslmode`. `make test-unit` no abre
Postgres y sí corre. Lo que no se pueda ejecutar se reporta como no ejecutado
(AGENTS.md §4); el job `Tests (Postgres)` de CI es la verificación fiable.

**Trampas de Git Bash** que dan un resultado falso en vez de un error:

- Un argumento que empieza por `/` se convierte en ruta de Windows
  (`npx playwright test -g "/patrón"` no encuentra tests): quitá la barra o
  prefijá `MSYS_NO_PATHCONV=1`. Dentro de una cadena no se convierte, y Node
  recibe `/c/...` tal cual: pasala por `cygpath -m`.
- Un heredoc cuyo cuerpo lleva comillas simples falla con «unexpected EOF»:
  escribí el script en un fichero y ejecutalo.
- No hay `jq`: usá el `--jq` de `gh`.

**Antes de levantar la API en local, mirá a qué base apunta tu `.env`.** Si es
una base compartida, cada API local retiene conexiones de su pooler aunque no
reciba tráfico: arrancala con los pools al mínimo (`DB_POOL_SIZE=2`,
`DB_READ_POOL_SIZE=2`, `DB_POOL_MIN_SIZE=1`, `DB_READ_POOL_MIN_SIZE=1`) y parala
al acabar. La ruta mínima en PowerShell está en
[windows-happy-path.md](windows-happy-path.md).

**Sesiones remotas (Claude Code web).** El hook `session_start_pg.py` provisiona
Postgres al arrancar (cluster local, rol, base, `pg_trgm` y `vector`) y deja
`TEST_DATABASE_URL` en `.env`: `make test-unit` y `make check` valen también ahí.
Si no lo consigue, lo dice en su mensaje.

- El setup script del entorno «Tenderflow» instala las dependencias de Python,
  `web/node_modules`, `diff-cover` y el hook de git de pre-commit. Se edita en los
  ajustes del entorno, no en el repo.
- Si faltan las de Python, van en un `.venv`: el `pip` del sistema no puede
  reemplazar los paquetes que instaló Debian. `pip install -r requirements-dev.txt`
  (incluye las de producción) y `pip install -e .`. El Makefile llama a `ruff`,
  `mypy` y `pytest` por su nombre: activá el `.venv` antes de `make`.
- `make lock` compila `requirements-dev.txt` con `--constraint=requirements.txt`:
  CI prueba las versiones que corre producción.

### 2.3 Lo que verifica un cambio además de los tests

- **Cambios en el prompt de clasificación** (`services/llm_tech_labeling.py`):
  los tests sustituyen al proveedor, así que no dicen nada del prompt.
  `make eval-clasificacion` lo mide contra el LLM real —estabilidad entre
  repeticiones, confianza en las respuestas que se contradicen y, con
  `--contra`, qué anuncios cambian respecto a la ejecución anterior—. Manual y
  fuera de CI: consume cuota del proveedor. `make eval-llm` hace lo propio con
  la generación RAG.
- **Cambios en el glosario del MCP o en la descripción o la salida de una tool**:
  `make eval-mcp` hace las preguntas de `mcp_server/evaluacion.xml` a un LLM real
  contra el servidor desplegado; con `--contra` dice cuáles dejó de acertar
  ([runbook](runbooks/mcp-interno.md)).
- **Con una BD sembrada**, y por eso fuera de `make check`: `make fuzz-api`
  (ninguna operación devuelve 5xx) y los E2E de Playwright, que en CI corren contra
  Postgres, la API y el build de producción y bloquean el merge.
- `make audit-truth-check` mide la verdad del dato contra una BD real; su versión
  programada avisa por correo. `make mutation-sample` y `make web-mutation` son
  informes, no gates.

## 3. Workflows

Los pasos de post-flight de abajo asumen entorno completo. Si el CLI `graphify`
no está instalado, omití `graphify update .`; si no hay Postgres, ejecutá los
controles disponibles y reportá los tests como no ejecutados (AGENTS.md §4).

### 3.1 Añadir un endpoint a la API

1. **Define el contrato**: el DTO request/response (Pydantic v2) va junto a su ruta si solo lo usa ella; si lo comparten dos o más rutas, en el submódulo de su dominio de `shared/dto/`, re-exportado desde `shared/dto/__init__.py` (el criterio está en su docstring).
2. **Repositorio**: si lee/escribe datos nuevos, añade método en `db/repositories/<entidad>.py` (patrón existente: ver `db/repositories/licitaciones/`, un paquete con un mixin por familia de métodos cuando el fichero crece). Si requiere SQL nuevo, mantén upsert idempotente. Un solo sitio por entidad: `audit`, `webhooks`, `watchlist` y `empresas` tienen además un módulo `db/<x>.py` con la lógica con estado (cadena hash, firma, backfill); el reparto está en [ADR-022](adr/ADR-022-frontera-de-persistencia.md) y en la cabecera de cada fichero.
3. **Lógica de dominio**: si el endpoint transforma datos o aplica una regla de negocio, añade función en `services/<dominio>.py`. Si es CRUD passthrough, la ruta puede llamar a `db.*` directo ([ADR-024](adr/ADR-024-services-biblioteca-no-frontera.md)). SQL nuevo nunca va en la ruta: vive en `db/` (§3).
4. **Ruta**: crea o edita el router en `api/routes/<recurso>.py`. Si requiere auth, `Depends(require_any_auth)` (sesión o API key) o `Depends(require_api_key)` / `require_scope("…")` (solo API key). Registralo en `api/app.py` (sección `include_router`). Cada operación nueva entra en `NUEVAS` de `scripts/check_api_surface.py` con su motivo (AGENTS.md §0); `make check-api-surface` lo comprueba.
5. **Errores**: `HTTPException(status_code=…, detail="motivo en español")`; el manejador de `api/errors.py` la convierte en `ProblemDetail`. Un tipo de error propio es una subclase registrada allí ([api-design.md](api-design.md)).
6. **Tests**: crea `tests/test_<recurso>_api.py` con `fastapi.testclient.TestClient`. Si hace BD, usa fixture `tmp_db` de `conftest.py`. La categoría sale sola: `integration` en cuanto el test usa `tmp_db`/`api_db` (directo o vía `client`/`api_key`/`auth`), `unit` si no; no pongas marker (AGENTS.md §3.4).
7. **Post-flight**: `/check` → `graphify update .`.

### 3.2 Añadir una página al frontend

1. **Nueva ruta**: crea directorio en `web/src/app/(dashboard)/<nombre>/page.tsx`.
2. **Componentes reutilizables**: van en `web/src/components/`. UI primitivos en `web/src/components/ui/`.
3. **Carga de datos**: usa los hooks de TanStack Query en `web/src/hooks/`. API client en `web/src/lib/api-client.ts`.
4. **Tests**: tests e2e con Playwright en `web/e2e/` (`web/src/test/` solo tiene helpers de vitest).

### 3.3 Añadir un job al scraper

1. **Filtro keywords**: si filtra por tecnología nueva, añade lista en `config/keywords.py` (patrón: `SAP_KEYWORDS`, `TECHNOLOGY_KEYWORDS`).
2. **Fuente nueva**: un conector en `scraper/connectors/` registrado en `REGISTERED_SOURCES` y lanzado con `run_connector`, que ya hace descarga → parse → filtrar → clasificar → upsert ([ADR-009](adr/ADR-009-framework-conectores-multifuente.md)).
3. **Upsert**: usa `db.upsert` (idempotente). Si falla, va a DLQ automáticamente. Ver runbook [dlq-replay.md](runbooks/dlq-replay.md).
4. **Circuit breaker / reintentos**: usa los wrappers existentes en `scraper/` (no implementes uno nuevo).
5. **Tests integration**: `tests/test_<pipeline>_integration.py` (queda marcado `integration` por usar `tmp_db`; sin marker manual, AGENTS.md §3.4).
6. **Schedule**: registrá en `scheduler/run_update.py` y si corresponde en `.github/workflows/scrape*.yml` (condiciones en AGENTS.md §6).

### 3.4 Fix de bug

1. **Reproducir con test primero**: añadí test que falla con el bug actual (`tests/test_<area>_<bug>.py`). Sin marker de categoría: lo infiere `tests/conftest.py` (AGENTS.md §3.4).
2. **Localiza la causa**: `graphify query "<síntoma>"` o `graphify path "<entry>" "<componente>"`.
3. **Fix mínimo**: cambio puntual; no aproveches para refactor.
4. **Verifica**: el test añadido pasa, `/check` verde, no rompiste otros tests.
5. **Post-flight**: `graphify update .`.
6. **Commit**: convencional. Sin `--no-verify`.

### 3.5 Refactor / mover archivos

1. **Antes**: corre `/check` para tener una baseline verde.
2. **Mueve / renombra**.
3. **Actualiza imports**: usa Edit en cada caller (graphify path te dice cuáles).
4. **Post-flight obligatorio**: `graphify update . --force` (porque eliminás nodos viejos).
5. **Verifica**: `/check` verde + ningún `from <old-path>` en grep.
6. **ADR**: si cambiás boundaries entre paquetes (p.ej. mover lógica de `db/` a `services/`), abrí un ADR en `docs/adr/`.

---

## 4. Patterns por área

| Decisión | Regla |
|---|---|
| ¿SQL crudo o ORM? | SQL crudo con repositorios finos (ver [ADR-001](adr/ADR-001-sql-crudo-vs-orm.md)), siempre dentro de `db/`. Las excepciones legacy congeladas por TID251 no autorizan SQL nuevo fuera de esa capa. |
| ¿Cómo importar desde `db/`? | Preferí la fachada `from db.database import X` para aislarte de la organización interna (ver su docstring para el catálogo de símbolos). Pero **abrir conexiones está baneado por TID251 en ambas formas**: ni `db.connection.connect`/`connect_read` ni sus alias `db.database.connect`/`connect_read` fuera de la whitelist de `pyproject.toml` — la fachada no es vía de escape. Necesitás una query nueva: va a `db/` (repository o función de módulo, [ADR-022](adr/ADR-022-frontera-de-persistencia.md)). |
| ¿Servicio vs `db/` directo en la ruta? | **CRUD simple → `db.*` directo desde la ruta; regla de negocio o transformación de dominio → `services/`** ([ADR-024](adr/ADR-024-services-biblioteca-no-frontera.md)). `services/` es biblioteca, no frontera obligatoria: no envuelvas un passthrough (leer por id, listar paginado, log de auditoría) en una capa que no transforma nada. La ruta siempre orquesta auth, validación y serialización. |
| ¿Cache en frontend? | Invalidación cross-process vía `db/cache_signal.py` para refrescar datos server-side tras cada scraping. |
| ¿API de una biblioteca externa? | La versión vigente es la de `requirements.txt` y `web/package-lock.json`, no la que recuerdes: varias dependencias van por versiones mayores recientes (sobre todo en `web/`) que cambiaron su API. Antes de escribir contra una API que no hayas comprobado en el propio repo, consultá su documentación de esa versión —Context7 (`resolve-library-id` → `query-docs`) si tu cliente lo tiene conectado; si no, la documentación oficial—. Para dominio, SQL y reglas del repo no sirve: ahí mandan el código, los ADR y AGENTS.md. |
| ¿Cómo añado settings? | Campo nuevo en el mixin de su dominio (`config/settings_<dominio>.py`; `config/settings.py` solo los compone), con sus validadores al lado + default seguro + entry en `.env.example`. Nunca leer `os.environ` directo. |
| ¿Cómo añado un test slow? | Nombrá el archivo con token `performance` o `load`, o marca explícito con `@pytest.mark.slow`. `make test` excluye `integration_e2e` por defecto. |
| ¿Tabla nueva en la BD? | Además de la migración, **clasifícala en `mcp_server/catalogo.py`** (visible / columnas excluidas / oculta) y regenera el SQL del rol con `python scripts/gen_mcp_grants.py`; `tests/test_mcp_catalogo_integration.py` falla si queda sin clasificar. Una tabla con credenciales o secretos va como oculta. El SQL regenerado lo reaplica la entrega tras el merge, detrás de la migración ([ADR-042](adr/ADR-042-entrega-automatica-tras-ci.md)); si la migración no es aditiva, `migrate.yml` al lanzarlo a mano. |
| ¿Rate limit? | `services/rate_limiting.py` (en BD) o `services/rate_limit_redis.py` (Redis, opcional). No reinventar. |
| ¿Auth en endpoint nuevo? | Sesión o API key: `Depends(require_any_auth)` (`api/routes/dual_auth.py`). Solo API key: `Depends(require_api_key)`, o `require_scope("…")` si pide un scope (`api/auth.py`; referencia, `api/routes/webhooks.py`). |
| ¿Ampliar el golden del clasificador SAP? | Tres pasos, todos en `scripts/`: muestrear con `sample_golden_candidates.py` (BD, o un export CSV/JSONL con `--desde`), etiquetar con `revisar_golden_candidates.py <fichero>` (terminal, guarda tras cada respuesta, reanudable, no enseña `keyword_match` ni `ml_proba`) y medir con `revisar_golden_candidates.py --estado` (mínimos de `services/ml_eval.py` y bootstrap del umbral con `ml_eval.umbral_bootstrap`). **Las etiquetas las pone una persona**: nunca se generan ni se rellenan con reglas o LLM. Detalle en [model-rollback.md](runbooks/model-rollback.md#ampliar-el-golden-del-clasificador-sap). El golden de «¿es TI?» tiene su propio flujo ([etiquetado-ti.md](runbooks/etiquetado-ti.md)). |

---

## 5. Glosario del dominio

Los códigos sueltos de los comentarios (`S2.1`, `D16`) están en
[codigos-internos.md](codigos-internos.md).

| Término | Significado |
|---|---|
| **PLACSP** | Plataforma de Contratación del Sector Público (España) — fuente de las licitaciones. |
| **CODICE / UBL** | Formato XML estándar europeo en que PLACSP publica los anuncios. |
| **CPV** | Common Procurement Vocabulary — códigos UE para clasificar bienes/servicios licitados. `CPV_PREFIXES_TI` en `config/constants.py` son los prefijos de software y servicios TI (48/72: corroboran keywords ambiguas y son la población del clasificador); `CPV_PREFIXES_UNIVERSO` añade la 32 (telecomunicaciones) y decide qué se ingiere sin keyword (`cpv_ti_universe`) en todas las fuentes con CPV. |
| **CCAA** | Comunidad Autónoma — mapeada desde NUTS3 vía `shared/geo.py`. |
| **NUTS3** | Nomenclatura europea de unidades territoriales nivel 3 (provincia ES). |
| **Licitación** | Anuncio de contratación pública (pre-info, anuncio, adjudicación, formalización). |
| **Adjudicación** | Decisión de a qué empresa se asigna la licitación. Tabla separada en BD. |
| **DLQ** | Dead Letter Queue — registros que el upsert no pudo procesar. Se reintentan y se cierran solos: [dlq-replay.md](runbooks/dlq-replay.md). |
| **KPI precompute** | Job batch que pre-calcula métricas para el dashboard (evita queries pesadas en runtime). Ver `scheduler/kpi_precompute.py`. |
| **Watchlist** | Suscripción de usuario a criterios (CPV, keyword, CCAA, importe mínimo) → email automático. |
| **pgvector** | Índice vectorial para similitud semántica entre licitaciones y para el retrieval de pliegos (`documento_vectores`, solo los que están en juego). Sustituyó a FAISS, retirado el 2026-07-04: el motor de búsqueda es Postgres y solo Postgres (`tsvector`, `pg_trgm`, pgvector). |
| **FTS** | Full-text search con `tsvector`/`ts_rank_cd` de Postgres, usado por `services/investigador/` (el nombre `fts5_*` sobrevive en algunas firmas por compatibilidad de contrato). La búsqueda del Investigador y el contexto general de `/ask` entran por `services/investigador/busqueda.py`: interpreta los filtros de la frase (`consulta.py`) y busca en anuncios y en pasajes de pliego (`db/repositories/investigador.py`). |
| **Concept drift** | Cambio en la distribución de los datos (PSI) y reentrenamiento por feedback — `scheduler/concept_drift.py`. |
| **ETag** | Header HTTP para cache de exports PDF (ver [ADR-006](adr/ADR-006-etag-pdf-export-ratelimit-redis.md)). |

---

## 6. Cuándo NO seguir este playbook

- El usuario pide explícitamente otra cosa.
- Hay un ADR posterior que contradice algo aquí (los ADRs son la fuente de verdad sobre decisiones arquitectónicas; este playbook describe el estado vigente).
- El código contradice este playbook **consistentemente**: probablemente el playbook está desactualizado → marcá el desajuste y proponé update.
