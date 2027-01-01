# RFC Format — licitaciones-sap

Todos los RFCs siguen esta estructura.

Quién produce un RFC y cuándo hace falta está en `AGENTS.md` §5.

## Índice

Un RFC implementado se borra cuando ya nadie lo necesita para entender el código:
lo que decidió vive en el código, en un ADR o en el runbook. Los que el código
todavía cita por fecha o número (`20260611-1`, `RFC 2026-09-26`…) y no están en la
tabla se leen en el historial:

```bash
git log --diff-filter=D --name-only --format=%h -- docs/rfc
```

<!-- BEGIN indice-rfc (generado por scripts/gen_rfc_index.py — no editar a mano) -->

**20 RFC**, de los cuales **12** siguen abiertos. `approved` 5 · `draft` 1 · `implemented` 8 · `partially-implemented` 6.

**Criterio de `implemented`: que el código exista en el árbol, no que el PR se haya mergeado.** Un RFC cuyo código está pero cuyo PR quedó abierto está implementado; uno cuyo PR se mergeó sin dejar código, no.

La columna «Evidencia» sale del frontmatter del propio RFC (`evidence:`, `implemented_evidence:` o `superseded_reason:`, el primero que traiga). Un RFC `implemented` sin evidencia declarada no falla el check, pero obliga a quien lo lea a buscarla: declarala.

Esta tabla se genera con `python scripts/gen_rfc_index.py`; CI la verifica con `--check`, y un RFC sin `status` —o con uno fuera del vocabulario— lo hace fallar.

| Estado | Significado |
|---|---|
| `approved` | Acordado; el código todavía no existe. |
| `draft` | Borrador, sin acordar. |
| `implemented` | El código existe en el árbol. |
| `obsolete` | Ya no aplica (la arquitectura que describe no existe). |
| `partially-implemented` | Parte del código existe; el RFC dice qué falta. |
| `rejected` | Descartado. |
| `review` | En revisión. |
| `superseded` | Sustituido por otro RFC o graduado a ADR. |

| RFC | Estado | Fecha | Evidencia |
|---|---|---|---|
| [Retirar `user_key` del payload del webhook `watchlist_rule.matched`](2026-09-18-rfc-retirar-user-key-payload-watchlist-rule-matched.md) | `approved` | 2026-09-18 | — |
| [Lo que la convención de la API dejó congelado: sobres de paginación, `type` de error por condición e idioma de las rutas](2026-11-08-rfc-convencion-api-lo-incompatible.md) | `approved` | 2026-11-08 | — |
| [El asistente del cliente: un segundo perfil del MCP, atado a una persona y una organización](2026-12-26-rfc-asistente-de-cliente-por-mcp.md) | `approved` | 2026-12-26 | Aprobado el 2027-01-01. Código en el árbol y apagado (MCP_CLIENTES_ENABLED) hasta confirmar el encargo de tratamiento. mcp_server/perfiles.py, mcp_server/tools/organizacion.py, mcp_server/auth/proveedor.py, tests/test_mcp_perfil_cliente.py, tests/test_escenario_asistente_propio.py |
| [Borrar sin preguntar las tablas y columnas que llevan 30 días retiradas](2026-12-30-rfc-borrar-lo-retirado.md) | `approved` | 2026-12-30 | — |
| [Entrar en la misma cuenta con Google y con Microsoft, vinculando el segundo desde Ajustes](2026-12-30-rfc-vincular-microsoft.md) | `approved` | 2026-12-30 | — |
| [Retirada de los endpoints antiguos de seguimiento (favoritos, empresas vigiladas y descartes) en favor de `/follows`](2026-09-19-rfc-retirada-endpoints-watchlist.md) | `draft` | 2026-09-19 | — |
| [Alta con correo y contraseña para quien tiene el acceso concedido](2026-10-21-rfc-alta-con-contrasena-tras-concesion.md) | `implemented` | 2026-10-21 | Revisión `v154_verificacion_email`, `db/email_verification.py`, `services/email_verification.py`, `POST /auth/register` (modo cerrado), `POST /auth/verify-email` y la comprobación de `POST /auth/login` en `api/routes/auth.py`; página `web/src/app/verificar-correo/`. Criterios en `tests/test_auth_alta_cerrada.py` y el recorrido CU-31 en `tests/test_escenario_alta_tras_concesion.py`. Pendiente fuera del código: las credenciales de correo en Render (§7). Revisado el 2026-12-27: la contraseña se elige al abrir el enlace, no en el alta. |
| [Claves de API de la organización: una integración del equipo no depende de quien la montó](2026-12-26-rfc-claves-de-organizacion.md) | `implemented` | 2026-12-26 | api/routes/organization_api_keys.py, api/scopes.py (ScopeDeOrganizacion), shared/tenant_context.py (limitar_a_organizacion), db/repositories/api_keys.py (traspasar_claves_de_organizacion), tests/test_escenario_claves_de_organizacion.py |
| [La solicitud de un correo corporativo se concede sola, solo a esa dirección](2026-12-26-rfc-conceder-acceso-automatico.md) | `implemented` | 2026-12-26 | services/concesion_automatica.py, db/access_grants.py (resolver_por_regla), v216_access_grants_regla, tests/test_concesion_automatica.py, tests/test_escenario_acceso_automatico.py |
| [Aplicar `v234`: disparadores que anotan las reparaciones masivas de datos](2026-12-30-rfc-diario-de-reparaciones.md) | `implemented` | 2026-12-30 | db/alembic/versions/v234_diario_reparaciones.py, db/diario_reparaciones.py, scheduler/reparacion_protegida.py, tests/test_diario_reparaciones.py |
| [El administrador puede quitar la verificación en dos pasos, mandar un enlace de contraseña y dar acceso sin solicitud](2026-12-31-rfc-acciones-de-acceso-del-administrador.md) | `implemented` | 2026-12-31 | Quitar los dos pasos y mandar el enlace: api/routes/admin_users.py, services/password_reset.py, tests/test_ficha_de_persona.py. Dar acceso sin solicitud: api/routes/admin_solicitudes.py, tests/test_access_grants_integration.py. |
| [Invitar a un compañero le da acceso a Outvey, solo a esa dirección](2026-12-31-rfc-la-invitacion-da-acceso.md) | `implemented` | 2026-12-31 | services/concesion_automatica.py (revisar_invitacion), db/access_grants.py (conceder_invitado_por_regla), services/organizations.py (create_invitation), tests/test_concesion_automatica.py, tests/test_escenario_acceso_automatico.py |
| [Conceder acceso OAuth desde el producto con auditoría](242-acceso-oauth-dinamico.md) | `implemented` | 2026-09-01 | Revisión `v95_access_grants` (tabla `access_grants`), `db/access_grants.py`, `services/access_grants.py`, las rutas de `api/routes/admin_solicitudes.py` (PATCH con `conceder`, `GET` y `DELETE /grants`) y el callback de `api/routes/auth.py` (`_oauth_access_allowed`). La evidencia son los tests citados junto a cada criterio de aceptación de este RFC; los de `tests/test_access_grants_integration.py` corren contra Postgres. Revisado el 2026-10-09, al cerrar los huecos que encontró la auditoría del issue. |
| [Recuperación segura de contraseña para cuentas locales](243-recuperacion-contrasena-local.md) | `implemented` | 2026-09-01 | Revisión `v96_password_reset_tokens`, `db/password_reset.py`, `services/password_reset.py` y las rutas `/password-reset/request` y `/password-reset/confirm` de `api/routes/auth.py`, con cuotas por IP y por hash del email (`_password_reset_rate_allowed`). Cada criterio de aceptación cita el test que lo prueba (`tests/test_password_reset.py`, `tests/test_password_reset_limites.py`). Revisado contra el código el 2026-10-09: la auditoría de ese día encontró cinco huecos (política de confirm distinta de la del alta, tokens hermanos vivos tras el cambio, cubo de cuota compartido, canal temporal en request y token en el log del backend `console`) y se cerraron con sus tests. |
| [Retirada de tres endpoints de analítica sin consumidor y del listado por offset](2026-09-06-rfc-retirada-endpoints-analitica.md) | `partially-implemented` | 2026-09-06 | Fase 1 (deprecación) en el árbol (comprobado el 2026-11-01): [DEPRECADO 2027-01-15] con deprecated=True en api/routes/analytics.py y api/routes/licitaciones/listado.py, y tests/test_deprecacion_cabeceras.py. Falta la fase 2, borrar los cuatro handlers, a partir del 2027-01-15. |
| [Retirada de lo que la campana dejó de usar (campos de mercado de `GET /notifications`, `POST /notifications/read`), del stream SSE y de `forecast/retendering`](2026-10-23-rfc-retirada-campana-antigua-y-stream.md) | `partially-implemented` | 2026-10-23 | Fase 1 (anuncio) en el árbol (comprobado el 2026-11-01): [DEPRECADO 2027-02-01] en api/routes/notifications.py, api/routes/stream.py y api/routes/analytics.py (forecast/retendering). La fase 2, el borrado, es a partir del 2027-02-01. |
| [Identidad de las licitaciones de PLACSP: el expediente acotado por el órgano (`placsp:<ID_PLATAFORMA>:<ContractFolderID>`)](2026-10-24-rfc-identidad-placsp-organo-expediente.md) | `partially-implemented` | 2026-10-24 | Fases A y B en el árbol (comprobado el 2026-11-01): v163_identidad_placsp_fase_a, v164_identidad_placsp_rekey, shared/identidad_placsp.py (clave_placsp), su uso en scraper/codice_parser.py, docs/runbooks/rekey-placsp-organo.md y ADR-038. Aplicado en producción (comprobado el 2026-12-27: 0 filas sin órgano y todas las claves con la forma nueva); reingesta y limpieza de hijas hechas el 2026-11-01, y sus scripts y su workflow retirados. Falta retirar la resolución por alias en la API el 2027-04-30. |
| [De dónde sale la IP del cliente cuando la API está detrás de Vercel y del proxy de Render](2026-10-24-rfc-ip-del-cliente-tras-vercel-y-render.md) | `partially-implemented` | 2026-10-24 | Código en el árbol: cabecera x-tf-origin-secret en api/middleware.py, API_ORIGIN_SECRET en config/settings.py, web/src/lib/server-prefetch.ts, tests/test_unit_ip_cliente_origen.py y docs/runbooks/ip-del-cliente.md. Secreto puesto en Vercel y Render y verificado en el log de producción el 2026-11-07 (origen acreditado, IP pública y distinta por persona); api/diagnostico_proxy.py retirado ese día. Faltan los pasos 4-6 de la verificación de §7. |
| [Acotar el `offset` de `/publico` y paginar el sitemap por cursor](2026-11-06-rfc-offset-publico.md) | `partially-implemented` | 2026-11-06 | El listado, en el árbol (2026-12-31): `_MAX_OFFSET_PUBLICO` en api/routes/publico.py, el mismo corte en web/src/app/(publico)/_components/paginacion.tsx y tests/test_unit_publico_cotas.py. Falta el cursor `despues_de` del sitemap y retirar su `offset`. |
| [Retirada de las resoluciones del TACRC: conector, avisos, pantallas y `GET /resoluciones`](2026-12-31-rfc-retirada-tacrc.md) | `partially-implemented` | 2026-12-31 | Fase 1 en el árbol: sin conector ni avisos ni pantallas, y `[DEPRECADO 2027-04-01]` en api/routes/resoluciones.py. La fase 2, borrar la ruta y retirar la tabla, es a partir del 2027-04-01. |

<!-- END indice-rfc -->

---

## Nombre de archivo

`docs/rfc/NNN-slug-descriptivo.md`

Donde `NNN` es el número de issue de GitHub con padding a 3 dígitos (ej: `042-documentar-facade-db.md`).

---

## Plantilla

```markdown
---
rfc: NNN
title: <título descriptivo>
issue: <URL del issue de GitHub>
author: <quién lo escribió>
date: YYYY-MM-DD
status: draft | review | approved | rejected | superseded | implemented | partially-implemented | obsolete
supersedes: <RFC anterior si aplica>
---

## Contexto

<¿Por qué se necesita este cambio? ¿Qué problema resuelve? Referencias a ADRs relevantes.>

## Decisión

<La decisión técnica propuesta, descrita con precisión. Qué se hace, qué NO se hace.>

## Alternativas consideradas

| Alternativa | Pros | Contras | Motivo de descarte |
|---|---|---|---|
| ... | ... | ... | ... |

## Impacto en invariantes (AGENTS.md §3)

| Invariante | Impacto | Mitigación |
|---|---|---|
| §3.1 Typing strict | Ninguno / Afecta módulo X | ... |
| §3.2 Upsert idempotente | Ninguno / Nueva operación Y | ... |
| §3.3 Migraciones append-only | Ninguno / Nueva migración Z | ... |
| §3.4 Auto-marking tests | Ninguno | — |
| §3.5 Pydantic v2 DTOs | Ninguno / Campo W cambia | ... |
| §3.6 HMAC/argon2 auth | Ninguno | — |

## Plan de implementación

1. <Paso 1 — archivo(s) afectados>
2. <Paso 2>
3. ...

**Archivos de partida**: `<lista de archivos relevantes>`
**Riesgo estimado**: bajo | medio | alto
**Tiempo estimado**: <N horas/días>

## Acceptance criteria

- [ ] <Criterio verificable 1>
- [ ] <Criterio verificable 2>
- [ ] `make lint && make typecheck && make test-unit` pasan en verde
- [ ] diff-cover ≥ 80% en líneas nuevas

## Notas de review

<Qué se objetó y cómo se resolvió, con fecha.>
```

---

## Estados del ciclo de vida

| Status | Significado |
|---|---|
| `draft` | Borrador, sin acordar |
| `review` | Esperando una decisión |
| `approved` | Acordado; se puede implementar |
| `rejected` | Descartado con justificación |
| `superseded` | La decisión se mudó a otro documento vivo —otro RFC o un ADR— que se cita en `superseded_by` |
| `implemented` | Implementado y verificado en código (todos los acceptance criteria cumplidos) |
| `partially-implemented` | Criterio/bug central implementado y verificado; criterios secundarios diferidos (ver notas de review) |
| `obsolete` | Ya no aplica (problema desaparecido o resuelto por otra vía) |

---

## Qué significa `implemented` (criterio explícito)

**Un RFC pasa a `implemented` cuando el código existe en el árbol, no cuando su
PR aparece mergeado.** El PR se mergea, se revierte a medias, se renombra el módulo o el
trabajo entra por otra rama, y el front matter se queda donde estaba porque nadie
lo mira al cerrar el PR.

En la práctica:

1. Se localiza en el árbol lo que el RFC prometía —el módulo, la revisión
   Alembic, la ruta, el guardarraíl de CI— con un comando que se pueda repetir.
2. Se anota en el front matter `implemented_on` (fecha de la comprobación) y
   `implemented_evidence` (qué se encontró y dónde). La evidencia es la parte que
   importa: sin ella, el estado vuelve a ser una afirmación sin respaldo.
3. Si lo prometido no está entero, el estado es `partially-implemented` y la
   evidencia dice qué falta. No hay estado intermedio optimista.

`obsolete` sigue el mismo criterio por el otro lado: se marca cuando se comprueba
que los ficheros o superficies que el RFC ataca **ya no existen**, con el comando
que lo demuestra en `obsolete_reason`. Y `superseded` cuando la decisión se mudó a
otro documento vivo (típicamente un ADR), citándolo en `superseded_by` como wikilink
entre comillas: `superseded_by: "[[ADR-016-destino-persistencia-supabase]]"`.
