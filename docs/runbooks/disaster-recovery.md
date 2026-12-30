# Runbook: Disaster Recovery (Postgres / Supabase)

**Propósito**: recuperar el servicio tras un fallo catastrófico: pérdida o
corrupción de la base de datos, proyecto de Supabase inaccesible, despliegue
roto en Render, plano de cron parado o credenciales comprometidas.

**Responsable**: quien esté de guardia (ver
[observability-alerts.md](observability-alerts.md) §receptor de guardia).

| Objetivo | Valor declarado | Estado |
|---|---|---|
| RTO (tiempo de recuperación) | < 2 h | **medido solo en parte**: el simulacro mensual cronometra copiar, restaurar, comprobar y servir los datos de mercado; lo demás sigue afirmado — ver §8 |
| RPO (pérdida máxima de datos) | < 24 h (backup diario gestionado por Supabase; menor con PITR si el plan lo incluye) | depende del plan de Supabase, no de este repo |

**Reescrito el 2026-09-14.** La versión anterior de este runbook abría
`data/licitaciones.db` con `sqlite3`, motor retirado en
[ADR-021](../adr/ADR-021-retirada-sqlite.md): quien lo hubiera seguido en un
incidente habría perdido la primera media hora comprobando un fichero que no
existe. Todo lo que sigue es Postgres.

---

## 0. Antes de tocar nada: cuál es el fallo

Los síntomas se parecen y las acciones no. Diagnosticar primero, en este orden:

```bash
# 1. ¿Responde la API y con qué schema?
curl -s https://<api>/api/v1/health/ready | python -m json.tool
#    - "schema_revision": "ok…"     → código y base alineados
#    - "schema_revision": "behind…" → falta migrar (no es un desastre: §5)
#    - "schema_revision": "ahead…"  → el código desplegado es más viejo que la base (rollback de deploy, §4)
#    - sin respuesta         → servicio caído (§4) o base inaccesible (§2)

# 2. ¿Responde la base?
psql "$DATABASE_ADMIN_URL" -c "SELECT now(), current_database(), version();"
psql "$DATABASE_ADMIN_URL" -c "SELECT COUNT(*) FROM licitaciones;"
psql "$DATABASE_ADMIN_URL" -c "SELECT MAX(fecha_extraccion) FROM licitaciones;"

# 3. ¿Cuál es el último backup bueno?
#    Dashboard de Supabase → Database → Backups (diarios, y PITR si está activo).
```

| Síntoma | Escenario | Sección |
|---|---|---|
| `SELECT` falla, filas corruptas, tablas desaparecidas | Pérdida o corrupción de datos | §2 |
| Proyecto de Supabase pausado, borrado o inaccesible | Pérdida del proveedor | §3 |
| API caída o devolviendo 5xx tras un push | Despliegue roto | §4 |
| `schema_revision: behind` | Migraciones sin aplicar | §5 |
| Datos frescos no llegan desde hace > 36 h | Plano de cron parado | §6 |
| Credencial expuesta | Compromiso | [SECURITY.md](../SECURITY.md) tabla de rotación, y después §7 |

---

## 1. Requisitos del que actúa

- `DATABASE_ADMIN_URL` (rol dueño; **solo** para restaurar y migrar).
- Acceso a GitHub (secrets y `gh`), al dashboard de Render y al de Supabase
  (con permiso para restaurar backups del proyecto).
- `psql` en la máquina.

---

## 2. Restaurar la base de datos desde backup

Las copias las hace Supabase (backups diarios del proyecto y, según el plan,
Point-in-Time Recovery). El repo ya no mantiene dumps propios: `backup.yml`,
`restore-drill.yml` y `scripts/backup_db.py` se retiraron el 2026-09-28 por
duplicar lo que el proveedor ya hace. El simulacro mensual (§8) no los
reintroduce: su copia vive en el disco del runner y se destruye con él. Aquí solo el orden y las comprobaciones
que un incidente exige.

```bash
# 2.1 Congelar la escritura: apagar el cron y la cola mientras dure la restauración.
#     Actions: gh workflow disable scrape-daily.yml  (y ml-scoring, pliegos, healthcheck)
#     Render:  JOBS_CONSUMIDOR_EN_API=0 en tenderflow-api (la cola a demanda la consume la API, ADR-028 §G)

# 2.2 Elegir el punto de restauración: Supabase → Database → Backups.
#     Con PITR, el instante justo anterior al incidente; si no, el último diario.

# 2.3 Restaurar desde el dashboard (mismo proyecto, misma URL). El proyecto
#     queda inaccesible mientras dura; esperar a que vuelva a "Healthy".

# 2.4 Comprobar.
DATABASE_URL="$DATABASE_ADMIN_URL" ENV=prod APP_PROFILE=scraper python -m alembic current
#   → debe ser la cabeza del repo (si no: §5)
psql "$DATABASE_ADMIN_URL" -c "SELECT COUNT(*) FROM licitaciones;"
psql "$DATABASE_ADMIN_URL" -c "SELECT source, last_seen_updated FROM ingestion_cursors ORDER BY 1;"
python scripts/verify_audit_chain.py             # la cadena de auditoría sigue íntegra
```

**Los cursores de ingesta vuelven al punto del backup.** No hay que
recalcularlos: cada conector retoma desde su cursor y el upsert es idempotente
(AGENTS.md §3.2), así que la siguiente pasada de `scrape-daily` rellena el
hueco sola. Lo que sí se pierde es lo que los usuarios escribieron después del
backup (oportunidades, comentarios, seguimientos): avisarlo en el
post-mortem con la hora exacta del punto restaurado.

```bash
# 2.5 Reactivar y forzar una pasada.
gh workflow enable scrape-daily.yml && gh workflow run scrape-daily.yml
# Si el hueco supera lo que cubre el ATOM en vivo, bulk del mes en curso:
gh workflow run scrape-bulk.yml -f months=1
```

---

## 3. Pérdida del proveedor: reconstruir el proyecto de Supabase

Solo si el proyecto no vuelve (borrado, región caída sin ETA, cuenta bloqueada).

1. Crear proyecto nuevo en Supabase **en la región de la UE que documente
   [docs/legal/subencargados.md](../legal/subencargados.md)**; anotar la nueva
   `DATABASE_URL` con `sslmode=verify-full` y el certificado en `db/certs/`.
2. Extensiones antes de restaurar:
   `CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS unaccent;`
3. Recuperar los datos. Los backups de Supabase viven dentro del proyecto: si
   el proyecto se pierde, pedir a soporte de Supabase la última copia y
   restaurarla con `psql`/`pg_restore` contra la URL nueva (rol dueño). Si no
   hay copia recuperable, crear el esquema con
   `DATABASE_URL="$DATABASE_ADMIN_URL" python -m alembic upgrade head` y
   reingerir los datos públicos con `gh workflow run scrape-bulk.yml`; los
   datos de usuario (oportunidades, comentarios, seguimientos) se pierden.
4. Ejecutar `scripts/setup_pg_roles.sql` con el rol dueño para recrear
   `tenderflow_app` y las políticas RLS, darle contraseña con
   `ALTER ROLE tenderflow_app LOGIN PASSWORD …` y verificar que puede DML y no DDL
   ([persistence-tripwires.md](persistence-tripwires.md), Parte 2, control 1).
5. Rotar secretos: `DATABASE_URL` y `DATABASE_ADMIN_URL` en GitHub Secrets y en <!-- pragma: allowlist secret -->
   los cinco servicios de Render (`render.yaml` los declara `sync: false`).
6. Redesplegar la API (`gh workflow run deploy.yml`) y esperar
   `/health/ready → schema_revision: ok`.
7. Reactivar el cron (§2.5).

---

## 4. Despliegue roto en Render

Un push a `master` que deja la API en 5xx o sin arrancar.

```bash
# 4.1 `entrega.yml` ya vuelve sola al commit anterior si la verificación falla (ADR-042).
#     Si no lo hizo, a mano, sin esperar a un arreglo. Primero se apaga la entrega:
gh workflow disable entrega.yml
#     Apagarla no para la que ya está en curso, que puede llevar horas esperando para
#     migrar. Se cancela aparte (si su job «Migrar» está en `alembic upgrade`, esperá a
#     que acabe: cortarlo puede dejar un índice a medias):
gh run list --workflow entrega.yml --limit 5
gh run cancel <id del que siga en curso>
gh workflow run deploy.yml -f commit=<sha completo del bueno> -f vuelta_atras=true
#     Con GitHub caído: dashboard de Render → TenderFlow (la API) → Deploys → "Rollback".
#     Con el arreglo ya en master, el primer deploy lo lanza una persona. Mientras no lo
#     haga, la entrega ve que alguien volvió atrás a mano y se para en cada push:
gh workflow run deploy.yml
gh workflow enable entrega.yml

# 4.2 `schema_revision: ahead` tras volver es lo normal: una migración aditiva no molesta al código
#     anterior y no se deshace. Solo si se migró a mano algo que ese código no entiende:
DATABASE_URL="$DATABASE_ADMIN_URL" ENV=prod APP_PROFILE=scraper python -m alembic downgrade -1
#     Las revisiones son append-only y todas tienen downgrade (AGENTS.md §3.3);
#     `plan` primero: alembic history -r current:head para ver qué se deshace.

# 4.3 Comprobar y anotar.
curl -s https://<api>/api/v1/health/ready | python -m json.tool
```

Nunca `--no-verify`, nunca `git push --force` a `master` para "arreglar" un
deploy: el camino es rollback + fix + PR.

---

## 5. Migraciones pendientes (`schema_revision: behind`)

No es un desastre, pero aparece en todos los demás. `entrega.yml` aplica solas las
migraciones aditivas ([ADR-042](../adr/ADR-042-entrega-automatica-tras-ci.md)); si hay
alguna que no lo es, o no encuentra hueco, su run queda en rojo, manda un correo
con el motivo y no toca nada. Los push siguientes también quedan en rojo, sin otro
correo mientras el motivo sea el mismo. A mano, el orden es **primero `migrate.yml`,
después `deploy.yml`**: `deploy.yml` corre `python -m db.schema_revision` antes de
llamar a Render y no despliega si la BD va por detrás (o por delante) del commit
elegido; un rollback consciente a código más viejo que el schema pasa con
`vuelta_atras`.

**Todo `apply` se ensaya antes en una copia** (job «Ensayar en una copia»,
[ADR-047](../adr/ADR-047-ampliar-contraer-y-ensayar.md)) y solo se lanza desde `master`.
Si sale en rojo, producción no cambió. Lo que dice y qué hacer:

- «filas incumplen …»: la restricción espera a la reparación de esas filas.
- «no funciona con el esquema nuevo»: el código que sirve hoy se rompería. Falta la
  migración que lo prepara, o desplegar antes.
- «antes de migrar ya falla»: el fallo no es de la migración. Mirá el smoke de producción.
- «no se sabe qué commit sirve la API»: `/api/v1/health/ready` no contesta o no trae
  `commit`, o falta la variable `SMOKE_BASE_URL`. Cuando conteste, relanzá.
- «Plano de datos en curso»: hay una pasada escribiendo. Relanzá cuando termine.
- En una urgencia, si el fallo es ajeno a la migración:
  `gh variable set ENSAYO_MIGRACIONES --body off`, relanzar, y después
  `gh variable delete ENSAYO_MIGRACIONES`.

**Qué pasa mientras no se migra** (desde el 2026-12-01, [ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)).
La ingesta y el scoring **no se paran**: `scrape-daily.yml` y `ml-scoring.yml`
corren el último commit de `master` cuyas migraciones casan con la BD
(`scheduler/generacion_compatible.py`) y el preflight lo confirma. Se reconoce en
el run por la anotación «Migración pendiente», que nombra las revisiones y el
commit que corre. Lo que queda bloqueado:

- todo lo mergeado desde la primera migración pendiente: no corre en el plano
  de datos;
- `deploy.yml`, cuyo preflight no despliega con la BD por detrás;
- `healthcheck.yml` da `schema_behind` crítico, con el asunto «Crítico:
  migración pendiente, lanzá migrate.yml».

Si además sale «Workflow más nuevo que el código», un paso del YAML llama a algo
que el commit elegido aún no tiene: falla hasta migrar (los conectores tienen
`continue-on-error`). Si el run **no** cambia de commit y el preflight falla,
la causa es otra: `ahead` con revisiones que `master` no conoce (alguien migró
desde una rama), BD ilegible (`unknown`) o historia incompleta; se lee en el
log del paso «Elegir la generación compatible con la BD» (`generacion_elegida`,
campo `motivo`).

Orden para salir del estado: `migrate.yml` (`plan`, luego `apply`) **cuando no
haya ninguna pasada de `scrape-daily`, `scrape-bulk`, `operaciones-datos`,
`reprocesos`, `pliegos` ni `ml-scoring` en curso o en cola**: si la hay, el `apply` falla en su primer paso
y dice cuál esperar, porque migrar a mitad dejaría código viejo escribiendo
sobre el esquema nuevo. La siguiente pasada vuelve sola a la punta de `master`;
después `deploy.yml`.

Mientras dure: el healthcheck del final de cada `scrape-daily` es el del commit
viejo (avisos con el formato de entonces), y `ml-scoring` puede salir en rojo
con «ML scoring degradado a baseline» si el modelo activo se entrenó con
columnas que ese commit no tiene (ADR-041, Consecuencias).

```bash
# plan antes de apply: qué revisiones faltan
DATABASE_URL="$DATABASE_ADMIN_URL" ENV=prod APP_PROFILE=scraper python -m alembic history -r current:head
# ventana: comprobar en Supabase → Database → Backups que hay copia reciente, y después
gh workflow run migrate.yml
# verificar
curl -s https://<api>/api/v1/health/ready | grep -o '"schema_revision":"[^"]*"'
```

Si faltan muchas revisiones (producción llegó a ir 30 por detrás en
septiembre de 2026), aplicarlas **por tandas** y comprobar `/health/ready` y
`make audit-truth-check` entre tanda y tanda.

**Tras una migración que añade tablas o columnas**, el rol de solo lectura del
MCP no las ve hasta regenerar sus grants: clasificarlas en
`mcp_server/catalogo.py` si el ratchet lo pide, `python scripts/gen_mcp_grants.py`
(cambio de catálogo, va en un PR) y volver a aplicar
`scripts/setup_pg_role_mcp.sql` con el rol admin ([mcp-interno.md](mcp-interno.md),
paso 1.3; no toca la contraseña).

---

## 6. Plano de cron parado

Los datos dejan de refrescarse pero todo lo demás responde.

- **Actions** (`SCHEDULER_PLANE=actions`): GitHub desactiva los `schedule:` tras
  60 días sin actividad en el repositorio y no avisa. `gh workflow list` muestra
  `disabled_inactivity`; `gh workflow enable <fichero>` los reactiva. También
  mirar la pestaña Usage por si se agotaron los minutos.
- **Worker** ([ADR-033](../adr/ADR-033-plano-de-cron-en-el-worker.md)): no
  aplica desde el 2026-10-19, cuando `tenderflow-worker` se retiró; el cron es
  solo de Actions.
- En ambos casos, `scheduler/healthcheck.py` (cada 6 h) debería haber
  alertado por `source_ingestion_health`; si no lo hizo, el receptor de
  alertas es el segundo incidente (ver [observability-alerts.md](observability-alerts.md)).

---

## 7. Después de una rotación de credenciales

Tras seguir la tabla de rotación de [SECURITY.md](../SECURITY.md):

1. Revocar todas las sesiones y claves si la credencial comprometida fue
   `API_HMAC_SECRET`, `SIGNING_KEY` o `TOTP_ENCRYPTION_KEY` (los usuarios
   vuelven a entrar; las claves API se reemiten desde `/ajustes`).
2. Redesplegar los cinco servicios de Render y relanzar los workflows que la
   usen.
3. Verificar `python scripts/verify_audit_chain.py` y que `/security/audit/verify`
   sigue devolviendo íntegro: la cadena registra la rotación.

---

## 8. Ensayo

### 8.1 Simulacro automático, cada mes

`mantenimiento-mensual.yml` (día 2, 02:41 UTC; también a mano) corre
`scripts/simulacro_restauracion.py`:

1. Copia con `pg_dump` el esquema `public` entero y los datos de las tablas de
   mercado. De usuarios, organizaciones, credenciales, operación y lo que los
   usuarios revisan o anotan (`ml_feedback` y las colas de revisión de empresas y
   órganos) solo viaja la definición. Tampoco se copian los fragmentos, las páginas
   de los pliegos ni las puntuaciones por tecnología: son derivados y ocupan 9,1 de
   los 12,6 GB (2026-12-26). **Sí viajan datos personales públicos**: el nombre y el
   NIF de los adjudicatarios que son personas físicas, tal como los publican las
   fuentes oficiales. Están en el runner de GitHub lo que dura el simulacro.
2. Restaura en un Postgres 17 del propio runner.
3. Comprueba la revisión de Alembic, los recuentos tabla a tabla (con un 2 % de
   tolerancia, porque la ingesta puede escribir entre medias) y la última
   extracción, y refresca las vistas materializadas.
4. Arranca la API contra esa base y le pasa `scripts/smoke_prod.py`.
5. Guarda fecha, duración de cada fase y resultado en `registros_mantenimiento`.
   La copia desaparece con el runner: no hay artefactos.

**Dónde se lee**: en el log del run, en el informe mensual y en
`registros_mantenimiento` con `tipo = 'simulacro_restauracion'`. El healthcheck
avisa con `_fallido`, `_viejo:<días>` (más de 45 días sin uno bueno) o `_nunca` (45
días desde la entrega sin ninguno), los tres con el prefijo
`simulacro_restauracion`.

**Puesta en marcha (una vez, el propietario).** Tras aplicar `v217` y desplegar,
lanzarlo a mano: `gh workflow run mantenimiento-mensual.yml`. Prueba la copia
contra producción sin esperar al día 2, y GitHub puede descartar ese primer cron:
sin este paso no se relanzaría hasta 33 días después del alta del workflow.

**Qué demuestra**: que el esquema y los datos de mercado se pueden volcar,
restaurar y servir, y cuánto tarda.

**Qué no demuestra**:

- Que la copia de Supabase sirva. Con el secret opcional `SUPABASE_ACCESS_TOKEN`
  el simulacro mira en su API que exista una de las últimas 48 h, y falla si no;
  sin él, sale «sin medir». Restaurarla de verdad es §8.2.
- Que se recuperen los datos de los usuarios: esas tablas se restauran vacías.
- El tiempo de las derivadas, ni el de apagar el cron, avisar y volver a abrir.

**Si falla**, el log dice la fase. `copiar`: conexión, versión de `pg_dump` o una
migración en curso (espera 30 s por el bloqueo). `restaurar`: el esquema no se
sostiene solo; el objeto sale en el log. `comprobar`: faltan filas.
`refrescar_vistas` o `servir`: el código no arranca con lo restaurado. Se relanza
con `gh workflow run mantenimiento-mensual.yml`.

### 8.2 Ensayo completo, a mano

Nada automático prueba §2 entero, con la copia de Supabase, el cron apagado, los
cursores retomando y los usuarios avisados.

Cómo ensayar sin tocar producción: restaurar un backup de Supabase en un
proyecto nuevo ("Restore to new project" en el dashboard), apuntar un
despliegue de preview a esa base, lanzar una pasada de `scrape-daily` a mano y
cronometrar de principio a fin.

| Fecha | Escenario ensayado | Duración medida | Resultado | Quién |
|---|---|---|---|---|
| _(sin ensayos registrados)_ | | | | |

---

## 9. Post-mortem

En `docs/runbooks/incident-playbooks.md` o el canal de incidentes, dentro de
las 48 h: causa raíz, cronología con horas, tiempo de recuperación medido,
datos perdidos (hora del punto restaurado y qué escribieron los usuarios después), y qué
cambia en este runbook. Un runbook que no cambia tras un incidente es un
runbook que nadie leyó.
