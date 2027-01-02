# Seguridad y rotación de credenciales

Qué secretos hay y cómo se rotan, qué controles rigen y con qué plazos. Para
cuestionarios de clientes B2B está [seguridad-resumen.md](seguridad-resumen.md).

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
| `VIGIA_TURNOS_APP_PRIVATE_KEY` | Clave privada de la GitHub App que relanza turnos: solo Actions en este repositorio. No caduca | Render env (API) | [El vigía de turnos](runbooks/observability-alerts.md#32-el-vigía-de-turnos) |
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
| `VERCEL_DEPLOY_HOOK_URL` | Quien la conoce solo puede construir la web de `master`; repetirlo gasta el cupo diario de Vercel |
| `EMAIL_WEBHOOK_SECRET` | Autentica los avisos de rebote y queja del ESP (`whsec_…` en Resend, `usuario:contraseña` en Postmark): solo sirve para fingir un rebote. Se cambia al cambiar de ESP; Resend firma con las dos claves mientras tanto |
| `VAPID_PRIVATE_KEY` | Identifica a Outvey ante los servicios push: cambiarla corta los avisos de cada dispositivo hasta que su dueño vuelve a abrir la web ([avisos-push.md](runbooks/avisos-push.md)) |
| `VIGIA_TURNOS_APP_ID` | Identificador de la GitHub App del vigía; lo que rota es su `VIGIA_TURNOS_APP_PRIVATE_KEY` |
| `VIGIA_TURNOS_GITHUB_TOKEN` | Solo en Render, y solo mientras no esté la GitHub App que lo sustituye. Token fino de este repositorio con Actions: Read and write ([observability-alerts.md §3.2](runbooks/observability-alerts.md)); caduca solo, en un año como mucho, y GitHub avisa |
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

## Procedimiento de rotación

### Postgres / Supabase (`DATABASE_URL`)

Cada 90 días: la contraseña pasa por portátiles y scripts. Es la de `tenderflow_app`;
el botón **Reset database password** de Supabase cambia la del rol dueño, que es otra.

1. En el editor SQL de Supabase: `ALTER ROLE tenderflow_app PASSWORD '<nueva>';`.
2. Reconstruir la `DATABASE_URL` (Supavisor session pooler, puerto 5432) con
   `?sslmode=verify-full` y actualizarla en: **Render** (env var), **GitHub →
   Settings → Secrets → Actions**, y el `.env` local de cada maintainer.
3. `make doctor` (o `python scripts/doctor.py`) para verificar la conexión; el DSN
   sale enmascarado.
4. Reiniciar API y scheduler para que tomen la nueva credencial.

### Rol administrador (`DATABASE_ADMIN_URL`)

1. Supabase Dashboard → Project → Database → **Reset database password**.
2. Reconstruir el DSN y guardarlo **solo** en GitHub → Settings → Secrets →
   Actions.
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

En GitHub son opcionales. El tope del gasto de IA no depende de ellos: consta también en
Postgres (`gasto_ia_diario`, [COSTES §5](COSTES.md#5-llm)). Sin ellos, o con un `REDIS_URL` de
desarrollo (`localhost`), `pliegos.yml` no deja hechos los resúmenes de las licitaciones: cada
uno se hace cuando alguien lo pide. Para tenerlos hace falta además
`RESUMEN_PREGEN_ENABLED`, apagado por defecto. Los dos valores son los de Render (servicio
de la API → Environment); cada orden pide el suyo sin mostrarlo, y la dirección tiene que ser
la pública, `rediss://`, porque GitHub no ve la red interna de Render:

```bash
gh secret set REDIS_URL --repo dkalds/tenderflow
gh secret set REDIS_PASSWORD --repo dkalds/tenderflow
```

Se comprueba en la pasada siguiente de `pliegos.yml`: el log no trae
`llm_budget_redis_error_fallback_memory`.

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
3. Guardarlo en ese **entorno** (no en el repositorio) como `ROTACION_GITHUB_TOKEN`:
   quien lo tenga puede sobrescribir cualquier secret, y el entorno solo lo da a
   `master`.
4. Comprobar que la clave actual es solo `analytics:read,licitaciones:read` y tiene
   dueño: con más permisos la rotación se niega.

A los 60 días de la clave, o si le quedan menos de 21, pide la sustituta a la API
por la cola, la prueba contra producción, la guarda en el secret y deja la anterior
viva dos días. Si algo falla, el smoke sigue con la clave de antes, el run queda en
rojo con aviso y el lunes siguiente se revoca la que quedó a medias. Todo queda en
`audit_log` con `auto:rotacion_smoke`.

A mano: crear en Mi perfil › Mi cuenta una clave con esos dos scopes, guardarla en el
secret, lanzar `smoke.yml` y revocar la anterior.

## Edad de los secretos

Nadie apunta cuándo rotó nada. Cada plano compara a diario los secretos de su
entorno con la huella de la última vez (tabla `secretos_huellas`, Argon2id con sal
propia); si no casa, el valor es nuevo y la cuenta vuelve a cero. Nunca se guarda ni
se registra el valor, su longitud ni un prefijo. De una URL cuenta solo la
contraseña: cambiar el puerto no es rotar.

- **Actions**: `secretos.yml`, a diario. Es también quien avisa por todos.
- **API**: el job `custodia` (`scheduler/custodia.py`), en su hilo de fondo.

El correo llega a los **80 días** (aviso) y a los **90** (error), con el nombre, el
plano, la edad y el enlace al procedimiento, y se repite cada semana mientras siga
igual. Los secretos que nadie puede medir van nombrados al final de ese mismo correo:
ningún aviso sale solo por ellos. En los runs, que son públicos, solo salen recuentos.

**La edad cuenta desde que se estrenó la vigilancia**, no desde que se creó el
secreto: hasta la primera rotación el correo dice «al menos N días». Si alguno lleva
más de 90, rotarlo ya.

Se apaga con `SECRETOS_EDAD_ENABLED=false`, por plano: como variable de repositorio
en GitHub (que además corta el aviso) y como variable de la API en Render.

## Configuración que hay que mantener

- **`AUDIT_HMAC_KEY`**: 32 caracteres o más y distinta de las claves de sesión y de
  API. Sin ella no arrancan en producción ni la API (`APP_PROFILE=api`) ni el MCP; el
  scraper y el worker no la usan.
- **Firma** (`shared/signing.py`): sin `SIGNING_KEYS_JSON` ni `SIGNING_KEY`, en
  prod/staging `sign` y `verify` lanzan `RuntimeError`. Solo `ENV=dev` firma con una
  clave efímera.
- **Webhooks salientes**: `WEBHOOK_ALLOWED_HOSTS` es una lista explícita de dominios,
  sin comodín global; vacía, quedan deshabilitados. La necesitan, con el mismo valor,
  la API (Render) y el cierre de la pasada (variable de Actions): al proceso que no la
  tiene no le sale ninguno, y lo que le tocaba queda pendiente sin contar como fallo
  del receptor. El secret de un webhook se rota con
  `POST /api/v1/webhooks/{id}/rotate-secret` y no borrándolo: conserva id e historial e
  invalida el anterior al instante. Firma y protección contra replays, en
  [integraciones/webhooks.md](integraciones/webhooks.md).
- **Descarga de documentos**: `DOCUMENT_ALLOWED_HOSTS` se limita a fuentes de
  contratación aprobadas. Las conexiones salientes fijan la IP validada, verifican
  TLS/SNI y rechazan redirecciones. `DOCUMENT_EXTRACTION_TIMEOUT_SECONDS` tiene que ser
  positivo: cada PDF, documento de Office u OpenDocument y ZIP se lee en un proceso
  aislado, que se corta al agotar ese plazo y no puede pedir más de 768 MiB de memoria (en
  Windows solo rige el plazo). En un ZIP el plazo es de cada documento, con el doble para
  todos: el que lo agota se salta, y la fila dice en `error_detail` qué falta. El OCR de
  los escaneados va aparte, con `DOCUMENT_OCR_TIMEOUT_SECONDS`. Un pliego que se relee del
  almacén se descarta si su sha256 no es el de su fila, que se anota al descargarlo o, si
  es anterior a esa comprobación, la primera vez que se relee.
- **CORS**: con `APP_PROFILE=api` en prod/staging, `CORS_ALLOWED_ORIGINS` solo admite
  `https://…` (y el loopback por `http`). Un `*` o un origen `http://` aborta el
  arranque, porque la API responde con cookies de sesión.
- **TLS de la base**: en prod/staging, o con un host remoto en cualquier entorno,
  `DATABASE_URL` y `MCP_DATABASE_URL` no admiten `sslmode` ausente, `disable`, `allow` ni
  `prefer`. `require` y `verify-ca` pasan, pero
  no verifican el nombre del servidor: lo recomendado es `verify-full` con
  `DATABASE_SSL_ROOT_CERT` (la CA de Supabase).
- **Redis**: con un host público, `rediss://`; con `redis://` avisa al arrancar.
- **Claves de API**: producción y staging rechazan las que no tienen `user_id`; se ven y
  se revocan en Ops › Accesos y claves (`GET`/`DELETE /api/v1/admin/api-keys`). Ninguna
  nace sin dueño ni sin caducidad: 90 días por defecto, 365 como máximo. Hay un tope de
  claves vivas por persona y por organización (`MAX_CLAVES_VIVAS`), porque cada una trae
  su cuota de peticiones.
- **Modelos `.pkl`** (`joblib.load` ejecuta código): el fichero y su `.sha256` salen de
  la misma Release, así que solo un pin **fuera de ella** protege si alguien la controla.
  Fijar el sha256 publicado en el entorno de los jobs y servicios que cargan modelos:
  `ML_MODEL_SHA256`, `ML_TECH_MODEL_SHA256`, `ML_BAJA_MODEL_SHA256`,
  `ML_BAJA_LOTE_MODEL_SHA256` y `ML_RETENCION_MODEL_SHA256`. Con pin, tiene que coincidir:
  al activar otra versión se cambia también. Sin él, el log trae
  `model_integrity.sin_pin_fuera_de_banda` (prod/staging) o `*.verificacion_circular` (al
  descargar).
- **MCP interno**: las tools que pueden devolver texto de terceros lo marcan, también en
  sus errores (`open_world_hint`, `contenido_no_confiable: true`); el login pide el código TOTP a las
  cuentas que lo tienen y rechaza las ligadas a otro proveedor o `sub`; un token se emite
  para la URL de este servidor y solo vale en ella (`resource`, RFC 8707), y toda vuelta a la
  aplicación dice qué servidor le contesta (`iss`, RFC 9207); el registro de
  clientes y `/authorize` tienen cuota por IP, y `consultar_sql` corta a los 15 s y solo
  lee mercado: los datos de clientes piden otra tool, `consultar_sql_clientes`, con otro rol
  y un motivo que queda auditado. Con `MCP_CIMD_HOSTS` (apagada) descarga el documento que
  identifica al cliente, solo de esos hosts y sin redirecciones. Detalle
  en [mcp-interno.md](runbooks/mcp-interno.md) y
  [ADR-036](adr/ADR-036-acceso-interno-por-mcp.md).
- **MCP de clientes** (`MCP_CLIENTES_ENABLED`, apagado por defecto;
  [RFC](rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md)): `/equipo/mcp` es otro
  servidor, con su ámbito, su audiencia y sus tools; una tool sin clasificar en
  `mcp_server/perfiles.py` impide arrancar. El token va ligado a persona y organización, y
  la pertenencia se comprueba en cada petición, sin caché.
- **Imágenes**: Renovate propone los digests de los Dockerfile y del compose. La imagen de
  Grafana de `render.yaml` no la ve: se sube a mano junto con la del compose.

### Hardening de la integración Supabase

- **RLS defensiva** (`v52_rls_lockdown.py`): RLS en todas las tablas de `public` y
  `REVOKE` a `anon`/`authenticated`, de modo que la Data API queda cerrada aunque se
  reactive.
- **Funciones `SECURITY DEFINER`** (`v59`): revocado `EXECUTE` a `PUBLIC` sobre
  `public.rls_auto_enable()`. Su `ALTER DEFAULT PRIVILEGES` no alcanza a las funciones
  futuras: en Postgres el de un esquema no quita lo que da el global, así que cada una
  nueva lleva su propio `REVOKE`.
- **Data API desactivada**: confirmarlo en Supabase Dashboard → Settings → API. Es la
  defensa primaria; la RLS es la de profundidad.
- **Timeouts de pool**: `statement_timeout` e `idle_in_transaction_session_timeout` en
  cada conexión.
- **Logs sin credenciales** (`observability/logging.py`): `redact_dsn` quita la
  contraseña de `DATABASE_URL`, y `AccessLogQueryRedactor` deja `token`, `code`, `state`,
  `id_token`, `access_token`, `u`, `t` y `k` como `[REDACTED]` en el access log de uvicorn.
  `u`/`t` y `t`/`k` son las firmas sin caducidad del calendario y de las bajas. El token
  del dossier de comité va en la ruta (`/compartido/…`) y se quita también de ahí, en los
  logs, en Sentry y en lo que reporta el navegador. El log de un workflow lo lee cualquiera:
  ahí tampoco salen el dominio ni el asunto de un correo de producto. Las
  respuestas del calendario salen con `Cache-Control: private, no-store`.

**Rol de la app separado del dueño** (desde el 2026-12-30). La API y los jobs conectan
como `tenderflow_app` (solo DML, `NOINHERIT`, `NOBYPASSRLS`, sin `CREATE` en `public`),
que `migrate.yml` mantiene con `scripts/setup_pg_roles.sql`; `DATABASE_ADMIN_URL`, la del
dueño, es solo para `migrate.yml` y el simulacro mensual. Es lo que hace efectiva la RLS por tenant de
la sección siguiente. Falta rotar la contraseña del dueño, que hasta ese día viajaba en
el runtime: paso 10 de [persistence-tripwires.md](runbooks/persistence-tripwires.md).

El servicio MCP ya conecta con el suyo, `tenderflow_mcp_app`, desde el 2026-12-30
([mcp-interno.md](runbooks/mcp-interno.md), paso 6). Si volviera a un rol que se salta la
RLS, el arranque en prod rechazaría el acceso de clientes.

Para que no se deshaga por descuido:

- `database_admin_url()` (`config/settings_bd.py`) es la única vía a esa credencial y solo
  la sirve con `APP_PROFILE=scraper`, el perfil de `migrate.yml`. No es campo de
  `Settings`: la API no tiene ni atributo que leer (`tests/test_settings_admin_url.py`).
- `scripts/check_env_parity.py` falla si `DATABASE_ADMIN_URL` aparece en `render.yaml`.
- `migrate.yml` no migra sin `DATABASE_ADMIN_URL`: falla antes de tocar el esquema.

## Aislamiento por organización en dos capas

Decisión y motivos en [ADR-034](adr/ADR-034-rls-por-tenant.md).

1. **Capa primaria, la aplicación.** `api/tenancy.py` resuelve la organización activa de
   cada petición y los repositorios de `db/` filtran por `organization_id`. Es
   obligatorio y lo prueba `tests/test_organization_sql_isolation.py`.
2. **Respaldo, la RLS por tenant** (`v128`). La organización viaja en
   `shared/tenant_context.py`; `db/connection.py` emite `SET LOCAL app.organization_id`
   al abrir cada transacción con ámbito, y las políticas `tenant_scope_*` (permisiva) y
   `tenant_guard_*` (restrictiva) ocultan las filas ajenas y rechazan escribirlas.

Límites que conviene tener presentes:

- Los superusuarios y los roles `BYPASSRLS` no están sujetos a RLS: el respaldo se
  ejerce desde que la app usa `tenderflow_app`. `tests/test_rls_tenant_scope_integration.py` lo prueba con un rol
  que emula a `tenderflow_app`.
- Sin ámbito (scheduler, scripts, migraciones) se ve todo, salvo en tres tablas que no
  enseñan ninguna fila: `pursuit_attachment_chunks`, `pursuit_cost_lines` y
  `organization_documents`. Las filas legadas con `organization_id NULL` se ven desde
  cualquier ámbito.
- Fijan ámbito las rutas que pasan por `api/tenancy.py` y las que abren
  `services/organizations.py::alcance_resuelto`. Lo que deba cruzar organizaciones dentro
  de una petición lo declara con `tenant_scope(None)`.
- Una tabla nueva con `organization_id` añade `FORCE ROW LEVEL SECURITY` y las dos
  políticas en su migración, o se declara excluida con motivo en el test estructural, que
  falla si no se decide.

## Defensas automatizadas (reforzadas en CI)

- **En cada commit** (`.pre-commit-config.yaml`): ruff, mypy, bandit, `detect-secrets`,
  gitleaks, `detect-private-key` y `check-added-large-files` (más de 1 MB).
- **En cada PR** (`ci.yml`): bandit, `pip-audit`, Semgrep sobre lo que cambia y
  `npm audit` sobre `web/package-lock.json` (`scripts/check_npm_audit.py`), que falla con
  avisos `high` o `critical`, también en dependencias de desarrollo. `master` los repite
  (menos Semgrep) si ningún PR los pasó sobre el mismo código en el último día.
- **En cada push a `master`**, antes de desplegar, y en los PR que cambian la imagen o sus
  dependencias (`ci.yml`): Trivy sobre la imagen.
- **Cada lunes** (`security.yml`): Semgrep sobre el repo entero (`p/ci`, `p/python`, `p/security-audit`,
  `p/owasp-top-ten`), `pip-audit` y Trivy: lo que puede ponerse en rojo sin que cambie el
  código. Semgrep y Trivy suben su SARIF a la pestaña de seguridad.
- **Renovate** abre las actualizaciones de versión y las de seguridad (`renovate.json`,
  semanal). Las *security updates* de **Dependabot** siguen encendidas porque son las que abren
  las de dependencias **indirectas de npm**, que Renovate no propone. En Python repiten
  las suyas y estropean los lockfiles: se cierra el PR de Dependabot y se queda el de
  Renovate, o se corre `make lock` en su rama si no hay otro.
  «Reglas del PR» no le pide a Renovate la sección `## Revisión` si el PR solo lleva
  commits suyos y ficheros de versiones. Lo que `renovate.json` deja fusionar
  solo, con todos los checks en verde
  ([ADR-047](adr/ADR-047-ampliar-contraer-y-ensayar.md)): las menores
  y los parches a los 7 días de publicarse; las mayores de Python y de la web, y lo que
  carga modelos entrenados, a los 14; credenciales, cifrado y capa de BD, a los 30.
  A mano quedan las menores de una 0.x, las mayores de acciones y de imágenes, las
  herramientas de lint y las acciones de terceros. Un parche de seguridad sigue la misma
  regla sin esperar la antigüedad, salvo una mayor de credenciales, cifrado o BD, que
  sigue a mano.

## Protección de endpoints

- **Bloqueo del login**: 5 intentos fallidos en 5 minutos por IP y cuenta
  (`db/rate_limits.py::is_login_locked_out`), con 429 y `Retry-After`. El intento se apunta
  antes de verificar la contraseña, para que las peticiones en paralelo no pasen todas; si
  la tabla de límites no responde, se deniega. Una IPv6 cuenta por su /64.
- **Pausa por cuenta**, sumando todas las IP (`api/routes/auth/login.py`): a partir de 20
  fallos por hora, una pausa que se duplica de 15 s a dos minutos. Para que nadie pueda dejar
  fuera a un titular, no alcanza a la red desde la que esa cuenta ya abrió sesión
  (`sessions.ip`, hasta 30 días después de cerrarla o de que caduque, `purge_expired_sessions`;
  una IPv6, por su /64), donde sigue el bloqueo
  de 5 intentos. Desde una red nueva, restablecer la contraseña pone el contador a cero:
  abrir el enlace demuestra el buzón.
- **El login no delata qué correos tienen cuenta**: sin hash con el que comparar verifica
  contra uno ficticio del mismo coste (`verify_password_against_dummy`). Un intento contra
  un correo sin cuenta solo deja log, no auditoría.
- **Sesiones** en servidor y revocables, con caducidad deslizante (`db/sessions.py`):
  `SESSION_IDLE_HOURS` (24 h) de inactividad y un techo de `SESSION_ABSOLUTE_DAYS` (30
  días) desde el login. «Recordar este equipo» alarga la inactividad a
  `SESSION_REMEMBER_DAYS` con el mismo techo. Las acciones sensibles
  (`require_recent_session`) exigen login y segundo factor recientes, por viva que esté la
  sesión.
- **Rate limit global** (`RateLimitMiddleware`) por IP verificada; solo quedan fuera la raíz
  y las sondas de salud. Una `X-API-Key` solo abre cubo propio si existe y está activa.
  `extract-async` y `guion` comparten el tope de los endpoints pesados.
- **Lecturas sin sesión** (`/publico`): como mucho cuatro a la vez
  (`api/concurrency.py::run_publico`; 503 con `Retry-After` si no hay hueco en 10 s), para
  que no ocupen las conexiones que usan las organizaciones. El listado pagina hasta 10.000.
- **Coste del KDF**: las rutas que hashean o verifican una contraseña o un código de
  recuperación comparten un tope de tres a la vez (`api/concurrency.py::run_kdf`; 503 con
  `Retry-After` si no hay hueco en 5 s), y las contraseñas tienen un máximo de 512
  caracteres. El alta, que hashea con la respuesta ya enviada, espera sin plazo y de una en
  una, para no retrasar a quien entra.
- **`GET /licitaciones/stream`**: 2 conexiones por cuenta y 50 en total (429 al pasarse).
  Sin ese tope agotarían las 200 de `--limit-concurrency`, que cortan también la sonda de
  salud.
- **Cuerpo de la petición** (`api/_middleware_security.py`): si la ruta lo lee y no termina
  de llegar, 408; se espera al cliente 20 s, más lo que avance. Toda respuesta que sale sin
  haberlo recibido entero cierra la conexión, también un 429 o un preflight de CORS.
- **Búsquedas por texto** (`api/cupo_busqueda.py`): 3 a la vez por cuenta entre el listado,
  la paleta, el Investigador, la exportación, la vista previa y el detalle de una regla, el
  buscador de órganos de las cuentas y las rutas de `/analytics`, `/organos` y
  `/competitive` que admiten `q`: el pool de lectura se reparte entre todas. Lo que sale de
  la caché no cuenta. Las de más esperan hasta 20 s y solo entonces reciben un 429; con 20
  ya en espera, el 429 es inmediato. Un texto sin tres letras o cifras seguidas lleva además
  un techo de 10 s por sentencia (503 `query-timeout`), o el de la analítica si es más bajo.
- **Trabajo que comparten todas las cuentas**: el volumen de una no le quita el turno a las
  demás (`shared/turnos.py`).
  - Reglas de alerta: 50 por persona entre las organizaciones donde puede escribir, sin
    contar la que se crea sola (409 al pasarse, `MAX_REGLAS_POR_PERSONA`). De cada persona
    se evalúan como mucho esas 50, cuenten o no para el tope, y las que se crearon solas. La
    evaluación va por turnos de persona y para a los 300 s; la pasada siguiente sigue por la
    persona a la que le tocaba, salga bien o mal lo que se evaluó antes.
  - Reparto de eventos: cada lote coge por turnos los de cada organización, y lo que no
    ha tenido ni un intento no caduca con el plazo de lo atascado, salvo los avisos de algo
    que vence mañana o antes (`db/events.py`).
  - Reportes de dato: 25 abiertos por persona (409 al pasarse, `MAX_REPORTES_ABIERTOS`),
    y los 50 de cada pasada se reparten por turnos de persona.
  - Pliegos: la descarga, el troceado y la ficha de cada noche, y las fichas que pide el
    resumen diario, van por turnos de organización (`POR_TURNOS_SQL`).
- **`ALLOW_SELF_REGISTRATION`** (alta abierta, sin probar el buzón) impide arrancar en prod y
  staging. En dev, el alta abierta no acepta las invitaciones pendientes de la dirección.
- **SQL**: todas las consultas usan parámetros, y los identificadores interpolados se
  validan antes contra una regex (`db/connection.py`, `db/repositories/base.py`).
- **XML**: lxml con `resolve_entities=False` y `no_network=True`, contra XXE.
- **Correos a gente de fuera**: el nombre de una organización sale en una línea, sin
  caracteres de control y sin direcciones web (`services/email_html.py::nombre_en_correo`);
  si lleva una, se pone un nombre genérico. El de acceso concedido no lleva nada de lo que
  se escribió en el formulario, lo conceda la regla o una persona.

### Acceso OAuth dinámico

`OAUTH_ALLOWED_EMAILS` y `OAUTH_ALLOWED_DOMAINS` son el arranque estático;
`access_grants` añade concesiones de email o dominio desde el producto. El callback exige
una coincidencia en uno de los dos; una tabla vacía o una caída de Postgres deniega fuera
de desarrollo. Las bajas las hace un admin; las altas, un admin o la regla del correo
corporativo. Las dos dejan auditoría, sin el email ni el dominio.

- **Regla del correo corporativo** ([RFC](rfc/2026-12-26-rfc-conceder-acceso-automatico.md),
  `services/concesion_automatica.py`): concede sola la dirección, nunca el dominio, de una
  solicitud cuyo dominio recibe correo, con topes de 24 horas y sin deshacer una decisión
  humana en contra. Solo entra quien controla ese buzón. Se apaga con
  `ACCESO_AUTO_CONCEDER=false`.
- **La misma regla, al invitar a un equipo**
  ([RFC](rfc/2026-12-31-rfc-la-invitacion-da-acceso.md)): concede la dirección invitada,
  con topes propios por organización o persona que invita, por dominio y en total. A quien
  invita no se le dice si se concedió. Se apaga con `ACCESO_AUTO_INVITACION=false`.
- **Claves de API personales**: en cada petición se comprueba que su titular sigue teniendo
  acceso (`services/access_grants.py::titular_con_acceso`); si no, 401. La clave de una
  organización no depende de quien la creó
  ([ADR-030](adr/ADR-030-identidad-user-id-y-oidc.md) §D).
- **Revocar echa en el momento**: a quien entraba solo por esa concesión se le cierran las
  sesiones y las conexiones del MCP en la misma transacción (`db/access_grants.py`). Quitar
  una dirección de la lista estática no: las sesiones no se vuelven a comprobar, y siguen
  hasta caducar o hasta que se desactive la cuenta.
- **Conceder un acceso pide la sesión reciente del administrador**: una clave de API no basta.
  Tampoco para mandar un enlace de contraseña, quitar un bloqueo de inicio de sesión,
  reactivar una cuenta ni hacer administrador a alguien
  ([RFC 2026-12-31](rfc/2026-12-31-rfc-acciones-de-acceso-del-administrador.md)).
- **Direcciones**: un único `@` con algo a cada lado (`oauth_email_parts`); lo demás se
  deniega. El dominio de un proveedor de correo público o desechable (`dominio_abierto`, en
  `shared/concesiones_acceso.py`) no se puede conceder: dejaría entrar a cualquiera de sus
  cuentas. Esas solicitudes se conceden por email.
- **Lo ya decidido**: dar acceso a quien se le retiró responde 409 salvo que se pida a
  propósito (`volver_a_conceder`), y con la cuenta desactivada responde 409 siempre.
- **Correo acreditado**
  ([ADR-037](adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md)): Google con
  `email_verified`; Microsoft con el claim opcional `xms_edov`, que hay que pedir en el
  manifiesto de la aplicación, y el correo solo de `email`, nunca de `preferred_username` ni
  `upn`. Una identidad no se vincula a una cuenta que ya entra con **otro** proveedor aunque
  el correo coincida: vuelve a `/login?error=account_other_provider` y deja
  `auth.login_failed`.

### Segundo factor (TOTP)

Se gestiona en Mi perfil › Mi cuenta, siempre con sesión reciente
(`require_recent_session`).

- **Alta**: `POST /auth/totp/setup` entrega el secreto una sola vez y lo guarda cifrado y
  sin confirmar; repetirlo lo sustituye. `POST /auth/totp/confirm` lo activa con el primer
  código y devuelve diez códigos de recuperación, guardados solo como hash Argon2.
- **Un código vale una sola vez** (RFC 6238 §5.2), también en el consentimiento del MCP:
  `db/totp.py::use_totp_code` solo acepta un período posterior a `totp_secrets.last_counter`.
  Se toleran 30 segundos de desfase en cada sentido.
- **Baja** (`DELETE /auth/totp`): pide un código vigente o uno de recuperación, aunque la
  sesión ya haya pasado el segundo factor, para que un navegador abierto no baste.
- **Baja por el administrador** (`remove_totp` en `POST /admin/users/{id}/deactivate`): para
  quien perdió el móvil y los códigos. Exige la sesión reciente del administrador, cierra las
  sesiones del titular y le avisa por correo
  ([RFC 2026-12-31](rfc/2026-12-31-rfc-acciones-de-acceso-del-administrador.md)).
- **Códigos nuevos** (`POST /auth/totp/recovery-codes`): pide un código del autenticador,
  no uno de recuperación, e invalida los anteriores.
- Los fallos tienen límite de intentos (`MFA_MAX_FAILURES` en `MFA_FAILURE_WINDOW_SECONDS`).

Una acción sensible con la sesión antigua responde 403 con el tipo propio
`…/errors/reauthentication-required`, y la consola ofrece volver a entrar.

### Activación del alta con contraseña

La contraseña del formulario de alta nunca abre la cuenta, porque cualquiera puede
rellenarlo con el correo de otro. La que vale se elige con el enlace en la mano, en
`POST /auth/verify-email`, que en una sola transacción gasta el token, fija la contraseña y
marca el correo verificado (`db/email_verification.py::consume_verification_token`). Una
contraseña rechazada por la política no gasta el enlace, y un token pendiente deja de valer
si la cuenta se verifica por otro camino.

### Recuperación de contraseña local

- **No revela si existe la cuenta**, ni por el cuerpo ni por el tiempo:
  `POST /auth/password-reset/request` responde antes de emitir el token, la auditoría y el
  correo (`services/password_reset.py`). Las cuentas solo-OAuth y las desactivadas no
  reciben token ni pueden consumirlo.
- **Token** aleatorio de 32 bytes, guardado solo como SHA-256, de un uso y 30 minutos. Pedir
  otro invalida los anteriores.
- **Confirmar** revoca, en una transacción, los demás tokens pendientes, todas las sesiones y
  las claves de API personales. Pasa la política de contraseñas
  (`config/password_policy.py`) antes de tocar el token, y comprueba el token antes de
  hashear. El segundo factor no se toca: se sigue pidiendo en el siguiente login.
- **El enlace** lleva el token en el fragmento `#token=`, que no llega al servidor ni a sus
  logs. Su origen sale de la configuración (`services/app_urls.py`), nunca de la cabecera
  `Host`. `EMAIL_BACKEND=console`, que escribe el correo en el log, no arranca en producción
  ni en staging, y el redactor quita el token igualmente.
- **Cuotas**: 5 solicitudes por IP cada 15 minutos y 3 por email cada hora, con el mismo 202
  al superarlas; 5 confirmaciones por IP cada 15 minutos, con 429. Si el limitador falla, se
  deniega.
- Un correo que no sale deja `password_reset_email sent=false` en el log, con el dominio del
  destinatario y nunca la dirección ni el token.
- **Mandado por el administrador** (`send_password_link`): el mismo token, solo a una cuenta
  activa y con acceso concedido, también a la que nunca tuvo contraseña. La respuesta dice si
  el correo salió y no lleva el enlace.

### Cambio de contraseña con sesión

`POST /auth/password/change` (Mi perfil › Mi cuenta) pide la contraseña actual y la nueva, con
sesión, CSRF y el segundo factor verificado si la cuenta lo tiene. Aplica la misma política,
gasta los enlaces de recuperación pendientes y revoca **las demás** sesiones y las claves de
API personales. Cinco contraseñas actuales erróneas por cuenta en 15 minutos lo bloquean
(429). Una cuenta que solo entra con un proveedor (409) pide un enlace a su correo para crear
la primera contraseña: no hay formulario, para que una sesión abierta no baste.

Tras el cambio y tras un reset, al titular le llega un correo de aviso, sin ningún token.

## Auditoría

`audit_log` es una cadena de hashes firmada con HMAC (`db/audit.py`): cada fila enlaza con la
anterior y una cabecera firmada ancla el último hash y el número de filas, así que se detecta
tanto una fila alterada como un borrado por la cola. Que falte la cabecera es una rotura,
salvo en una cadena por estrenar, y después de la primera fila firmada no vale ninguna sin firmar.

El MCP tiene la suya, `mcp_audit_log` (v232), con el mismo mecanismo, otra cabecera,
otro candado y el nombre de la cadena dentro de lo firmado: ni se esperan ni valen las
filas de una en la otra. Lo que sigue vale para las dos; en el healthcheck la del MCP
sale como `auditoria_mcp_rota:<id>` y el script la verifica con `--cadena mcp`. En el
acceso de administración, una consulta cuya fila no se pudo escribir no entrega su
respuesta.

**Se verifica sola a diario**, entera, en el job `custodia` de la API
(`scheduler/custodia.py`). No corre en Actions porque quien tiene `AUDIT_HMAC_KEY`, que vive
solo en Render, puede reescribir la cadena. Si está rota sale una alerta crítica con el id de
la fila y el healthcheck queda en crítico (`auditoria_rota:<id>`) hasta que una verificación
la dé por íntegra; más de tres días sin verificar es un aviso (`auditoria_sin_verificar`). Qué
hacer: [playbook §8](runbooks/incident-playbooks.md#8-cadena-de-auditoría-rota). A mano, con
`python scripts/verify_audit_chain.py` (usa la BD de `DATABASE_URL`) o
`GET /api/v1/security/audit/verify` (administración). Se apaga, purga incluida, con
`AUDITORIA_VERIFICACION_ENABLED=false`.

**Retención** (180 días): la aplica ese mismo job, y solo si la cadena está íntegra; la purga
de Actions se la salta por no poder firmar. Borra el extremo antiguo y firma en la misma
transacción un ancla (`audit_chain_state`, fila `audit_log.purge`) de la que arranca la
verificación. Se niega si la cadena no es continua en la frontera, para no blanquear una
rotura.

**Eventos.** El catálogo cerrado es `shared/audit_events.py`, y quién escribe cada uno se
busca con `git grep` de su constante. Un tipo fuera del catálogo se registra igual y deja
`audit_event_type_unknown` en el log: es un bug del llamante.

| Familia | Eventos |
|---|---|
| `org.*` | `created`, `deleted`, `settings_updated`, `nifs_updated`, `capabilities_updated`, `member_added`, `member_role_changed`, `member_removed`, `ownership_transferred`, `left`, `invitation_sent`, `invitation_resent`, `invitation_revoked`, `invitation_accepted`, `mcp_client_connected`, `mcp_client_disconnected`, `document_uploaded`, `document_updated`, `document_deleted` (los de documentos llevan el id y el tipo, nunca el título ni el nombre del fichero) |
| `auth.*` | `login_success`, `login_failed`, `logout`, `logout_all`, `password_reset_requested`, `password_reset_completed`, `password_changed`, `signup_requested`, `email_verified`, `totp_enabled`, `totp_disabled`, `totp_recovery_codes_regenerated`, `session_revoked`, `mcp_client_revoked` |
| `api_key.*` | `created`, `rotated`, `revoked` (las de organización, con `resource=org:<id>`; `revoked` también lo emite el Secret Scanning de GitHub) |
| `export.*` | `downloaded` (el del tablero, con `resource=org:<id>`), `calendar_link_created`, `share_link_created` (el de comité, con `resource=org:<id>`; nunca el token) |
| `gdpr.*` | `export`, `delete` |
| `user.*` | `admin_changed`, `deactivate`, `reactivate`, `anonymize`, `viewed` (un administrador abrió la ficha de alguien), `password_link_sent`, `sessions_revoked`, `login_unlocked`, `totp_removed` |
| acceso | `solicitud_acceso.estado`, `access_grant.granted`, `access_grant.revoked`, `access_grant.notified` |
| `email.*` | `suppressed` (un rebote o una queja paró el correo; actor `auto:correo_<proveedor>`, nunca la dirección), `suppression_lifted` |
| `webhook.*` | `created`, `updated`, `deleted`, `secret_rotated`, `redelivered` |
| configuración | `feature_flag.set`, `tecnologias_keyword.{added,removed,seeded}`, `empresa.review_resolved`, `dedupe.review_resolved`, `organo.review_resolved`, `reporte_dato.review_resolved`, `model.activated` |
| operación | `dlq.requeued`, `dlq.discarded`, `audit_chain.acknowledged`, `task.launched` (qué tarea automática lanzó a mano un administrador, con `resource=workflow:<fichero>`) |
| producto | `feedback.submitted`, `pursuit.weights_proposal_applied`, `pursuit.imported` (cuántas ofertas pasadas se importaron de una hoja, con `resource=org:<id>`; nunca lo que decía), `go_no_go.weights_updated`, `pursuit_attachment.indexing_changed` (quién permitió o no que un adjunto se cite; [ADR-040](adr/ADR-040-memoria-de-la-organizacion.md)) |
| `watchlist_rule.*` | `created`, `updated`, `deleted`, `paused_all` (la baja del enlace del correo, sin recurso) |

Reglas del rastro:

- **Best-effort**, salvo para conceder y revocar acceso, donde la auditoría va en la misma
  transacción y es condición de la operación
  ([ADR-039](adr/ADR-039-auditoria-como-condicion-del-control-de-acceso.md)). Cerrar una cuenta
  retira su concesión sin esperar a la auditoría: el derecho al olvido no depende de ella. Añadir un
  evento espera como mucho 2 s al candado de la cadena; pasado eso se pierde y queda
  `audit_log_persist_failed` en el log.
- **Sin correos** (ADR-030 §D): el actor se guarda como `users.id`, y los eventos de
  organización llevan `resource="org:<id>"` y solo ids en `detail`. `auth.login_failed` solo se
  registra contra una cuenta que existe, también cuando rechaza Google o Microsoft.
- **Formato**: `event=… | outcome=… | [ip=… |] [resource=… |] payload`. Los valores de
  cabecera no pueden contener `|`, y el filtro por organización solo mira la cabecera: un
  nombre puesto por un usuario no puede plantar un evento en el rastro de otra organización.
- **No se renombran** los tipos ya persistidos: partiría el histórico y la etiqueta
  `event_type` de `audit_events_total`.

### Rastro de la administración

`GET /api/v1/admin/auditoria` (administración) devuelve, paginados y lo último primero, los
eventos de `user.*`, acceso, `email.*`, configuración y operación, más las claves revocadas
desde administración (`EVENTOS_ADMINISTRACION`, `db/repositories/audit.py`). El actor sale con
su nombre vigente: `null` si la cuenta está anonimizada, `script:<nombre>` o `auto:<regla>` si
no fue una persona. Lo enseña `/ops` › Accesos y claves, junto a la verificación de la cadena.

### Export por organización

`GET /api/v1/organizations/{id}/audit` devuelve el rastro del tenant a su owner o admin (403 al
resto). Con API key exige el scope `audit:read`, que `pursuits:read` **no** implica. Admite
`desde`, `hasta`, `limit`, `cursor` y `formato=json|csv`; en CSV las celdas van neutralizadas
(`shared/export_safety.py`) y el cursor, en `X-Next-Cursor`. Solo salen las filas con
`resource="org:<id>"` en la cabecera: los eventos de usuario (`auth.*`, `api_key.*`, `gdpr.*`)
son de la persona y viajan en su export GDPR (`GET /me/data`).

### API keys: lo que un scope no basta para hacer

Cualquier usuario acuña una clave con los scopes que quiera (`POST /me/keys` solo reserva
`admin` y `*`), así que un scope no prueba un rol. Lo sensible se comprueba además en la ruta:

- **Gestionar el equipo** (miembros, invitaciones, NIF, plantillas, salir) pide
  `organizations:manage`, no `pursuits:write`.
- **Traspasar la propiedad** y **asignar un `owner`** exigen sesión reciente: ninguna API key
  sirve, ni con `*`. Nombrar o quitar administradores, reactivar o anonimizar una cuenta
  desde la consola, ayudar a alguien a entrar en la suya y conceder un acceso piden lo mismo
  (`api/routes/dual_auth.py::administrador_en_persona`).
- **Dar de baja una cuenta** le quita el rol de administrador, y reactivarla no se lo devuelve.
  Si su correo está en `OAUTH_ADMIN_EMAILS` hay que quitarlo también de ahí: esa lista concede
  el rol al entrar con Google.
- **Crear un enlace que abre sin credencial** (el de comité, el del calendario) pide sesión:
  sobreviviría a la clave, y revocarla no lo cerraría. Listar los de comité (sin el enlace) y
  revocarlos sigue abierto a una clave con `pursuits:read` y `pursuits:write`.
- **`/cuentas` y `/etiquetas`** usan `pursuits:read/write`, no los `data:*` que lleva una clave
  por defecto.
- **Lo que enseña el tablero desde otra ruta** pide `pursuits:read` además del scope de la ruta:
  exportarlo (`/exports/crm`, `/exports/download?recurso=pursuits`), filtrar el listado por
  etiqueta, la banda del equipo en las novedades, en el Radar la oportunidad y la
  elegibilidad de cada fila y, en un acuerdo marco, cuál de los admitidos es la
  organización (`api/scopes.py::lee_el_tablero`).
- **Etiquetar** (`POST /feedback`, que entrena los modelos compartidos) exige que el dueño de la
  clave sea administrador *hoy*, además de `feedback:write`.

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
| `client_errors` | 30 días (1 mes) | Huella sin PII de un fallo de JavaScript o de la API. No hace falta guardarla más de lo que dura investigar una regresión. | `python scripts/retention_cleanup.py --apply` |
| `csp_violations` | 30 días (1 mes) | Informes de la política CSP del navegador: directiva, recurso bloqueado y página, sin identidad. Sirven para ajustar la política tras un cambio. | `python scripts/retention_cleanup.py --apply` |
| `asistente_feedback` | 365 días (1 año) | Votos sobre las respuestas del asistente. La pregunta en texto solo existe con el opt-in de quien votó; el voto agregado deja de aportar pasado un año. | `python scripts/retention_cleanup.py --apply` |
| `organization_invitations` | 90 días (3 meses) | Invitaciones a una organización, desde que **caducan**. Guardan el correo de quien aún puede no tener cuenta; el hecho de la invitación queda en el audit log. | `python scripts/retention_cleanup.py --apply` |
| `email_supresiones` | 365 días (1 año) | Direcciones a las que no se escribe porque rebotaron o se quejaron, como hash. Al caducar se vuelve a probar. | `python scripts/retention_cleanup.py --apply` |
| `email_eventos` | 30 días (1 mes) | Envíos, rebotes y quejas del correo, sin dirección. Hacen idempotente el webhook del proveedor y dan la tasa de rebote. | `python scripts/retention_cleanup.py --apply` |
| `domain_events` | 365 días (1 año) | Outbox de eventos. Solo los **ya despachados**: uno pendiente es trabajo por hacer. El payload puede nombrar a quien originó el evento. | `python scripts/retention_cleanup.py --apply` |
| `pending_digests` | 30 días (1 mes) | Avisos por correo. Solo los **ya enviados**: llevan la dirección de quien los recibió, y hasta que caducan evitan repetir el mismo aviso. | `python scripts/retention_cleanup.py --apply` |
| `jobs` | 90 días (3 meses) | Cola de trabajo. Solo los **terminados** (`done`/`failed`), desde que terminaron: lo pendiente o en curso no caduca. El payload nombra el expediente y la organización que lo pidió. | `python scripts/retention_cleanup.py --apply` |
| `diario_reparaciones` | 30 días (1 mes) | Contenido previo de las filas que cambia una reparación masiva: el plazo para deshacerla. Nombra a adjudicatarios. Solo se conserva más tiempo lo **borrado** de tablas sin datos personales. | `python scripts/retention_cleanup.py --apply` |
| `documentos` | 720 días (24 meses) | **Solo el binario** del pliego en el almacén de objetos, de expedientes **cerrados** sin novedades desde entonces; la fila y su texto por página se conservan. Sin el binario no se puede re-extraer, y pasado el horizonte de los cortes competitivos ya no hace falta. | job programado `retention_cleanup` (el CLI no toca el almacén) |
| `rate_limits` | 24 h (fijo) | Ventanas de rate limit. Se purgan en cada pasada las de más de 24 h: la columna que manda es `ts`. | `python scripts/retention_cleanup.py --apply` (por `ts`, las de más de 24 h) |

<!-- END retencion -->

---

## Política de vulnerabilidades

Plazos contados desde que el aviso aparece en la pestaña de seguridad del repositorio:

| Severidad | Plazo máximo hasta el parche | Qué pasa si se agota |
|---|---|---|
| Crítica | 48 horas | Se para el trabajo en curso hasta cerrarlo. |
| Alta | 7 días naturales | Bloquea el merge de features nuevas en el área afectada. |
| Moderada | 30 días naturales | Entra en el backlog con fecha límite explícita. |
| Baja | Sin plazo fijo | Se agrupa con la siguiente actualización de dependencias. |

**Excepciones.** Un aviso que no aplica (la ruta vulnerable no se ejecuta, la dependencia es
de desarrollo y no viaja a producción) se **descarta con motivo escrito** en el propio aviso.
Descartar sin motivo no está permitido.

**Excepciones en `npm audit`.** Viven en `EXCEPCIONES`, dentro de
`scripts/check_npm_audit.py`, cada una con su motivo y su fecha de caducidad (90 días como
máximo). Una excepción caducada, o que ya no tapa ningún aviso, hace fallar el job: se renueva
re-evaluando o se retira.

**Avisos fantasma.** GitHub sigue emitiendo avisos contra el `uv.lock` retirado del árbol. Se
descartan uno a uno y con motivo, comparando la versión que parchea el aviso con el pin vivo
(`requirements*.txt`, `web/package-lock.json`). **Nunca** solo por el manifiesto que nombra:
GitHub lo atribuye mal y se taparía un aviso real.

**Medición.** `python scripts/check_security_alerts.py` consulta los avisos con `gh` y dice si
su manifiesto existe y qué versión fija el que está vivo; con `--check` falla si se incumple un
plazo. Sin `gh` autenticado dice **NO MEDIDO** y sale con 0, que no es «cumplido».

### Triaje del 2026-09-08

Los avisos #105 (`transformers`), #106 y #107 (`cryptography`) son fantasmas de `uv.lock`: no
hay parche que aplicar y el plazo no cuenta. Descartarlos en la pestaña, con motivo, es acción
del mantenedor.
