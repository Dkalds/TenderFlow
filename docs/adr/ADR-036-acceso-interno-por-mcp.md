---
id: ADR-036
title: "Acceso interno por MCP con rol de solo lectura: un servicio aparte, OAuth propio y el SQL lo limita Postgres"
status: accepted
date: 2026-10-15
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-016-destino-persistencia-supabase]]"
  - "[[ADR-022-frontera-de-persistencia]]"
  - "[[ADR-025-construccion-de-sql-y-pools]]"
  - "[[ADR-030-identidad-user-id-y-oidc]]"
  - "[[ADR-034-rls-por-tenant]]"
tags: [adr]
---

# ADR-036 — Acceso interno por MCP con rol de solo lectura: un servicio aparte, OAuth propio y el SQL lo limita Postgres

- **Estado:** aceptado
- **Fecha:** 2026-10-15
- **Relacionado:** [ADR-016](ADR-016-destino-persistencia-supabase.md)
  (Supabase y sus pools), [ADR-022](ADR-022-frontera-de-persistencia.md) (todo
  el SQL vive en `db/`), [ADR-025](ADR-025-construccion-de-sql-y-pools.md)
  (pools y construcción del SQL), [ADR-030](ADR-030-identidad-user-id-y-oidc.md)
  (identidad por `user_id`), [ADR-034](ADR-034-rls-por-tenant.md) (RLS por
  tenant, que este acceso atraviesa a propósito).
- **Revisión (2026-12-30):** dos roles de lectura en vez de uno, auditoría en cadena
  propia y rol propio para el servicio. Cambia los puntos 3 y 4 y dos consecuencias;
  ver el final del documento.
- **Revisión (2026-12-30):** el límite del rol sube de 5 a 8 conexiones y el pool baja
  de 5 a 3. Con 5 y 5, la instancia nueva de un deploy no podía conectar hasta que se
  cerraba la vieja, y `consultar_sql` fallaba unos minutos.
- **Revisión (2026-12-30):** tres textos dejan de ser legibles, aunque no sean
  credenciales ni secretos, porque la pantalla promete que son privados. La nota personal
  de un favorito (`watchlist_items.nota`): «Solo la ves tú». El motivo de un descarte del
  Radar (`radar_dismissals.motivo`): «Motivo (privado)»; el de equipo comparte columna y
  se oculta también. El nombre de un fichero adjunto (`pursuit_attachments.filename`):
  «solo los ve tu organización», y el de un currículo identifica a una persona; con él se
  oculta `index_error`, que cita los ficheros de dentro de un ZIP. El resto de cada fila
  sigue visible.
- **Revisión (2026-12-26, aprobada el 2027-01-01):** un segundo perfil para
  clientes, atado a una organización y apagado por defecto. Ver el final del
  documento y [su RFC](../rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md).
- **Revisión (2027-01-02):** cuatro herramientas de mercado más en los dos perfiles, la
  búsqueda con el criterio de la web, el cupo diario por asistente y hasta cuándo llegan
  los datos. Cambia el punto 4; ver el final del documento.
- **Diseño completo:** [`docs/superpowers/specs/2026-10-15-mcp-interno-design.md`](../superpowers/specs/2026-10-15-mcp-interno-design.md).
  Operación: [`docs/runbooks/mcp-interno.md`](../runbooks/mcp-interno.md).

---

## Contexto

El equipo interno (tres personas, todas con `users.is_admin = 1`) quiere
hacerle preguntas en lenguaje natural a la base de datos de TenderFlow desde
Claude u otro LLM, **de forma remota y desde varios dispositivos** —web,
escritorio y móvil—, no solo desde un checkout local con credenciales. Las
preguntas son analíticas y abiertas («¿qué empresas ganaron más importe en
Andalucía en 2025?»), y cruzan mercado **y** datos de clientes, de varias
organizaciones.

Lo que hay hoy no sirve para eso:

- La API REST (`api/`) está pensada para el frontend: rutas cerradas, una
  organización por petición (ADR-034), autenticación por sesión o API key. No
  hay una ruta para «cualquier consulta agregada».
- Una conexión local a Supabase obliga a repartir el DSN con permisos de
  escritura y solo funciona en el ordenador que lo tiene.

El protocolo MCP (Model Context Protocol) es lo que los clientes de LLM
entienden para conectarse a una herramienta remota, con OAuth 2.1 para la
identidad. claude.ai lo admite como «conector personalizado», que la persona
añade una vez y le aparece en todos sus dispositivos.

## Decisión

Se añade el paquete `mcp_server/` y un servicio Render, `tenderflow-mcp`, que lo
ejecuta con `python -m mcp_server`. Resumen de las secciones 2–4 del diseño:

1. **Un proceso aparte, capa más alta.** `mcp_server` va después de `api` en
   `scripts/check_layers.py::CAPAS`, con las aristas prohibidas
   `("mcp_server", "api")` y `("mcp_server", "scraper")`: lo que ambos necesiten
   baja a `services/` o `shared/`. No toca `api/` ni la superficie congelada
   (`scripts/check_api_surface.py` no cambia). Transporte Streamable HTTP sin
   estado, respuestas JSON, endpoint `/mcp`; SDK oficial `mcp==2.3.0`, con su
   propio lockfile (`requirements-mcp.in`) para que no entre en la imagen de la
   API. La imagen es la misma (`docker/Dockerfile.api` con
   `REQUIREMENTS_FILE=requirements-mcp.txt`).

2. **El servidor es su propio Authorization Server y delega la identidad en
   Google.** Registro dinámico de clientes (DCR) con una allowlist cerrada de
   `redirect_uris` (callbacks de Claude, loopback para pruebas y las URIs
   exactas de `MCP_REDIRECT_URIS_EXTRA`); PKCE S256; `/authorize` guarda la
   petición y manda a Google con un `state` de un solo uso; el callback exige
   `is_admin = 1`, sin `deactivated_at` y la misma regla de allowlist que el
   login web (`services.access_grants.acceso_oauth_permitido`). Tokens **opacos y
   propios**: código de 60 s de un solo uso, access token de 1 h, refresh de 30
   días con rotación y revocación de la familia si se reutiliza. En la base solo
   se guarda `sha256(token)` (`mcp_oauth_clients`, `mcp_oauth_tokens`, SQL en
   `db/mcp_oauth.py`). Cada petición vuelve a comprobar `is_admin` y
   `deactivated_at` (caché de 60 s): retirar el permiso corta el acceso sin
   esperar a que caduque el token.

3. **La barrera de lectura la pone Postgres, no el código.** Un rol dedicado,
   `tenderflow_mcp` (`NOCREATEDB … NOBYPASSRLS CONNECTION LIMIT 8`; nace
   `NOSUPERUSER` y el script lo comprueba, porque desde Postgres 16 tocar ese
   atributo exige ser superusuario y el `postgres` de Supabase no lo es,
   `default_transaction_read_only = on`, `statement_timeout = 15s`,
   `idle_in_transaction_session_timeout = 30s`), con `SELECT` solo sobre lo que
   el catálogo `mcp_server/catalogo.py` marca como visible y una política
   `tenderflow_mcp_read … USING (true)` por tabla (ve todas las organizaciones,
   como se decidió; las tablas con credenciales quedan sin grant). El SQL de
   los grants se **genera** (`scripts/gen_mcp_grants.py` →
   `scripts/setup_pg_role_mcp.sql`) y un ratchet falla si aparece una tabla sin
   clasificar: por defecto, una tabla nueva no se expone. `db/consulta_libre.py`
   envuelve la consulta, la lee por lotes con un cursor de servidor, veta unas
   pocas funciones (ver Consecuencias) y da errores útiles, pero **aunque
   fallara, el rol no puede escribir ni leer lo oculto**. Esta garantía cubre
   `consultar_sql` y las tools de esquema, que son las que corren con el rol
   (ver el párrafo tras la lista).

4. **Seis tools de lectura** (`describir_esquema`, `describir_tabla`,
   `consultar_sql`, `buscar_licitaciones`, `buscar_en_pliegos`,
   `ficha_licitacion`), con 500 filas, 100 000 caracteres de respuesta y 20 000
   de SQL como techos, un rate limit de 60 llamadas por minuto y 1 000 al día
   por usuario, y **cada llamada auditada** (`audit_log`, `action = "mcp.<tool>"`,
   con el SQL completo; ver abajo quién puede leerla) por un único helper
   (`mcp_server.auth.proveedor.auditar_oauth`).

**Dos roles, dos garantías.** `consultar_sql`, `describir_esquema` y
`describir_tabla` corren con `MCP_DATABASE_URL` (rol `tenderflow_mcp`): para
ellas vale el criterio 3 del diseño, «la garantía la da Postgres». El MCP
conserva además `DATABASE_URL` (rol de la app) para las tablas OAuth, la lectura
de `users` y la escritura en `audit_log`, **y para las tres tools de dominio**:
`buscar_licitaciones`, `buscar_en_pliegos` y `ficha_licitacion` leen datos de
negocio con los servicios y repositorios de la aplicación
(`services.licitaciones.search_advanced`, `services.rag.fragmentos`,
`services.expediente`), es decir, con el rol de la app. Ahí lo que impide
escribir o leer secretos no es el rol sino que el SQL es **fijo**, del
repositorio: el LLM solo aporta valores de parámetros enlazados y validados por
los modelos de entrada, nunca texto SQL, y las columnas que salen las elige el
código.

## Alternativas descartadas

- **Solo tools curadas, sin SQL libre.** Más seguro por construcción, pero cada
  pregunta nueva exige una tool nueva y el equipo quería preguntar sin
  intermediarios. Con el rol de solo lectura el SQL libre no añade capacidad de
  escritura ni de lectura de secretos, que es lo que se quería evitar. Las tools
  de dominio (`buscar_licitaciones`, `ficha_licitacion`…) se conservan para lo
  que ya existe y se pide a menudo.
- **Un servidor MCP de terceros contra la base de datos** (un MCP genérico de
  Postgres/Supabase). Habría que darle el DSN y quedaría fuera del catálogo de
  visibilidad, del rate limit y de la auditoría propios; los de terceros
  tampoco resuelven la autenticación del equipo (suelen ir por stdio, en local).
- **Montarlo dentro de `tenderflow-api`.** Una ruta `/mcp` en la API compartiría
  proceso, event loop (ADR-035) y credenciales con lo que sirve a los clientes,
  y metería el SDK y su OAuth en la imagen de la API. Un servicio aparte cuesta
  un `starter` de Render, pero separa superficie pública, rol de BD y ritmo de
  despliegue.

## Consecuencias

**Riesgo aceptado: los datos de clientes viajan al proveedor del LLM.** Una
consulta que devuelve filas de clientes envía esas filas al proveedor del
cliente MCP que use cada persona (Anthropic en claude.ai, OpenAI en ChatGPT). Se
decidió con los ojos abiertos («mercado y datos de clientes»): el acceso es solo
de administradores, queda auditado con autor y SQL, y las credenciales y los
secretos no son legibles ni por el rol. Si algún día el ámbito crece más allá de
estas tres personas, esta decisión se revisa antes.

- **`audit_log` es legible por el propio MCP.** Siguiendo «todo visible salvo
  credenciales y secretos», el catálogo marca `audit_log` como visible (la tabla
  entera, incluidas `user_key` y los hashes de la cadena, revisados como no
  secretos). Cualquier admin puede, con
  `consultar_sql`, leer el historial de auditoría de los demás: el SQL que han
  ejecutado por el MCP, los correos de logins denegados y las acciones del resto
  de la aplicación. Se acepta para este equipo; si el ámbito crece, se oculta la
  tabla (una línea en el catálogo y regenerar los grants).
- **Un segundo camino de lectura a la base de datos**, fuera de `api/` y de
  `db/repositories/`, con su propio rol, su propio pool (máximo 3) y sus propias
  garantías. El perímetro de seguridad pasa a ser el catálogo y el SQL generado:
  hay que mantenerlos al día cuando se crean tablas (lo vigila el ratchet).
- **Un servicio más que operar**: variables propias (`MCP_*`), un redirect URI
  más en Google, un deploy hook más en `deploy.yml`, y un runbook. Una caída del
  MCP no afecta a la API, ni al revés: comparten la base de datos, no el
  proceso.
- **Funciones vetadas en `consultar_sql`: denylist, riesgo residual
  aceptado.** Algunas funciones de `pg_catalog` que `PUBLIC` puede ejecutar
  tocan estado compartido con la aplicación, y en Supabase un rol no
  superusuario no puede retirarles `EXECUTE` sin afectar a otros roles y a los
  internals de la plataforma. Los cerrojos de aviso son comunes a todos los
  roles: `SELECT pg_advisory_lock(hashtext('tenderflow.audit_log.chain.v1'))`
  bloquearía cada `log_action` de la API (y sus filas se perderían por
  timeout); igual con los cerrojos de `tecnologia_pliego` o de las familias
  OAuth. `pg_notify` y las señales (`pg_cancel_backend`,
  `pg_terminate_backend`) llegan a otros procesos; `pg_logical_emit_message`
  **escribe WAL aun en una transacción de solo lectura** (gigabytes en los 15 s
  de una consulta llenarían el disco y Supabase pasaría la base a solo
  lectura), y `pg_current_xact_id`/`txid_current` asignan un xid cuyo commit
  también escribe; las ranuras de replicación retendrían WAL (hoy las frena
  `NOREPLICATION`). `query_to_xml`, `cursor_to_xml`, `ts_stat`, `ts_rewrite` o
  `dblink` ejecutan SQL escrito en texto, que esquivaría el veto.
  `db/consulta_libre.py` rechaza antes de ejecutar cualquier identificador en
  posición de código con esos nombres (`pg_advisory_*`, `pg_try_advisory_*`,
  `pg_logical_*`, `pg_create_*`, `pg_copy_*`, `pg_replication_*`, `dblink*`,
  `set_config`…), con un
  recorrido léxico que sigue el de Postgres 16 (`scan.l`: `E'…'`, continuación
  de literales, comentarios, cadenas entre dólares; `U&"…"` se rechaza) y que
  los tests contrastan con Postgres real. Es **defensa en profundidad, no
  frontera**: el rol sigue siendo el límite principal (no escribe ni lee lo
  oculto). La lista sale de revisar las funciones de `pg_catalog` que `PUBLIC`
  puede ejecutar en PG16 (2026-10-15, informe de la revisión final); una
  función dañina que falte, una de una extensión instalada después o un cambio
  léxico de una versión futura de Postgres quedaría abierta. No daría lectura de
  lo oculto ni escritura de datos (lo impiden los grants y la solo lectura),
  pero sí podría afectar al servidor compartido: bloquear o señalar a otros
  procesos, o consumir recursos como WAL o disco. Por eso cada extensión nueva
  obliga a repasar la lista. El motor del
  riesgo es la **inyección de instrucciones**: el LLM lee el texto de los
  pliegos (`buscar_en_pliegos`, `documentos.texto`), escrito por terceros, y un
  pliego hostil podría pedirle que ejecute una de esas llamadas.
- **El DCR y `/authorize` no piden autenticación y escriben en la base**:
  topes por campo (registro ≤ 8 KB, petición pendiente ≤ 4 KB), rate limit
  **global** (30 registros/h, 600 autorizaciones/h y 60/h por cliente; no por
  IP, porque la IP de confianza la resuelve `api.middleware`, fuera del alcance
  de las capas del MCP) y una purga horaria (`db.mcp_oauth.purgar`) de lo
  caducado, lo revocado y los clientes huérfanos.
- **La auditoría escribe en la misma cadena firmada que la API**
  (`AUDIT_HMAC_KEY` compartida): el MCP se niega a arrancar en prod sin ella.
- **Deuda conocida**, anotada en el runbook y en el backlog: el
  `client_secret` del DCR queda legible en `mcp_oauth_clients.datos` (oculto
  para el rol MCP); los logs de acceso de uvicorn son texto plano e incluyen la
  query string del callback de OAuth; una única celda enorme del resultado de
  `consultar_sql` se carga entera en memoria antes de recortarse.
  *Actualización 2026-10-29:* el `client_secret` ya no se guarda (se deriva de
  `SIGNING_KEY` y el `client_id`), el log de acceso de uvicorn está apagado y
  las celdas `text`/`varchar`/`xml` se recortan en Postgres; quedan los
  `json`/`jsonb` y los arrays enormes (runbook `mcp-interno.md` §7). Después,
  ese mismo día, también los `json`/`jsonb` y los arrays de tipos nativos.
  *Actualización 2026-11-02 (auditoría de seguridad):* los tipos sin tope que
  no son texto (`bit`, `varbit`, `tsvector`, `tsquery`, `jsonpath`, `record`)
  también se recortan en Postgres y los `bytea` ni se transfieren; el DCR y
  `/authorize` tienen además cuota **por IP** (10 registros/h y 30
  autorizaciones/h; el middleware del propio MCP lee la IP del último salto
  global de `X-Forwarded-For`, así que ya no depende de `api.middleware`); el
  login rechaza las cuentas con TOTP confirmado y las ligadas a otro proveedor
  o a otro `sub` de Google, y el callback de Google exige la cookie `mcp_login`
  (HMAC del nonce, `Path` del callback, `SameSite=Lax`) que `/authorize` fijó en
  el navegador que inició el flujo — sin pantalla de consentimiento por cliente,
  que sigue pendiente; las tools que pueden devolver texto de terceros
  declaran `open_world_hint` y marcan su salida con `contenido_no_confiable:
  true`; y `consultar_sql` impone el techo de 15 s si el rol llega sin
  `statement_timeout`.
  *Actualización 2026-11-29:* el callback de Google muestra una pantalla
  intermedia de consentimiento (`POST /oauth/consentimiento`, ligada con la
  cookie `mcp_consent` y CSP estricta) con el cliente y su `redirect_uri`, y
  cuando la cuenta tiene TOTP confirmado pide el código 2FA (o un código de
  recuperación, con el mismo lockout MFA de `db/rate_limits.py`) en el mismo
  formulario — las cuentas con TOTP ya pueden conectar el MCP si
  `TOTP_ENCRYPTION_KEY` está configurada (y fallan cerrado si falta). El
  servidor activa Sentry (`service="tenderflow-mcp"`), expone `/metrics`
  (protegido con API key `metrics:read` vía `services.auth`, raspado por
  Prometheus con alertas `McpDown`, `McpErrorRateHigh` y `McpPoolSaturated`) y
  `/readyz` (sonda con caché de 5 s sobre el pool `tenderflow_mcp`), publica
  `glosario.md` como MCP Resource (`tenderflow://glosario`) y cuatro MCP
  Prompts analíticos (`mcp_server/prompts.py`), y amplía `buscar_en_pliegos`
  (FTS directo sobre `documento_chunks.search_vector`) y `buscar_licitaciones`
  (toda `licitaciones`, `ml_tecnologias`, sin duplicados confirmados ni `AGR`
  por defecto, FTS con fallback léxico). `db/consulta_libre.py` reduce los
  viajes a Postgres (caché de `statement_timeout` por conexión, `BEGIN READ
  ONLY`, `RESET ALL` + precisión en 1 viaje e introspección de
  `describir_tabla` en 1 conexión), añade pistas para `42883`/`22007`/`22008`/`22P02`,
  y `lecturas_agrupadas` hereda `techo_de_sentencia` para agrupar en una sola
  conexión las lecturas de `ficha_licitacion`.
  *Actualización 2026-11-30:* revocación inmediata de tokens MCP al desactivar,
  anonimizar o degradar admin en `api/routes/admin_users.py` y en `DELETE /me`;
  `tenderflow-mcp:8080` admitido en `allowed_hosts` para el scrape interno de
  Prometheus; rate limit por IP + comprobación de `Origin`/`Sec-Fetch-Site`/
  `Content-Type` en las rutas HTML de OAuth y middleware `_SeguridadHttp`
  (cabeceras OWASP + límite de 256 KiB en `POST /mcp`); `describir_tabla`
  expone índices (filtrando columnas excluidas), acepta `incluir_ejemplo=false`
  y cachea metadatos 5 min; `consultar_sql` añade `solo_plan=true` (`EXPLAIN`
  sin `ANALYZE`); `db/consulta_libre.py` recorta también arrays de tipos propios
  (enums) descubiertos en `pg_type`; y `scripts/mcp_revocar.py` añade `--listar`
  y `--familia`.

## Revisión 2026-12-26 — un segundo perfil para clientes

**Aprobada por el propietario el 2027-01-01.** Este ADR decidió que solo entran administradores y pidió
revisarse antes de que el ámbito creciera. Esta es esa revisión; el diseño, el
modelo de amenazas y las alternativas están en
[su RFC](../rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md).

Cambia esto:

- El mismo servicio atiende un segundo servidor MCP en `/equipo/mcp`, para
  miembros de una organización: seis herramientas de lectura sobre esa
  organización, sin SQL ni esquema. El token va atado a la persona y a la
  organización.
- «Solo administradores» pasa a ser la regla de `/mcp`, no la del servicio.

Y no cambia nada de lo demás: `/mcp`, el rol `tenderflow_mcp`, su catálogo y los
tokens emitidos siguen igual. `audit_log` **no** se oculta: solo la lee el SQL
libre, que sigue siendo de administradores, y de las llamadas de clientes no se
guarda el texto libre que escribieron.

Está apagado (`MCP_CLIENTES_ENABLED`) hasta que se confirme el encargo de tratamiento.

## Revisión 2026-12-30 — mercado y clientes por separado

Medido en producción tras diez semanas de uso: de las 3.000 consultas de
`consultar_sql`, solo 274 tocaban tablas de clientes, usuarios o auditoría, pero las
otras 2.726 corrían con el mismo permiso. El LLM lee texto de pliegos escrito por
terceros, así que cualquiera de ellas podía acabar leyendo datos de clientes sin que
la persona lo hubiera pedido. Y la garantía por organización no era tal: el proceso
conecta con el rol dueño del schema, que se salta la RLS.

Donde el texto de arriba diga otra cosa, manda esto:

1. **Dos roles de lectura.** `tenderflow_mcp` ve solo mercado. Las tablas que el
   catálogo marca `de_cliente` las lee `tenderflow_mcp_clientes`, sin login, que se
   asume dentro de una única transacción. Lo hace una séptima tool,
   `consultar_sql_clientes`, con un `motivo` obligatorio que se audita. El cliente MCP
   pide permiso por tool: esa es la que no se marca «permitir siempre». El riesgo
   aceptado (los datos viajan al proveedor del LLM) pasa a ser una decisión por
   consulta, no de cada conexión.
2. **Rol propio para el servicio.** `tenderflow_mcp_app` sustituye al rol de la app en
   la `DATABASE_URL` del MCP: escribe solo en OAuth, auditoría, cuota, 2FA y avisos
   operativos, y la RLS le afecta. El rol se crea solo y sin login; el propietario lo
   activó el 2026-12-30 (runbook, paso 6). Con un rol que se salte la RLS, el
   arranque en prod rechaza `MCP_CLIENTES_ENABLED`.
3. **Cadena de auditoría propia.** Las filas `mcp.*` van a `mcp_audit_log` (`v232`), con
   el mismo mecanismo que `audit_log`: eran el 85 % de ella en diciembre y competían por
   su candado. En administración, si la fila no se puede escribir, la tool no entrega ni
   el resultado ni su error. El helper único es ahora `registrar_mcp`. Las dos cadenas son visibles para
   el MCP, pero solo con `consultar_sql_clientes`.
4. **Una vista sin duplicados.** `licitaciones_unicas` (`v233`) es la fila que hay que
   contar: 831 de 1.184 agregados sobre `licitaciones` contaban dos veces las que llegan
   por varias fuentes. El glosario dirige a ella; la tabla sigue visible.
5. **CIMD además de DCR.** La especificación MCP 2026-07-28 da el registro dinámico por
   obsoleto. Con `MCP_CIMD_HOSTS`, un cliente se identifica con la URL de su documento:
   se descarga solo de esos hosts y sus `redirect_uris` pasan por la misma allowlist.
   Vacía por defecto. El DCR se queda mientras haya clientes que lo usen.

No cambia lo demás: servicio aparte, SQL libre de solo lectura limitado por Postgres,
dos servidores según el perfil y ninguna tool de escritura.

## Revisión 2027-01-02 — el asistente contesta lo mismo que la web

El MCP y la web daban respuestas distintas a la misma pregunta, y el asistente no tenía
forma de saberlo. Donde el texto de arriba diga otra cosa, manda esto:

1. **Un solo criterio de búsqueda.** `buscar_licitaciones` casa con `texto_libre_sql`, el
   del listado: todas las palabras, con sus equivalentes, en título, descripción u órgano.
   Antes miraba solo el índice de texto, que no cubre ni el órgano ni los equivalentes, y
   no pasaba al criterio de la web salvo que no saliera nada: una búsqueda con pocos
   resultados parecía completa sin serlo. La relevancia ya solo ordena. Y busca en lo
   mismo que el listado (`universo_producto_sql`), no en toda la tabla: así no salen como
   vigentes los avisos retirados del radar, que conservan su estado y su plazo, ni las
   republicaciones `pending`. Quedan dos diferencias queridas, que las descripciones
   dicen: las publicaciones agregadas (`AGR`) solo salen si se piden, y la tecnología se
   filtra también por la del clasificador. `buscar_en_pliegos` sin expediente se puede
   acotar por comunidad, tecnología, publicación y plazo, y avisa si casaban más
   fragmentos de los que puntúa.
2. **Cuatro herramientas de mercado, en los dos perfiles:** `ficha_empresa`,
   `ficha_organo`, `similares` y `vencimientos_mercado`. No calculan nada: llaman a los
   servicios y repositorios de las pantallas de Competencia, Órganos, la ficha y
   Renovaciones, y solo dan datos públicos del mercado, los mismos que un cliente ya ve en
   la web. Como las demás tools de dominio, leen con la `DATABASE_URL` del servicio y SQL
   fijo. Dos diferencias, que también dicen: Competencia suma las identidades que parecen
   la misma empresa sin estar fusionadas y `ficha_empresa` da una sola; y
   `vencimientos_mercado` no trae los contratos acabados que pueden seguir en prórroga.
3. **Cupo diario por asistente.** En administración, 1.000 llamadas en 24 h con cada
   `client_id` y 3.000 entre todos los de una persona: una tarea automática desde un
   asistente dejaba sin consultas a los demás. El tope común existe porque volver a
   conectar puede dar otro `client_id`. El límite por minuto y los cupos de clientes no
   cambian. El error dice qué cupo se llenó y cuándo cabe la siguiente: la ventana es
   deslizante, y «inténtalo mañana» no era verdad.
4. **Hasta cuándo llegan los datos.** Las respuestas de mercado llevan `datos_hasta` (la
   última lectura de la ingesta) y, si las hay, `fuentes_paradas`. Sin ello, «no hay nada
   nuevo» se decía igual con la ingesta parada.
