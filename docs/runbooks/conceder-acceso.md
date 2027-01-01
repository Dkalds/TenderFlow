# Runbook: conceder acceso a quien lo ha solicitado

El acceso a Outvey es **por solicitud o por invitación de un equipo**. A un
correo de empresa se le concede solo; los demás esperan en Ops a que decida una
persona. Este runbook dice qué hace la regla, cómo se atiende lo que deja y cómo
se da acceso a quien no lo ha pedido.

---

## La regla automática

Al enviarse el formulario se encola un job (`services/concesion_automatica.py`)
que concede **esa dirección, nunca su dominio**, y escribe a la persona. No hay
que hacer nada. El porqué está en el
[RFC](../rfc/2026-12-26-rfc-conceder-acceso-automatico.md).

Se queda en la cola, con un aviso al operador que dice el motivo:

| Motivo | Qué hacer |
|---|---|
| Correo público o desechable | Decidir: conceder por email o descartar |
| Dirección mal formada, o dominio que no existe o no recibe correo | Suele ser una errata: descartar |
| Dominio sin comprobar tras 3 intentos | El DNS no contestó: conceder a mano si se reconoce la empresa |
| Decisión previa en contra (acceso revocado, solicitud descartada, cuenta desactivada) | La regla no la deshace: decidir de nuevo |
| Tope de 24 horas | Mirar si las solicitudes tienen sentido y conceder a mano |
| Acceso concedido, pero el correo no salió | Revisar `email_producto_failed` y «Reenviar aviso» (§2.1) |

Con la regla, la persona elige su contraseña desde un enlace que llega a su
buzón: la que ponga en el alta no se guarda. Al elegirla se activan también las
invitaciones de equipo que tuviera pendientes.

**Al invitar a alguien a un equipo** corre la misma regla sobre la dirección
invitada ([RFC](../rfc/2026-12-31-rfc-la-invitacion-da-acceso.md)), también al
reenviar la invitación. No le manda otro correo —ya le llega la invitación— ni
avisa al operador: quien no la pasa sale en «Invitados que no pueden entrar en su
equipo» (§2.1). Expulsar a alguien del equipo no le retira el acceso, y retirar
su invitación o dejar que caduque tampoco, aunque fuera a una dirección
equivocada: se revoca aquí (§3).

**Qué cuenta como correo público.** Los dominios de
`shared/correo_abierto/` (unos 36.000, de dos listas públicas), los
que faltan en ellas y están en `shared/concesiones_acceso.py`, y cualquier
dominio cuyo servidor de correo sea el de uno de esos proveedores. Una empresa
con su correo en Proton, Zoho, Yandex o Tutanota también cae ahí: se concede a
mano.

Las listas son una copia con la fecha en su cabecera. No hace falta seguirlas,
pero si se cuela un desechable se refrescan así, se corrige la fecha y se sube
por PR:

```bash
cd shared/correo_abierto && export LC_ALL=C
GH=https://raw.githubusercontent.com
curl -fsS "$GH/disposable-email-domains/disposable-email-domains/main/disposable_email_blocklist.conf" |
  sort -u > /tmp/desechables
curl -fsS "$GH/Kikobeats/free-email-domains/master/domains.json" |
  jq -r '.[]' | sort -u | comm -23 - /tmp/desechables > /tmp/gratuitos
for f in desechables gratuitos; do
  { grep '^#' "$f.txt"; cat "/tmp/$f"; } > "/tmp/$f.nuevo" && mv "/tmp/$f.nuevo" "$f.txt"
done
git diff --stat .   # unas decenas de líneas; si se vacían, la descarga falló
```

**Ajustes** (variables de Render; valen al reiniciar). Los de solicitudes e
invitaciones van aparte, y ninguna gasta los topes de la otra:

| | Solicitudes | Invitaciones |
|---|---|---|
| Apagarla (`=false`) | `ACCESO_AUTO_CONCEDER` | `ACCESO_AUTO_INVITACION` |
| Tope de 24 horas por dominio | `ACCESO_AUTO_MAX_POR_DOMINIO` (3) | `ACCESO_AUTO_INVITACION_MAX_POR_DOMINIO` (3) |
| Por organización, y por persona que invita | — | `ACCESO_AUTO_INVITACION_MAX_POR_ORGANIZACION` (10) |
| En total | `ACCESO_AUTO_MAX_DIARIAS` (10) | `ACCESO_AUTO_INVITACION_MAX_DIARIAS` (50) |

Un equipo que invita el mismo día a más de 3 compañeros de su empresa llega al
tope del dominio: a los demás se les da acceso en Ops, o su equipo les reenvía la
invitación al día siguiente.

Necesita que la API consuma la cola de trabajos, que es lo normal en producción
(`JOBS_CONSUMIDOR_EN_API`); si no la consume, las solicitudes avisan al operador
como antes y los invitados esperan en Ops.

**Qué ha concedido**: en Ops, «Concedido por la regla automática» o «por la
invitación de un equipo»; en la auditoría, el autor `auto:correo_corporativo` o
`auto:invitacion`, con los ids del equipo y de quien invitó en el detalle. Se
revoca como cualquier otra (§3) y lo revocado no se vuelve a conceder solo,
tampoco con una etiqueta (`ana+otra@` es el buzón de `ana@`).

**Anonimizar una cuenta borra su correo, también de una concesión retirada.** Si
esa persona vuelve a pedir acceso, la regla la trata como a alguien nuevo, salvo
que quede una solicitud suya descartada o su dominio esté revocado. Para que la
decisión de no dejarla entrar se mantenga, basta con desactivar la cuenta: se
anonimiza cuando la persona pide el borrado, no para retirarle el acceso.

---

## 0. ¿Me entero de lo que queda en la cola?

Hay dos canales, y conviene tener al menos uno vivo. El correo llega solo por lo
que espera a una persona; el webhook, por toda solicitud nueva:

| Canal | Cómo se activa | Cómo comprobar que funciona |
|---|---|---|
| **Email** | `ALERT_EMAIL_TO` + `ALERT_SMTP_USER` + `ALERT_SMTP_PASSWORD` | Buscar `alert_email_sent` en los logs tras una solicitud |
| **Webhook** | Suscripción a `solicitud_acceso.creada` con su host en `WEBHOOK_ALLOWED_HOSTS` | `GET /api/v1/webhooks` y `POST /api/v1/webhooks/{id}/ping` |

Ninguno de los dos lleva el email ni el mensaje de quien escribe: dicen que hay
algo que atender y cuántas cosas hay. El dato de contacto se lee en la cola, que
exige ser administrador.

Si **ninguno** está configurado, la cola solo se descubre mirándola, y este
runbook empieza por el paso 1 cada mañana.

---

## 1. Ver la cola

```bash
curl -s -H "X-API-Key: $ADMIN_API_KEY" \
  "$API/api/v1/admin/solicitudes-acceso?estado=pendiente" | jq
```

Cada fila trae `id`, `email`, `empresa`, `mensaje`, `origen` y `created_at`.

---

## 2. Decidir, conceder y avisar

**La concesión, el cambio de estado y su auditoría** van en una misma
transacción ([ADR-039](../adr/ADR-039-auditoria-como-condicion-del-control-de-acceso.md)):
si algo falla no queda nada a medias. El correo viene después y es best-effort:
si no sale, la respuesta lo dice (`notificado: false`).

**Dar acceso se hace en Ops › Accesos y claves, con una sesión reciente.** Una clave de
API responde 403, aunque sea de un administrador. Si la sesión es antigua, el aviso
ofrece «Volver a entrar».

- «Conceder email y avisar»: una sola dirección, la opción normal (`"conceder":"email"`).
- «Conceder dominio»: todas sus cuentas, solo tras aprobar al cliente completo
  (`"conceder":"domain"`).

Las dos avisan siempre a la persona, se pase o no `notificar`. Las hace
`PATCH /api/v1/admin/solicitudes-acceso/<id>`.

La respuesta incluye `grant_id`, que identifica la concesión revocable. Las
variables `OAUTH_ALLOWED_EMAILS`/`OAUTH_ALLOWED_DOMAINS` se conservan como
bootstrap de emergencia y no se editan para altas normales.

**El dominio de un proveedor de correo público no se concede.** Si la solicitud
viene de `gmail.com`, `hotmail.fr`, `yopmail.com` o cualquier otro dominio de las
listas de correo público y desechable (`dominio_abierto`, en
`shared/concesiones_acceso.py`), `"conceder":"domain"` responde **422** con el
motivo y no cambia nada: ni concesión ni estado. Conceder ese dominio dejaría
entrar a cualquiera con una cuenta ahí, y el formulario de solicitud es público.
Para esas solicitudes se usa `"conceder":"email"`, que sigue funcionando.
También es 422 una solicitud cuyo correo no dé para la concesión pedida (por
ejemplo, un dominio sin punto).

La respuesta trae `notificado`:

| Valor | Significado | Qué hacer |
|---|---|---|
| `true` | El correo salió | Nada |
| `false` | Se pidió y **no** salió: SMTP sin configurar, buzón que rechaza, la solicitud ya estaba atendida, o se pidió avisar **sin conceder** a una dirección que no tiene acceso (`solicitud_acceso_aviso_sin_acceso` en los logs) | Revisar `email_producto_failed` en los logs y reenviar el aviso (§2.1). En el último caso falta conceder: darle acceso sin solicitud (§2.1) lo hace y le escribe |
| `null` | No se pidió aviso | Nada |

El orden lo impone el servidor: si no puede persistir la concesión, no marca la
solicitud como atendida ni envía el correo.

`notificar: true` **sin** `conceder` no habilita a nadie: marca la solicitud como
atendida y solo escribe a la persona si su dirección ya entra (lista estática o
una concesión anterior, por ejemplo la de su dominio). Si no entra, el estado
cambia igual y la respuesta lleva `notificado: false`.

Marcar `notificar: true` sobre una solicitud **que ya estaba `atendida`** no
reenvía nada (devuelve `notificado: false`): pulsar dos veces no puede escribir
dos veces a la misma persona.

### 2.1. Sin solicitud: a quien llega por otro lado y a los invitados

En Ops › Accesos y claves, «Dar acceso sin solicitud»
(`POST /api/v1/admin/solicitudes-acceso/grants`).

Vale lo de arriba: misma sesión reciente, misma validación, misma auditoría y el mismo `notificado`. Si
esa dirección tenía una solicitud pendiente, queda atendida. Con `"kind":"domain"`
no se escribe a nadie (`null`) y las solicitudes de ese dominio siguen en la cola,
porque a quien las envió todavía no se le ha dicho nada.

Responde **409**, dice por qué y no escribe a nadie en tres casos: el acceso ya
estaba activo; la cuenta está desactivada (hay que reactivarla antes, en
«Usuarios»); o el acceso se retiró. Para devolver uno retirado se añade
`"volver_a_conceder":true`, que es lo que hace el botón «Volver a conceder».
Igual que con la regla automática, `ana+otra@` cuenta como el buzón de `ana@`.

Volver a escribir a una persona con acceso, hasta 3 intentos por hora, salga o no
el correo:

```bash
curl -s -X POST -H "X-API-Key: $ADMIN_API_KEY" \
  "$API/api/v1/admin/solicitudes-acceso/grants/<grant_id>/aviso" | jq
```

**Los invitados a un equipo a los que la regla no dio acceso** (correo público,
dominio sin comprobar, decisión previa en contra o tope del día) chocan con
`access_not_granted` al abrir su enlace. A esas personas, y a las invitaciones
que caducaron sin usarse en los últimos 30 días, las enseña la misma pantalla y
`GET /api/v1/admin/solicitudes-acceso/invitados`. A quien las invitó no se le
dice, porque dejaría sondear qué dominios tienen acceso. Una invitación caducada
la tiene que reenviar su equipo: dar el acceso no la revive.

---

## 3. Revocar una concesión dinámica

```bash
curl -s -H "X-API-Key: $ADMIN_API_KEY" \
  "$API/api/v1/admin/solicitudes-acceso/grants" | jq
curl -s -X DELETE -H "X-API-Key: $ADMIN_API_KEY" \
  "$API/api/v1/admin/solicitudes-acceso/grants/<grant_id>" | jq
```

A quien entraba solo por esa concesión, revocarla le cierra las sesiones y las
conexiones del MCP en el momento, le impide volver a entrar y deja sin efecto sus
claves de API personales (401 desde la petición siguiente; las claves vuelven a valer
si se concede de nuevo, las sesiones no). No toca a quien conserva otra vía: un
administrador, la lista estática u otra concesión viva. Las claves de una
organización siguen vivas: no son de la persona. La auditoría dice a cuántas cuentas
se cerró (`cuentas_cerradas`).

Dos casos se cortan a mano, con «Cerrar sus sesiones» en la ficha de la persona: a
quien se le quita después el rol de administrador, y a quien entra por Google o
Microsoft con una dirección que cambió allí después de darse de alta.

Quitar una dirección de las variables de entorno no cierra nada: para cortar esa
cuenta, desactívala desde Ops › Accesos y claves. Una entrada estática de entorno no puede revocarse desde este endpoint.

---

## 4. Descartar

En la misma pantalla, «Descartar» (`{"estado":"descartada"}`). No abre nada, así
que no pide una sesión reciente y vale también la clave de un administrador.

Un descarte **nunca** envía correo, aunque se pase `notificar: true`: el aviso
dice "ya puedes entrar", y mandárselo a alguien a quien se ha rechazado sería
peor que el silencio.

---

## Comprobaciones

- Todo cambio de estado queda en el log de auditoría encadenado
  (`solicitud_acceso.estado`), verificable con `scripts/verify_audit_chain.py`.
- Cada alta/baja dinámica deja `access_grant.granted`/`access_grant.revoked` con
  el `user_id` del administrador —o la regla, como actor— y el id de la
  concesión, sin copiar el email o dominio al detalle del audit log.
  `access_grants` guarda quién concedió (`granted_by`, o `granted_by_rule` si fue
  una regla) y quién revocó (`revoked_by`). Reenviar el aviso deja
  `access_grant.notified`, con `outcome` según saliera o no.
- El correo a la persona registra sólo el **dominio** del destinatario
  (`solicitud_acceso_aviso_persona`), nunca la dirección completa. Desde GitHub
  Actions, ni el dominio: ese log es público.
- Reenviar el formulario con el mismo email **no** crea una fila nueva mientras
  la anterior siga pendiente: se actualiza la que ya había.

## Ficheros

- `api/routes/admin_solicitudes.py` — la cola, el cambio de estado, conceder con o
  sin solicitud, reenviar el aviso, revocar y los invitados sin acceso.
- `db/access_grants.py` — las concesiones: conceder (con la solicitud si la hay, en
  una transacción), revocar, listar y la consulta que hace el login.
- `services/access_grants.py` — quién puede entrar, y qué invitados no.
- `services/concesion_automatica.py` — la regla automática, para solicitudes e invitados.
- `services/organizations.py` — invitar, que la pone en marcha.
- `shared/concesiones_acceso.py` — correo público y desechable: lo que no se
  concede como dominio ni concede la regla.
- `services/solicitudes_acceso.py` — qué dicen los avisos y a quién.
- `api/routes/publico_solicitudes.py` — la entrada del formulario y los dos avisos.
- `db/solicitudes_acceso.py` — la persistencia de la cola.
