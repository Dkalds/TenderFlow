# Mi perfil, un solo sitio — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** «Mi perfil» pasa a ser el único sitio de la persona: qué busca, qué avisos recibe y su cuenta. Absorbe Ajustes y responde a una pregunta que hoy nadie contesta: cuáles de las abiertas son para ti.

**Architecture:** Una regla nueva, «para ti», separada de la puntuación, vive en `services/analytics/para_ti.py`. La usan la vista previa del perfil, el Radar y un productor nuevo de avisos sobre el outbox. La entrega de avisos gana día, hora, pausa y relevo en una tabla por persona, y el resumen sale a su hora con un trabajo de la cola que ya consume la API. La web pinta lo que calcula el servidor.

**Tech Stack:** Python, Postgres, pytest; Next.js 16, React 19, Vitest, Playwright.

**Spec:** el lienzo «Mi perfil» que aprobó el propietario el 2026-12-31 (seis tableros: Qué busco, Avisos, Mi cuenta, La primera vez, móvil y Dónde queda cada cosa).

## Global Constraints

- **Para ti** = lleva una de tus palabras o tus CPV, está donde trabajas, cabe en tu importe y no lleva ninguna palabra excluida. Una licitación sin comunidad o sin importe no se descarta por eso.
- Precedencia del motivo: excluida, sin coincidencia, zona, máximo, mínimo.
- La puntuación no cambia: «para ti» es otra pregunta.
- La web no cuenta ni puntúa: totales, puntos y hallazgos llegan del servidor.
- Los plazos no se silencian nunca: en pausa van a quien te releva, y si no hay nadie, a ti.
- Quien no toque nada sigue recibiendo lo mismo que hoy y a la misma hora.
- Migración solo aditiva (v243). Sin entradas nuevas en ninguna lista congelada.
- `/ajustes` y todas sus vistas siguen abriendo donde toca, incluido `?baja=1` del correo.
- Todo el SQL en `db/`; typing strict; sin `--no-verify`; sin PR hasta que el propietario lo pida.

## Decisiones que el diseño dejaba abiertas

- **Sin palabras ni CPV propios no hay «para ti»**: se abre «La primera vez», no una lista vacía.
- **«¿Echas en falta alguna?» busca en todas las abiertas**, también fuera del ámbito de la organización: si no sale por eso, lo dice.
- **Las palabras excluidas quitan del Radar.** Comunidad e importe no: el Radar ya tiene sus filtros y su penalización, y quitarlas de golpe vaciaría listas que hoy se usan.
- **Los avisos «Solo las calientes / Todas / Ninguna» son dos tipos del catálogo** (`perfil.caliente` y `perfil.nueva`), no un ajuste aparte: así la baja por enlace, la campana y el resumen funcionan sin código propio.
- **La hora elegida es exacta** porque la cierra la cola (`run_after`), no la pasada de cada cuatro horas. Quien no elige sigue en la ventana de siempre.
- **«Avisarme» crea una alerta normal** de Mi Watchlist con esa palabra.

## Review Focus

1. **Un perfil compartido por la organización con palabras excluidas**: se aplican a quien lo hereda, y a nadie más. → Task 1.
2. **Una palabra que es a la vez CPV o lleva caracteres de expresión regular** (`C++`, `72267100`): ni error ni coincidencias de más. → Task 2.
3. **Una pausa que empieza con avisos ya encolados** y otra que acaba en un día sin resumen: nada se pierde ni sale dos veces. → Task 5.
4. **El relevo deja el equipo o se borra**: el plazo vuelve a la persona. → Task 5.
5. **`/ajustes?vista=notificaciones&baja=1`** desde un correo antiguo: llega a Avisos con su confirmación. → Task 7.

---

### Task 1: Dónde se guarda

**Files:** `db/alembic/versions/v243_perfil_y_entrega.py`, `db/repositories/user_profiles.py`, `db/repositories/notification_settings.py` (nuevo), `db/users.py`, `services/gdpr.py`, `services/analytics/_scoring_core.py`, `services/analytics/scoring.py`, `api/routes/_me_profile.py`, `api/routes/me.py`, `api/routes/_me_cuenta.py`

**Interfaces (produces):**
- Columnas `user_profiles.excluidas_json TEXT`, `users.cargo TEXT`; tabla `user_notification_settings(user_id PK, pausa_hasta DATE, relevo_user_id, resumen_dias SMALLINT[], resumen_hora SMALLINT, resumen_enviado_el DATE, updated_at)`.
- `ScoringProfile.ccaa: tuple[str, ...]`, `ScoringProfile.excluidas: tuple[str, ...]`.
- `PUT/GET /me/profile` con `ccaa` y `excluidas`; `GET/PATCH /me/account` con `cargo`.

- [ ] Test: guardar y releer `ccaa` y `excluidas`; el perfil heredado los trae; el borrado de cuenta quita la fila de entrega y suelta el relevo.
- [ ] Migración, repositorios y rutas; `clasificar_migracion.py` la da por aditiva; `upgrade` y `downgrade` en local.

### Task 2: Para ti o no

**Files:** `services/analytics/para_ti.py` (nuevo), `services/analytics/scoring.py`, `services/analytics/_scoring_models.py`, `api/routes/radar.py`

**Interfaces (produces):**
- `Estado = Literal["para_ti","excluida","sin_coincidencia","zona","importe_max","importe_min"]`
- `clasificar(df, perfil) -> Encaje` con `estados`, `palabras`, `cpvs`, `excluidas` por fila.
- `ScoringFilters.para_ti: bool`; `get_scoring` quita lo excluido.

- [ ] Test: precedencia de motivos; `C++` y `72267100`; sin comunidad y sin importe cuentan; CPV por familia; sin palabras ni CPV no hay «para ti».

### Task 3: Vista previa, chequeo, encaje y propuesta

**Files:** `services/perfil/` (`vista_previa.py`, `chequeo.py`, `encaje.py`, `propuesta.py`, `vocabulario.py`), `api/routes/_me_profile.py`

**Interfaces (produces):**
- `POST /me/profile/preview` añade `para_ti`, `bandas`, `puntos`, `palabras`, `cpvs`, `excluidas`, `comunidades`, `chequeo`, `sugerencias`.
- `POST /me/profile/encaje` (perfil + `licitacion_id`): estado, motivos, arreglo y desglose de una sola.
- `GET /me/profile/propuesta?empresa_id=` : palabras, CPV, comunidades e importe de sus contratos.

- [ ] Test por hallazgo del chequeo, con el umbral justo y uno por debajo; el arreglo que propone `encaje` la convierte en «para ti»; la propuesta de una empresa sin contratos llega vacía, no inventada.

### Task 4: Lo nuevo que es para ti

**Files:** `shared/events.py`, `services/avisos_perfil.py` (nuevo), `services/avisos_outbox.py`, `services/email_digest.py`

- [ ] Test: primera pasada sin histórico; una sola vez por licitación y equipo; no avisa de lo descartado ni de lo excluido; caliente al momento y el resto al resumen por defecto.

### Task 5: Pausa, relevo y hora

**Files:** `services/entrega_avisos.py` (nuevo), `scheduler/jobs/event_dispatch.py`, `scheduler/watchlist_alerts.py`, `scheduler/pipeline_pasos_impl.py`, `scheduler/worker.py`, `services/jobs.py`, `db/repositories/watchlist.py`, `scheduler/healthcheck.py`

**Interfaces (produces):**
- `EntregaUsuario(pausa_hasta, relevo_user_id, dias, hora, enviado_el)`; `en_pausa(entrega, hoy)`, `toca_resumen(entrega, ahora)`.
- Trabajo de cola `resumen_a_su_hora`, con `run_after` en la hora elegida y deduplicado por turno.

- [ ] Test: sin ajustes, igual que hoy; en pausa nada sale salvo plazos; al volver, un solo correo; relevo fuera del equipo; dos trabajos del mismo turno envían una vez.

### Task 6: Dos semanas a la vista y correo de prueba

**Files:** `services/repaso_avisos.py` (nuevo), `api/routes/me.py`

- [ ] `GET /me/notification-preferences` y su `PUT` añaden `entrega`; `GET …/repaso` y `POST …/prueba`. Test de recuentos y de límite de envíos.

### Task 7: La pantalla

**Files:** `web/src/app/(dashboard)/mi-perfil/**`, `web/src/app/(dashboard)/ajustes/**` (se muda), `web/src/lib/space-views.ts`, `web/src/lib/query-keys.ts`, `web/next.config.ts`

- [ ] Tres pestañas, primera vez y móvil; redirecciones de `/ajustes`; estados de carga, vacío y error; teclado y lector de pantalla en el mapa, el mar y los rangos. Pantallas a 1440, 1200 y 390 px.

### Task 8: Papeles

- [ ] `docs/casos-de-uso.md`, `docs/STATUS.md`, `docs/api-design.md`, ADR-012 (el trabajo con hora), `scripts/check_api_surface.py`, contrato y tipos generados. Gates completos y `revisor`.
