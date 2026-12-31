# Runbook: correo transaccional

**Propósito**: saber por dónde sale cada correo del producto, cómo cambiar de
transporte (SMTP de Gmail ↔ un ESP con dominio propio), qué tiene que estar en
el DNS para que llegue a la bandeja de entrada y no a spam, qué mirar cuando
deja de llegar, y qué pasa cuando rebota o alguien se queja.

**Responsable**: el mantenedor.

**Última verificación contra el repositorio**: 2026-09-14 (Ola 1 · «Correo
como sistema»). Contrastado leyendo `observability/mailer.py`,
`observability/alerts.py`, `config/settings.py`, `scheduler/watchlist_alerts.py`
y `api/routes/watchlist_rules.py`. **No se contrastó contra Render ni contra
ningún proveedor**: lo que dependa de un dashboard va marcado como acción
humana. La §5 se escribió con su código el 2026-12-26.

---

## 1. Qué correo sale y por dónde

Todo el correo del proyecto —de operación y de producto— entra por
`observability/alerts.py::_entregar_email` y sale por
`observability/mailer.py::enviar`. No hay otra puerta; si aparece una
(`smtplib` fuera de `mailer.py`), es una regresión.

| Correo | Quién lo dispara | Función de entrada |
|---|---|---|
| Alertas de operación (`[Outvey] [WARN] …`) | `scheduler/*`, `services/ml/*`, healthcheck en GitHub Actions | `observability.alerts.notify` → `_send_smtp` |
| Digest de watchlist (diario / semanal / inmediato) | `scheduler/watchlist_alerts.py::send_pending_digests` | `enviar_email_transaccional(…, unsubscribe_url=…)` |
| Evento suelto (asignación, comentario) | `scheduler/jobs/event_dispatch.py` | `enviar_email_transaccional` |
| Novedades de las empresas vigiladas | `scheduler/competitor_alerts.py` | `enviar_email_transaccional(…, unsubscribe_url=…)` |
| Invitación a una organización | `services/organizations.py` | `enviar_email_transaccional` |
| Recuperación de contraseña | `services/password_reset.py` | `enviar_email_transaccional` |
| Aviso de acceso concedido | `services/solicitudes_acceso.py` | `enviar_email_transaccional` |
| Activación del alta con contraseña y «ya tienes cuenta» | `services/email_verification.py` | `enviar_email_transaccional` |
| **Informe semanal de pipeline** (con PDF adjunto) | `scheduler/jobs/informes_programados.py` | `mailer.enviar(Mensaje(..., adjuntos=[...]))` |

Lo que el mailer garantiza a todos, sea cual sea el backend:

- **Texto + HTML siempre.** Si el llamante solo pasa HTML, el texto plano se
  deriva conservando los enlaces (`texto_desde_html`). Un correo solo-HTML es
  la señal de spam más barata de evitar.
- **`Message-ID` y `Date`** por SMTP (un relay no siempre los añade). Por HTTP
  los pone el proveedor: son su identificador para rebotes y quejas.
- **`List-Unsubscribe` + `List-Unsubscribe-Post`** (RFC 8058) cuando el
  llamante pasa una URL de baja, la misma URL firmada del pie del correo. El
  digest usa `/api/v1/watchlist/rules/baja`, que pausa las reglas
  (`services/email_digest.py::url_de_baja_alertas`); los avisos de eventos, el
  informe semanal y el de empresas vigiladas, `/api/v1/notifications/baja`, que
  apaga solo ese correo (`url_de_baja_de_tipo`). La baja la hace el `POST`, sin
  sesión y con la firma como permiso. Lo mandan el cliente de correo que la
  ejecuta en un clic (Gmail, Yahoo y Outlook, sin cookies y sin seguir
  redirecciones, de ahí que responda 200 y no 303) y el botón de `/baja-correo`.
  `GET` en la misma ruta, que es el enlace del pie, no cambia nada: redirige a esa
  página. **La web se publica después de la API** (`deploy.yml`): si se cambia la
  ruta de la página, la nueva tiene que estar publicada antes de que la API
  redirija a ella.
- **Adjuntos** (`Mensaje.adjuntos`, desde 2026-09-15). Por SMTP el
  `multipart/alternative` de siempre pasa a ser la primera parte de un
  `multipart/mixed`; por los dos ESP el contenido viaja en base64 dentro del
  JSON. **Sin adjuntos el correo conserva la forma de siempre**, y eso es
  deliberado: cambiar la estructura MIME de todo el correo por una función que
  la mayoría de los mensajes no usa sería riesgo gratis.

  La trampa que esto evita: colgar texto, HTML y PDF como tres hermanos de un
  `mixed` hace que el cliente enseñe el texto plano **y** el HTML uno detrás de
  otro en vez de elegir. Las alternativas van juntas en su propio contenedor,
  y hay test que lo fija (`tests/test_informes_programados.py`).

  Un adjunto sin bytes o sin nombre se descarta antes de salir: por SMTP sería
  una parte vacía y por HTTP un 422 del ESP que tumbaría el correo entero.
- **Nunca propaga.** Un proveedor caído devuelve un `ResultadoEnvio` con
  `ok=False`; quien llama lo registra. No hay reintentos en esta capa.

## 2. Backends y cómo cambiar

`EMAIL_BACKEND` elige el transporte. Variables (todas en `config/settings.py`,
documentadas en `.env.example`):

| Variable | Default | Uso |
|---|---|---|
| `EMAIL_BACKEND` | `smtp` | `smtp` · `resend` · `postmark` · `console` (solo desarrollo: con `ENV=prod` o `staging` el arranque lo rechaza) |
| `EMAIL_FROM` | `""` → `ALERT_SMTP_USER` | Dirección remitente. Con un ESP, **obligatoria** y de un dominio verificado |
| `EMAIL_FROM_NAME` | `Outvey` | Nombre que se muestra: `Outvey <no-reply@…>` |
| `EMAIL_REPLY_TO` | `""` | Reply-To global (un buzón de soporte, por ejemplo) |
| `EMAIL_API_KEY` | `""` | Clave del ESP. Secreto: solo por variable de entorno, nunca en el repo |
| `EMAIL_WEBHOOK_SECRET` | `""` | Autentica los rebotes y quejas del ESP (§5.1). Secreto |
| `ALERT_SMTP_*` | Gmail, 587 | Solo el backend `smtp` |

En `ENV=prod` con `resend` o `postmark`, `EMAIL_API_KEY` y `EMAIL_FROM` son
obligatorias y el proceso **no arranca** sin ellas (validador
`_validate_prod_email_backend`). Con el default `smtp` nada cambia respecto a
antes.

### 2.1 `smtp` (el que hay)

Es el código que siempre existió: STARTTLS contra `ALERT_SMTP_HOST:PORT` con
la contraseña de aplicación de Gmail. Limitaciones que motivan el resto de
este runbook: Gmail reescribe el `From` a la cuenta autenticada (salvo alias
verificado), así que `EMAIL_FROM` no sirve para enviar desde un dominio propio;
el límite diario de una cuenta normal es bajo; y solo se detecta el rebote que
el servidor contesta en el acto (§5.1).

### 2.2 `resend`

`POST https://api.resend.com/emails` con `Authorization: Bearer <EMAIL_API_KEY>`.

1. En Resend: **Domains → Add domain** con el dominio de `EMAIL_FROM` (o un
   subdominio, `mail.tudominio.es`, que aísla la reputación del dominio
   principal). Publicar los registros que te da (§3) y esperar a «Verified».
2. **API Keys → Create**: permiso *Sending access* y, si lo ofrece,
   restringido a ese dominio. Copiar la clave: es `EMAIL_API_KEY`.
3. Render (dashboard): `EMAIL_BACKEND=resend`, `EMAIL_FROM=no-reply@…`,
   `EMAIL_API_KEY=<clave>`. Redeploy.
4. Webhook de rebotes y quejas (§5.1) y prueba de humo (§6).

Las etiquetas (`tags`) del mensaje salen como `{"name": "category", "value":
…}`; Resend solo admite `[A-Za-z0-9_-]` y el mailer normaliza el resto a `-`.

### 2.3 `postmark`

`POST https://api.postmarkapp.com/email` con `X-Postmark-Server-Token:
<EMAIL_API_KEY>`.

1. En Postmark: **Sender Signatures → Domains → Add domain** y publicar DKIM
   y Return-Path (§3). Sin dominio verificado, al menos una *Sender Signature*
   confirmada para la dirección exacta de `EMAIL_FROM`.
2. **Servers → (tu server) → API Tokens**: copiar el *Server API token*. Es
   `EMAIL_API_KEY`. Se usa el *message stream* por defecto (`outbound`).
3. Render: `EMAIL_BACKEND=postmark`, `EMAIL_FROM`, `EMAIL_API_KEY`. Redeploy.
4. Webhook de rebotes y quejas (§5.1) y prueba de humo (§6).

Postmark admite **una** etiqueta por mensaje: el mailer manda la primera.
Responde `200` con `ErrorCode: 0` cuando acepta; cualquier otro `ErrorCode`
se trata como rechazo aunque el HTTP sea 200.

### 2.4 `console`

No envía nada: escribe el correo entero (dominio del destinatario, asunto,
encabezados y cuerpo en texto) al log estructurado. Para desarrollo —leer un
correo o seguir el enlace de una invitación sin buzón— y para tests. **Nunca en
producción**: el validador no lo impide porque un entorno de staging sin salida
de correo es un uso legítimo.

El enlace de recuperación de contraseña es la excepción: sale en el log con el
token sustituido (`…/restablecer-contrasena#token=***REDACTED***`). El redactor
de `observability/logging.py` no distingue entornos, y una credencial que
cambia la contraseña de una cuenta no puede quedar en un log por haber elegido
este backend. Para recorrer ese flujo en local hace falta un buzón de verdad
(`smtp` contra un servidor de pruebas).

### 2.5 Vuelta atrás

`EMAIL_BACKEND=smtp` (o borrar la variable) y redeploy. Las credenciales
`ALERT_SMTP_*` no se tocan al pasar a un ESP precisamente para que la vuelta
atrás sea un cambio de una variable.

### 2.6 Dónde viven las variables

- **Render (API)**: dashboard → *Environment*. Desde 2026-10-21 `render.yaml`
  declara en el servicio de la API `EMAIL_BACKEND` (`value: smtp`),
  `EMAIL_FROM`, `EMAIL_REPLY_TO`, `EMAIL_API_KEY`, `ALERT_EMAIL_TO`,
  `ALERT_SMTP_USER` y `ALERT_SMTP_PASSWORD` con `sync: false`. Hasta entonces
  no estaban y en producción no salía ningún correo (`enviado: false` en el
  log, motivo `not_configured`) sin que se notara. Ahora el arranque deja
  `email_backend_not_configured` a nivel `warning` si al backend le faltan
  credenciales, y cada envío perdido deja `mailer_not_configured`, también en
  `warning`.
- **GitHub Actions** (`healthcheck.yml` y los jobs que llaman a `notify`):
  llevan su propio bloque `env:` con `ALERT_*`. Si se quiere que las alertas de
  esos jobs también salgan por el ESP hay que añadir ahí `EMAIL_BACKEND`,
  `EMAIL_FROM` y `EMAIL_API_KEY` (como secret). Mientras no se haga, esos jobs
  siguen por SMTP: no es un fallo, es el default.
- **Enlaces de los correos que salen de Actions** (digests, avisos de eventos,
  empresas vigiladas e informe semanal, en el cierre de `scrape-daily.yml` y
  `scrape-bulk.yml`): `SIGNING_KEY`, como secret y con **el mismo valor que en
  Render**, firma el enlace de baja; sin él el correo sale sin enlace y el log
  deja `email_digest_token_baja_failed` o `baja_tipo_token_failed`. Si Render usa `SIGNING_KEYS_JSON`, van ese secret y
  la variable `SIGNING_KEY_ACTIVE`. `CORS_ALLOWED_ORIGINS` está escrito en los
  dos workflows: al cambiar de dominio, se cambia también ahí.
- **Rotación de `EMAIL_API_KEY`**: 90 días (tabla de `docs/SECURITY.md`).
  Crear la clave nueva en el proveedor → sustituirla en Render → redeploy →
  revocar la vieja. No hay periodo de solape que gestionar porque el mailer
  lee la clave en cada envío.

## 3. Checklist DNS del dominio remitente (SPF / DKIM / DMARC)

Sin esto un ESP entrega, pero Gmail y Yahoo lo mandan a spam o lo rechazan:
desde febrero de 2024 exigen SPF **y** DKIM alineados con el dominio del
`From`, DMARC publicado, `List-Unsubscribe` de un clic y una tasa de quejas
por debajo del 0,3 %. El mailer cubre los encabezados; el DNS lo pone el
mantenedor. Los valores exactos los da cada proveedor al añadir el dominio;
esto es la lista de lo que tiene que quedar publicado.

- [ ] **DKIM**: el registro (TXT o CNAME según proveedor, selector tipo
      `resend._domainkey` / `<hash>._domainkey`) publicado y marcado como
      verificado en el proveedor. Es el que **alinea** con el `From`: sin él
      DMARC falla aunque SPF pase.
- [ ] **SPF**: el `include:` del proveedor en el TXT del dominio (o del
      subdominio de envío / Return-Path que el proveedor configure). Un solo
      registro SPF por nombre, máximo 10 lookups; si ya hay uno (Google
      Workspace…), se **amplía**, no se duplica.
- [ ] **Return-Path / bounce domain**: el CNAME que pide el proveedor
      (`pm-bounces.` en Postmark; `send.` o el que indique Resend). Es donde
      vuelven los rebotes y lo que hace que SPF alinee.
- [ ] **DMARC**: `_dmarc.<dominio>` TXT `v=DMARC1; p=none;
      rua=mailto:<buzón-informes>` para empezar; subir a `p=quarantine` y luego
      `p=reject` cuando los informes muestren que todo el correro legítimo
      alinea. Sin DMARC publicado, Gmail trata el dominio como sospechoso.
- [ ] **`EMAIL_FROM` en ese dominio** (o subdominio) y **no** en `gmail.com`:
      con un `From` de Gmail, DMARC de Google (`p=none` pero con alineación
      exigida por los receptores) hace que el correo vaya a spam.
- [ ] **Registro PTR / reverse DNS**: lo gestiona el ESP para sus IPs; no hay
      nada que hacer salvo que se envíe desde IP propia (no es el caso).
- [ ] **Verificación**: `dig TXT <selector>._domainkey.<dominio>`, `dig TXT
      <dominio>` (SPF) y `dig TXT _dmarc.<dominio>`; después un envío de
      prueba a una cuenta de Gmail y «Mostrar original» → `SPF: PASS`,
      `DKIM: PASS`, `DMARC: PASS`. Google Postmaster Tools con el dominio dado
      de alta para ver reputación y tasa de spam.

## 4. Qué monitorizar

- **Métrica**: `alert_delivery_failed_total{canal="email", motivo=…}`
  (`observability/runtime_metrics.py`). Motivos: `not_configured` (faltan
  credenciales o remitente), `smtp`, `network` (no se pudo hablar con el
  transporte: DNS, TLS, timeout de 15 s), `provider` (el ESP respondió con
  error: clave revocada, remitente no verificado, cuota), `invalid` (mensaje
  sin destinatario o sin cuerpo). Un `provider` sostenido tras un cambio de
  clave es la firma de una rotación a medias. Solo cubre los procesos
  scrapeables (API y worker).
- **Consola** (Ops › Hoy › Correos, `GET /admin/correos`): lo enviado, lo que
  falló y lo que espera, venga del proceso que venga. Cada intento que no sale deja
  en `ops_events` un `correo_fallido` con `<qué correo era>:<motivo>`, sin
  dirección ni asunto, y se borra a los 30 días. Son intentos, no correos: un
  resumen o un aviso que falla se reintenta en cada pasada y suma otra vez.
- **Paso en error**: si había correos que enviar y no salió ninguno, `digests`,
  `event_dispatch` o `informes_programados` terminan en error con «no salió ningún
  correo». Si falla alguno, el paso queda bien y el fallo se ve en la consola. Los
  que el mensaje da por fallidos «al prepararse» no llegaron al proveedor: no están
  en la consola, y su causa está en el log (`watchlist_digest_fallo` o
  `informe_semanal_fallido`).
- **Log** (structlog): `mailer_failed` (backend, motivo, error del proveedor
  recortado a 300 caracteres), `mailer_not_configured`, y los eventos del
  llamante que ya existían: `alert_email_sent|failed|network_error`,
  `email_producto_sent|failed|network_error`, `watchlist_digest_sent`. Todos
  llevan `backend` y `provider_id`. Ninguno lleva la dirección completa de una
  persona (dominio solo) ni la clave del ESP (`EMAIL_API_KEY` está en la lista
  de redacción de `observability/logging.py`). En GitHub Actions, cuyo log es
  público, tampoco salen el dominio ni el asunto: se siguen por `provider_id`.
- **Resumen que no sale** (`watchlist_digest_sent` con `enviado=false`, o
  `watchlist_digest_fallo` si algo lanzó): solo ese destinatario se reintenta
  en la pasada siguiente, durante tres días. Después sus filas se dan por
  perdidas con `watchlist_digest_perdido`.
- **En el proveedor**: tasa de rebote, quejas de spam y estado del dominio.
  Resend y Postmark los muestran por etiqueta (`watchlist-digest` ya sale
  etiquetado). Los rebotes y las quejas los recibe además el proyecto (§5).
- **Google Postmaster Tools**: tasa de spam por debajo del 0,3 % y reputación
  de dominio «alta». Si baja, lo primero que se revisa es la baja en un clic
  (§1) y que nadie reciba digests que no pidió.

## 5. Rebotes y quejas

Un rebote permanente o una queja de spam hace, en una transacción
(`db/email_supresion.py::registrar_incidencia`):

1. Mete la dirección en la lista de supresión (`email_supresiones`, v215), que
   guarda su SHA-256 y no la dirección.
2. Pausa las alertas que escriben a ese buzón y las de la cuenta que lo tiene.
3. Deja `email.suppressed` en la auditoría, con autor `auto:correo_<proveedor>`.

Un rebote blando (buzón lleno, fallo pasajero) solo se cuenta. Tampoco suprime
un rechazo que habla del mensaje y no del buzón (contenido, tamaño, cuota).

### 5.1 De dónde llega la señal

| Backend | Cómo se entera | Qué hay que hacer una vez |
|---|---|---|
| `smtp` | Solo del rechazo inmediato: si el servidor contesta un 5.1.1, 5.1.2, 5.1.3, 5.1.6 o 5.1.10 al enviar | Nada |
| `resend` | `POST /api/v1/webhooks/email/resend`, firmado con Svix | Crear el webhook (abajo) |
| `postmark` | `POST /api/v1/webhooks/email/postmark`, con HTTP básica | Crear el webhook (abajo) |

**Con SMTP de Gmail la cobertura es parcial.** Gmail acepta casi todo y
devuelve el rebote después, como correo al buzón remitente, que nadie lee; las
quejas no las comunica. Para tenerlos todos hay que pasar a un ESP (§2).

Para activar el webhook, una vez:

- **Resend**: *Webhooks → Add endpoint*, URL
  `https://<host-de-la-api>/api/v1/webhooks/email/resend`, eventos
  `email.bounced`, `email.complained` y `email.suppressed`. Copiar el *signing
  secret* (`whsec_…`) a `EMAIL_WEBHOOK_SECRET` en Render.
- **Postmark**: en el *message stream*, *Webhooks → Add webhook*, URL
  `…/webhooks/email/postmark`, *Bounce* y *Spam complaint*, con usuario y
  contraseña inventados para esto. En Render,
  `EMAIL_WEBHOOK_SECRET=usuario:contraseña`.

Sin `EMAIL_WEBHOOK_SECRET`, o con el del otro proveedor, la ruta contesta 404.
Con la firma mal, 401. Una entrega repetida (mismo `svix-id`) contesta 200 y no
hace nada; un fallo de la base contesta 5xx y el proveedor reintenta. La firma
caduca a los 5 minutos.

### 5.2 A quién se deja de escribir

El mailer consulta la lista antes de enviar. Cada correo dice qué respeta:

| Correo | Con rebote | Con queja |
|---|---|---|
| Resúmenes, eventos, informes, invitaciones | no sale | no sale |
| Acceso concedido, contraseñas | no sale | sale: la persona lo acaba de pedir |
| Enlace que activa la cuenta (verificación, o contraseña si la concedió la regla) | sale | sale: es la forma de salir de la lista |
| Alertas de operación | sale | sale: su silencio no lo notaría nadie |

Si la lista no se puede leer, el correo sale (`mailer_supresion_no_consultada`).

### 5.3 Cómo se sale de la lista

- La persona abre un enlace que le llega: el que activa su cuenta al darse de
  alta (el de verificación o, con el acceso concedido por la regla automática, el
  de elegir contraseña) o el de restablecer la contraseña. El de restablecer no
  sale tras un rebote (§5.2).
- Tras una **queja**, la persona crea o reactiva una alerta en Mi Watchlist.
- Un administrador, en Ops › Usuarios, con «Volver a escribir».
- A los 365 días del último rebote o queja (`RETENTION_EMAIL_SUPRESIONES_DAYS`).

Ninguna reactiva las alertas pausadas: eso lo hace la persona.

**Con un ESP hay dos listas.** Resend y Postmark llevan la suya y las salidas de
arriba no la tocan. Si la dirección sigue ahí, el proveedor omite el envío; con
Resend llega además `email.suppressed` y vuelve a entrar en la nuestra. Tras
«Volver a escribir», quitarla también en el panel del proveedor (*Suppressions*).

Resend omite igual por un rebote que por una queja y el evento no dice cuál: a
quien ya está en la lista no se le cambia el motivo.

### 5.4 Vigilancia

El healthcheck avisa (`correo_rebotes_altos`) si en 24 horas hay 3 o más rebotes
y quejas y pasan del 2 % de los envíos. Se calcula sobre `email_eventos`, porque
parte del correo sale de GitHub Actions y Prometheus no lo ve;
`email_bounces_total{proveedor, tipo}` cubre solo la API y el worker.

## 6. Prueba de humo

En local, sin buzón:

```bash
EMAIL_BACKEND=console python -c "
from observability.mailer import Mensaje, enviar
print(enviar(Mensaje(to='prueba@example.com', subject='Humo', html='<p>hola <a href=\"https://x.example\">x</a></p>')))
"
```

Debe imprimir `ResultadoEnvio(ok=True, …, backend='console')` y dejar en el
log un evento `mailer_console` con el texto derivado del HTML
(`hola x (https://x.example)`).

Contra un ESP recién configurado, lo mismo con `EMAIL_BACKEND=resend|postmark`,
`EMAIL_FROM` y `EMAIL_API_KEY` en el entorno y un destinatario propio en Gmail;
después «Mostrar original» en Gmail y comprobar `SPF/DKIM/DMARC: PASS` y los
encabezados `List-Unsubscribe` si se pasó `unsubscribe_url`. Un `ok=False` con
`motivo='provider'` trae el mensaje del proveedor en `error`: remitente sin
verificar y clave sin permiso de envío son los dos habituales.

### 6.1 La prueba semanal

`recuperacion-contrasena.yml` recorre «olvidé mi contraseña» contra producción cada
miércoles (`scheduler/jobs/recuperacion_contrasena.py`): lo pide en la API, espera el
correo hasta 5 minutos, abre su enlace, cambia la contraseña y entra con ella. Con el
buzón de siempre no hay nada que configurar: usa `ALERT_SMTP_USER` y
`ALERT_SMTP_PASSWORD`, que en Gmail también sirven para leer por IMAP.

- **La cuenta**: `<buzón>+tenderflow-recuperacion@<dominio>`, que llega al mismo buzón.
  La crea la primera pasada con el nombre «Cuenta de servicio: prueba de recuperación».
  No tiene acceso, y la prueba cuenta con ello: con la contraseña buena la API debe
  responder `403 access_not_granted`. No concederle acceso ni hacerla administradora.
- **En el buzón** deja dos correos por semana. Un filtro puede marcarlos como leídos,
  pero no archivarlos ni borrarlos: se buscan en la bandeja de entrada. El buzón se
  abre en solo lectura.
- **Si el buzón no deja leer** (otro proveedor, IMAP cerrado) el run sale en verde con
  un aviso amarillo: solo comprobó que la aplicación envió algún correo tras la petición.
- **Apagarla**: deshabilitar el workflow en Actions.

Un fallo llega por correo y como issue `fallo-automatico`:

| Motivo | Qué mirar |
|---|---|
| `el correo no llegó a la bandeja de entrada` | Los logs de la API a esa hora. `mailer_failed` con motivo `network`: Render bloquea el SMTP saliente (puertos 25, 465 y 587) en los servicios web gratuitos, así que hace falta un plan de pago o un ESP (§2). `password_reset_email` con `sent` a `true`: salió, y está en spam o en un filtro |
| `el enlace del correo no cambió la contraseña` | `CORS_ALLOWED_ORIGINS`, de donde sale el enlace, y los logs de `/auth/password-reset/confirm` |
| `la cuenta de servicio puede entrar` | Su dirección o su dominio están en `OAUTH_ALLOWED_EMAILS`, `OAUTH_ALLOWED_DOMAINS` o en las concesiones |
| `la dirección de la prueba ya es de otra cuenta` | Alguien la registró, o la de servicio es ahora administradora |
| Solo el nombre de un error | Un fallo ajeno (red, base de datos). Se calla el mensaje porque el run es público |

## 7. Referencias

- `observability/mailer.py` — el transporte y sus garantías.
- `observability/alerts.py` — contrato de fallo, log y métrica de entrega.
- `db/email_supresion.py`, `services/correo_webhook.py` y
  `api/routes/webhooks_correo.py` — rebotes y quejas.
- `services/email_digest.py` — cuerpo del digest y token de baja firmado.
- `docs/runbooks/observability-alerts.md` — los dos planos de alertas.
- `docs/SECURITY.md` — rotación de `EMAIL_API_KEY` y `ALERT_SMTP_PASSWORD`.
- RFC 8058 (baja en un clic); requisitos de Google/Yahoo para remitentes
  (febrero 2024).
