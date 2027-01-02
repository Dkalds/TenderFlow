# Subencargados y ubicación del tratamiento

**Estado: borrador para revisión del propietario (2026-09-14).** Complementa el
[registro de tratamientos](registro-tratamientos.md) §3 y §4 y el
[anexo de encargo](anexo-encargo-tratamiento.md). Las casillas marcadas
**propietario** solo puede rellenarlas quien tiene acceso a los paneles de cada
proveedor; no se inventan.

Un cliente B2B pregunta tres cosas antes de firmar: quién más toca sus datos,
dónde y con qué base de transferencia. Este documento las contesta desde lo que
el repositorio puede afirmar y deja explícito lo que no.

---

## 1. Lista de subencargados

| Proveedor | Qué hace | Qué dato ve | Región declarada | Dónde consta | Mecanismo de transferencia |
|---|---|---|---|---|---|
| **Supabase** (Postgres) | Base de datos de producción y sus backups | Todas las categorías del registro | `eu-west-3` (París), confirmada por el propietario el 2026-12-30 | `DATABASE_URL` (fuera del repo) | DPA de Supabase; base alojada en la UE |
| **Render** | API, worker, Prometheus, Alertmanager, Grafana | Peticiones, logs de aplicación (con secretos redactados), métricas | `frankfurt` (`render.yaml`, cinco servicios) | `render.yaml` | DPA de Render; tratamiento en la UE |
| **Vercel** | Frontend Next.js, logs de acceso, RUM (`@vercel/analytics`, `@vercel/speed-insights`) | IP, user-agent, rutas; eventos de producto de baja cardinalidad (`web/src/lib/analytics.ts`) | Edge global; funciones en `fra1` (Fráncfort; `web/vercel.json`), confirmada por el propietario el 2026-12-30 | proyecto de Vercel (fuera del repo) | DPA de Vercel |
| **GitHub** (Actions) | Plano de cron de producción (ADR-012): ingesta, ML, healthcheck | Conecta a la base con credenciales de producción desde runners **en EE. UU.** | `ubuntu-latest` (EE. UU.) | `.github/workflows/*.yml` | DPA de GitHub + SCC. **Se elimina como subencargado de datos al mover el cron al worker ([ADR-033](../adr/ADR-033-plano-de-cron-en-el-worker.md))**; hasta entonces es un tratamiento fuera del EEE que hay que declarar |
| **Google** (SMTP Gmail) | Envío de correo transaccional y alertas | Direcciones de correo de usuarios, contenido de invitaciones, digestos y recuperación de contraseña | Global | `ALERT_SMTP_*` | DPA de Google Workspace. Sustituible por un ESP con dominio propio (ver [correo-transaccional.md](../runbooks/correo-transaccional.md)) |
| **Google / Microsoft** (OIDC) | Identidad federada | Email y nombre del perfil al iniciar sesión | Global | `api/routes/auth/oauth.py` | Responsables independientes de su lado (no subencargados) |
| **Google, Mozilla, Apple y Microsoft** (servicios push, opcional) | Entregan los avisos en el móvil o el ordenador de quien los activa; cuál, lo decide su navegador (`HOSTS`, en `shared/web_push.py`) | El identificador que ellos mismos dieron a ese navegador, cuándo se le avisa y el contacto de la aplicación. El mensaje va cifrado y no pueden leerlo; dice qué hay, sin expediente ni organización | Global | `VAPID_PRIVATE_KEY` (API); sin ella no se usa ninguno | **Propietario: confirmar** si son subencargados o responsables de su lado |
| **NVIDIA NIM / OpenAI / Anthropic** (LLM, opcional) | Asistente `/ask`, ficha del pliego, etiquetado tecnológico | **Texto de licitaciones y pliegos, que es dato público**; el prompt no incluye identidad del usuario ni dato de la organización (ver `llm/prompts.py`, `services/rag/`). Presupuesto y proveedor por configuración | EE. UU. (por defecto) | `NVIDIA_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | Sin dato personal por diseño; si un cliente exige que ni el texto público salga del EEE, se desactiva con `PLIEGO_FACTS_ENABLED=false` y sin clave de LLM |
| **Sentry** (opt-in) | Errores de aplicación: API (`observability/sentry.py`) y, desde 2026-10-10, frontend (`@sentry/nextjs`; organización `tenderflow`, alta por la integración del Marketplace de Vercel) | API: tipo, mensaje y pila del error (sin variables locales), ruta sin query string, `host`, `user-agent` y `referer`; sin cookies, cuerpo, resto de cabeceras (`X-API-Key`, `X-Forwarded-For`), email ni trazas de rendimiento (`observability/sentry.py`; el SDK viaja en los lockfiles desde 2026-10-11, antes el módulo no enviaba nada). Frontend: mensaje y stack del error, ruta sin query string, `user-agent`; sin cookies, IP reenviada, email ni grabación de pantalla (`web/src/lib/sentry-opciones.ts`). La IP de origen la ve Sentry al recibir la petición, como cualquier servidor | Alemania (`de.sentry.io`), confirmada por el propietario el 2026-12-30 | `SENTRY_DSN` (API), `NEXT_PUBLIC_SENTRY_DSN` (frontend, en Vercel) | DPA de Sentry; desactivado si no hay DSN |

## 2. Lo que no hay

- No hay proveedor de pagos ni de facturación (no existe la capa comercial).
- No hay proveedor de soporte con acceso a la base (no hay impersonación).
- No hay CDN con dato personal. El almacén de objetos
  ([ADR-029](../adr/ADR-029-almacen-de-objetos.md)) guarda pliegos públicos y
  ficheros de cada organización: adjuntos de oportunidad y su biblioteca de
  documentos, que **puede llevar currículos** (bucket privado, enlaces firmados
  que caducan). Su proveedor es, por tanto, subencargado de ese dato.

## 3. Casillas que solo el propietario puede cerrar

- [x] Región del proyecto de Supabase: `eu-west-3` (París), UE (2026-12-30).
- [x] Región de funciones del proyecto de Vercel: `fra1` (Fráncfort) (2026-12-30).
- [x] Organización y región de Sentry: `tenderflow`, Alemania (2026-12-30).
- [ ] Fecha y versión del DPA firmado con cada proveedor (enlace al documento).
- [ ] Aviso a clientes ante alta de un subencargado nuevo: plazo (30 días es el
      habitual) y canal, que se escriben en el
      [anexo de encargo](anexo-encargo-tratamiento.md).

Cuando estas casillas estén cerradas, este documento se enlaza desde
`/seguridad` en la superficie pública.
