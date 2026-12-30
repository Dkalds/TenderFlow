.PHONY: status schema-doc product-status job-parity skills-inventory install dev lint format typecheck audit audit-truth-check fuzz-api mutation-sample capture-placsp-fixtures test test-all test-parallel test-unit test-afectados test-integration test-e2e test-property test-load lock lock-hashes scrape scrape-daily scrape-bulk api doctor seed seed-full seed-reset clean kpi runbook-dlq-replay runbook-rate-limit-reset runbook-model-rollback runbook-disaster-recovery check check-frontend-invariants check-api-contract check-agent-docs audit-truth help migrate-alembic migrate-status migrate-history web-dev web-build web-codegen web-lint web-typecheck web-test-e2e web-test-e2e-ui web-docker
.PHONY: web-test web-test-coverage check-env-parity check-public-surface check-layers check-prints check-any-count check-api-surface check-api-convencion
.PHONY: check-casos-uso casos-uso web-mutation reencolar-documentos reparar-letras-cambiadas inventario-uso gates gates-deps backlog-estado

# ── Ayuda ────────────────────────────────────────────────────────────────
help:  ## Muestra esta ayuda
	@echo "Targets disponibles:"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-25s\033[0m %s\n", $$1, $$2}'

.DEFAULT_GOAL := help

# ── Instalación ──────────────────────────────────────────────────────────
install:  ## Instala dependencias de producción
	pip install -r requirements.txt
	pip install -e .

dev:  ## Instala dependencias de desarrollo + pre-commit
	pip install -r requirements-dev.txt
	pip install -e .
	pre-commit install

# ── Calidad ──────────────────────────────────────────────────────────────
lint:  ## Linting con ruff
	ruff check .

format:  ## Formatea código con ruff
	ruff format .

typecheck:  ## Type checking con mypy
	mypy .

audit:  ## Auditoría de dependencias
	pip-audit --strict --desc

# `(unit or integration)`: misma cobertura que antes de inferir `integration`
# por uso de fixtures PG — el gate local no encoge, solo la taxonomía es real.
check:  ## Lint + typecheck + tests unit+integration (ideal para desarrollo)
	ruff check .
	mypy .
	# `-n auto` como en CI: en serie, la parte unitaria sola tardaba ~170 s frente a
	# ~45 con 4 CPU (2026-11-19). Cada worker trabaja en su propio schema.
	pytest tests/ -m "(unit or integration) and not slow" -q -n auto

# Todos los `scripts/check_*.py` en un paso, sin cortar en el primero que
# falla: la lista y el motivo de los que quedan fuera están en
# `scripts/run_gates.py` (`--list`), y un script nuevo sin clasificar rompe
# `tests/test_unit_run_gates.py`.
gates:  ## Todos los gates y ratchets que solo necesitan la stdlib, con resumen (no fail-fast)
	python scripts/run_gates.py

gates-deps:  ## Los gates que importan la app (superficie, convención, contrato, paridad de jobs)
	python scripts/run_gates.py --deps

check-analytics-unbounded:  ## Ningún método analítico materializa sin cota (ADR-023, C3.2)
	python scripts/check_analytics_unbounded.py

check-frontend-invariants:  ## Integridad analítica del frontend (ADR-014, bloqueante)
	python scripts/check_frontend_invariants.py --strict
	python scripts/check_inline_styles.py
	python scripts/check_title_attrs.py
	python scripts/check_ortografia_ui.py

check-layers:  ## Ningún paquete importa de una capa superior (ratchet, solo encoge)
	python scripts/check_layers.py

check-prints:  ## Ningún print() en scraper/, services/ y scheduler/ fuera de un __main__
	python scripts/check_prints.py

check-any-count:  ## El número de Any en producción no sube (ratchet, solo encoge)
	python scripts/check_any_count.py

check-api-convencion:  ## Paginación y errores de la API dentro de la convención (ratchet, solo encoge)
	ENV=dev APP_PROFILE=api python scripts/check_api_convencion.py

check-api-surface:  ## Una operación nueva de la API llega con su motivo (AGENTS.md §0)
	ENV=dev APP_PROFILE=api python scripts/check_api_surface.py

inventario-uso:  ## Uso por espacio/vista, operaciones sin llamadas y sin consumidor en el repo (ARGS="espacios --csv f.csv", "api --prom-json f.json" o "consumidores [--bloque]")
	python scripts/inventario_uso.py $(ARGS)

check-casos-uso:  ## Cada caso de uso tiene un recorrido (escenario o E2E) y la tabla está al día
	python scripts/check_casos_uso.py

casos-uso:  ## Regenera la tabla de trazabilidad de docs/casos-de-uso.md
	python scripts/check_casos_uso.py --write

check-api-contract:  ## Ratchet del contrato API↔web + fixtures del frontend
	python scripts/check_openapi_contract.py
	python scripts/check_contract_fixtures.py

check-agent-docs:  ## Valida instrucciones, skills, commands, hooks, docs generados y backlog
	python scripts/check_agent_docs.py
	python scripts/gen_retention_doc.py --check
	python scripts/gen_rfc_index.py --check
	python scripts/gen_adr_index.py --check
	python scripts/check_backlog_freshness.py

backlog-estado:  ## Qué queda de cada ítem del backlog (clase y Estado actual): leer esto antes de proponer mejoras
	python scripts/check_backlog_freshness.py --estado

check-env-parity:  ## Variables obligatorias en prod declaradas en render.yaml y documentadas
	python scripts/check_env_parity.py

# `--strict` y no el modo aviso: es el único control automático de la
# restricción dura del producto (la superficie anónima publica solo el dato
# base del anuncio oficial). Estuvo escrito y pasando limpio sin que lo
# invocara nadie —ni este Makefile, ni CI, ni pre-commit— mientras varios
# docstrings afirmaban lo contrario; un gate que nadie ejecuta es documentación.
check-public-surface:  ## La superficie anónima no expone adjudicatarios, NIF ni analítica propia
	python scripts/check_public_surface.py --strict

smoke-prod:  ## Chequeo sintético contra producción (SMOKE_BASE_URL + SMOKE_API_KEY)
	python scripts/smoke_prod.py

check-coverage-modules:  ## Pisos de cobertura por módulo (correr tras make test / coverage xml)
	python scripts/check_coverage_per_module.py

audit-truth:  ## Auditoría de verdad del dato: fecha_limite, multi-lote, UTE, baja (requiere BD)
	python scripts/audit_domain_truth.py

audit-truth-check:  ## Igual que audit-truth pero falla si un umbral se supera (lo que corre el cron)
	python scripts/audit_domain_truth.py --check

fuzz-api:  ## Fuzzing del contrato API: ninguna operación puede devolver 5xx (requiere BD sembrada)
	python scripts/fuzz_api_contract.py

mutation-sample:  ## Mutation testing sobre una muestra de módulos (MODULES="a.py b.py")
	python scripts/run_mutation_sample.py $(if $(MODULES),--modules $(MODULES),)

capture-placsp-fixtures:  ## Extrae expedientes reales de los ZIP cacheados al corpus golden
	python scripts/capture_placsp_fixtures.py --listar

# ── Tests ────────────────────────────────────────────────────────────────
test:  ## Suite de tests estándar (excluye integration_e2e)
	pytest tests/ --ignore=tests/test_integration_e2e.py

test-all:  ## Ejecuta TODOS los tests sin excepción
	pytest tests/

# Opt-in (2026-08): el fixture de sesión materializa el DDL una sola vez entre
# workers (lock de fichero en el tmp compartido del run) y los schemas por test
# llevan el pid, así que no colisionan. Validar tiempos en CI (activar -n auto
# en ci.yml midiendo antes/después) antes de hacerlo default.
test-parallel:  ## Suite en paralelo con pytest-xdist (-n auto, opt-in)
	pytest tests/ -n auto --ignore=tests/test_integration_e2e.py

test-integration:  ## Tests de integración (requieren BD real)
	pytest tests/ -m integration

# Sin --timeout: pytest-timeout no está en requirements-dev y el flag rompía
# el target con "unrecognized argument" (revisión de arquitectura 2026-08).
test-perf:  ## Tests de rendimiento (marker slow)
	pytest tests/test_performance.py -m slow

# ── Tests por categoría (markers nuevos en F0) ───────────────────────────
# `unit` es real desde 2026-08: un test cuyo cierre de fixtures abre Postgres
# (`_pg_schema` → tmp_db/api_db/client…) se infiere `integration`, no `unit`.
test-unit:  ## Tests unitarios rápidos (sin BD real)
	pytest tests/ -m "unit and not slow" -n auto

# testmon guarda en `.testmondata` qué código ejecuta cada test y la siguiente
# pasada corre solo los que tocan algo cambiado. Con `-m` deja de deseleccionar
# salvo con `--testmon-forceselect`. Solo sigue `.py`: un fixture de datos que
# cambia no reselecciona nada, así que antes de subir sigue mandando `test-unit`.
test-afectados:  ## Solo los tests unitarios que toca el cambio (pytest-testmon; la 1.ª pasada los corre todos)
	pytest tests/ -m "unit and not slow" --testmon-forceselect -n auto

test-e2e:  ## Tests end-to-end
	pytest tests/ -m e2e

eval-llm:  ## Eval manual de generación RAG con un LLM real (sin BD, fuera de CI; requiere la API key del LLM)
	python scripts/eval_rag_generation.py

eval-ficha:  ## Eval de la ficha del pliego con el LLM real (sin BD, fuera de CI; requiere la API key del LLM)
	python scripts/eval_ficha.py

test-property:  ## Tests basados en propiedades (hypothesis)
	pytest tests/ -m property

test-load:  ## Tests de carga/benchmark
	pytest tests/ -m load

# El prompt de clasificación, no la generación RAG (eso es `eval-llm`). Llama al
# proveedor de `LLM_TECH_LABELING_MODEL`: necesita su API key y consume cuota.
.PHONY: eval-clasificacion
eval-clasificacion:  ## Eval manual del prompt «¿es TI?» con el LLM real: estabilidad y A/B (ARGS="--entrada f.jsonl --contra antes.json")
	python scripts/eval_clasificacion_llm.py $(ARGS)

.PHONY: eval-mcp
eval-mcp:  ## Eval del MCP desplegado con el LLM real (requiere MCP_TOKEN y NVIDIA_API_KEY; ARGS="--contra antes.json")
	python scripts/evaluar_mcp.py $(ARGS)

# ── Lockfile reproducible con hashes (uv) ────────────────────────────────
# Requiere uv instalado (https://github.com/astral-sh/uv).
# Genera requirements.txt y requirements-dev.txt con --generate-hashes.
#
# Plataforma y versión de Python van explícitas porque el lockfile no lleva
# markers: sin ellas la resolución sale del intérprete de quien ejecute el
# comando. Compilando desde Windows, por ejemplo, se cuela `colorama` (dep
# condicional de click/tqdm) y a partir de ahí viaja al CI de Linux como si
# fuera obligatoria. 3.13 es la versión que ejercita el CI y con la que se
# generó el lock vigente.
LOCK_TARGET := --python-platform x86_64-unknown-linux-gnu --python-version=3.13

# La cabecera de cada lockfile es el comando que Renovate vuelve a ejecutar
# para recompilarlo (renovate.json, manager `pip-compile`), y su parser solo
# admite un subconjunto de opciones de uv, siempre con `=`: `--output-file=`
# y no `-o`, `--python-version=3.13`, `--constraint=`. `--python-platform` no
# está entre ellas —con `-o` o con la plataforma en la cabecera, Renovate deja
# de gestionar el fichero («Option … not supported (yet)»)—, así que se pasa
# al compilar pero no se escribe: Renovate corre en Linux x86_64, donde omitirla
# resuelve lo mismo. `tests/test_unit_lock_cabeceras.py` fija el formato.
lock_cmd = uv pip compile $(1) --output-file=$(2) $(3) --generate-hashes --python-version=3.13

define compilar_lock
	uv pip compile $(1) --output-file=$(2) $(3) --generate-hashes $(LOCK_TARGET) --quiet 		--custom-compile-command "$(strip $(call lock_cmd,$(1),$(2),$(3)))"
endef

lock:  ## Genera lockfiles reproducibles con hashes (uv pip compile)
	$(call compilar_lock,requirements.in,requirements.txt,)
	# Con la restricción, desarrollo no puede fijar otra versión de un paquete de
	# producción: CI prueba con este lock y debe ser lo que corre en producción.
	$(call compilar_lock,requirements-dev.in,requirements-dev.txt,--constraint=requirements.txt)
	# C3.1: el corte API / pipeline. `requirements-api.txt` es el que instala
	# docker/Dockerfile.api. `--constraint=requirements.txt` es lo que impide
	# que la imagen de producción corra versiones que el CI no probó: los dos
	# hijos salen con los MISMOS pines que el lock histórico, solo que menos.
	# `scripts/check_requirements_sync.py` lo verifica pin a pin.
	$(call compilar_lock,requirements-api.in,requirements-api.txt,--constraint=requirements.txt)
	$(call compilar_lock,requirements-pipeline.in,requirements-pipeline.txt,--constraint=requirements.txt)
	# Servidor MCP interno (mcp_server/): proceso aparte, de solo lectura. Hereda
	# el cono de la API (`-r requirements-api.in`) y añade `mcp`.
	$(call compilar_lock,requirements-mcp.in,requirements-mcp.txt,--constraint=requirements.txt)

lock-hashes: lock

# ── Scraper ──────────────────────────────────────────────────────────────
scrape:  ## Backfill de un mes específico (YEAR=2024 MONTH=1)
	python -m scheduler.run_update --backfill $(YEAR) $(MONTH)

# Sin --daily, run_update cae al carril bulk (refresh de MONTHS meses): el
# target llevaba corriendo el bulk bajo el nombre del diario.
scrape-daily:  ## Ejecuta el carril diario (feed ATOM en vivo)
	python -m scheduler.run_update --daily

scrape-bulk:  ## Refresca los últimos N meses (MONTHS=3) — equivalente a scrape-bulk.yml
	python -m scheduler.run_update --months $(or $(MONTHS),3)

# ── KPIs ─────────────────────────────────────────────────────────────────
kpi:  ## Pre-computa KPIs
	python -m scheduler.kpi_precompute

# ── API ──────────────────────────────────────────────────────────────────
## Arranca la API REST en modo desarrollo (requiere uvicorn)
api:  ## Arranca FastAPI API en modo desarrollo
	PYTHONPATH=$(CURDIR) uvicorn api.app:app --host 0.0.0.0 --port 8080 --reload

# ── Web (Next.js frontend) ───────────────────────────────────────────────
web-dev:  ## Arranca Next.js en modo desarrollo (puerto 3000)
	cd web && npm run dev

web-build:  ## Build de producción del frontend Next.js
	cd web && npm run build

web-codegen:  ## Genera cliente TS tipado desde la API OpenAPI (requiere API corriendo en :8080)
	cd web && npm run codegen

openapi:  ## Exporta api/openapi.json offline + regenera web/src/generated/api.d.ts
	python scripts/export_openapi.py
	cd web && npm run codegen:file

web-lint:  ## Lint y formato del frontend Next.js (el formato se arregla con `npm run format`)
	cd web && npm run lint && npm run format:check

web-typecheck:  ## Type checking del frontend Next.js
	cd web && npm run typecheck

web-test:  ## Tests unitarios del frontend (bun test)
	cd web && npm run test

# La cobertura sigue en vitest: `bun test` no mide ramas ni admite umbrales por
# carpeta. Pasa por web/scripts/run-vitest.mjs, no por `vitest run` a pelo:
# vitest sale con **exit 0** cuando no consigue arrancar sus workers
# (`[vitest-pool]: Failed to start forks worker`) y reporta "no tests". El
# runner comprueba cuántos ficheros corrieron de verdad contra un ratchet.
# Para saltártelo a sabiendas existe `npm run test:raw` (no usar en CI).
web-test-coverage:  ## Tests del frontend con cobertura (vitest; los umbrales que aplica CI)
	cd web && npm run test:coverage

web-mutation:  ## Mutation testing del frontend sobre una muestra de src/lib (FILES="src/lib/a.ts,src/lib/b.ts")
	cd web && npm run test:mutation $(if $(FILES),-- --mutate "$(FILES)",)

web-test-e2e:  ## Run Playwright E2E tests
	cd web && npx playwright test

web-test-e2e-ui:  ## Run Playwright E2E tests with UI
	cd web && npx playwright test --ui

web-docker:  ## Build and run web service via Docker
	docker compose up --build web

# ── Migraciones ──────────────────────────────────────────────────────────
migrate-alembic:  ## Aplica todas las migraciones Alembic pendientes (sistema canónico)
	alembic upgrade head

migrate-status:  ## Muestra el estado actual de las migraciones Alembic
	alembic current

migrate-history:  ## Muestra el historial de migraciones Alembic
	alembic history --verbose

# ── Doctor: verifica entorno antes de despliegue ─────────────────────────
doctor:  ## Verifica entorno antes de despliegue
	python scripts/doctor.py

status:  ## Regenera docs/STATUS.md desde el código (paridad de jobs, ratchet, endpoints)
	python scripts/gen_status.py

# Necesita TEST_DATABASE_URL: el esquema se lee de una BD migrada, no del árbol
# de migraciones. Es el precio de que el documento no pueda mentir.
schema-doc:  ## Regenera docs/database-schema.md desde una BD migrada a head
	python scripts/gen_schema_doc.py

product-status:  ## Métricas de producto: funnel, win rate, euros y tiempo de decisión
	python scripts/product_status.py

medir-solape:  ## Cuánto de la contratación TI autonómica llega ya por PLACSP (D16, antes de abrir un conector)
	python scripts/medir_solape_agregados.py

# Lo ejecuta el propietario contra producción (docs/runbooks/documentos-reencolar.md).
# Sin APLICAR=1 solo cuenta.
reencolar-documentos:  ## Devuelve a pending los documentos `unsupported` cuyo formato ya se lee (S8)
	python scripts/reencolar_documentos_no_soportados.py $(if $(APLICAR),--aplicar,) $(if $(SIN_TEXTO),--sin-texto,) $(if $(RECHAZADOS),--rechazados,) $(if $(FALLOS_PYPDF),--fallos-pypdf,)

reparar-letras-cambiadas:  ## Repara el texto guardado de los PDF con las tildes cambiadas («ClÆusula»)
	python scripts/reparar_letras_cambiadas.py $(if $(APLICAR),--aplicar,)

job-parity:  ## Verifica que todo job del registry tiene plano de ejecución (ADR-012)
	python scripts/check_job_parity.py

skills-inventory:  ## Regenera docs/skills-inventory.md desde skills-lock.json
	python scripts/gen_skills_inventory.py

# ── Seed: datos de desarrollo ────────────────────────────────────────────
seed:  ## Inserta datos de ejemplo en la BD local (licitaciones + usuario demo)
	python scripts/seed_dev.py

seed-full:  ## Seed completo con predicciones demo (mata el 404 en /predicciones)
	python scripts/seed_dev.py --with-predicciones

seed-reset:  ## Seed desde cero (borra seed previo y reinicia)
	python scripts/seed_dev.py --reset --with-predicciones

# ── Limpieza ─────────────────────────────────────────────────────────────
clean:  ## Limpia artefactos de build y caché
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -f cov80.txt full_cov.txt _test_summary.txt pytest-run.txt
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov

# ── Runbooks ejecutables ─────────────────────────────────────────────────
# Extrae y ejecuta bloques de código bash de los runbooks Markdown.
runbook-dlq-replay:
	@echo "==> Runbook: dlq-replay"
	@python -c "import re,subprocess,pathlib; md=pathlib.Path('docs/runbooks/dlq-replay.md').read_text(); [subprocess.run(b,shell=True) for b in re.findall(r'```bash\\n(.*?)\\n```',md,re.DOTALL)]"

runbook-rate-limit-reset:
	@echo "==> Runbook: rate-limit-reset"
	@python -c "import re,subprocess,pathlib; md=pathlib.Path('docs/runbooks/rate-limit-reset.md').read_text(); [subprocess.run(b,shell=True) for b in re.findall(r'```bash\\n(.*?)\\n```',md,re.DOTALL)]"

runbook-model-rollback:
	@echo "==> Runbook: model-rollback"
	@python -c "import re,subprocess,pathlib; md=pathlib.Path('docs/runbooks/model-rollback.md').read_text(); [subprocess.run(b,shell=True) for b in re.findall(r'```bash\\n(.*?)\\n```',md,re.DOTALL)]"

runbook-disaster-recovery:
	@echo "==> Runbook: disaster-recovery"
	@python -c "import re,subprocess,pathlib; md=pathlib.Path('docs/runbooks/disaster-recovery.md').read_text(); [subprocess.run(b,shell=True) for b in re.findall(r'```bash\\n(.*?)\\n```',md,re.DOTALL)]"

# ── Extras ───────────────────────────────────────────────────────────────────

.PHONY: docker-build security coverage-html pre-commit diff-cover

docker-build:  ## Build all Docker images
	docker compose build

security:  ## Run security scanners locally (bandit + semgrep)
	bandit -r api db scraper scheduler services shared config observability llm mcp_server -q
	@echo "bandit OK"
	semgrep --config auto --quiet api db scraper scheduler services shared config observability llm mcp_server || true
	@echo "semgrep done"

coverage-html:  ## Generate HTML coverage report
	pytest tests/ -x -q --cov=. --cov-report=html --ignore=tests/test_integration_e2e.py -m "not slow"
	@echo "Coverage report: htmlcov/index.html"

pre-commit:  ## Run all pre-commit hooks
	pre-commit run --all-files

# El mismo gate que el job de tests de CI: 80 % de cobertura sobre las líneas
# que la rama cambia frente a origin/master. CI lo mide con la suite entera;
# aquí, por defecto, con la unitaria, así que una línea que solo ejercita un
# test de integración sale como falta: pasá esos tests en TESTS. diff-cover
# viene en requirements-dev.txt, con la misma versión que usa CI.
diff-cover:  ## Cobertura de las líneas del diff frente a origin/master, el gate de CI (TESTS="tests/test_x.py")
	@command -v diff-cover >/dev/null || { echo "Falta diff-cover: pip install -r requirements-dev.txt"; exit 1; }
	pytest $(or $(TESTS),tests/ -m "unit and not slow") -q --cov=. --cov-report=xml --cov-fail-under=0
	diff-cover coverage.xml --compare-branch=origin/master --fail-under=80
