# Seguridad y rotación de credenciales

Este documento centraliza las prácticas de seguridad del proyecto. La mayoría
de las defensas están verificadas por tests automatizados (ver
`tests/test_config_settings.py`). Aquí registramos las que requieren acción humana
periódica.

Para cuestionarios de seguridad de clientes B2B (resumen de controles, cifrado,
continuidad y lo que no se ofrece) está [seguridad-resumen.md](seguridad-resumen.md).

## Secretos gestionados

Las dos tablas son las listas de `services/secretos_edad.py`, y un test exige que
coincidan y que ningún secreto de los workflows ni de `render.yaml` se quede
fuera: un secreto nuevo entra en una de las dos en el mismo cambio.

### Rotan cada 90 días

Los rota el maintainer, salvo `SMOKE_API_KEY` si se enciende su rotación. La edad
se mide sola: ver [Edad de los secretos](#edad-de-los-secretos).

| Variable | Alcance | Dónde vive | Procedimiento |
|---|---|---|---|
| `DATABASE_URL` | Credenciales Postgres/Supabase (user:pass embebidos) | GitHub Secrets + Render env + `.env` | [Postgres / Supabase](#postgres--supabase-database_url) |
| `DATABASE_ADMIN_URL` | DSN del rol DUEÑO del schema: el único con DDL y el único que bypassa la RLS de `v52` | **Solo** GitHub Secrets (lo usan `migrate.yml`, también llamado desde `entrega.yml`, y, para leer, el simulacro de `mantenimiento-mensual.yml`). Nunca en Render ni en el `.env` de la API. **No la mide nadie**: con DDL, no se lleva a otro workflow para saber su edad | [Rol administrador](#rol-administrador-database_admin_url) |
| `ALERT_SMTP_PASSWORD` | App Password de Gmail (16 chars) | GitHub Secrets + Render env + `.env` | [Correo](#correo-alert_smtp_password-y-email_api_key) |
| `EMAIL_API_KEY` | Clave del ESP (Resend / Postmark) cuando `EMAIL_BACKEND` no es `smtp`; sólo permiso de envío | Render env (dashboard) + `.env`; si el healthcheck de GitHub Actions cambia de backend, también GitHub Secrets | [Correo](#correo-alert_smtp_password-y-email_api_key) |
| `GOOGLE_CLIENT_SECRET` | Login con Google | Render env (API y MCP) | [Google OAuth](#google-oauth-google_client_secret) |
| `OAUTH_MICROSOFT_CLIENT_SECRET` | Login con Microsoft, si se activa ([ADR-037](adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md)) | Render env (API) | [Microsoft Entra ID](#microsoft-entra-id-oauth_microsoft_client_secret) |
| `API_ORIGIN_SECRET` | Acredita al proxy de Vercel ante la API (IP del cliente) | Render env + Vercel | [ip-del-cliente.md](runbooks/ip-del-cliente.md#rotar-el-secreto) |
| `REDIS_URL` | Conexión a Redis, con la contraseña embebida | GitHub Secrets + Render env | [Redis](#redis-redis_password-y-redis_url) |
| `REDIS_PASSWORD` | Contraseña de Redis cuando no va en la URL | GitHub Secrets + Render env | [Redis](#redis-redis_password-y-redis_url) |
| `NVIDIA_API_KEY` | Proveedor de LLM | GitHub Secrets + Render env | [Proveedores de LLM](#proveedores-de-llm) |
| `OPENAI_API_KEY` | Proveedor de LLM alternativo | GitHub Secrets | [Proveedores de LLM](#proveedores-de-llm) |
| `ANTHROPIC_API_KEY` | Proveedor de LLM alternativo | GitHub Secrets | [Proveedores de LLM](#proveedores-de-llm) |
| `DOCUMENT_BLOB_SECRET_ACCESS_KEY` | Escritura en el almacén de pliegos ([ADR-029](adr/ADR-029-almacen-de-objetos.md)) | GitHub Secrets | [Almacén de objetos](#almacén-de-objetos-document_blob_) |
| `DOCUMENT_BLOB_SUPABASE_KEY` | Clave de servidor de Supabase, si el almacén de pliegos usa ese backend | Donde se configure el almacén; en Actions hay que añadirla a `secretos.yml` para medirla | [Almacén de objetos](#almacén-de-objetos-document_blob_) |
| `SMOKE_API_KEY` | Clave de API de solo lectura con la que `smoke.yml` sondea producción | GitHub Secrets | [Clave del smoke](#clave-del-smoke-smoke_api_key) |
| `TEST_PYPI_TOKEN` | Publicación del SDK en TestPyPI | GitHub Secrets | [TestPyPI](#testpypi-test_pypi_token) |
| `ROTACION_GITHUB_TOKEN` | Opcional: escribe `SMOKE_API_KEY` al rotarla. **No la mide nadie** (solo la ve el trabajo que rota); caduca sola y GitHub avisa | Entorno `rotacion-secretos` de GitHub | [Clave del smoke](#clave-del-smoke-smoke_api_key) |
| `MCP_DATABASE_URL` | DSN del rol de solo lectura del MCP. **No la mide nadie**: ese servidor no puede escribir en la BD | Render env (servicio MCP) | [mcp-interno.md](runbooks/mcp-interno.md) |
| `GF_SECURITY_ADMIN_PASSWORD` | Administrador de Grafana. **No la mide nadie**: solo la tiene Grafana | Render env (Grafana) | Cambiarla en Render y redesplegar Grafana |

### No rotan por calendario

Se cambian si se filtran o si cambia lo que nombran, no por fecha. No avisan.

| Variable | Por qué |
|---|---|
| `AUDIT_HMAC_KEY` | Hay una sola: cambiarla deja sin verificar toda la cadena de auditoría |
| `API_HMAC_SECRET` | Cambiarla invalida de golpe todas las claves de API emitidas |
| `TOTP_ENCRYPTION_KEY` | Cambiarla inutiliza el segundo factor de todas las cuentas |
| `SIGNING_KEY` | Firma enlaces sin caducidad (calendario, baja de correos): cambiarla los rompe todos. Tiene que valer lo mismo en Render y en GitHub Secrets ([correo-transaccional.md §2.6](runbooks/correo-transaccional.md#26-dónde-viven-las-variables)) |
| `SIGNING_KEYS_JSON` | Firma los mismos enlaces: el solape no evita la rotura, solo la aplaza hasta retirar la clave vieja. Si se filtra: [playbook §7](runbooks/incident-playbooks.md#7-enlace-firmado-filtrado-calendario-ics-o-baja-de-correos) |
| `WEBHOOK_SIGNING_KEY` | De ella se deriva el secreto de cada webhook de cliente |
| `API_ORIGIN_SECRET_PREVIOUS` | Es el valor anterior de `API_ORIGIN_SECRET` mientras se rota |
| `HEALTHCHECK_HEARTBEAT_URL` | URL del latido: quien la conoce solo puede fingirlo |
| `RENDER_DEPLOY_HOOK_URL` | Quien la conoce solo puede redesplegar `master` |
| `RENDER_MCP_DEPLOY_HOOK_URL` | Quien la conoce solo puede redesplegar `master` |
| `EMAIL_WEBHOOK_SECRET` | Autentica los avisos de rebote y queja del ESP (`whsec_…` en Resend, `usuario:contraseña` en Postmark): solo sirve para fingir un rebote. Se cambia al cambiar de ESP; Resend firma con las dos claves mientras tanto |
| `VIGIA_TURNOS_GITHUB_TOKEN` | Solo en Render. Token fino de este repositorio con Actions: Read and write ([observability-alerts.md §3.2](runbooks/observability-alerts.md)); caduca solo, en un año como mucho, y GitHub avisa |
| `SUPABASE_ACCESS_TOKEN` | Opcional, solo en GitHub Secrets: lee las copias del proveedor en `mantenimiento-mensual.yml`; caduca solo |
| `VERCEL_TOKEN` | Opcional, solo en GitHub Secrets: lee la factura en `mantenimiento-mensual.yml`; caduca solo |
| `VERCEL_TEAM_ID` | Identificador del equipo |
| `ALERTMANAGER_WEBHOOK_URL` | URL de destino de avisos, no da acceso a datos |
| `SENTRY_DSN` | Solo permite enviar errores, no leerlos |
| `PSCP_APP_TOKEN` | Identifica la cuota en un portal de datos abiertos |
| `DOCUMENT_BLOB_ACCESS_KEY_ID` | Es el identificador; rota con su `SECRET_ACCESS_KEY` |
| `GOOGLE_CLIENT_ID` | Identificador público |
| `DATABASE_SSL_ROOT_CERT` | Certificado público; cambia cuando Supabase rota su CA |
| `ALERT_EMAIL_TO` | Dirección de correo |
| `ALERT_SMTP_USER` | Dirección de correo |

Turso/libSQL se retiró como backend (ADR-020, 2026-07-26); `TURSO_AUTH_TOKEN`
y `TURSO_DATABASE_URL` ya no existen como secretos gestionados. Los backups
propios (`backup.yml`, `BACKUP_ENCRYPTION_KEY`, bucket S3/R2) se retiraron el
2026-09-28: las copias de la base las gestiona Supabase.

## Procedimiento de rotación

### Controles nuevos (2026-07-26)

- Configurar `AUDIT_HMAC_KEY` con al menos 32 caracteres, diferente de las claves de sesión/API. El proceso API (`APP_PROFILE=api`) no arranca en producción sin ella; scraper/worker no la usan (`db/audit.py` solo lo llama código del servidor HTTP) y no la exigen.
- Configurar `WEBHOOK_ALLOWED_HOSTS` como lista explícita de dominios aprobados. Sin esa lista, los webhooks salientes quedan deshabilitados en producción.
- Rotar el secret de un webhook con `POST /api/v1/webhooks/{id}/rotate-secret` en vez de borrarlo y recrearlo: conserva id e historial, invalida el anterior al instante (sin gracia) y queda en auditoría como `webhook.secret_rotated`. Las entregas llevan además `X-Webhook-Timestamp` y `X-Webhook-Signature-V2` para que el receptor rechace replays; receta en [integraciones/webhooks.md](integraciones/webhooks.md).
- Mantener `DOCUMENT_ALLOWED_HOSTS` limitado a fuentes de contratación aprobadas. Las conexiones HTTP salientes fijan la IP validada, verifican TLS/SNI y rechazan redireccionamientos.
- Asociar o rotar las API keys heredadas sin `user_id`: producción y staging las rechazan para evitar que una clave sin propietario pueda actuar como administrador. Desde 2026-10 se ven y se revocan en Ops › Administración (`GET`/`DELETE /api/v1/admin/api-keys`), y ninguna clave nueva puede nacer sin dueño ni sin caducidad en ningún entorno (`api/auth.py::create_api_key`: 90 días por defecto, 365 como máximo).
- Conservar `DOCUMENT_EXTRACTION_TIMEOUT_SECONDS` positivo en producción: cada extracción de PDF corre en un proceso aislado y se termina al exceder ese presupuesto.
- La cadena de auditoría se verifica sola a diario ([Auditoría](#auditoría)); `python scripts/verify_audit_chain.py` queda para el runbook de incidentes (verifica la BD de `DATABASE_URL`; `--db-path` se retiró con SQLite, ADR-021). La verificación requiere recorrer la cadena completa; `--limit` ya no es válido porque ocultaría roturas o borrados.

### Configuración, MCP y modelos ML (auditoría 2026-11)

- **CORS**: con `APP_PROFILE=api` en prod/staging, `CORS_ALLOWED_ORIGINS` solo admite `https://…` (y el loopback por `http`); un `*` o un origen `http://` aborta el arranque, porque la API responde con cookies de sesión (`allow_credentials=True`).
- **Firma (`shared/signing.py`)**: sin `SIGNING_KEYS_JSON` ni `SIGNING_KEY` (del entorno o de `settings`), solo `ENV=dev` firma con una clave efímera; en prod/staging `sign`/`verify` lanzan `RuntimeError`. Antes caía a una clave derivada del PID, que cualquiera calcula.
- **TLS del MCP**: `MCP_DATABASE_URL` cumple la misma política de `sslmode` que `DATABASE_URL` (sin `sslmode`, `disable`, `allow` o `prefer` es un error de arranque en prod/staging o con host remoto; `verify-full` es lo que pide el runbook). `require`/`verify-ca` cifran pero no verifican el nombre del servidor: igual que en `DATABASE_URL`, no se rechazan.
- **Redis**: `redis://` hacia un host público avisa al arrancar (usa `rediss://`); `REDIS_PASSWORD` también llega al almacén de nonces OAuth (antes quedaba en `NOAUTH` y caía a memoria) y el registro del nonce es un único `SET NX`.
- **MCP de clientes** (`MCP_CLIENTES_ENABLED`, apagado por defecto; [RFC](rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md)): `/equipo/mcp` es otro servidor MCP, con su ámbito, su audiencia y su registro de tools; una tool sin clasificar en `mcp_server/perfiles.py` impide arrancar. El token va ligado a persona y organización, y la pertenencia se comprueba en cada petición, sin caché.
- **MCP**: las tools que pueden devolver texto de terceros (todas menos `describir_esquema`) declaran `open_world_hint` y su salida lleva `contenido_no_confiable: true`; el login rechaza cuentas con TOTP confirmado y cuentas ligadas a otro proveedor o `sub` ([ADR-037](adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md)) y el callback de Google exige la cookie que `/authorize` fijó en el mismo navegador; el DCR y `/authorize` tienen cuota por IP; `consultar_sql` impone 15 s si el rol llega sin `statement_timeout` y no transfiere `bytea` ni celdas sin tope. Detalle en [runbooks/mcp-interno.md](runbooks/mcp-interno.md) y [ADR-036](adr/ADR-036-acceso-interno-por-mcp.md).
- **Modelos `.pkl`** (`joblib.load` ejecuta código): el `.pkl` y su `.sha256` salen de la misma Release, así que solo un pin **fuera de ella** impide que quien la controle sustituya los dos. Fijar `ML_MODEL_SHA256` y `ML_TECH_MODEL_SHA256` (sha256 del artefacto publicado) en el entorno de los jobs y de los servicios que cargan modelos; si el pin está, debe coincidir. Sin pin, el log trae `model_integrity.sin_pin_fuera_de_banda` (prod/staging) o `*.verificacion_circular` (al descargar).
- **Imágenes**: Renovate propone los digests (`docker:pinDigests`) de los Dockerfile y del compose; la imagen de Grafana de `render.yaml` no la ve y se sube a mano junto con la del compose. Prometheus ya no arranca con `--web.enable-lifecycle`.

### Postgres / Supabase (`DATABASE_URL`)

La `DATABASE_URL` lleva la password del rol embebida y ha viajado por `.env`,
laptops, scripts ETL y GitHub/Render secrets durante la migración (ADR-016).
**Rotarla tras el cutover** y luego cada 90 días:

1. Supabase Dashboard → Project → Database → **Reset database password**.
2. Reconstruir la `DATABASE_URL` (Supavisor session pooler, puerto 5432) con
   `?sslmode=verify-full` y actualizarla en: **Render** (env var), **GitHub →
   Settings → Secrets → Actions**, y el `.env` local de cada maintainer.
3. `make doctor` (o `python scripts/doctor.py`) para verificar conectividad — el
   DSN se muestra enmascarado (solo host/puerto/db).
4. Reiniciar API/scheduler para que tomen la nueva credencial.

El paso 1 cambia la contraseña del rol **dueño**. Si el runtime ya usa
`tenderflow_app`, la suya se cambia con `ALTER ROLE tenderflow_app PASSWORD …`
desde el rol dueño, y lo demás es igual.

### Rol administrador (`DATABASE_ADMIN_URL`)

1. Supabase Dashboard → Project → Database → **Reset database password**.
2. Reconstruir el DSN y guardarlo **solo** en GitHub → Settings → Secrets →
   Actions. Si `DATABASE_URL` todavía usa el rol dueño, cambia a la vez (sección
   anterior): las dos llevan la misma contraseña.
3. Lanzar `migrate.yml` con `mode=plan`, que no escribe, para comprobar que entra.

### Correo (`ALERT_SMTP_PASSWORD` y `EMAIL_API_KEY`)

- `ALERT_SMTP_PASSWORD`: crear otra contraseña de aplicación en
  <https://myaccount.google.com/apppasswords>, guardarla en GitHub Secrets y en
  Render, comprobar que llega un correo y borrar la anterior.
- `EMAIL_API_KEY`: crear la clave nueva en el panel del ESP, guardarla en Render,
  redesplegar, comprobar un envío y borrar la anterior. Detalle en
  [correo-transaccional.md](runbooks/correo-transaccional.md).

### Google OAuth (`GOOGLE_CLIENT_SECRET`)

En Google Cloud Console → APIs y servicios → Credenciales → el cliente OAuth:
añadir un secreto nuevo (los dos valen a la vez), guardarlo en Render en **todos**
los servicios que lo usan, redesplegar, comprobar el login y desactivar el viejo.

### Microsoft Entra ID (`OAUTH_MICROSOFT_CLIENT_SECRET`)

En Entra → Registros de aplicaciones → la aplicación → Certificados y secretos:
añadir un secreto nuevo (los dos valen a la vez), guardarlo en Render, redesplegar,
comprobar el login y borrar el viejo.

### Redis (`REDIS_PASSWORD` y `REDIS_URL`)

Cambiar la contraseña en el panel del proveedor y actualizar la variable en Render
y en GitHub Secrets. No admite dos a la vez: hasta el redespliegue, la API usa sus
alternativas en memoria.

### Proveedores de LLM

`NVIDIA_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`: crear la clave nueva en el
panel del proveedor, guardarla donde diga la tabla, redesplegar la API si está en
Render y revocar la anterior. Si uno ya no se usa, borrar el secret: deja de avisar.

### Almacén de objetos (`DOCUMENT_BLOB_*`)

Crear un par de claves nuevo limitado al bucket, cambiar **a la vez**
`DOCUMENT_BLOB_ACCESS_KEY_ID` y `DOCUMENT_BLOB_SECRET_ACCESS_KEY` en GitHub
Secrets, y borrar el par anterior tras una pasada en verde.

Con el backend `supabase`, `DOCUMENT_BLOB_SUPABASE_KEY`: crear otra clave secreta en
Supabase Dashboard → Settings → API Keys, cambiarla donde esté configurada y borrar la
anterior tras una pasada en verde.

### Clave del smoke (`SMOKE_API_KEY`)

Es una clave de API de la propia plataforma, así que puede rotarse sola
(`scheduler/jobs/rotar_clave_smoke.py`, los lunes en `secretos.yml`). **Viene
apagada**: escribir un secret exige un token que `GITHUB_TOKEN` no puede dar.

Para encenderla, una vez:

1. GitHub → Settings → Environments → crear `rotacion-secretos` y limitar sus
   *Deployment branches* a `master`.
2. Crear un *fine-grained personal access token* solo para este repositorio, con
   **Secrets: Read and write** y nada más, y la caducidad que permita la cuenta.
3. Guardarlo en ese **entorno** (no en el repositorio) como `ROTACION_GITHUB_TOKEN`.
4. Comprobar que la clave actual es solo `analytics:read,licitaciones:read` y tiene
   dueño: con más permisos la rotación se niega.

Quien tenga ese token puede sobrescribir cualquier secret del repositorio (no
leerlos). Por eso va en un entorno que solo `master` puede usar.

Qué hace a los 60 días de la clave, o si le quedan menos de 21: pide la sustituta
a la API por la cola —solo ella tiene `API_HMAC_SECRET`; vuelve cifrada con una
clave de un solo uso—, la prueba contra producción, la guarda en el secret y deja
la anterior viva dos días. Si algo falla, el smoke sigue con la clave de antes, el
run queda en rojo con aviso, y el lunes siguiente se revoca la que quedó a medias. Las
claves solo las toca la API, y cada emisión, revocación o acortado queda en
`audit_log` con `auto:rotacion_smoke`.

A mano: crear en Ajustes → API una clave con esos dos scopes, guardarla en el
secret, lanzar `smoke.yml` y revocar la anterior.

### TestPyPI (`TEST_PYPI_TOKEN`)

Crear un token nuevo en <https://test.pypi.org/manage/account/token/> con alcance
al proyecto del SDK, guardarlo en GitHub Secrets y borrar el anterior.

### Hardening de la integración Supabase

Defensas activas (revisión de seguridad 2026-07, ADR-016):

- **TLS verificado**: `config.settings` rechaza `sslmode=disable/allow/prefer` en
  prod/staging y recomienda `verify-full` + `DATABASE_SSL_ROOT_CERT` (CA de Supabase).
- **RLS defensiva** (`db/alembic/versions/v52_rls_lockdown.py`): RLS habilitada en
  todas las tablas de `public` + `REVOKE` a `anon`/`authenticated`, de modo que la
  Data API/PostgREST queda cerrada aunque se reactive (fail-closed).
- **Funciones SECURITY DEFINER cerradas** (`v59`): revocado `EXECUTE` a
  `PUBLIC` sobre `public.rls_auto_enable()` y sobre futuras funciones de
  `public`, evitando que una función de administración de RLS sea invocable
  desde roles no confiables.
- **Data API desactivada**: confirmar en Supabase Dashboard → Settings → API que la
  Data API está deshabilitada (defensa primaria; la RLS es la de profundidad).
- **Timeouts de pool**: `statement_timeout` / `idle_in_transaction_session_timeout`
  server-side en cada conexión (evitan DoS por agotamiento del pool).
- **Redacción de DSN**: la password de `DATABASE_URL` se redacta en logs y en las
  rutas de error de conexión (`observability.logging.redact_dsn`).
- **Query en el access log de uvicorn**: la línea de acceso lleva la ruta con su
  query, así que `configure_logging` instala sobre `uvicorn.access`
  `observability.logging.AccessLogQueryRedactor`, que deja `token`, `code`,
  `state`, `id_token`, `access_token`, `u`, `t` y `k` como `nombre=[REDACTED]`
  en cualquier ruta (la clave del feed Atom y el `code`/`state` del callback
  OAuth, que entre el 2026-10-17 y el 10-21 quedaron en claro en los logs de
  Render; `u`/`t` del enlace del calendario ICS y `t`/`k` de los enlaces de
  baja, firmas sin caducidad). Las respuestas del calendario salen con
  `Cache-Control: private, no-store`.

**Cutover de roles: pendiente a 2026-09-06.** El script
`scripts/setup_pg_roles.sql` ya prepara `tenderflow_app` con solo DML,
`NOINHERIT`, `NOBYPASSRLS` y sin `CREATE` en `public`; las políticas RLS
explícitas están incluidas. Falta ejecutarlo con el rol administrador, guardar
`DATABASE_ADMIN_URL` solo para Alembic y cambiar el runtime a ese rol.

**El procedimiento completo, con sus dos controles de aceptación en comandos
copiables, está en `docs/runbooks/persistence-tripwires.md` (Partes 1 y 2).**

Lo que el repositorio ya deja preparado, para que el cutover no se pueda
deshacer por descuido:

- `config/settings.py::database_admin_url()` es la única vía de acceso a la
  credencial de administración, y solo la sirve con `APP_PROFILE=scraper` —el
  perfil de `migrate.yml`—: cualquier otro perfil, sin declarar o mal escrito,
  levanta (allowlist, no lista de prohibidos). No es campo de `Settings`: la API
  no tiene ni atributo que leer. Fijado por `tests/test_settings_admin_url.py`.
- `scripts/check_env_parity.py` falla si `DATABASE_ADMIN_URL` aparece en
  `render.yaml` — un servicio que atiende HTTP no puede llevarla en su entorno.
- `.github/workflows/migrate.yml` la usa y avisa en el resumen del run cuando
  cae al fallback de `DATABASE_URL`. El paso 10 del runbook convierte ese aviso
  en error una vez completado el cutover.

El servicio MCP tiene su propio rol, `tenderflow_mcp_app`, y su cutover no depende del
de la API ([mcp-interno.md](runbooks/mcp-interno.md), paso 6). Mientras no se haga, el
acceso de clientes no puede encenderse en prod: el arranque lo rechaza si el rol de
`DATABASE_URL` se salta la RLS.

Alcance de lo que cierra: el DDL (la app deja de poder alterar el schema) y la
Data API de Supabase (`anon`/`authenticated` quedan en deny-all). El
aislamiento entre organizaciones es otra cosa: lo aplica la capa de aplicación
y, desde `v128`, lo respalda la RLS por tenant de la sección siguiente — que
solo se ejerce de verdad con un rol sin `BYPASSRLS`, es decir, tras el cutover.

Contexto de la migración a Postgres:
[ADR-016](adr/ADR-016-destino-persistencia-supabase.md).

## Aislamiento por organización en dos capas

Decisión en [ADR-034](adr/ADR-034-rls-por-tenant.md); migración
`db/alembic/versions/v128_rls_tenant_policies.py`.

1. **Capa primaria — aplicación.** `api/tenancy.py` resuelve la organización
   activa de cada petición y los repositorios de `db/` filtran por
   `organization_id`. Es el control que se prueba en
   `tests/test_organization_sql_isolation.py` y sigue siendo obligatorio.
2. **Respaldo — RLS por tenant.** Al resolver la organización,
   `api/tenancy.py` la deja en `shared/tenant_context.py` (un `ContextVar`
   que `anyio` copia al hilo del pool). `db/connection.py` emite `SET LOCAL
   app.organization_id = '<id>'` como primera sentencia de cada transacción
   con ámbito, y las políticas `tenant_scope_*` (permisiva) y `tenant_guard_*`
   (restrictiva) de cada tabla corporativa hacen invisibles las filas de
   otras organizaciones y rechazan insertarlas o moverlas allí. Un `WHERE`
   olvidado devuelve cero filas ajenas; un `INSERT` mal dirigido falla con
   `new row violates row-level security policy`.

Sin ámbito (scheduler, scripts, migraciones, backups) las políticas son paso
franco: la variable no está, o está a `''`, y se ve todo. Tres tablas son
estrictas y sin ámbito no enseñan ninguna fila: `pursuit_attachment_chunks`,
`pursuit_cost_lines` y `organization_documents`. Las filas legadas
con `organization_id NULL` siguen visibles desde cualquier ámbito. Una
operación que deba cruzar organizaciones dentro de una petición acotada lo
declara con `tenant_scope(None)` (hoy: `services/organizations.py::claim_legacy_scope`).

Límites que conviene tener presentes:

- Los superusuarios y los roles `BYPASSRLS` no están sujetos a RLS. El rol de
  la suite es superusuario, así que `tests/test_rls_tenant_scope_integration.py`
  ejerce las políticas con un rol sonda que emula a `tenderflow_app`.
- Las rutas que pasan por `api/tenancy.py` y las que abren `services/organizations.py::alcance_resuelto` (incluida la vertical de `pursuits`) fijan ámbito.
- Una tabla nueva con `organization_id` debe añadir `FORCE ROW LEVEL SECURITY`
  y las dos políticas en su migración, o declararse excluida con motivo en el
  test estructural; el test falla si no se decide.

## Edad de los secretos

Nadie apunta cuándo rotó nada. Cada plano compara a diario los secretos de su
entorno con la huella de la última vez (tabla `secretos_huellas`, Argon2id con sal
propia, el mismo KDF que las contraseñas); si no casa, el valor es nuevo y la cuenta
vuelve a cero. Nunca se guarda ni se registra el valor, su longitud ni un prefijo.
De una URL cuenta solo la contraseña: cambiar el puerto no es rotar.

- **Actions**: `secretos.yml`, a diario. Es también quien avisa por todos.
- **API**: el job `custodia`, que encola el cierre de la ingesta y consume la cola
  de la API en su hilo de fondo (`scheduler/custodia.py`).

El correo llega al cruzar los **80 días** (aviso) y los **90** (error), con el
nombre, el plano, la edad y el enlace al procedimiento, y se repite cada semana
mientras siga igual; rotar uno no manda otro. Los runs son públicos: ahí solo salen
recuentos. Los que nadie puede medir van nombrados al final de ese mismo correo, para
revisarlos a la vez: ningún aviso sale solo por ellos.

**La edad empieza a contar el día que se estrena la vigilancia**, no el día en que
se creó el secreto, que no se conoce. Hasta la primera rotación el correo dice «al
menos N días». Si alguno lleva más de 90, rotarlo ya: el sistema no puede saberlo.

Se apaga con `SECRETOS_EDAD_ENABLED=false`, por plano: como variable de repositorio
en GitHub (que además corta el aviso) y como variable de la API en Render.

## Defensas automatizadas (reforzadas en CI)

- **Pre-commit hooks** (`.pre-commit-config.yaml`): ruff, mypy, `detect-secrets`,
  `detect-private-key`, `check-added-large-files` (>1MB).
- **SAST Semgrep**: `p/ci`, `p/python`, `p/security-audit`, `p/owasp-top-ten`
  en cada push/PR y cada lunes.
- **`detect-secrets` en CI** con baseline `.secrets.baseline`; falla si hay
  nuevos hallazgos no auditados.
- **`pip-audit`** contra CVEs conocidas en dependencias.
- **`npm audit`** sobre `web/package-lock.json`, a través de
  `scripts/check_npm_audit.py`: falla con avisos `high` o `critical`, también
  en dependencias de desarrollo.
- **Dependabot** para actualizaciones de seguridad; las de versión las abre
  **Renovate** (semanal, `renovate.json`). Se fusionan solas, con todos los checks
  en verde y 7 días de antigüedad, las menores y los parches; a mano quedan las
  mayores, las menores de una 0.x, los modelos entrenados, credenciales y cifrado,
  la capa de BD, las herramientas de lint y las acciones de terceros.
- **SARIF upload** de Semgrep a GitHub Security tab.

## Protección de endpoints

- Frontend web: bloqueo del login tras 5 intentos fallidos en 5 minutos por
  par IP + cuenta (`db/rate_limits.py::is_login_locked_out`; el intento se
  apunta antes de verificar la contraseña, para que N peticiones en paralelo no
  pasen todas el control; responde 429 con `Retry-After` y, si no se pudo
  comprobar la tabla de límites, deniega con un plazo corto de 5 s). Una IPv6
  cuenta por su /64. Sobre ese bloqueo, un contador de fallos **por cuenta**, de
  todas las IP (`api/routes/auth.py::_pausa_por_cuenta`): a partir de 20 fallos
  por hora exige una pausa entre intentos que se duplica (15 s, 30 s, 60 s…) hasta
  dos minutos. No bloquea del todo, para que nadie pueda dejar fuera a un
  titular; el coste es que quien ataca una cuenta puede retrasar el acceso de su
  dueño, que siempre tiene la recuperación de contraseña. Sesiones server-side
  revocables con caducidad **deslizante**
  (`db/sessions.py`): cada petición validada vuelve a poner el plazo de
  inactividad en `now + SESSION_IDLE_HOURS` (24 h), sin superar nunca el techo
  absoluto `created_at + SESSION_ABSOLUTE_DAYS` (30 días), pasado el cual la
  sesión se rechaza aunque esté fresca. «Recordar este equipo» en el login
  alarga la ventana de inactividad a `SESSION_REMEMBER_DAYS` con el mismo
  techo. La renovación no toca `created_at` ni `mfa_verified_at`: las acciones
  sensibles (`require_recent_session`) siguen exigiendo login y segundo factor
  recientes con independencia de lo viva que esté la sesión.
- El login no distingue por tiempo un correo sin cuenta (o una cuenta
  solo-OAuth) de una contraseña mala: sin hash con el que comparar verifica
  contra uno ficticio del mismo KDF y coste que `hash_password`
  (`shared/auth_core.py::verify_password_against_dummy`). Queda una diferencia
  menor: cuando el correo tal cual no encuentra cuenta se hace una segunda
  búsqueda en minúsculas, una consulta más frente al coste del KDF. Un intento
  contra un correo sin cuenta no escribe en la auditoría (la cadena serializa
  cada escritura tras un lock global): queda el log estructurado.
- Rate limit global (`api/middleware.py::RateLimitMiddleware`): se cuenta por IP
  verificada, con la IPv6 agrupada por su /64. Una `X-API-Key` solo abre cubo
  propio y tier si la clave existe y está activa; una inventada cuenta como una
  petición sin cabecera, y el resultado se recuerda con TTL y tope de entradas
  (`_tier_de_clave`). La ruta de la ficha de pliego (`extract-async`) y `guion`
  comparten el tope de los endpoints pesados. El login y la confirmación del reset hashean tras un
  bulkhead de tres hilos (`api/concurrency.py::run_kdf`; 503 con `Retry-After`
  si no hay hueco en 5 s), y las contraseñas de login y alta tienen tope de 512
  caracteres. `GET /licitaciones/stream` admite 2 conexiones por cuenta y 50 en
  total (429 al pasarse): `--limit-concurrency` de uvicorn corta con 503, la
  sonda de salud incluida, al llegar a 200 conexiones.
- `ALLOW_SELF_REGISTRATION` (alta abierta, sin probar el buzón) impide arrancar
  en prod y staging (`config/settings.py::_validate_prod_closed_registration`);
  en dev, el alta abierta no acepta las invitaciones pendientes de la dirección.
- SQL: todas las queries usan parámetros posicionales. Los nombres de columna se
  validan contra regex `^[a-zA-Z_]\w*$` antes de usarse en `ALTER TABLE`.
- XML: lxml con `resolve_entities=False`, `no_network=True` para prevenir XXE.

### Acceso OAuth dinámico

`OAUTH_ALLOWED_EMAILS`/`OAUTH_ALLOWED_DOMAINS` siguen siendo el bootstrap
estático. `access_grants` añade concesiones de email o dominio administrables
desde el producto. El callback exige una coincidencia estática o dinámica; una
tabla vacía o una caída de Postgres deniega el acceso fuera de desarrollo. Las
bajas requieren admin; las altas, admin o la regla del correo corporativo. Las
dos dejan eventos de auditoría sin copiar el email o dominio al audit log.

Esa regla ([RFC](rfc/2026-12-26-rfc-conceder-acceso-automatico.md),
`services/concesion_automatica.py`) concede sola la dirección —nunca el dominio—
de una solicitud corporativa cuyo dominio recibe correo, con topes de 24 horas y
sin deshacer una decisión humana en contra. No amplía quién entra más allá de
quien controla ese buzón, porque la contraseña se elige al abrir el enlace que
llega a él. Se apaga con
`ACCESO_AUTO_CONCEDER=false`.

Una clave de API personal se rige por la misma regla que el login, en cada
petición: si su titular no es administrador, no está en la lista estática ni
tiene una concesión viva, la respuesta es 401
(`services/access_grants.py::titular_con_acceso`). La clave de una organización
no depende de quien la creó ([ADR-030](adr/ADR-030-identidad-user-id-y-oidc.md)
§D). Las sesiones abiertas no se vuelven a comprobar: siguen hasta caducar o
hasta que se desactive la cuenta.

Dos reglas acotan qué se compara y qué se concede. Una dirección tiene que
tener exactamente un `@` con algo a cada lado (`oauth_email_parts`, en
`shared/auth_core.py`); lo que no la tiene se deniega en la lista estática, en
`access_grants` y al leer el token, sin mirar «lo que va tras el último `@`».
Y el dominio de un proveedor de correo público (`gmail.com`, `outlook.com`…;
lista en `shared/concesiones_acceso.py`) no se puede conceder como dominio: el
formulario de solicitud es público, y un clic sobre una solicitud enviada desde
Gmail dejaría entrar a cualquier cuenta de Gmail. Esas solicitudes se conceden
por email.

La allowlist solo decide sobre un correo que el proveedor acredita
([ADR-037](adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md)): Google
con `email_verified`, Microsoft Entra ID con el claim opcional `xms_edov` (el
dueño del dominio del correo está verificado), que hay que pedir en el
manifiesto de la aplicación. Con Microsoft el correo sale solo de `email`, nunca
de `preferred_username` ni de `upn`. Y una identidad no se vincula a una cuenta
que ya entra con **otro** proveedor solo porque el correo coincide: el callback
vuelve a `/login?error=account_other_provider` y deja `auth.login_failed` en el
rastro de esa cuenta.

### Segundo factor (TOTP)

Se activa y se quita desde Ajustes › Seguridad, y los cuatro pasos exigen sesión
reciente (`require_recent_session`). `POST /auth/totp/setup` entrega el secreto
una sola vez, dentro del URI `otpauth://` (emisor `TenderFlow`), y lo guarda
cifrado y sin confirmar; repetirlo antes de confirmar lo sustituye, así que un
alta abandonada no deja la cuenta sin forma de activarlo. `POST
/auth/totp/confirm` lo da por bueno con el primer código y devuelve los diez
códigos de recuperación, que solo se guardan como hash Argon2 y no se pueden
volver a ver.

Cada código TOTP vale una sola vez (RFC 6238 §5.2), también en el
consentimiento del MCP. `totp_secrets.last_counter` guarda el período del último
aceptado y `db/totp.py::use_totp_code` solo acepta uno posterior, con un `UPDATE`
condicionado: de dos peticiones simultáneas con el mismo código pasa una. Se
siguen tolerando 30 segundos de desfase del reloj en cada sentido.

Quitarlo (`DELETE /auth/totp`) pide un código vigente o uno de recuperación,
que queda gastado, aunque la sesión ya haya pasado el segundo factor: sin él,
cualquiera delante de un navegador abierto podía desactivarlo sin el móvil. Los
fallos cuentan contra el mismo límite de intentos que el login.

El 403 de una acción sensible con la sesión antigua lleva el tipo propio
`…/errors/reauthentication-required` (`api/errors.py`): tiene arreglo —volver a
entrar— y la consola lo ofrece, en vez de confundirlo con un 403 de permiso.

### Activación del alta con contraseña

La contraseña del formulario de alta nunca abre la cuenta: cualquiera puede
rellenarlo con el correo de otro, y quien recibe dos enlaces no distingue cuál
pidió. La que vale se elige con el enlace en la mano, en `POST
/auth/verify-email`, que en una sola transacción gasta el token, fija la
contraseña y marca el correo verificado
(`db/email_verification.py::consume_verification_token`). El orden es el del
reset: política, token vigente y solo entonces argon2, y un rechazo no gasta el
enlace. Un token pendiente deja de valer si la cuenta se verifica por otro camino.

### Recuperación de contraseña local

`POST /auth/password-reset/request` no revela si existe la cuenta, ni por el
cuerpo ni por lo que tarda: en línea solo valida y cuenta las cuotas; emitir el
token, el evento de auditoría y el correo ocurren con la respuesta ya enviada
(`services/password_reset.py::process_password_reset_request`). El token es
aleatorio (`secrets.token_urlsafe(32)`) y en Postgres sólo se guarda su
SHA-256. Caduca en 30 minutos y se consume una vez. Pedir uno nuevo invalida
los anteriores, y la confirmación —en una sola transacción— invalida además
cualquier otro pendiente de la cuenta y revoca todas sus sesiones activas y sus
claves de API personales (`db/password_reset.py::_revocar_credenciales`). Las
cuentas solo-OAuth y las desactivadas no reciben token ni pueden consumirlo. La
contraseña nueva pasa por la misma política que el alta
(`config/password_policy.py::check_account_password`), antes de tocar el token:
un rechazo no gasta el enlace. El enlace se comprueba antes de hashear la
contraseña nueva (`db/password_reset.py::reset_token_vigente`): un token
inventado no cuesta un argon2. El segundo factor no se toca: una cuenta con
TOTP lo sigue pidiendo en el siguiente login.

El token viaja en el fragmento `#token=` del enlace. El navegador no envía el
fragmento, así que no llega al servidor ni a sus access logs, y la pantalla lo
saca de la barra de direcciones al cargar. Donde sí puede acabar es en el log
de la propia API con `EMAIL_BACKEND=console`, que escribe el cuerpo del correo
en el evento `mailer_console`: el redactor de `observability/logging.py`
sustituye el valor de `#token=`, y ese backend no arranca en producción ni en
staging (`config/settings.py::_validate_prod_email_backend`). El origen del enlace sale
de la configuración (`services/app_urls.py`), nunca de la cabecera `Host`.

Cuotas: 5 solicitudes por IP cada 15 minutos y 3 por hash del email cada hora
—cuentan igual exista o no la cuenta, y al superarlas la respuesta es el mismo
202—, y 5 confirmaciones por IP cada 15 minutos en un cubo aparte (429 con
`Retry-After`). Si el limitador falla, se deniega. Los tokens usados/expirados
se purgan por retención.

Un correo que no sale deja `password_reset_email sent=false` a nivel `warning`,
con el dominio del destinatario y nunca la dirección ni el token.

### Cambio de contraseña con sesión

`POST /auth/password/change` (Ajustes › Seguridad) pide la contraseña actual y
la nueva, con sesión, CSRF y el segundo factor ya verificado si la cuenta lo
tiene. La nueva pasa por la misma política que el alta y el reset. En una
transacción cambia el hash, gasta los enlaces de recuperación pendientes,
revoca **las demás** sesiones —la que hace el cambio sigue— y las claves de API
personales. Cinco contraseñas actuales erróneas por cuenta en 15 minutos
bloquean el cambio (429); solo cuentan los fallos. Una cuenta que entra solo
con un proveedor no tiene contraseña que cambiar (409): desde la misma pantalla
pide un enlace a su correo para crear la primera. No hay formulario ahí a
propósito: una sesión dejada abierta no debe bastar para estrenar otra forma de
entrar. Queda `auth.password_changed` en el audit log, con el número de claves
revocadas.

Tras el cambio y tras un reset, al titular le llega «Tu contraseña de
TenderFlow ha cambiado» (`services/password_reset.py::send_password_changed_email`),
en segundo plano y sin poder fallar la petición. No lleva ningún token: enlaza
a la pantalla donde se pide uno.

## Auditoría

`audit_log` es una cadena de hashes firmada con HMAC (`db/audit.py`): cada
fila enlaza con la anterior y una cabecera firmada ancla el último hash y el
número de filas, así que se detectan tanto la alteración de una fila como el
borrado por la cola. Se verifica con `scripts/verify_audit_chain.py` o con
`GET /api/v1/security/audit/verify` (administración), en una sola transacción
`REPEATABLE READ` y por lotes: una escritura intercalada no da un falso positivo.

El MCP tiene la suya, `mcp_audit_log` (v230), con el mismo mecanismo, otra cabecera,
otro candado y el nombre de la cadena dentro de lo firmado: ni se esperan ni valen las
filas de una en la otra. Lo que sigue vale para las dos; en el healthcheck la del MCP
sale como `auditoria_mcp_rota:<id>` y el script la verifica con `--cadena mcp`. En el
acceso de administración, una consulta cuya fila no se pudo escribir no entrega su
respuesta.

**Se verifica sola a diario**, entera, en el job `custodia` de la API
(`scheduler/custodia.py`): `AUDIT_HMAC_KEY` vive solo en Render, y no se lleva a Actions
porque quien la tiene puede reescribir la cadena. Si está rota sale una alerta
crítica con el id de la fila, sin su contenido, y el healthcheck queda en crítico
(`auditoria_rota:<id>`, un recordatorio al día) hasta que una verificación la dé por
íntegra; más de tres días sin verificar es un aviso (`auditoria_sin_verificar`). Qué
hacer, y cómo dar una rotura por investigada para seguir verificando desde ahí:
[playbook §8](runbooks/incident-playbooks.md#8-cadena-de-auditoría-rota). El mismo
job aplica la retención de `audit_log`, y solo si la cadena está íntegra; la purga
de Actions se la salta por no poder firmar el ancla. Se apaga, purga incluida, con
`AUDITORIA_VERIFICACION_ENABLED=false`.

La retención de `audit_log` (180 días) purga el extremo antiguo por `id` y firma
en la misma transacción un **ancla de purga** (`audit_chain_state`, fila
`chain_name = 'audit_log.purge'`: el `this_hash` de la última fila borrada y el
total de filas purgadas), de la que arranca la verificación. Siempre se conserva
la última fila, de la que cuelga la cabecera firmada, y la purga se niega si la
cadena no es continua en la frontera (no blanquea una rotura). Una BD cuyas
filas viejas se borraron con el `DELETE` anterior se reancla en la primera purga.
Añadir un evento espera como mucho 2 s al candado que serializa la cadena
(`lock_timeout`); pasado eso el evento se pierde y queda `audit_log_persist_failed`
en el log, en vez de agotar el pool de escritura.

Desde 2026-09 los tipos de evento son un **catálogo cerrado** en
`shared/audit_events.py`. `db.audit.log_event` lo consulta de forma blanda: un
tipo fuera del catálogo se registra igual y deja `audit_event_type_unknown`
en el log — es un bug del llamante, no un motivo para perder el rastro.

| Familia | Eventos | Dónde se escriben |
|---|---|---|
| `org.*` | `created`, `deleted`, `settings_updated`, `nifs_updated`, `capabilities_updated`, `member_added`, `member_role_changed`, `member_removed`, `ownership_transferred`, `left`, `invitation_sent`, `invitation_resent`, `invitation_revoked`, `invitation_accepted`, `mcp_client_connected`, `mcp_client_disconnected`, `document_uploaded`, `document_updated`, `document_deleted` | `api/routes/pursuits.py`, `organization_settings.py`, `organizations_capacidad.py`, `_me_cuenta.py` y `mcp_server/auth/proveedor.py`; los de la biblioteca de documentos, `db/repositories/organization_documents.py`, en la misma transacción que el cambio y con el id y el tipo, nunca el título ni el nombre del fichero |
| `auth.*` | `login_success`, `login_failed`, `logout`, `logout_all`, `password_reset_requested`, `password_reset_completed`, `password_changed`, `totp_enabled`, `totp_disabled`, `totp_recovery_codes_regenerated`, `session_revoked`, `mcp_client_revoked` | `api/routes/auth.py`, `api/routes/me.py`, `api/routes/_me_cuenta.py` y `services/password_reset.py` (la solicitud de recuperación, que se registra después de responder) |
| `api_key.*` | `created`, `rotated`, `revoked` | `api/routes/_me_keys.py` las personales y `api/routes/organization_api_keys.py` las de organización (con `resource=org:<id>`); `revoked` también lo emite la revocación por Secret Scanning de GitHub (`api/routes/security.py`) |
| `export.*` | `downloaded`, `calendar_link_created` | `api/routes/exports.py`, `api/routes/_exports_tablero.py` (el tablero y el CRM) y `api/routes/_exports_calendario.py` (el enlace) |
| `gdpr.*` | `export`, `delete` | `api/routes/me.py` |
| `user.*` | `admin_changed`, `deactivate`, `reactivate`, `anonymize` | `api/routes/admin_users.py` |
| acceso | `solicitud_acceso.estado`, `access_grant.granted`, `access_grant.revoked` | `db/access_grants.py`, en la misma transacción que la concesión o la revocación ([ADR-039](adr/ADR-039-auditoria-como-condicion-del-control-de-acceso.md)); un cambio de estado sin concesión, `api/routes/admin_solicitudes.py` |
| `email.*` | `suppressed` (un rebote o una queja paró el correo; actor `auto:correo_<proveedor>`, nunca la dirección), `suppression_lifted` | `db/email_supresion.py` y `api/routes/admin_users.py` |
| `webhook.*` | `created`, `updated`, `deleted`, `secret_rotated`, `redelivered` | `api/routes/webhooks.py` |
| configuración | `feature_flag.set`, `tecnologias_keyword.{added,removed,seeded}`, `empresa.review_resolved`, `dedupe.review_resolved`, `organo.review_resolved`, `reporte_dato.review_resolved`, `model.activated` | rutas de administración; las dos colas del dato en `api/routes/admin_revision.py` |
| operación | `dlq.requeued`, `dlq.discarded`, `audit_chain.acknowledged` | `api/routes/admin_dlq.py`; el último, `db/audit.py` (`scripts/verify_audit_chain.py --reconocer-hasta`), en la misma transacción que el reconocimiento |
| producto | `feedback.submitted`, `pursuit.weights_proposal_applied`, `go_no_go.weights_updated`, `pursuit_attachment.indexing_changed` (quién permitió o dejó de permitir que un adjunto se cite, con `resource=org:<id>`; [ADR-040](adr/ADR-040-memoria-de-la-organizacion.md)) | `api/routes/feedback.py`, `services/pursuits_pesos.py`, `services/go_no_go_puntuacion.py`; el del adjunto, `db/repositories/pursuit_attachments.py`, en la misma transacción que el permiso |
| `watchlist_rule.*` | `created`, `updated`, `deleted`, `paused_all` (la baja del enlace del correo, sin recurso) | `api/routes/watchlist_rules.py`; la alerta por defecto, en `services/watchlist_rules.py` |

`detail` se persiste como `event=… | outcome=… | [ip=… |] [resource=… |] payload`.
Los valores de cabecera no pueden contener `|` (el escritor lo sustituye por `¦`,
y un payload que empiece como una cabecera se marca con `detail=`) y el filtro por
organización solo mira la cabecera: el nombre de una API key o de un webhook, que
llega al payload, no puede plantar un evento en el rastro de otra organización.

El rastro es best-effort —un fallo al escribirlo no tumba la operación— salvo
para conceder y revocar acceso, donde es condición de la operación (ADR-039).

Reglas del rastro (ADR-030 §D): el actor se guarda como `users.id` —columna
`user_id` desde v129 y `user_key = str(id)`—, nunca el correo. Los eventos de
organización llevan `resource="org:<id>"` y en `detail` solo ids (`user_id`,
`invitation_id`, recuentos); `auth.login_failed` solo se registra contra una
cuenta que existe (un intento contra una inexistente deja el log, no el audit) y
se escribe con la respuesta ya enviada. Los nombres persistidos antes del catálogo
(`auth.session_revoked`, `api_key.*`, `gdpr.export`, `gdpr.delete`) se
conservan: renombrarlos partiría el histórico y la etiqueta `event_type` de
`audit_events_total`.

### Rastro de la administración

`GET /api/v1/admin/auditoria` (administración) devuelve, paginados y lo último
primero, los eventos de las familias `user.*`, acceso, `email.*`, configuración y operación,
más las claves revocadas desde administración, con el nombre vigente del actor (`null` si la cuenta está
anonimizada, `script:<nombre>` si lo hizo un script de operación, `auto:<regla>` si fue una regla). Lo enseña `/ops` › Administración, junto a la verificación de la
cadena, que esa pantalla solo lanza cuando se le pide porque recorre la tabla
entera (la diaria no depende de ella). La lista de eventos es `EVENTOS_ADMINISTRACION` (`db/repositories/audit.py`).

### Export por organización

`GET /api/v1/organizations/{id}/audit` devuelve el rastro del tenant a su
owner o admin (un `member`/`viewer` recibe 403, igual que quien no es
miembro). Para API keys exige el scope `audit:read`, que `pursuits:read` **no**
implica. Parámetros: `desde`/`hasta` (fechas ISO en UTC, ambos días incluidos),
`limit` (hasta `MAX_PAGE_LIMIT`), `cursor` (el `next_cursor` de la página
anterior) y `formato=json|csv`. JSON responde
`CursorPaginatedResponse[AuditEntryOut]` (`id`, `ts`, `event_type`,
`actor_user_id`, `outcome`, `resource`, `detail`); CSV responde la misma
página con las celdas neutralizadas (`shared/export_safety.py`) y el cursor
siguiente en la cabecera `X-Next-Cursor`. Solo salen las filas con
`resource="org:<id>"` **en la cabecera del `detail`**: los eventos de usuario (`auth.*`, `api_key.*`,
`gdpr.*`) son de la persona y viajan en su export GDPR (`GET /me/data`).

### API keys: lo que un scope no basta para hacer

Cualquier usuario acuña una clave con los scopes que quiera (`POST /me/keys`
solo reserva `admin` y `*`), así que un scope no es una prueba de rol. Lo
sensible se comprueba además en la ruta (auditoría de 2026-11):

- **Administrar el equipo** (miembros, invitaciones, NIF, plantillas, salir)
  pide `organizations:manage`, no `pursuits:write`: la clave que mueve
  oportunidades desde un CRM no añade miembros.
- **Traspasar la propiedad** y **asignar un `owner`** exigen sesión reciente
  (`require_recent_session`, con MFA reciente si la cuenta lo tiene): ninguna
  API key sirve, ni con `*`. El traspaso bloquea la fila del owner dentro de su
  transacción, así que dos traspasos simultáneos no dejan dos owners.
- **`/cuentas` y `/etiquetas`** son del tablero: usan `pursuits:read/write`, no
  los `data:*` que lleva una clave por defecto.
- **Exportar el tablero** (`/exports/crm`, `/exports/download?recurso=pursuits`)
  pide `pursuits:read` además de `exports:read`.
- **Etiquetar** (`POST /feedback`, que entrena los modelos compartidos) exige
  que el dueño de la clave sea administrador *hoy*; el scope `feedback:write`
  por sí solo no basta. El gate de promoción del clasificador SAP compara con
  el artefacto activo resuelto por el registro (no por su `path` de runner),
  rechaza al candidato si no puede medir el activo y exige un holdout de al
  menos 60 ejemplos.

## Reporte de vulnerabilidades

Abrir un issue **privado** (Security advisory) en GitHub con etiqueta
`security`. No divulgar públicamente antes del parche. Respuesta en 72h.

---

## Retención de datos

<!-- BEGIN retencion (generado por scripts/gen_retention_doc.py — no editar a mano) -->

Los plazos son configuración (`RETENTION_*` en `config/settings.py`, documentados en
`.env.example`) y la política vive en `scheduler/retention.py::POLITICA_RETENCION`.
Esta tabla se genera con `python scripts/gen_retention_doc.py`; CI la verifica con
`--check`, así que no puede quedarse atrás respecto del código que purga.

El job programado `retention_cleanup` la aplica a diario. Las tablas
`licitaciones` y `adjudicaciones` **no** se purgan: son el dato público que el
producto existe para conservar.

| Tabla | Plazo | Motivo | Comando |
|---|---|---|---|
| `extraction_runs` | 90 días (3 meses) | Diagnóstico de la ingesta. Pasado un trimestre, un run concreto ya no explica nada que la serie agregada no cuente mejor. | `python scripts/retention_cleanup.py --apply` |
| `audit_log` | 180 días (6 meses) | Trazabilidad de acciones de usuario para investigar un incidente. Encadenado por HMAC-SHA-256: se purga por el extremo antiguo, nunca por el medio, y la purga firma un ancla para que la cadena siga verificando. En producción la hace la API, la única que tiene la clave (`scheduler/custodia.py`). | `python scripts/retention_cleanup.py --apply` |
| `mcp_audit_log` | 180 días (6 meses) | Quién consultó qué por el MCP, en una cadena propia. Misma finalidad, mismo plazo y misma purga anclada que `audit_log`. | `python scripts/retention_cleanup.py --apply` |
| `failed_extractions` | 30 días (1 mes) | Cola de fallos. Solo se purgan los **resueltos**: un fallo abierto no caduca por tiempo. | `python scripts/retention_cleanup.py --apply` |
| `licitaciones_history` | 365 días (1 año) | Histórico de cambios de un expediente. Un año cubre el ciclo completo de licitación y adjudicación. | `python scripts/retention_cleanup.py --apply` |
| `access_log` | 180 días (6 meses) | Accesos a la plataforma. Dato personal: se conserva lo mínimo para investigar abuso y no más. | `python scripts/retention_cleanup.py --apply` |
| `idempotency_keys` | 1 día | Solo tienen que sobrevivir al reintento que las justifica. | `python scripts/retention_cleanup.py --apply` |
| `webhook_deliveries` | 90 días (3 meses) | Historial de entregas para depurar un webhook que falla. El reintento vive en horas, no en meses. | `python scripts/retention_cleanup.py --apply` |
| `solicitudes_acceso` | 720 días (24 meses) | **Plazo publicado en el aviso legal.** Cambiarlo cambia una promesa hecha al visitante en el momento de la recogida (RGPD art. 13). | `python scripts/retention_cleanup.py --apply` |
| `password_reset_tokens` | 7 días | Un token de recuperación caducado no sirve para nada y sí identifica a quien lo pidió. | `python scripts/retention_cleanup.py --apply` |
| `email_verification_tokens` | 7 días | Enlace de activación del alta con contraseña: caducado no sirve para nada y sí identifica a quien se dio de alta. | `python scripts/retention_cleanup.py --apply` |
| `users` | 7 días | **Solo las altas con contraseña que nadie verificó**, sin OAuth ni sesiones: cuentas que nunca se usaron con el correo de una persona. Ninguna otra cuenta caduca por tiempo. | `python scripts/retention_cleanup.py --apply` |
| `client_errors` | 30 días (1 mes) | Huella sin PII de un fallo de JavaScript. No hace falta guardarla más de lo que dura investigar una regresión. | `python scripts/retention_cleanup.py --apply` |
| `csp_violations` | 30 días (1 mes) | Informes de la política CSP del navegador: directiva, recurso bloqueado y página, sin identidad. Sirven para ajustar la política tras un cambio. | `python scripts/retention_cleanup.py --apply` |
| `asistente_feedback` | 365 días (1 año) | Votos sobre las respuestas del asistente. La pregunta en texto solo existe con el opt-in de quien votó; el voto agregado deja de aportar pasado un año. | `python scripts/retention_cleanup.py --apply` |
| `organization_invitations` | 90 días (3 meses) | Invitaciones a una organización, desde que **caducan**. Guardan el correo de quien aún puede no tener cuenta; el hecho de la invitación queda en el audit log. | `python scripts/retention_cleanup.py --apply` |
| `email_supresiones` | 365 días (1 año) | Direcciones a las que no se escribe porque rebotaron o se quejaron, como hash. Al caducar se vuelve a probar. | `python scripts/retention_cleanup.py --apply` |
| `email_eventos` | 30 días (1 mes) | Envíos, rebotes y quejas del correo, sin dirección. Hacen idempotente el webhook del proveedor y dan la tasa de rebote. | `python scripts/retention_cleanup.py --apply` |
| `domain_events` | 365 días (1 año) | Outbox de eventos. Solo los **ya despachados**: uno pendiente es trabajo por hacer. El payload puede nombrar a quien originó el evento. | `python scripts/retention_cleanup.py --apply` |
| `jobs` | 90 días (3 meses) | Cola de trabajo. Solo los **terminados** (`done`/`failed`), desde que terminaron: lo pendiente o en curso no caduca. El payload nombra el expediente y la organización que lo pidió. | `python scripts/retention_cleanup.py --apply` |
| `documentos` | 720 días (24 meses) | **Solo el binario** del pliego en el almacén de objetos, de expedientes **cerrados** sin novedades desde entonces; la fila y su texto por página se conservan. Sin el binario no se puede re-extraer, y pasado el horizonte de los cortes competitivos ya no hace falta. | job programado `retention_cleanup` (el CLI no toca el almacén) |
| `rate_limits` | 24 h (fijo) | Ventanas de rate limit. Se purgan en cada pasada las de más de 24 h: la columna que manda es `ts`. | `python scripts/retention_cleanup.py --apply` (por `ts`, las de más de 24 h) |

<!-- END retencion -->

---

## Política de vulnerabilidades

Un aviso de seguridad sin plazo se queda abierto. Estos son los plazos, contados
desde que el aviso aparece en la pestaña de seguridad del repositorio:

| Severidad | Plazo máximo hasta el parche | Qué pasa si se agota |
|---|---|---|
| Crítica | 48 horas | Se para el trabajo en curso hasta cerrarlo. |
| Alta | 7 días naturales | Bloquea el merge de features nuevas en el área afectada. |
| Moderada | 30 días naturales | Entra en el backlog con fecha límite explícita. |
| Baja | Sin plazo fijo | Se agrupa con la siguiente actualización de dependencias. |

**Excepciones.** Un aviso que no aplica —la ruta vulnerable no se ejecuta, la
dependencia es de desarrollo y no viaja a producción— se **descarta con
motivo escrito** en el propio aviso. Descartar sin motivo no está permitido:
es indistinguible de ignorar.

**Excepciones en `npm audit`.** `npm audit` no permite ignorar un aviso, así
que las del job «Security audit» viven en `EXCEPCIONES`, dentro de
`scripts/check_npm_audit.py`, cada una con su motivo y su fecha de caducidad
(90 días como máximo). Una excepción caducada, o que ya no tapa ningún aviso,
hace fallar el job: se renueva re-evaluando o se retira, no se queda.

**Avisos fantasma.** Un aviso contra un fichero de lock que ya no existe en el
árbol (por ejemplo el `uv.lock` retirado) no es un falso positivo del
escaneo: es un aviso sobre un artefacto que GitHub sigue viendo en el
historial. Se cierran en bloque, con una nota que diga cuál fue el fichero y
cuándo se retiró.

**Medición.** `python scripts/check_security_alerts.py`. Los avisos son estado
de GitHub y no del repositorio, así que el script los **consulta** con `gh` en
vez de derivarlos; lo que aporta el árbol es lo que convierte una lista en un
triaje: si el manifiesto del aviso sigue existiendo, y qué versión fija el
manifiesto que sí está vivo. Sin `gh` autenticado dice **NO MEDIDO** y sale con
0 — no «cumplido», que es la confusión que hace que la siguiente vulnerabilidad
de verdad se pierda entre los fantasmas.

### Triaje del 2026-09-08

Los tres avisos abiertos (dos altos, uno moderado) son **los tres fantasmas**:

| # | Sev. | Paquete | Manifiesto | Veredicto |
|---|---|---|---|---|
| 107 | alta | `cryptography` | `uv.lock` | El manifiesto no está en el árbol. `requirements.txt` fija `cryptography==50.0.0` y el aviso se parchea en `49.0.0`: lo desplegado no es vulnerable. |
| 106 | moderada | `cryptography` | `uv.lock` | Igual que el anterior. |
| 105 | alta | `transformers` | `uv.lock` | Ningún manifiesto vivo lo declara. Solo llega como transitiva de `sentence-transformers`, que es el extra opcional `[ml]` y no entra en el conjunto fijado. |

Ninguno tiene parche que aplicar, así que **el plazo de siete días no cuenta**:
lo que queda es descartarlos con motivo en la propia pestaña, que es acción del
mantenedor —esta sesión no cierra avisos de seguridad por su cuenta— y que la
sección «Avisos fantasma» de arriba ya prescribe.
