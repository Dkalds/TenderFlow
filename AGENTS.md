# AGENTS.md

Fuente canónica de instrucciones para todos los agentes. `CLAUDE.md` y
`.github/copilot-instructions.md` solo añaden adaptaciones de plataforma. **Si
editás una regla común, editála aquí.**

Este archivo contiene únicamente reglas siempre relevantes. El detalle
operativo vive en [docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md), el estado
calculado en [docs/STATUS.md](docs/STATUS.md), el trabajo priorizado en
[docs/IMPROVEMENT_BACKLOG.md](docs/IMPROVEMENT_BACKLOG.md) y el diagnóstico
UX/UI del frontend con su roadmap por olas en
[docs/UX_AUDIT.md](docs/UX_AUDIT.md).

---

## 0. Alcance y prioridades

**Antes de añadir una superficie nueva** (endpoint, espacio de consola,
pantalla), comprobá que ninguna existente cubre ya el caso, y que la que añadís
muestra datos reales desde el primer commit: el producto llegó a acumular 154
endpoints y 13 espacios de consola en doce días, y varias de esas superficies
mostraban datos fabricados o placeholder.

**Un skill instalado que encaja con la tarea es obligatorio, no una
sugerencia**: se carga antes de escribir el cambio, y aplicar sus reglas de
memoria no lo sustituye. Qué skill encaja con qué trabajo lo dice la
adaptación de cada plataforma (`CLAUDE.md` para Claude Code).

La misma pregunta vale para cualquier cambio, no solo para superficies. El
skill `ponytail` (instalado desde `skills-lock.json`, se usa en nivel lite)
fija la escalera que se recorre antes de escribir: ¿hace falta?, ¿ya existe
en el repo?, ¿lo da la biblioteca estándar o una dependencia instalada?,
¿cabe en una línea legible?; y pide nombrar en una línea lo que se dejó
fuera y lo que no se comprobó. Es un criterio sobre el tamaño del cambio, no
una licencia para recortar §3 y §4: el typing strict, los DTOs tipados, el
test que cubre el caso de uso y los docs generados forman parte del «cambio
completo», no del adorno. Un atajo deliberado con límite conocido se marca en
el código como `shortcut: <límite>, <cuándo subirlo>` en vez de `TODO`, para
que `git grep 'shortcut:'` sea el libro de deuda.

Para la API esa comprobación deja rastro: `scripts/check_api_surface.py` falla
ante una operación que no esté en la línea base
(`api/superficie_congelada.txt`, que solo encoge) ni en su lista `NUEVAS`, donde
cada operación añadida lleva escrito qué superficie existente se miró y por qué
no alcanza. No es un congelamiento —añadir un endpoint cuesta una línea—; lo
que impide es añadirlo sin haberse hecho la pregunta.

Salvo que el usuario priorice otra cosa, seguí el orden de
[docs/IMPROVEMENT_BACKLOG.md](docs/IMPROVEMENT_BACKLOG.md). Un ítem cerrado se
**borra** del backlog en vez de acumularse: el rastro es el PR que lo cerró
(`git log` y su descripción), y lo duradero va a su sitio —ADR, RFC o
runbook—. [docs/archive/IMPROVEMENT_BACKLOG_CERRADOS.md](docs/archive/IMPROVEMENT_BACKLOG_CERRADOS.md)
es histórico congelado: no se le añade nada. Un backlog que nadie puede leer
entero no prioriza nada.

**Una mejora se verifica antes de proponerla.** El **Problema** de un ítem se
queda en el día en que se abrió; lo que sigue abierto lo dice su línea
**Estado actual**, que se reescribe (no se apila) cada vez que el ítem avanza y
lo clasifica como `código`, `propietario`, `medir` o `mixto`. El backlog se lee para
proponer con `make backlog-estado` (título, clase y Estado actual de cada
ítem), no en diagonal. Antes de proponer o planificar algo, sea del backlog o
nuevo, buscá en el código el símbolo, fichero o setting que daría por ausente.
El 2026-11-07 un informe propuso siete mejoras leyendo solo los Problema y
cinco ya estaban hechas: faltaban acciones del propietario, que viven en la
sección «Acciones del propietario» del backlog. Lo sostienen
`check_backlog_freshness.py`, que falla si un ítem no tiene Estado actual o
tiene una nota posterior a él, y, en Claude Code y Codex, un hook que recuerda
esta regla cuando se piden mejoras.

No escribas aquí hechos calculables (conteos de tests, coverage, tamaño de
ratchets, jobs o endpoints): pertenecen a [docs/STATUS.md](docs/STATUS.md), que
genera `make status`. Los RFCs de features ya existentes se implementan sin
crear otro RFC; las excepciones están en la política de §5.

---

## 1. Cómo navegar el código (graphify-first)

Usá este orden para preguntas de arquitectura y relaciones cross-file:

1. Si el ejecutable `graphify` está disponible y existe `graphify-out/graph.json`,
    usá `graphify query`, `graphify path` o `graphify explain`. El CLI es opcional
    y el paquete publicado se llama `graphifyy`; no lo añadas a las dependencias
    del proyecto ni ejecutes su instalación salvo que la tarea pida configurar
    Graphify.
2. Si el CLI no está, usá `python scripts/code_map.py` (solo biblioteca
    estándar, lee el árbol tal como está): `simbolo <nombre>` da la definición y
    sus usos, `importadores <módulo>` quién lo importa, `paquete <paquete>` y
    `fichero <ruta>` el esquema. Cubre el código Python.
3. Para lo demás (frontend, SQL, configuración), búsqueda textual y el mapa de
    [docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md). Seguí con la tarea: la
    ausencia del CLI no es un error.

Leé archivos raw cuando vayas a modificar o depurar código concreto, o cuando
ninguna de las dos herramientas tenga el detalle necesario.

En Claude Code el orden no depende de acordarse: con el CLI y el grafo
disponibles, el hook de búsqueda bloquea el primer `grep`/`rg` de la sesión que
busca un símbolo por el código hasta que se haya consultado el grafo
(`CLAUDE.md`, **Hooks**). Para un literal, un documento o un fichero que ya
conocés, buscá directamente.

**`graphify-out/` no se versiona**: es una caché local que puede ir por detrás
del código; se pone al día con `graphify update .` cuando el CLI está
disponible. De la documentación solo tiene los títulos de sección, no el texto
(ni eso, si se generó con `--code-only`), y el SQL solo si está instalado su
parser: usalo como mapa y verificá en los archivos fuente los detalles que
importen. La configuración MCP de VS Code
(`.vscode/mcp.json`) y cómo generar el grafo están en
[docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md) §2.1.

---

## 2. Mapa de áreas

El mapa detallado, entry points y documentación por paquete viven en
[docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md). Límites que hay que conservar:

- `db/` posee la persistencia y todo SQL.
- `services/` contiene reglas y transformaciones de dominio; no es una frontera
    obligatoria para CRUD simple.
- `api/` expone HTTP y `web/` solo consume contratos tipados de esa API.
- `scraper/` ingiere; `scheduler/` orquesta su ejecución. Los modelos con los
    que se clasifica viven en `services/ml/`, no en `scraper/`: servir una
    predicción no depende del paquete de ingesta.
- **Los imports van hacia abajo.** Orden de capas, de abajo arriba:
    `config < observability < shared < llm < db < services < scraper <
    scheduler < api < mcp_server`. Un paquete importa de sí mismo y de los que
    tiene por debajo; además ni `api/` ni `mcp_server/` importan de `scraper/`,
    y `mcp_server/` no importa de `api/`. Un import dentro de una
    función cuenta igual. `scripts/check_layers.py` es un ratchet cuya lista
    de violaciones heredadas (`CONGELADAS`) ya está vacía, y **no se le añaden
    entradas** —si dos capas necesitan la misma pieza, la pieza baja, o se
    invierte la dependencia.

---

## 3. Invariantes que nunca romper

1. **Typing strict en todo el código de producción**: `pyproject.toml` declara `strict = true` global. Los únicos overrides son `tests.*`/`scripts.*` y dependencias de terceros sin stubs. Si tocás cualquier `.py` de producción, sale strict o no sale. No añadas `# type: ignore` ni `Any` sin un comentario inline que explique el motivo, y nunca abras un override nuevo de módulo en `pyproject.toml`.
2. **Upsert idempotente**: cualquier escritura desde scraper debe poder re-ejecutarse sin duplicar (ver `db/upsert.py`).
3. **Migraciones append-only**: nunca modificar migraciones alembic ya commiteadas. Siempre nueva revisión. El esquema cambia solo así: nada de DDL por el MCP o la CLI de Supabase (`execute_sql`, `supabase migration`, `supabase db push`), que aquí es solo el host de Postgres.
4. **Auto-marking de tests**: `tests/conftest.py` infiere `unit`, `integration`, `e2e`, `property` y `load` por nombre, y además marca `integration` todo test cuyo cierre de fixtures abra Postgres (`tmp_db`/`api_db`, directo o transitivo vía `client`/`api_key`/`auth`) — `unit` significa "sin BD" de verdad, y también sin red: un test `unit` que resuelva o conecte fuera de la máquina falla (guard de `tests/conftest.py`; si necesita una respuesta DNS, parchea `socket.getaddrinfo`). `load` casa como palabra del nombre del módulo, y `tests/test_markers_automarking.py` lista por nombre los módulos que quedan fuera de `make check`. No introduzcas markers manuales de categoría: renombrá el test (la categoría por BD sale sola del fixture). Las excepciones históricas están congeladas por `scripts/check_agent_docs.py`; `slow` sí puede marcarse explícitamente. `make check` corre `unit or integration`; `make test-unit` es el bucle rápido sin BD.
5. **DTOs Pydantic v2** son el contrato API↔web (`shared/dto/`, un submódulo por dominio re-exportado desde `shared/dto/__init__.py`). Cambios a campos requieren migración consciente. Una ruta nueva **nace tipada**: `dict[str, Any]` genera `{ [key: string]: unknown }` en el cliente y obliga al frontend a duplicar la forma a mano. `scripts/check_openapi_contract.py` es un ratchet con allowlist decreciente — **no se le añaden entradas**.
6. **HMAC-signed CSRF + argon2/bcrypt** para auth (`shared/auth_core.py`). No reemplazar por algo más débil.
7. **Pre-commit obligatorio**: ruff + mypy + bandit + codespell + gitleaks + detect-secrets + `check-agent-docs` corren en cada commit (`.pre-commit-config.yaml` es la lista vigente). No bypassear con `--no-verify`.
8. **Frontend siempre vía API**: `web/` no accede a `db.*` ni a la capa Python de servicios de forma directa; consume `api/` mediante HTTP/OpenAPI y contratos tipados. Código nuevo **debe** respetar este invariante.
9. **Un solo plano de orquestación por entorno**: los planos GitHub Actions y APScheduler nunca corren activos contra la misma BD (ADR-012). Variable `SCHEDULER_PLANE` declara el dueño.
10. **Todo el SQL vive en `db/`** (ADR-022). `db/repositories/*` (clases) y `db/*.py` (funciones de módulo) son el mismo estrato; ninguno se migra al otro por estilo. SQL nuevo fuera de `db/` está prohibido. El ratchet TID251 lo hace cumplir: su whitelist de violaciones legacy (`[tool.ruff.lint.per-file-ignores]` en `pyproject.toml`) ya está vacía —solo quedan `db/**` y `tests/*`, exentos por diseño— y **no se le añaden entradas**. También prohíbe abrir `db.connection.connect`/`connect_read` o sus alias en `db.database` fuera de `db/` y `tests/`. Los fragmentos SQL constantes viven en `db/sql_fragments.py`; `services/` los importa de allí e interpola con `# noqa: S608` justificado inline. El conteo vigente está en [docs/STATUS.md](docs/STATUS.md).

    **Quién puede llamar a `db/`** (ADR-024): este invariante gobierna *dónde vive el SQL*, no *qué capa invoca persistencia*. `services/` es biblioteca de dominio, no frontera obligatoria. La regla vigente es **CRUD simple → `db.*` directo (incluido desde `api/routes/`); regla de negocio o transformación de dominio → `services/`**. No refactorices un passthrough (leer por id, listar paginado, log de auditoría, crear/revocar sesión) para meterle una capa de servicio que no transforma nada.

---

## 4. Validación y comandos

El [Makefile](Makefile) es la fuente de comandos; el catálogo y la matriz de
prerrequisitos están en [docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md).

- Para cambios Python: `make lint`, `make typecheck` y `make test-unit`.
    `make check` es el atajo fail-fast: lint, typecheck y la suite
    `(unit or integration) and not slow` (necesita `TEST_DATABASE_URL`).
- `/check` es un workflow de Claude, no un alias de `make check`: corre
    `make lint`, `make typecheck` y `make test-unit` por separado y reporta los
    tres aunque uno falle. No ejecuta los tests de integración.
- `make gates` corre todos los gates y ratchets que solo necesitan la
    biblioteca estándar, sin cortar en el primer fallo: es lo que se puede
    ejecutar en un checkout sin dependencias. `make gates-deps` corre, aparte,
    los que importan la app.
- Antes de subir: `make diff-cover` reproduce el gate de CI que exige un 80 %
    de cobertura sobre las líneas que cambia la rama (por defecto con la suite
    unitaria: lo que solo cubre un test de integración sale como falta hasta
    que se le pasa en `TESTS=`), y `git commit` pasa los
    hooks de pre-commit solo si su hook de git está instalado
    (`pre-commit install`; §3.7). Sin ellos, esos dos fallos llegan por el CI.
- Para cambios frontend: `make web-lint`, `make web-typecheck` y los tests
    relevantes. Los cambios analíticos también requieren
    `make check-frontend-invariants`.
- Para contratos API: `make check-api-contract`. Para customizaciones de
    agentes: `make check-agent-docs`.
- Si añadís un módulo, movés código entre paquetes o tocás imports entre
    ellos: `make check-layers`. Si añadís o retirás una ruta de la API:
    `make check-api-surface` y `make status`. En CI corren dos veces: en
    `make gates` y `make gates-deps` (`scripts/run_gates.py`), y dentro de
    la suite (`tests/test_unit_ratchet_*.py`). Cuáles de esos tests de
    ratchet repiten un gate de `run_gates.py` lo congela
    `tests/test_unit_run_gates.py`; fuera de ese patrón hay otros tests que
    también corren un gate sobre el árbol (p. ej. el de `user_key`).
- Si añadís, cambiás o retirás algo que una persona hace con el producto de
    punta a punta: [docs/casos-de-uso.md](docs/casos-de-uso.md) es el catálogo,
    y cada caso necesita un recorrido —un test de escenario por la API
    (`tests/test_escenario_*.py`) o un E2E (`web/e2e/`)— que lo cite por su
    identificador. `make check-casos-uso` lo comprueba y `make casos-uso`
    regenera la tabla; corre también dentro de la suite
    (`tests/test_unit_ratchet_casos_uso.py`).
- Gates que exigen BD sembrada y por eso no entran en `make check`: `make
    fuzz-api` (ninguna operación puede devolver 5xx; ratchet `KNOWN_5XX` que
    solo encoge) y los E2E de Playwright, que en CI corren contra Postgres +
    API + build de producción y **bloquean el merge**. `make audit-truth-check`
    mide la verdad del dato contra una BD real y su versión programada avisa
    por email. `make mutation-sample` y `make web-mutation` (Stryker sobre
    `web/src/lib`) son informes, no gates.

Los tests con BD usan exclusivamente Postgres y requieren `TEST_DATABASE_URL`;
`make test-unit` no abre Postgres y corre sin ella. Si faltan dependencias,
Postgres o el CLI de Graphify, ejecutá solo los controles disponibles y reportá
explícitamente cuáles no se ejecutaron y por qué. Un control omitido no cuenta
como verde y no se sustituye por otro motor.

[docs/STATUS.md](docs/STATUS.md) se regenera con `make status`; no lo edites a
mano.

---

## 5. Workflow estándar

**Pre-flight:**
1. Para preguntas de arquitectura o relaciones entre ficheros, seguí el orden de §1 (Graphify CLI → `scripts/code_map.py` → búsqueda textual).
2. Lee [docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md) si vas a tocar un área que no conocés.
3. Revisa [docs/IMPROVEMENT_BACKLOG.md](docs/IMPROVEMENT_BACKLOG.md) si te pidieron "encuentra una mejora".

**Post-flight (siempre tras editar `.py`):**
1. Corré `/check` o los tres controles Python de §4. Si faltan prerrequisitos, reportá los controles no ejecutados.
2. Si el CLI y `graphify-out/graph.json` están disponibles, corré `graphify update .`; usá `--force` para módulos nuevos, renames o moves. Si no están, omitilo. (En Claude Code y Codex lo lanza solo el hook de Stop al acabar el turno; `--force` sigue siendo a mano.)
3. Si el cambio contradice una decisión registrada en `docs/adr/` o un invariante de la sección 3, abrí una nueva revisión ADR en `docs/adr/` antes de mergear.
4. Si el cambio resuelve (total o parcialmente) un ítem de [docs/IMPROVEMENT_BACKLOG.md](docs/IMPROVEMENT_BACKLOG.md), borralo del backlog (o anotá progreso parcial) en ese mismo cambio, y pon en el PR «Cierra: <título del ítem>» con la medición que lo demuestra. Si la decisión o el procedimiento tienen que sobrevivir al PR, van a un ADR o a un runbook. No dejarlo para después.
5. Si tocaste customizaciones de agentes, corré `make check-agent-docs`.

**Regla general de las instrucciones:** describen el estado real del repo, no la intención. Si encontrás una que el código desmiente, arreglá la instrucción en el mismo cambio (o anotala en el backlog si el arreglo es grande) — una instrucción falsa cuesta más que ninguna.

### Política de RFCs

Un RFC formal (`docs/rfc/`) se requiere **solo** para:
- Cambios de schema/persistencia irreversibles (ej. migración de motor de BD).
- Cambios breaking al contrato API público (campos eliminados, semantica cambiada).
- Decisiones de seguridad/auth (nuevos mecanismos, rotación de secretos masiva).
- Borrado irreversible de datos de producción.

Para todo lo demás: backlog en [docs/IMPROVEMENT_BACKLOG.md](docs/IMPROVEMENT_BACKLOG.md) + PR directo. Los RFCs de UX/features existentes no generan nuevos RFCs.

---

## 6. Cuándo pedir confirmación al humano

Estas acciones requieren **OK explícito** antes de ejecutar:

- Tocar `db/alembic/` (migraciones de schema).
- Modificar secrets, `.env*`, `.gitleaks.toml`, `.secrets.baseline`.
- Editar workflows `.github/workflows/` (CI/CD, scrape, release).
- Cambiar dependencias en `pyproject.toml`, `requirements*.in`, `requirements*.txt`.
- Borrar tests existentes o relajar markers strict en `pyproject.toml`.
- `git reset --hard`, force-push, ramas borradas, reescritura de historia.
- `git push`, **excepto** cuando el usuario o el harness ya asignaron una rama de
    trabajo para la tarea (típico en Claude Code web / sesiones remotas): a esa rama
    se pushea sin volver a preguntar.

    Sobre `master`: el camino por defecto sigue siendo rama + PR, y a `master` no se
    pushea directo por iniciativa propia. **Pero si el usuario lo pide nombrando ese
    destino** ("push a master", "mergea esto a master"), esa es la decisión: se
    ejecuta sin volver a preguntar y sin reproponer el PR — basta con decir qué se va
    a hacer antes de hacerlo, y avisar de lo que el push arrastra (rebase pendiente,
    controles no ejecutados, cambios que no son tuyos). Un "subilo" o un "hacé push" a
    secas **no** es esa autorización: ahí aplica el camino por defecto.
- Crear/cerrar PRs e issues en GitHub (incluso desde una rama ya autorizada).
- Ejecutar la capacidad real de un skill con efectos externos (deploy,
    automatización de navegador contra un sitio real, CLI de infraestructura
    contra recursos reales — ej. `deploy-to-vercel`, `agent-browser`,
    `upstash-cli`) sin que el usuario haya pedido esa acción puntual. Esto
    aplica sin importar el `trust` del skill: `trust: first-party` clasifica
    la confianza en el *origen* (el vendor que lo publica), no si la *acción*
    en sí es segura de ejecutar sin permiso. El skill puede estar instalado y
    usarse para consulta/lectura de su documentación libremente; lo que
    requiere OK explícito es invocar la acción que cambia estado fuera del
    repo.

Si durante la ejecución de una tarea descubrís que completarla requiere una acción de esta lista, detené la tarea, describí qué acción necesitás y por qué, y esperá confirmación explícita antes de continuar.

Para todo lo demás (editar código de feature, añadir tests, refactor local), procedé sin pedir confirmación a menos que el cambio sea irreversible.

---

## 7. Referencias

- [docs/AGENT_PLAYBOOK.md](docs/AGENT_PLAYBOOK.md): paquetes, workflows,
  comandos, prerrequisitos y glosario.
- [docs/c4-architecture.md](docs/c4-architecture.md),
  [docs/database-schema.md](docs/database-schema.md) y
  [docs/api-design.md](docs/api-design.md): arquitectura y contratos.
- [docs/README.md](docs/README.md): índice de `docs/`. Un documento nuevo de
  primer nivel se enlaza ahí (`tests/test_docs_paths.py` lo exige). En `docs/`
  los links del cuerpo van en markdown relativo y los wikilinks solo en el
  frontmatter; `make check-agent-docs` lo verifica
  ([docs/runbooks/obsidian.md](docs/runbooks/obsidian.md) explica por qué).
- [docs/adr/README.md](docs/adr/README.md) (índice generado desde el frontmatter
  de cada ADR con `python scripts/gen_adr_index.py`), [docs/runbooks/](docs/runbooks/),
  [docs/sli-slo.md](docs/sli-slo.md) y [docs/SECURITY.md](docs/SECURITY.md):
  decisiones y operación.
- [docs/COSTES.md](docs/COSTES.md): coste mensual por proveedor, umbral de
  alerta y fecha de medición.
- [docs/legal/registro-tratamientos.md](docs/legal/registro-tratamientos.md) y
  [docs/legal/anexo-encargo-tratamiento.md](docs/legal/anexo-encargo-tratamiento.md):
  registro del art. 30 RGPD y anexo de encargo para clientes B2B. Ambos tienen
  casillas que **solo puede rellenar el propietario** (identidad societaria,
  DPA de cada encargado); están marcadas como tales y no se inventan.
- Decisiones estructurales vigentes que aún no tienen implementación completa:
  [ADR-027](docs/adr/ADR-027-backbone-de-eventos-outbox.md) (outbox sobre
  `domain_events`), [ADR-028](docs/adr/ADR-028-cola-de-trabajo-y-worker.md)
  (cola y worker; acota ADR-012),
  [ADR-029](docs/adr/ADR-029-almacen-de-objetos.md) (almacén de objetos;
  revoca «texto por página, sin blob store»),
  [ADR-030](docs/adr/ADR-030-identidad-user-id-y-oidc.md) (`user_id` como
  identidad interna, OIDC, y quién posee el dato personal frente al
  corporativo), [ADR-031](docs/adr/ADR-031-seguimiento-unificado.md)
  (tabla `follows`) y
  [ADR-032](docs/adr/ADR-032-semantica-del-importe-y-maestro-de-organos.md)
  (semántica del importe y maestro de órganos). **Leelos antes de tocar
  eventos, notificaciones, documentos binarios, identidad, seguimiento o
  importes**: fijan la forma que esos cambios deben tener.

Los commands viven en `.claude/commands/`, sus copias portables en
`.agents/skills/source-command-*` y los skills instalados en
`skills-lock.json`. `make check-agent-docs` valida targets y rutas citadas,
slash-commands, paridad recursiva de skills, copias exactas de commands, que
los hooks vivan en un solo árbol (`.claude/hooks/`, que Codex también lanza) y
los plugins OpenCode.

Cada skill de `skills-lock.json` declara `trust` (`first-party`: org del vendor
de la herramienta que documenta — `anthropics`, `vercel-labs`, `upstash`,
`supabase`; `community`: cualquier otro mantenedor). Ver
`scripts/classify_skill_trust.py`. Tabla completa (nombre, trust, source,
descripción) en [docs/skills-inventory.md](docs/skills-inventory.md),
generada con `make skills-inventory` (`scripts/gen_skills_inventory.py`) — no
se edita a mano.

Los skills instalados son genéricos y de terceros: donde choquen con este
archivo, manda este archivo. Choques ya vistos: markers manuales de categoría,
SQLite o una carpeta por tipo de test (§3.4, §4); handlers `async` sobre el
`db/` síncrono; cambios de esquema fuera de Alembic (§3.3), que el skill
`supabase` y el MCP de Supabase proponen con `execute_sql` o `supabase
migration` —por eso ese skill no se invoca solo—; instalar skills
en global (`-g`) o sin pasar por `skills-lock.json` y los dos árboles; y,
con `ponytail`, tratar el typing strict, los DTOs, el test del caso de uso o
los docs generados como «boilerplate que nadie pidió», o dar por hecho un
cambio con un self-check de asserts en lugar de los controles de §4.

**Asimetría de enforcement entre clientes**: solo `.claude/settings.json`
declara un `permissions.allow` (allow-list de comandos Bash auto-aprobados).
`.codex/hooks.json` y `.opencode/opencode.json` no tienen un mecanismo
equivalente en este repo — Codex y OpenCode no auto-aprueban ni restringen
comandos a nivel de repo, así que la sección 6 de este archivo (y no la config
de Claude) es la única barrera real para esos dos clientes. No asumas que
restringir `.claude/settings.json` alcanza para todos los clientes.
