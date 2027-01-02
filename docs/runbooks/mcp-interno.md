# Runbook: MCP interno de Outvey

Servidor MCP de **solo lectura** para que el equipo (admins) pregunte a la base
de datos desde Claude u otro cliente MCP. Decisión y riesgos aceptados:
[ADR-036](../adr/ADR-036-acceso-interno-por-mcp.md). Diseño:
[`docs/superpowers/specs/2026-10-15-mcp-interno-design.md`](../superpowers/specs/2026-10-15-mcp-interno-design.md).

| Qué | Valor |
|---|---|
| Servicio | Render, `tenderflow-mcp` (`render.yaml`), `python -m mcp_server`. En producción desde el 2026-10-17 |
| Host | `https://tenderflow-mcp.onrender.com` (`srv-db9cr1om7kps73ctg25g`) |
| Endpoint MCP | `https://tenderflow-mcp.onrender.com/mcp` |
| Endpoint de clientes | `https://tenderflow-mcp.onrender.com/equipo/mcp`, solo con `MCP_CLIENTES_ENABLED` (paso 5). **Apagado** |
| Health / Ready / Metrics | `GET /healthz` → `{"ok": true, "commit": "…"}`, con el commit que sirve · `GET /readyz` (pool `tenderflow_mcp`, caché 5 s) · `GET /metrics` (Prometheus, `metrics:read`) |
| Callback / Consentimiento | `GET /oauth/google/callback` → pantalla `POST /oauth/consentimiento` (cliente, destino y TOTP si la cuenta lo tiene) |
| Rol de BD de lectura | `tenderflow_mcp` (`scripts/setup_pg_role_mcp.sql`, generado): solo mercado. Para clientes, usuarios y auditoría, `consultar_sql_clientes` asume `tenderflow_mcp_clientes`, sin login, durante esa consulta |
| Rol de BD del proceso | `tenderflow_mcp_app` (mismo SQL), activo desde el 2026-12-30 (paso 6). No es dueño del schema y la RLS le afecta |
| Quién entra | `users.is_admin = 1`, sin `deactivated_at`, y en la allowlist de login: `OAUTH_ALLOWED_EMAILS`/`OAUTH_ALLOWED_DOMAINS` **del servicio MCP** o una concesión en `access_grants` |
| Despliegue | `.github/workflows/deploy.yml`, secret opcional `RENDER_MCP_DEPLOY_HOOK_URL` |

---

## 1. Alta (cuatro pasos manuales, del dueño del proyecto)

Los pasos 1 a 3 están hechos en producción; se repiten enteros para recrear el
servicio o la base. El paso 4 es por persona. El host de Render solo se conoce al
crear el servicio, así que el paso 3 va en dos tiempos: crear con valores
provisionales y, tras el primer deploy, fijar los reales y hacer el paso 2.

### Paso 1 — Crear el rol de solo lectura en Supabase

1. Migraciones al día (el script aborta si falta alguna tabla visible del
   catálogo): Actions → *Apply DB migrations (alembic)* con `mode=apply`, o en
   local `alembic upgrade head` con el rol admin.
2. Generar una contraseña y sustituir el placeholder en una copia temporal
   (**no la subas al repo**):

   ```bash
   PASS=$(openssl rand -base64 32 | tr -d '/+=' | cut -c1-32)
   sed "s/<GENERAR_PASSWORD_FUERTE>/$PASS/" scripts/setup_pg_role_mcp.sql > /tmp/setup_mcp.sql
   ```

   Si la contraseña no debe pasar por ningún registro, crea el rol con
   `PASSWORD NULL` y fíjala después desde el SQL Editor de Supabase
   (`ALTER ROLE tenderflow_mcp PASSWORD '…';`).

3. Aplicarlo con el rol admin (dueño del schema) y de forma atómica: sin
   `--single-transaction`, un error a medias deja el rol sin permisos.

   ```bash
   psql -v ON_ERROR_STOP=1 --single-transaction "$DATABASE_ADMIN_URL" -f /tmp/setup_mcp.sql
   shred -u /tmp/setup_mcp.sql   # o rm: contiene la contraseña
   ```

   Es idempotente, y la contraseña solo se fija al **crear** el rol; para
   cambiarla, sección 3.

   Con el rol ya creado no hay que repetirlo a mano: `migrate.yml` reaplica este
   fichero detrás de cada migración, y `entrega.yml` también cuando cambia sin
   migración o cuando no sabe qué sirve la API ([ADR-042](../adr/ADR-042-entrega-automatica-tras-ci.md)). Para
   forzarlo: `gh workflow run migrate.yml -f mode=grants-mcp`.
4. Construir `MCP_DATABASE_URL` con el **session pooler de Supavisor**, donde
   el usuario lleva el ref del proyecto:

   ```
   postgresql://tenderflow_mcp.<project-ref>:<PASS>@<host-del-pooler>:5432/postgres?sslmode=verify-full
   ```

   `verify-full` necesita `DATABASE_SSL_ROOT_CERT` en el servicio (la CA de
   Supabase, `db/certs/README.md`), como en la API.
5. Comprobar con ese DSN, desde tu máquina:

   ```bash
   psql "$MCP_DATABASE_URL" -c "SELECT count(*) FROM licitaciones"      # OK
   psql "$MCP_DATABASE_URL" -c "SELECT * FROM api_keys LIMIT 1"         # ERROR 42501
   psql "$MCP_DATABASE_URL" -c "CREATE TABLE x(a int)"                  # ERROR (permiso / read-only)
   ```

### Paso 2 — Redirect URI en Google Cloud

Google Cloud Console → APIs y servicios → Credenciales → el **mismo** cliente
OAuth que usa la API (`GOOGLE_CLIENT_ID`) → *URI de redireccionamiento
autorizados* → añadir exactamente, sin barra final:

```
https://<host>/oauth/google/callback
```

Si no coincide al carácter con `MCP_GOOGLE_REDIRECT_URI`, Google responde
`redirect_uri_mismatch` en el login.

### Paso 3 — Crear el servicio en Render

1. **A mano, no con *New → Blueprint*.** Mientras el Blueprint no esté vinculado
   (checklist de la cabecera de `render.yaml`), una *New Blueprint Instance*
   crearía **todos** los servicios del fichero, incluida una segunda API contra
   la base de producción. Dashboard → *New → Web Service* → este repo, con lo
   mismo que declara `render.yaml`:

   | Campo del dashboard | Valor |
   |---|---|
   | Name | `tenderflow-mcp` (con otro nombre, el host cambia) |
   | Runtime / Language | **Docker** |
   | Region | Frankfurt (la de los demás servicios) |
   | Branch | `master` |
   | Dockerfile Path | `docker/Dockerfile.api` |
   | Docker Build Context Directory | `.` |
   | Docker Command | `python -m mcp_server` |
   | Instance Type (plan) | Starter |
   | Health Check Path | `/healthz` |
   | Auto-Deploy | **Off** (Settings → Build & Deploy): solo despliega `deploy.yml` |

   Cuando el Blueprint se vincule, comprobar antes que su definición coincide con
   lo creado aquí; si no, el *Sync* lo recrearía.
2. Variables, todas en el servicio `tenderflow-mcp`:

   | Variable | Valor |
   |---|---|
   | `ENV` | `prod` |
   | `APP_PROFILE` | `mcp` (perfil propio, ni API ni worker) |
   | `REQUIREMENTS_FILE` | `requirements-mcp.txt`. Render la pasa como **build arg**: instala el SDK `mcp`; sin ella el arranque falla con `ModuleNotFoundError: mcp` |
   | `HEALTHCHECK_PATH` | `/healthz` |
   | `DB_POOL_SIZE`, `DB_READ_POOL_SIZE` | `2` y `2` |
   | `DATABASE_URL` | Tablas OAuth, `users`, auditoría y las tools con SQL fijo. La de `tenderflow_mcp_app` (paso 6), no la de `tenderflow-api` |
   | `DATABASE_SSL_ROOT_CERT` | La misma que la API |
   | `MCP_DATABASE_URL` | El DSN del paso 1 |
   | `MCP_PUBLIC_URL` | `https://<host>`, **sin barra final y sin `:443`** (al crear: provisional) |
   | `MCP_GOOGLE_REDIRECT_URI` | Exactamente `MCP_PUBLIC_URL` + `/oauth/google/callback` (al crear: provisional) |
   | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Los mismos que la API |
   | `SIGNING_KEY` | La misma que la API (32+ caracteres) |
   | `REDIS_URL`, `REDIS_PASSWORD` | Los mismos que la API (cuota por usuario y nonce de `state`) |
   | `OAUTH_ALLOWED_EMAILS` | **Obligatoria en la práctica.** Correos de Google de los admins que usan el MCP, separados por comas (o `OAUTH_ALLOWED_DOMAINS` para dominios enteros). El MCP lee **sus propias** variables, no las de `tenderflow-api`. Sin ninguna, solo entra quien tenga concesión en `access_grants` |
   | `AUDIT_HMAC_KEY` | **La misma que la API** (32+ caracteres): otra clave rompe la cadena de auditoría; vacía o corta, el MCP no arranca en prod |
   | `API_HMAC_SECRET` | La misma que la API (valida la API key `metrics:read` de Prometheus en `GET /metrics`) |
   | `TOTP_ENCRYPTION_KEY` | La misma clave Fernet que la API. Sin ella no pueden conectar las cuentas con TOTP; las demás, sí |
   | `SENTRY_DSN` | Opcional: el DSN de backend de la API (los errores llegan con `service=tenderflow-mcp`) |
   | `MCP_REDIRECT_URIS_EXTRA` | Opcional, ver paso 4 (ChatGPT) |
   | `MCP_CIMD_HOSTS` | Opcional; `claude.ai`. Hosts de los que se acepta un cliente identificado con una URL (CIMD), separados por comas. Vacía, los clientes se registran por DCR, como hasta ahora |

   **Valores provisionales al crear.** Vacías, `MCP_PUBLIC_URL` y
   `MCP_GOOGLE_REDIRECT_URI` abortan el arranque; usa
   `https://provisional.invalid` y
   `https://provisional.invalid/oauth/google/callback`. Tras el primer deploy,
   copia el host real, sustituye las dos, da de alta el redirect URI en Google
   (paso 2) y relanza el deploy. Hasta entonces el login no funciona.
3. Comprobar: `curl -sS https://<host>/healthz` → `{"ok":true,"commit":"…"}`;
   `curl -sS -i https://<host>/mcp` → `401` con `WWW-Authenticate: Bearer
   resource_metadata=…`. Después, la lista de la sección 6.
4. **Deploy hook para CI:** Render → `tenderflow-mcp` → Settings → Deploy Hook;
   copiar la URL a un secret del repo con nombre `RENDER_MCP_DEPLOY_HOOK_URL`.
   Mientras no exista, `deploy.yml` omite el MCP con un aviso y no falla. Con él,
   espera hasta 15 min a que `/healthz` diga que sirve el commit desplegado, y falla
   si no llega; entonces, tras mirar Render → *Events*, se relanza con `gh workflow
   run deploy.yml` («Re-run failed jobs» se retira, porque la API ya cambió). No
   espera en una vuelta atrás ni con `skip_smoke`. El host está escrito en ese paso:
   si cambia, se cambia ahí.

### Paso 4 — Cada persona añade el conector

**Antes**, añade su correo a `OAUTH_ALLOWED_EMAILS` del servicio MCP (Render →
`tenderflow-mcp` → *Environment*; guardar redespliega) o dale una concesión en
`access_grants`. Tiene que ser admin activo.

- **claude.ai**: Configuración → Conectores → *Añadir conector personalizado* →
  `https://tenderflow-mcp.onrender.com/mcp` y login de Google. Se hace una vez y
  aparece en todos sus dispositivos.
- **ChatGPT** (donde el plan permita conectores personalizados): la misma URL.
  Usa un callback propio **por app**,
  `https://chatgpt.com/connector/oauth/<callback_id>`, que no se admite por
  defecto: el primer intento falla. Copia el `callback_id` que muestra, añade esa
  URI exacta a `MCP_REDIRECT_URIS_EXTRA` (varias, separadas por comas),
  redespliega y reintenta.

Los callbacks de Claude (`claude.ai`, `claude.com`) y el loopback (`localhost`,
`127.0.0.1`, para Claude Code y el Inspector) ya están incorporados.

---

### Paso 5 (opcional) — Abrirlo a clientes

> **Aprobado el 2027-01-01 y apagado**: falta confirmar el encargo de tratamiento
> ([RFC](../rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md), cuestión 2). Sin `MCP_CLIENTES_ENABLED` la ruta `/equipo/mcp` no
> existe (404).

El mismo servicio atiende un segundo servidor MCP para clientes en
`https://<host>/equipo/mcp`: herramientas de lectura sobre **una** organización y
sobre el mercado, sin SQL ni esquema. Caso de uso: CU-50.

0. **El paso 6, hecho** (lo está desde el 2026-12-30). En prod, con un rol que se salta la RLS, el servicio no
   arranca con `MCP_CLIENTES_ENABLED` encendido.
1. En `tenderflow-mcp`: `MCP_CLIENTES_ENABLED=true` y redesplegar. Comprobar:
   `curl -i https://<host>/equipo/mcp` → `401` cuyo `WWW-Authenticate` apunta a
   `/.well-known/oauth-protected-resource/equipo/mcp`.
2. Conectar una cuenta propia **que no sea admin** y ver que el asistente lista
   `mi_agenda`, `mis_oportunidades`, `vencimientos_cartera`, `buscar_licitaciones`,
   `buscar_en_pliegos`, `ficha_licitacion`, `similares`, `ficha_empresa`,
   `ficha_organo` y `vencimientos_mercado`, y ninguna más.
3. Solo entonces, en `tenderflow-api`: `MCP_CLIENTES_ENABLED=true` y
   `MCP_PUBLIC_URL` (la misma del MCP). Desde ese momento sale en Mi perfil › Mi
   cuenta, Conexiones.

**Alta de una persona.** La hace ella desde Mi perfil. Tiene que poder entrar con
Google con el mismo correo: `access_grants`, o `OAUTH_ALLOWED_EMAILS`/`_DOMAINS`
**del servicio MCP**. La pantalla avisa si le falta, pero lo calcula con las variables
de la API: si las listas difieren, manda la del MCP. Una cuenta vinculada a
Microsoft no puede. ChatGPT necesita su callback, como en el paso 4.

**Apagarlo.** Quitar `MCP_CLIENTES_ENABLED` del servicio MCP: al reiniciar, la ruta
desaparece y ningún token de cliente vale, ni para refrescar; los de administración
siguen igual. Quitarlo también de la API para que Mi perfil deje de ofrecerlo. Si se
vuelve a encender antes de 30 días, las conexiones no revocadas reviven.

### Paso 6 — Rol propio para `DATABASE_URL`

Hecho en producción el 2026-12-30; se repite para recrear el servicio. La `DATABASE_URL`
de la API no se usa aquí: su rol, `tenderflow_app`, escribe en todas las tablas.
`tenderflow_mcp_app` lee las tablas del catálogo, las de OAuth, el 2FA y
la cuota, y solo escribe en OAuth, auditoría, cuota, 2FA y `ops_events`
(`ESCRITURA_SERVICIO` en `mcp_server/catalogo.py`). La RLS por organización sí le afecta.

`migrate.yml` lo crea **sin login** y le reaplica los permisos detrás de cada migración.
Activarlo es cosa del propietario:

1. Ponerle contraseña y login, con el rol admin:

   ```bash
   PASS=$(openssl rand -base64 32 | tr -d '/+=' | cut -c1-32)
   psql "$DATABASE_ADMIN_URL" -c "ALTER ROLE tenderflow_mcp_app LOGIN PASSWORD '$PASS'"
   ```

2. En Render → `tenderflow-mcp`, cambiar `DATABASE_URL` a
   `postgresql://tenderflow_mcp_app.<project-ref>:<contraseña>@<host-del-pooler>:5432/postgres?sslmode=verify-full`.
   Solo en ese servicio: la API sigue con la suya.
3. Comprobar que una tool responde, que `GET /metrics` contesta y que la conexión es la
   nueva: `SELECT usename, count(*) FROM pg_stat_activity GROUP BY 1`.

**Vuelta atrás:** la `DATABASE_URL` de `tenderflow-api` (rol
`tenderflow_app`; sin probar con el MCP). El rol puede quedarse creado.
Un `42501` en los logs del MCP es un permiso que falta en `LECTURA_SERVICIO` o
`ESCRITURA_SERVICIO`: se añade ahí y se regenera el SQL, no se concede a mano.

---

## 2. Revocar el acceso a una persona

**Con urgencia, en este orden:**

1. Quítale `is_admin` o desactiva la cuenta desde Ops › Accesos y claves, que además revoca
   sus tokens del MCP en el acto. Por SQL, o retirándola de la allowlist /
   `access_grants`, dejan de valer en ≤ 1 min (caché de 60 s). **Sin este paso puede
   volver a entrar** con el login de Google.
2. Corta las sesiones abiertas con `mcp_revocar` (access, refresh y códigos sin
   canjear).

`mcp_revocar` se lanza desde la **shell del servicio** (Render → `tenderflow-mcp`
→ *Shell*), que ya tiene el entorno de producción y el SDK:

```bash
python -m scripts.mcp_revocar --email alguien@empresa.es
# → Revocados N tokens de alguien@empresa.es   (una línea por cuenta; exit 0)
#   correo desconocido: exit 1 con «ERROR: no existe ninguna cuenta…»

# Ver qué conectores/familias tiene activos sin revocar nada:
python -m scripts.mcp_revocar --email alguien@empresa.es --listar

# Revocar un solo conector (p. ej. un token de prueba del Inspector) sin cerrar claude.ai:
python -m scripts.mcp_revocar --email alguien@empresa.es --familia <family_id>
```

- El correo se compara **sin distinguir mayúsculas** y alcanza cuentas
  desactivadas; si varias casan, se revocan todas.
- Deja `mcp.revocacion_manual` en `mcp_audit_log`. Si falta `AUDIT_HMAC_KEY` o
  `SIGNING_KEY`, o tiene menos de 32 caracteres, aborta con un `ValidationError`
  de pydantic (traza, exit 1) y no revoca nada. No lo confundas con el exit 1 del
  correo desconocido, que no trae traza.
- Desde otra máquina: `pip install -r requirements-mcp.txt`,
  `DATABASE_SSL_ROOT_CERT` si el DSN es `verify-full`, y desde la raíz del repo
  `ENV=prod APP_PROFILE=mcp DATABASE_URL=… AUDIT_HMAC_KEY=… SIGNING_KEY=…` con los
  valores de producción. **Nunca con `ENV=dev` contra esa base**: firmaría la
  auditoría con la clave de desarrollo.

**Una conexión de cliente** (paso 5) la corta su dueño en Mi perfil › Mi
cuenta, Conexiones. También deja de valer en la petición siguiente, sin caché, si la
persona sale de la organización, se desactiva su cuenta, pierde el acceso con
Google o se borra la organización; si vuelve a ser miembro, tiene que conectar y
consentir otra vez. Cambiar de rol no la corta. Quien administra la organización no
puede cortar la de otro miembro sin sacarlo de ella; el operador, sí: `--listar`
dice la organización de cada familia (`admin` si es de administración) y
`--familia` corta esa sola.

---

## 3. Rotar la contraseña del rol `tenderflow_mcp`

Re-ejecutar `setup_pg_role_mcp.sql` **no** la cambia. A mano:

```bash
PASS=$(openssl rand -base64 32 | tr -d '/+=' | cut -c1-32)
psql "$DATABASE_ADMIN_URL" -c "ALTER ROLE tenderflow_mcp PASSWORD '$PASS'"
```

Luego, **de inmediato** (entre ambos pasos el MCP no consulta datos), actualizar
`MCP_DATABASE_URL` en Render y guardar para que redespliegue; si la contraseña
lleva caracteres especiales, codificarla en la URL. Verificar con `consultar_sql`
desde un cliente y con `/healthz`. Las conexiones abiertas con la contraseña vieja
las cierra el reinicio.

---

## 4. Diagnóstico

Logs: Render → `tenderflow-mcp` → *Logs*, en JSON (`mcp_server`). El log de acceso
de uvicorn está apagado a propósito (sección 7). Las alertas `McpDown`,
`McpErrorRateHigh`, `McpPoolSaturated` y `McpSinAuditoria` están en
[observability-alerts.md](observability-alerts.md) §2.

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| El servicio no arranca: `Configuración del MCP incompleta o inválida: …` | Falta o está mal formada una variable; el mensaje dice cuáles | Corregir en Render (paso 3) |
| El servicio no arranca: «La herramienta '…' no está en HERRAMIENTAS_POR_PERFIL» | Se registró una tool sin decidir quién la alcanza | Clasificarla en `mcp_server/perfiles.py`. En el perfil `cliente` solo si lee bajo la organización del token |
| Render marca el deploy como fallido tras un health check | `/healthz` responde 421/404, o el arranque abortó por configuración | Logs del arranque. Un 421 ahí es que el validador de `Host` alcanza la ruta: es un cambio de código |
| claude.ai: «Tenderflow wasn't connected. If you didn't cancel the sign-in, ask your Tenderflow admin for access.» En los logs, `GET /oauth/google/callback` → `302` y **ningún** `POST /token` después | El login se denegó (`access_denied`) o la persona pulsó «Cancelar» (`mcp.consentimiento_denegado`). `mcp_audit_log` trae `mcp.login_denegado` con `motivo`: `fuera_de_allowlist` (allowlist **del servicio MCP** o `access_grants`), `no_admin`, `sin_usuario_activo` o `cuenta_de_otro_proveedor` (ligada a otro proveedor o a otro `sub` de Google, ADR-037) | `SELECT detail, created_at FROM mcp_audit_log WHERE action IN ('mcp.login_denegado', 'mcp.totp_fallido') ORDER BY id DESC LIMIT 5`. Para `fuera_de_allowlist`, añadir el correo a `OAUTH_ALLOWED_EMAILS` en `tenderflow-mcp` y reintentar tras el redeploy |
| La pantalla de consentimiento responde `503` o `429` | `503`: cuenta con TOTP y falta `TOTP_ENCRYPTION_KEY` (`mcp.totp_fallido`, motivo `sin_clave`). `429`: demasiados intentos de MFA (motivo `bloqueado`) o de autorización | Poner la clave, o esperar |
| El cliente da vueltas pidiendo login (**401 en bucle**) | (a) la persona ya no es admin/activa o no pasa la allowlist; (b) el token es de otro `MCP_PUBLIC_URL`/servicio; (c) `SIGNING_KEY` cambió y el `client_secret` de los clientes, derivado de ella, ya no vale en `/token`; (d) el conector se dio de alta sin `resource`: su token no vale en `/mcp` y su refresh responde `invalid_grant`, así que el cliente pide login una vez y, si no lo pide, se queda aquí | Mirar `mcp.login_denegado`. Quitar y volver a añadir el conector; si cambió `SIGNING_KEY`, todas las personas |
| `/authorize` vuelve al cliente con `error=invalid_target` | El `resource` de la petición falta o no es la URL de este servicio (`MCP_PUBLIC_URL` más `/mcp` o `/equipo/mcp`): el conector apunta a otro host, o el cliente no implementa RFC 8707 | Dar de alta el conector con la URL exacta. Un cliente que no manda `resource` no sirve |
| El cliente se queja de que el `iss` no coincide («iss mismatch») | El cliente leyó los metadatos de otro servidor, o de este por otra dirección: `iss` e `issuer` son siempre `MCP_PUBLIC_URL` (RFC 9207) | Dar de alta el conector con la URL exacta. Si el conector es de otro proveedor, no autorizarlo |
| El callback muestra «No se pudo completar el inicio de sesión: El inicio de sesión no empezó en este navegador.» (400) | Falta la cookie `mcp_login` que fija `/authorize`: el login se abrió en otro navegador o perfil, la URL la pasó otra persona, o el navegador bloquea cookies. En los logs, `mcp_oauth_callback_sin_ligadura` | Conectar desde el mismo navegador donde se pulsa «Conectar», sin copiar la URL de Google |
| `redirect_uri_mismatch` en Google | El paso 2 no coincide al carácter con `MCP_GOOGLE_REDIRECT_URI` | Corregir en Google Cloud o en la variable |
| El registro del cliente falla (`invalid_redirect_uri` en `/register`) | Un cliente con callback propio (ChatGPT) | Añadirlo a `MCP_REDIRECT_URIS_EXTRA` (paso 4) |
| `/register` responde `invalid_client_metadata` «Demasiados registros…» o «Registro desmedido…»; `/authorize` vuelve con `error=temporarily_unavailable` | Topes del registro abierto: 30 registros/h y 600 autorizaciones/h **globales**, 60/h por cliente y, por IP, 10 registros/h y 30 autorizaciones/h (claves `mcp:oauth:registro:ip:<ip>` y `mcp:oauth:autorizar:ip:<ip>`). Leer un documento CIMD tiene su cupo aparte, igual al de registro (`mcp:oauth:cimd`); campos de más de 500 caracteres o registro de más de 8 KB | Si es un abuso, esperar la hora o vaciar las claves `mcp:oauth:*` de `rate_limits`/Redis ([rate-limit-reset.md](rate-limit-reset.md)); si es un cliente legítimo con metadatos enormes, es un cambio en `mcp_server/auth/proveedor.py`. Si todos parecen la misma IP, ver sección 7 |
| Un conector que funcionaba da `invalid_client` / «Client ID … not found» | El cliente se purgó (más de 30 días sin tokens) o uno de sus `redirect_uris` ya no está en `MCP_REDIRECT_URIS_EXTRA`. Si el `client_id` es una URL, su host salió de `MCP_CIMD_HOSTS` o su documento no se pudo leer (`mcp_cimd_documento_rechazado` en los logs, con el motivo) | Quitar y volver a añadir el conector |
| **421 Misdirected Request** en `/mcp` | El `Host` no coincide con `MCP_PUBLIC_URL`: lleva `:443` explícito, o se llama por otro dominio | `MCP_PUBLIC_URL=https://host` sin puerto ni barra final; el mismo host en el conector |
| **403** con `Origin` en `/mcp` | Petición de navegador desde un origen que no es el propio servicio, claude.ai/claude.com, chatgpt.com o localhost | Si es un cliente legítimo nuevo, cambio de código en `mcp_server/servidor.py::_ORIGENES_CLIENTES` |
| `consultar_sql`: «La función X no está permitida en el MCP» | Función vetada: cerrojos `pg_advisory_*`, `pg_notify`, `set_config`, señales a otros procesos, las que escriben WAL (`pg_logical_*`, `txid_current`, ranuras de replicación) y las que ejecutan SQL en texto (ADR-036) | Reescribir la consulta. Si el LLM la escribió sin que nadie se lo pidiera, mirar si venía de un pliego (inyección de instrucciones) |
| `consultar_sql` devuelve **`42501`** inesperado | La tabla es de clientes y se lee con `consultar_sql_clientes`, es oculta a propósito (`api_keys`, `sessions`, `users.password_hash`…), o es nueva y falta clasificarla | Si es nueva: clasificar en `mcp_server/catalogo.py`, `python scripts/gen_mcp_grants.py` y mergear; la entrega reaplica el SQL (paso 1.3) |
| **`57014`** (timeout) | Consulta > `statement_timeout = 15s` del rol | Acotar por fecha o agregar antes; el límite no se sube desde el cliente |
| Una tool de dominio responde «La consulta tardó más de 15 s y se cortó» | El mismo techo en el pool de la app (`TECHO_SENTENCIA_MS` en `mcp_server/envoltura.py`): tiene 2 conexiones y dos llamadas lentas lo agotarían | Acotar con filtros o con el `id_externo`; si se repite, es un índice o un cambio en su repositorio |
| `25006` (read-only) | Se intentó escribir; está bloqueado a propósito | — |
| Error de conexión / agotado el pool (`couldn't get a connection`) | El pool llega a 3 conexiones por instancia y el rol tiene `CONNECTION LIMIT 8`, para que quepan las dos instancias de un deploy. `too many connections for role` en el log: algo más está usando el rol, o el pooler tarda en soltar las de una instancia que ya cerró | Esperar; si es continuo, mirar `pg_stat_activity` por `usename = 'tenderflow_mcp'` |
| Llamadas con error de cuota | Ventanas deslizantes, no días naturales. Por usuario: 60/min y, en 24 h, 1 000 con cada asistente conectado (`client_id`) y 3 000 entre todos. En `/equipo/mcp`: 30/min y 300 en 24 h por persona y organización, y 1 000 en 24 h por organización | El mensaje dice qué cupo se llenó y cuándo cabe la siguiente consulta. Las cuotas están en `mcp_server/envoltura.py::_cuotas` |
| `/equipo/mcp` responde 404 | `MCP_CLIENTES_ENABLED` no está en el servicio MCP | Paso 5 |
| Un cliente recibe 401 en `/equipo/mcp` con el token recién emitido | Ya no es miembro activo de esa organización, su cuenta está desactivada o perdió el acceso con Google; o usa un token de `/mcp`, que no es intercambiable | Mirar su membresía; `mcp.login_denegado` trae `clientes_apagado`, `sin_organizacion` u `organizacion_ajena` si falló al conectar |
| Una tool responde «Error interno» y `mcp_audit_log` trae `error = "interno: SalidaFueraDeEsquema"` | Lo que devolvió no casa con su `outputSchema` (el `TypedDict` `Salida*` de `mcp_server/tools/`); el log `mcp_tool_error_interno` lista los campos | Ajustar el `TypedDict` a la forma real; lo cubre `tests/test_mcp_servidor_integration.py` |
| Todas las tools de administración responden «**No se pudo registrar esta consulta en la auditoría**» (alerta `McpSinAuditoria`) | La fila de `mcp_audit_log` no se pudo escribir: `AUDIT_HMAC_KEY` ausente o distinta, la cadena del MCP está rota o falta la migración `v232`. El log `mcp_auditoria_no_escrita` lleva la traza | Poner la clave de la API; si es la cadena, `scripts/verify_audit_chain.py --cadena mcp` y [playbook §8](incident-playbooks.md#8-cadena-de-auditoría-rota). Uno suelto es una espera de más de 2 s al candado: reintentar |

---

## 5. Auditoría

Cada llamada a una tool y cada evento de OAuth escribe en `mcp_audit_log`, que tiene
su propia cadena firmada (migración `v232`): una consulta del MCP no espera a un inicio
de sesión de la API, ni al revés. Las filas anteriores siguen en `audit_log`
(`action LIKE 'mcp.%'`) hasta que las purgue la retención.

**En administración, sin rastro no hay respuesta**: si la fila no se puede escribir, la
tool devuelve un error en vez del resultado. En el perfil de cliente se entrega y queda
en el log. `created_at` es texto ISO; `detail` es JSON en texto, y
en las llamadas lleva `args`, `n_filas`, `duracion_ms` y `error`. `args.sql` y
`args.motivo` van enteros; si los demás argumentos no caben (`MAX_CHARS_DETALLE` en
`mcp_server/envoltura.py`), quedan recortados en `args.otros`. Acciones:
`mcp.<tool>` (por llamada), `mcp.login_ok`, `mcp.login_denegado`,
`mcp.consentimiento_denegado`, `mcp.totp_fallido`, `mcp.token_emitido`,
`mcp.token_rotado`, `mcp.token_revocado`, `mcp.refresh_reutilizado`,
`mcp.codigo_reutilizado`, `mcp.revocacion_manual`. Las llamadas cortadas por el
rate limit se auditan una vez por usuario, ventana (`min`/`dia`) y minuto.

Estas consultas se lanzan con el rol de la app, con el admin o con
`consultar_sql_clientes` (`consultar_sql` responde `42501`):

```sql
-- Qué se ha preguntado, por quién y cuándo (últimas 50)
SELECT a.created_at, u.email, a.action,
       a.detail::json->'args'->>'sql' AS sql,
       a.detail::json->>'n_filas'     AS n_filas,
       a.detail::json->>'duracion_ms' AS ms,
       a.detail::json->>'error'       AS error
FROM mcp_audit_log a
LEFT JOIN users u ON u.id = a.user_id
ORDER BY a.id DESC
LIMIT 50;

-- Actividad por persona y por tool en los últimos 7 días
SELECT u.email, a.action, count(*) AS llamadas
FROM mcp_audit_log a LEFT JOIN users u ON u.id = a.user_id
WHERE a.created_at >= to_char(now() - interval '7 days', 'YYYY-MM-DD')
GROUP BY 1, 2 ORDER BY 3 DESC;

-- Logins denegados y reutilización de tokens (señales de alarma)
SELECT a.created_at, a.action, a.detail
FROM mcp_audit_log a
WHERE a.action IN ('mcp.login_denegado', 'mcp.refresh_reutilizado', 'mcp.codigo_reutilizado')
ORDER BY a.id DESC LIMIT 50;

-- Errores de consultar_sql por SQLSTATE en 30 días
SELECT COALESCE(substring(a.detail::json->>'error' FROM 'SQLSTATE ([0-9A-Z]{5})'),
                'sin SQLSTATE') AS sqlstate,
       count(*) AS n,
       min(left(a.detail::json->>'error', 160)) AS ejemplo
FROM mcp_audit_log a
WHERE a.action IN ('mcp.consultar_sql', 'mcp.consultar_sql_clientes') AND a.detail::json->>'error' IS NOT NULL
  AND a.created_at >= to_char(now() - interval '30 days', 'YYYY-MM-DD')
GROUP BY 1 ORDER BY 2 DESC;
```

**Clientes.** Sus filas llevan en `detail` `perfil = "cliente"`, `organization_id` y
`client_id`, y del texto libre que escribieron solo la longitud. Conectar y
desconectar deja además, en `audit_log`, `org.mcp_client_connected` y
`org.mcp_client_disconnected` con `resource = org:<id>`, que es lo que ve la organización en Equipo › Actividad.

```sql
-- Uso por organización y persona en 7 días. Señales: una cuota agotada a diario,
-- o `mcp.tool_desconocida` pidiendo herramientas de administración (suele ser un
-- texto malicioso de un pliego que el asistente intentó obedecer).
SELECT a.detail::json->>'organization_id' AS org, a.user_id, a.action, count(*) AS n,
       count(*) FILTER (WHERE a.detail::json->>'error' IS NOT NULL) AS errores
FROM mcp_audit_log a
WHERE a.detail::json->>'perfil' = 'cliente'
  AND a.created_at >= to_char(now() - interval '7 days', 'YYYY-MM-DD')
GROUP BY 1, 2, 3 ORDER BY n DESC;
```

**La auditoría es visible para el MCP**, por decisión de ADR-036: cualquier admin puede
leer con `consultar_sql_clientes` el SQL que ejecutaron los demás y los correos de los
logins denegados. Está aceptado para un equipo de tres admins; si crece, hay que ocultar
`mcp_audit_log` y `audit_log` en `mcp_server/catalogo.py` y regenerar los grants.

---

## 6. Primera prueba manual (checklist)

Se hace tras un alta nueva (pasos 1–3). Marcado, lo ya comprobado en producción;
lo que está sin marcar sigue pendiente:

- [x] `curl https://<host>/healthz` → 200 con `"ok":true`, y el health check de
      Render lo da por bueno.
- [x] `curl -i https://<host>/mcp` → 401 con `WWW-Authenticate` que apunta a
      `/.well-known/oauth-protected-resource`.
- [ ] **MCP Inspector** contra la URL desplegada:
      `npx @modelcontextprotocol/inspector` → transporte *Streamable HTTP* →
      `https://<host>/mcp` → *OAuth*.
- [x] **Conector real de claude.ai con un admin**: `/register` → `/authorize` →
      Google → `/oauth/google/callback` → `/token` → conectado.
- [ ] Con un usuario **no admin** el login termina en error y deja
      `mcp.login_denegado` con motivo `no_admin`.
- [x] `tools/list` devuelve las seis: `describir_esquema`, `describir_tabla`,
      `consultar_sql`, `buscar_licitaciones`, `buscar_en_pliegos`,
      `ficha_licitacion`.
- [ ] Desde que hay una séptima, `consultar_sql_clientes`: el conector la lista, y
      `SELECT count(*) FROM users` da `42501` por `consultar_sql` y un número por ella.
      No marcar «permitir siempre» en esa: el permiso por llamada es su función.
- [ ] Desde el 2027-01-02 lista también `similares`, `ficha_empresa`, `ficha_organo` y
      `vencimientos_mercado`, y las respuestas de mercado traen `datos_hasta`. Mirar en
      «Medir el uso» el P95 de `buscar_licitaciones` antes y después: el criterio cambió.
- [x] Un `consultar_sql` real devuelve filas y corre como `tenderflow_mcp` con
      `transaction_read_only = on`; uno muy lento corta a los 15 s con `57014`.
- [ ] Su fila `mcp.consultar_sql` aparece en `mcp_audit_log` con el SQL.
- [ ] Un `consultar_sql` contra `api_keys` devuelve el error `42501` con su
      pista, sin tumbar el servidor.
- [x] Esquemas a los que llega el rol:
      `SELECT nspname FROM pg_namespace WHERE has_schema_privilege('tenderflow_mcp', oid, 'USAGE')`
      da `pg_catalog`, `information_schema`, `public` y, en Supabase, también `net`
      (`pg_net` está abierto a `PUBLIC`; lo frenan el modo de solo lectura y el veto
      a `net` y `http*`). Si sale otro, revisar sus funciones contra la lista de
      vetadas de `db/consulta_libre.py` antes de abrir el servicio.
- [ ] **CIMD** (solo si se pone `MCP_CIMD_HOSTS=claude.ai`): los metadatos traen
      `client_id_metadata_document_supported: true`, y un conector añadido de nuevo
      deja en `mcp_oauth_clients` un `client_id` que es una URL de claude.ai. Si
      falla, vaciar la variable devuelve a los clientes al DCR.
- [ ] Probar `mcp_revocar.py` con la cuenta de prueba: el siguiente refresh del
      cliente falla y vuelve a pedir login.

### Pasar la evaluación

Tras cambiar el glosario, la descripción de una tool o lo que devuelve. Son dos, las
dos a mano: informan, no bloquean, y cuestan llamadas al modelo.

**Las herramientas de cliente**, sobre una organización inventada en el Postgres de
pruebas. No hace falta token ni despliegue:

```bash
make eval-mcp-cliente                            # el modelo del producto
make eval-mcp-cliente MODELO=claude-haiku-5-5    # u otro de Claude u OpenAI
```

Un cliente conecta Claude o ChatGPT, no el modelo del producto: antes de abrirlo, se
pasa con uno de cada. Piden `ANTHROPIC_API_KEY` (y `pip install "anthropic<2"`) u
`OPENAI_API_KEY`, y se pagan. CI comprueba sin modelo que las respuestas siguen saliendo
de las herramientas (`tests/eval/test_eval_mcp_cliente.py`).

**Las de administración** (`mcp_server/evaluacion.xml`): diez preguntas con respuesta
verificada sobre datos de producción, que se comparan con la pasada anterior.

1. Sacar un access token (vale una hora) con el MCP Inspector, como en la lista de
   arriba, con un admin: aparece en el panel de autenticación.
2. Con `MCP_TOKEN` y `NVIDIA_API_KEY` en el entorno, desde la raíz del repo:

   ```bash
   make eval-mcp ARGS="--salida antes.json"
   ```

   Tras desplegar el cambio, con `--contra antes.json`: sale con 1 si falla una
   pregunta que antes acertaba. Usa el modelo del producto (NVIDIA NIM), o el de
   `--model`, y no le da
   `consultar_sql_clientes`: al proveedor solo le llegan datos de mercado. El modelo
   no contesta siempre igual: una pregunta que cambia se repite antes de tocar nada.

3. Una pregunta que falla se arregla en el glosario o en la descripción de la
   tool, nunca en la pregunta. Para cerrar el token antes de su hora,
   `mcp_revocar --familia`; sin esa opción cierra también los conectores de la
   persona.

### Medir el uso antes de cambiar el glosario o una tool

Llamadas, errores y P95 por tool (las filas OAuth no llevan `duracion_ms` y quedan
fuera):

```sql
SELECT action,
       count(*) AS llamadas,
       count(*) FILTER (WHERE detail::jsonb->>'error' IS NOT NULL) AS errores,
       percentile_disc(0.95) WITHIN GROUP (ORDER BY (detail::jsonb->>'duracion_ms')::int) AS p95_ms
FROM mcp_audit_log
WHERE detail::jsonb ? 'duracion_ms'
GROUP BY action
ORDER BY llamadas DESC
```

Los errores por SQLSTATE salen de la consulta de la sección 5: `57014` = cortada a
los 15 s, `42P01`/`42703` = tabla o columna mal nombrada, `22007`/`22008` = fecha en
texto mal convertida. Un SQLSTATE que se repite señala la sección del glosario que
falta o no se entiende; una tool sin llamadas, una descripción que el modelo no
reconoce.

---

## 7. Seguimientos conocidos

- **Pendiente: ver en producción que `CF-Connecting-IP` llega al MCP.** De ella
  salen los topes por IP de la sección 4. Si no llega se usa el último salto de
  `X-Forwarded-For`, que tras Render es el borde de Cloudflare: todos contarían
  como una misma IP. Se mira en el log de Render, porque `audit_log` no la guarda.
- **Purga de las tablas OAuth** (`db.mcp_oauth.purgar`), al arrancar y cada hora
  (log `mcp_oauth_purga`): peticiones y códigos caducados hace más de un día, access
  y refresh revocados o caducados hace más de 30, y clientes registrados hace más de
  30 días sin ningún token. Un refresh rotado hace más de 30 días se rechaza como
  desconocido, sin revocar la familia.
- **Celdas enormes de `consultar_sql`**: llegan recortadas desde Postgres
  (`db.consulta_libre.envolver_con_recorte`) con la marca `…[+N]`, sea cual sea su tipo.
  Solo pasan tal cual los de tamaño fijo (`OIDS_TAMANO_FIJO`: enteros, `float`, fechas,
  `uuid`…); un `json`/`jsonb` o un array, si no pasa de 100 000 caracteres; los `bytea`
  no se transfieren. El plan de `solo_plan` se lee línea a línea y cada una se recorta.
- **El `client_secret` del DCR no se guarda**: es
  `HMAC-SHA256(SIGNING_KEY, client_id)`. Por eso rotar `SIGNING_KEY` obliga a volver
  a añadir todos los conectores.
- **Log de acceso de uvicorn apagado** (`access_log=False`): llevaría el `code` y el
  `state` del callback de OAuth. Las llamadas a tools están en el log `mcp_tool` y en
  `mcp_audit_log`.
