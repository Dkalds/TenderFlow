---
tags: [integraciones, webhooks, seguridad]
---

# Webhooks: formatos (JSON, Slack, Teams), firma y rotación del secret

Cada entrega de Outvey —evento del catálogo, `ping` de prueba o reintento—
es un `POST` con cuerpo JSON y tres cabeceras de autenticidad calculadas con
el `secret` del webhook. El `secret` se devuelve **una sola vez**: al crear el
webhook (`POST /api/v1/webhooks`) y al rotarlo
(`POST /api/v1/webhooks/{id}/rotate-secret`). No se almacena en claro y no hay
forma de volver a leerlo ([cómo se guarda](#cómo-se-guarda)).

## Formatos del cuerpo

Cada webhook tiene un `formato` que decide **cómo** se serializa el evento
(D13 del plan v2: plantillas sobre el webhook genérico, sin integración OAuth
por plataforma). Los tres valores y las plantillas viven en
[`shared/events.py`](../../shared/events.py) (`renderizar`); la lista vigente la
sirve `GET /api/v1/webhooks/event-types` en el campo `formatos`.

| `formato` | Para qué receptor | Cuerpo |
|---|---|---|
| `json` (por defecto) | Tu propio endpoint | `{event, data, timestamp}`: el payload del evento tal cual. |
| `slack_blocks` | Webhook entrante de un canal de Slack | Mensaje de Block Kit con `text` de respaldo. |
| `teams_adaptive_card` | Webhook entrante de un canal de Teams | Mensaje con una Adaptive Card 1.5 adjunta. |

Un webhook creado sin `formato` —o uno anterior a que existiera la columna—
recibe `json`. Si el valor guardado no se reconoce, la entrega **no se pierde**:
cae también a `json`. Las firmas y cabeceras son las mismas en los tres
formatos, aunque Slack y Teams no las verifican; solo le sirven a un receptor
propio.

### Crear un webhook con cada plantilla

Desde Equipo › Conexiones, eligiendo a dónde llega, o por API.
El `organization_id` es opcional: sin él, el webhook es de tu organización
personal. `event_types` acepta tipos del catálogo y comodines (`*`,
`pursuit.*`, `licitacion.*`…).

**Quién puede gestionarlos.** Solo `owner` y `admin` de la organización, para
leer, crear, editar, probar, rotar el secret y reenviar entregas. La URL de un
webhook entrante de Slack o Teams es un secreto portador (quien la tiene publica
en el canal), así que ni `member` ni `viewer` la leen. Cuando alguien sale de la
organización, se le retira, borra su cuenta o se la dan de baja, sus webhooks
(`created_by`: quien lo creó o, después, quien cambió su URL o lo reactivó) quedan
**inactivos**: un `owner` o `admin` los revisa y los reactiva con
`PATCH {"active": true}`, y pasa a responder de ellos.

**Lo que es de una sola persona.** Un favorito privado, una empresa vigilada en
privado, un aplazamiento del Radar o lo que avisa una regla privada no salen
por el webhook de un equipo ni por los globales. Sí por el de la organización
personal de quien lo guardó.

```bash
# Tu endpoint: JSON crudo (el formato por defecto; el campo puede omitirse)
curl -X POST https://<api>/api/v1/webhooks \
  -H "X-API-Key: <clave con scope admin>" -H "Content-Type: application/json" \
  -d '{"name": "erp", "url": "https://erp.example.com/hooks/outvey",
       "event_types": ["pursuit.*"], "formato": "json"}'

# Slack: la URL es la del webhook entrante que creas en la app de Slack del canal
curl -X POST https://<api>/api/v1/webhooks \
  -H "X-API-Key: <clave con scope admin>" -H "Content-Type: application/json" \
  -d '{"name": "canal-licitaciones", "url": "https://hooks.slack.com/services/...",
       "event_types": ["pursuit.*", "adjudicacion.*"], "formato": "slack_blocks"}'

# Teams: la URL es la del webhook entrante (o flujo de Workflows) del canal
curl -X POST https://<api>/api/v1/webhooks \
  -H "X-API-Key: <clave con scope admin>" -H "Content-Type: application/json" \
  -d '{"name": "equipo-ofertas", "url": "https://<url-del-webhook-entrante-del-canal>",
       "event_types": ["pursuit.*"], "formato": "teams_adaptive_card"}'
```

El formato se cambia después con `PATCH /api/v1/webhooks/{id}` y
`{"formato": "slack_blocks"}`. Antes de activarlo, `POST
/api/v1/webhooks/{id}/ping` envía un evento `ping` **en el formato del
webhook**: es la forma de comprobar que la tarjeta llega y se pinta.

**Allowlist en producción.** En `prod` y `staging` los webhooks salientes solo
van a hosts listados en `WEBHOOK_ALLOWED_HOSTS`; sin esa variable, el alta se
rechaza y los eventos esperan sin salir, y no cuenta como fallo del receptor.
Para Slack o Teams, el host de la URL que te da la plataforma (`hooks.slack.com`
en Slack) tiene que estar en la lista.

### Ejemplos de cuerpo

Los tres son el mismo evento —`pursuit.assigned` con el payload de
`tests/test_s4_plantillas_webhook.py`— renderizado por `renderizar`. Ese test
valida las dos plantillas contra `tests/fixtures/block_kit_schema.json` y
`tests/fixtures/adaptive_cards_schema.json`.

`json`:

```json
{
  "event": "pursuit.assigned",
  "data": {
    "pursuit_id": 42,
    "licitacion_id": "PLACSP:2026/000123",
    "titulo": "Servicios de mantenimiento SAP",
    "organization_id": 7,
    "responsible_user_id": 3,
    "actor_user_id": 1
  },
  "timestamp": "2026-09-06T08:00:00+00:00"
}
```

`slack_blocks` (campos del payload en orden alfabético; `text` es lo que Slack
enseña en la notificación del móvil y en los clientes que no pintan bloques):

```json
{
  "text": "Te han asignado una oportunidad: Servicios de mantenimiento SAP",
  "blocks": [
    {
      "type": "header",
      "text": {
        "type": "plain_text",
        "text": "Te han asignado una oportunidad: Servicios de mantenimiento SAP"
      }
    },
    {
      "type": "section",
      "fields": [
        {"type": "mrkdwn", "text": "*actor_user_id*\n1"},
        {"type": "mrkdwn", "text": "*licitacion_id*\nPLACSP:2026/000123"},
        {"type": "mrkdwn", "text": "*organization_id*\n7"},
        {"type": "mrkdwn", "text": "*pursuit_id*\n42"},
        {"type": "mrkdwn", "text": "*responsible_user_id*\n3"},
        {"type": "mrkdwn", "text": "*titulo*\nServicios de mantenimiento SAP"}
      ]
    },
    {
      "type": "context",
      "elements": [
        {
          "type": "mrkdwn",
          "text": "Outvey · pursuit.assigned · 2026-09-06T08:00:00+00:00"
        }
      ]
    }
  ]
}
```

`teams_adaptive_card`:

```json
{
  "type": "message",
  "attachments": [
    {
      "contentType": "application/vnd.microsoft.card.adaptive",
      "contentUrl": null,
      "content": {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.5",
        "body": [
          {
            "type": "TextBlock",
            "text": "Te han asignado una oportunidad: Servicios de mantenimiento SAP",
            "weight": "Bolder",
            "size": "Medium",
            "wrap": true
          },
          {
            "type": "FactSet",
            "facts": [
              {"title": "actor_user_id", "value": "1"},
              {"title": "licitacion_id", "value": "PLACSP:2026/000123"},
              {"title": "organization_id", "value": "7"},
              {"title": "pursuit_id", "value": "42"},
              {"title": "responsible_user_id", "value": "3"},
              {"title": "titulo", "value": "Servicios de mantenimiento SAP"}
            ]
          },
          {
            "type": "TextBlock",
            "text": "Outvey · pursuit.assigned · 2026-09-06T08:00:00+00:00",
            "isSubtle": true,
            "spacing": "Small",
            "wrap": true
          }
        ]
      }
    }
  ]
}
```

En Slack y Teams los valores del payload se aplanan a texto (listas separadas
por comas, objetos como `clave=valor`), se omiten los vacíos, se recortan a
300 caracteres y se pintan como mucho ocho. El encabezado es el título del
evento en el catálogo seguido de `titulo`, `licitacion_id`, `id_externo` o
`rule_id` del payload, el primero que exista.

Los valores salen **escapados**: en Slack `&`, `<` y `>` (un `<https://…|texto>`
o un `<!channel>` en `empresa` o `titulo` se ve como texto, no como enlace ni
mención) y en Teams los caracteres de Markdown (`\`, `` ` ``, `*`, `~`, `[`, `]`).
El formato `json` no cambia.

## Eventos de avisos sobre lo que sigues

Los reparte el despachador del outbox (`scheduler/jobs/event_dispatch.py`),
que corre en cada pasada del cierre (paso `event_dispatch`, cada cuatro horas)
y, a demanda, en cuanto una persona provoca un evento que alguien espera ya
—abrir una oportunidad, cambiar su estado, decidirla o asignarla
(`pursuit.created`, `pursuit.state_changed`, `pursuit.decided`,
`pursuit.assigned`), o una solicitud de acceso (`solicitud_acceso.creada`)—:
esos salen en segundos, no en la siguiente pasada.
Todos llevan `organization_id` y sólo llegan a los webhooks de esa
organización (más los globales sin dueño). Los eventos de instancia, sin
organización (`solicitud_acceso.creada`, y `watchlist_match`, la watchlist de
instancia, que conserva su nombre anterior al catálogo), llegan
**solo** a los webhooks globales. `watchlist_match` sale, como siempre, una
vez por destinatario con coincidencias nuevas en sus entradas `immediate`,
siempre en formato `json`, y trae `recipient`, `total_matches` y `entries`
(`cpv_prefix`, `keyword`, `matches` y, desde 2026-11, `entry_id`).
La lista completa y vigente es la de
`GET /api/v1/webhooks/event-types`; esta tabla describe los que avisan de algo
que pasó en un expediente, una cuenta o un competidor que la organización
vigila.

| Evento | Cuándo sale | Campos que siempre trae |
|---|---|---|
| `licitacion.cambiada` | Cambia estado, importe, plazo, fin, duración, CPV o URL de un expediente que sigue el equipo: un favorito compartido con la organización o una oportunidad abierta. Lo que solo es favorito privado de alguien no sale al equipo. | `id_externo`, `changed_fields`, `valores` (`{campo: {antes, despues}}`, menos en `basado_nuevo`), `history_id`, `subtipo`, `aviso_titulo` |
| `licitacion.documento_nuevo` | Aparece un adjunto nuevo en un expediente que sigue el equipo, con el mismo criterio que `licitacion.cambiada`. El mismo pliego con el token de la URL rotado **no** cuenta (identidad por `source_hash`). | `id_externo`, `documento_id`, `tipo` (`legal`, `technical`, `additional`), `filename` |
| `licitacion.relanzada` | Parece que vuelve a salir un expediente que seguía el equipo y que quedó desierto o se anuló, con el mismo criterio que `licitacion.cambiada`; cuenta también la oportunidad que se cerró porque quedó desierto. Ninguna fuente publica ese enlace: se deduce del órgano, el título y el presupuesto. Uno por concurso, aunque la nueva salga por dos fuentes, mientras admite ofertas. | `id_externo` (la nueva), `anterior_id`, `motivo` (`desierto`, `desistimiento`, `renuncia`, `sin_adjudicar` o `anulada`), `titulo`, `aviso_titulo`, `aviso_detalle` |
| `competidor.adjudicacion_en_mi_segmento` | Una empresa que alguien vigila y comparte con la organización gana en un órgano de una de las cuentas de la organización, o en un CPV (4 dígitos) donde tiene oportunidades abiertas. Uno por organización, empresa y expediente; si solo se vigila en privado, no sale al equipo. Con `motivo=cuenta`, `referencia` es el nombre de la cuenta. | `id_externo`, `empresa_id`, `empresa`, `motivo` (`cuenta` u `oportunidad_abierta`), `referencia` |
| `cuenta.publicacion_nueva` | Entra en el corpus un expediente de cualquiera de los órganos de una cuenta objetivo de la organización. | `id_externo`, `organo`, `cuenta_id`, `cuenta_nombre` |
| `cuenta.vencimiento_proximo` | Un contrato adjudicado de un órgano de una cuenta entra en los seis meses previos a su fecha de fin (fin publicado o estimado por duración). Una vez por fecha de fin: una prórroga vuelve a avisar. | `id_externo`, `organo`, `cuenta_id`, `cuenta_nombre`, `fecha_fin` |
| `renovacion.en_segmento` | Contratos adjudicados del segmento de una regla de seguimiento compartida con el equipo cruzan los 12, 6 o 3 meses previos a su fecha de fin; los de una regla privada no salen al equipo. Uno por regla con todos ellos, como mucho cada siete días; no trae los que a seis meses ya contó `cuenta.vencimiento_proximo` con esa misma fecha de fin, ni los de la cartera propia que ya avisa a su responsable (`pursuit.cartera_vence`). | `rule_id`, `titulo` (nombre de la regla), `total`, `contratos` (los diez primeros: `licitacion_id`, `titulo`, `organo`, `adjudicatarias` con `empresa` e `importe_adjudicado`, `fecha_fin`, `fecha_fin_origen` y `ventana_meses`), `importe_base` (`sin_iva`), `enlace` (ruta de la consola), `aviso_titulo` y `aviso_detalle` |
| `plazo.recordatorio` | Se acerca el plazo de presentación (30, 7 o 1 días) o el de recurrir los pliegos (5 o 1) de una oportunidad abierta o de un favorito compartido con la organización; y, de la oportunidad, su próxima acción (7, 1 o el mismo día) o cualquier otro plazo de su pliego (7 o 1). Lo que es de una sola persona, un favorito privado o un aplazamiento del Radar, no sale al equipo. | `id_externo`, `licitacion_id`, `aviso` (qué plazo, a cuántos días y cuándo vence), `titulo`, `aviso_titulo`, `detalle` |
| `renovacion.en_ventana` | A 30, 7 y 1 días del fin de contrato de un favorito compartido con la organización; el de un favorito privado no sale al equipo. | Los de `plazo.recordatorio`, más `fecha_fin` |

**Cuentas de varios órganos.** Desde 2026-09-25 una cuenta es un cliente con
uno o varios órganos de contratación (el Ayuntamiento de Madrid contrata a
través de seis). En los avisos de cuenta, `organo` es el órgano que publicó y
`cuenta_nombre` el cliente al que pertenece; en una cuenta de un solo órgano
son el mismo nombre. `cuenta_nombre` es un campo **añadido**: el resto del
payload no cambia de forma.

Los dos avisos de cuenta salen del mismo universo que la ficha de la cuenta:
el analítico, sin las fuentes regionales que traen el censo entero de su
comunidad (`pscp_observed`) y sin duplicados confirmados. Un órgano catalán
en una cuenta no avisa de todo lo que publique en PSCP.

**`subtipo` y `aviso_titulo`.** Los avisos de `licitacion.*` traen el nombre
de lo que pasó, calculado por `services/avisos.py`: `subtipo` es uno de
`anulado`, `desierto`, `plazo_ampliado`, `plazo_acortado`,
`importe_corregido`, `adjudicado`, `documento_nuevo`, `basado_nuevo` o `cambio`
(el genérico, cuando el cambio no encaja en ninguno), y `aviso_titulo` es el
titular legible («Plazo ampliado al 12/10/2026»). Son campos **añadidos**: el
resto del payload de `licitacion.cambiada` no cambia de forma.

**`basado_nuevo`.** Ha aparecido un contrato basado que su fuente enlaza con un
acuerdo marco o un sistema dinámico que sigue el equipo. Sale como
`licitacion.cambiada` del marco, con `changed_fields: ["contrato_basado"]`,
`history_id` nulo y un campo más, `basado_id`, que es el expediente nuevo. No trae
`valores`: en el marco no ha cambiado ningún dato.

**`seguidores`.** El despachador usa a quién avisa la campana (`user_id`,
`organization_id` y, en los favoritos antiguos, una clave opaca derivada del
correo) para decidir los avisos personales, pero **no sale en el cuerpo del
webhook**. `licitacion.cambiada` se escribe una vez por organización, con
solo sus seguidores. Hasta 2026-11 el cuerpo llevaba `seguidores`, y con ellos
los de las demás organizaciones: si tu receptor lo leía, ya no está.

**Preferencias personales y webhooks de organización.** Un webhook es una
suscripción de la organización (la tabla `webhooks` no tiene `user_id`), y la
preferencia de Mi perfil › Avisos es de cada persona, por `(tipo,
canal)`. Como el aviso sale entero o no sale, el canal `webhook` no puede
filtrar destinatario a destinatario como hacen la campana y el correo; la regla
es el **opt-out unánime**:

- Solo afecta a los eventos con `webhook_en_ajustes` en `shared/events.py`: hoy
  `pursuit.task_due`, `pursuit.mentioned`, `pursuit.cartera_vence` y
  `organizacion.documento_caduca`. El resto sale por la suscripción sin mirar
  preferencias, aunque su campana y su correo sí se elijan en Avisos: muchos
  tienen un solo destinatario, y lo que esa persona prefiera no puede cortar la
  integración del equipo.
- El webhook **no** recibe el aviso solo si **todos** sus destinatarios lo
  apagaron para el canal Webhook. Basta uno que lo tenga encendido, o que nunca
  haya tocado el ajuste, para que salga.
- Quien no ha dicho nada cuenta como encendido, que es también lo que pinta la
  pantalla. Lo que la persona no dijo lo decide la suscripción de la
  organización, que sí lo pidió.
- El webhook no tiene digest, así que Avisos solo ofrece encenderlo o
  apagarlo. Una preferencia antigua de «Resumen diario» vale como encendido.
- Un fallo al leer las preferencias no silencia: el aviso sale, como si nadie
  hubiera dicho nada, y queda un aviso en el log.
- Un aviso bloqueado no deja fila en `webhook_deliveries` (no hubo intento de
  entrega); el despachador lo registra en el log como
  `event_dispatch_webhook_apagado_en_ajustes`.

**Eventos viejos.** Un evento que se atascó a medias, o que avisa de algo que vence mañana
o antes (`vence`), caduca a las `EVENT_DISPATCH_MAX_AGE_HOURS` horas (48 por defecto), y
otro al que no le ha llegado el turno, a los siete días: salvo las alertas de reglas, que no
caducan, un receptor no recibirá un aviso de hace más de una semana.

## Caducidad de la documentación acreditativa

| Evento | Cuándo sale | Campos que siempre trae |
|---|---|---|
| `organizacion.documento_caduca` | Un documento del perfil de capacidad de la organización cruza un umbral: 60, 30 o 7 días antes de su `vigente_hasta`, o al caducar (`umbral` = `0`). Una vez por umbral y por documento con esa vigencia; renovarlo con otra fecha vuelve a avisar. Lo escribe el paso diario `documentacion_avisos` del cierre. | `organization_id`, `documento_id` (estable para el documento y su vigencia), `documento`, `tipo` (`certificacion_tecnica`, `corriente_aeat`, `corriente_seguridad_social`, `rolece` o `clasificacion_empresarial`), `categoria` (`tecnica` o `administrativa`), `vigente_hasta`, `umbral`, `dias_restantes` (negativo si ya caducó) y `aviso_titulo` |

Los destinatarios (`seguidores`, que no viajan en el cuerpo) son el propietario y los administradores activos: quienes
pueden renovar el documento y cambiar el perfil. Es un evento con
`webhook_en_ajustes`, así que le aplica el opt-out unánime de arriba.

## Ciclo de vida de una oportunidad

Salen **solo por webhook** (ni campana ni correo) y los escribe el
repositorio de oportunidades en la misma transacción que el cambio: si el
cambio se revierte, el evento no sale. Un reintento con la misma
`X-Idempotency-Key` no publica otro. Los payloads los construye
`shared/events.py` (`payload_creacion_pursuit` y
`eventos_de_cambio_pursuit`).

| Evento | Cuándo sale | Campos que siempre trae |
|---|---|---|
| `pursuit.created` | Se abre una oportunidad (expediente completo o un lote). | `pursuit_id`, `licitacion_id`, `organization_id`, `lote_numero` (`null` si es el expediente completo), `titulo`, `estado` (`identified`) |
| `pursuit.state_changed` | Cambia el `status` de la oportunidad. Guardar el mismo estado no publica nada. | Los cinco primeros de `pursuit.created`, más `estado_anterior` y `estado_nuevo` |
| `pursuit.decided` | La decisión pasa a `go` o `no_go`. Volver a `pending` no es una decisión y no publica nada. | Los cinco primeros de `pursuit.created`, más `decision` |

`titulo` es el del expediente, recortado a 80 caracteres. El motivo de la
decisión (`decision_reason`) **no viaja**: es texto libre para el equipo y el
webhook lo entrega a un sistema de terceros. Por lo mismo, `pursuit.mentioned`
dice en qué comentario se mencionó a alguien (`comment_id`), no su texto.
Tampoco viaja ningún correo.

## Cabeceras

| Cabecera | Contenido | Para qué |
|---|---|---|
| `X-Webhook-Signature` | `sha256=<hex>`, con `hex = HMAC-SHA256(secret, cuerpo)` | Firma **v1**, sin cambios: la que ya verifican los receptores existentes. No protege contra replay. |
| `X-Webhook-Timestamp` | Segundos Unix (entero) de la entrega original | El sello que la firma v2 liga al cuerpo. |
| `X-Webhook-Signature-V2` | `v2=<hex>`, con `hex = HMAC-SHA256(secret, "{timestamp}." + cuerpo)` | Firma **v2**: la misma clave, pero sobre el sello y el cuerpo. Verificarla más la ventana de tiempo cierra el replay. |
| `X-Webhook-Event` | Tipo de evento (`pursuit.created`, `ping`…) | Enrutar sin parsear el cuerpo. |
| `X-Webhook-Delivery` | Identificador de la entrega (en todos los eventos; no en el `ping`) | Deduplicar: un reintento repite el mismo valor. |

La firma v2 se calcula sobre los **bytes crudos** del cuerpo tal como llegan,
precedidos del sello y un punto (`.`), en ASCII. No re-serialices el JSON
antes de verificar: cualquier cambio de orden de claves o de espacios daría
otra firma.

### Reintentos

Una entrega que falla se reintenta con backoff (hasta seis intentos, ver
`shared/webhook_retry.py`). Vale para todos los eventos, también los del
catálogo que reparte el despachador del outbox: desde 2026-10 los dos caminos
salen por la misma función (`db/webhooks.py::entregar_firmado`); antes una
entrega del outbox que fallaba no se reintentaba. El reintento reenvía **el mismo cuerpo, el mismo
`X-Webhook-Delivery` y el mismo `X-Webhook-Timestamp`** que el primer intento,
así que las dos firmas son idénticas en todos los intentos. Consecuencia para
la ventana de replay: un reintento tardío (el sexto cae a unos treinta minutos
del evento) llega con un sello más viejo que la ventana de cinco minutos. Si
quieres aceptar reintentos, deduplica por `X-Webhook-Delivery` y aplica la
ventana solo a identificadores que no hayas visto; si prefieres rechazarlos,
la ventana estricta es una decisión válida — Outvey los reintentará hasta
agotar el cupo y desactivará el webhook.

Al desactivar un webhook no sale nada más hacia esa dirección, tampoco los
reintentos: lo que estuviera pendiente queda como fallido en el historial, y se
puede reenviar a mano después de volver a activarlo; antes, el reenvío
responde `409`.

## Verificar una entrega

1. Lee el cuerpo como bytes, sin decodificar ni parsear todavía.
2. Toma `X-Webhook-Timestamp`; rechaza si no es un entero o si
   `|ahora - timestamp| > 300` segundos.
3. Calcula `HMAC-SHA256(secret, f"{timestamp}." + cuerpo)` y compáralo con el
   hex de `X-Webhook-Signature-V2` (sin el prefijo `v2=`) con una comparación
   de tiempo constante.
4. Solo entonces parsea el JSON y procesa el evento. Responde `2xx` rápido:
   la entrega tiene un timeout de cinco segundos.

Un receptor que solo verifique `X-Webhook-Signature` (v1) sigue funcionando,
pero no está protegido contra replay: migra a la v2 cuando puedas.

### Python

```python
import hashlib
import hmac
import time

VENTANA_S = 300


def verificar(secret: str, cabeceras: dict[str, str], cuerpo: bytes) -> bool:
    """True si la entrega es auténtica y reciente. `cuerpo` son los bytes crudos."""
    try:
        timestamp = int(cabeceras["X-Webhook-Timestamp"])
    except (KeyError, ValueError):
        return False
    if abs(time.time() - timestamp) > VENTANA_S:
        return False
    esperada = hmac.new(
        secret.encode("utf-8"), f"{timestamp}.".encode("ascii") + cuerpo, hashlib.sha256
    ).hexdigest()
    recibida = cabeceras.get("X-Webhook-Signature-V2", "").removeprefix("v2=")
    return hmac.compare_digest(esperada, recibida)
```

Con FastAPI: `cuerpo = await request.body()`; con Flask: `request.get_data()`.
Las cabeceras HTTP no distinguen mayúsculas — normaliza el acceso si tu
framework no lo hace.

### Node

```js
const crypto = require("node:crypto");

const VENTANA_S = 300;

// `cuerpo` es un Buffer con los bytes crudos (express.raw({ type: "*/*" })).
function verificar(secret, cabeceras, cuerpo) {
  const timestamp = Number.parseInt(cabeceras["x-webhook-timestamp"], 10);
  if (!Number.isInteger(timestamp)) return false;
  if (Math.abs(Date.now() / 1000 - timestamp) > VENTANA_S) return false;

  const esperada = crypto
    .createHmac("sha256", secret)
    .update(`${timestamp}.`)
    .update(cuerpo)
    .digest();
  const recibida = Buffer.from(
    String(cabeceras["x-webhook-signature-v2"] || "").replace(/^v2=/, ""),
    "hex",
  );
  return recibida.length === esperada.length && crypto.timingSafeEqual(esperada, recibida);
}
```

No uses `express.json()` delante del verificador: parsea y descarta los
bytes originales. Monta `express.raw()` en la ruta del webhook y parsea el
JSON después de verificar.

## Rotar el secret

```
POST /api/v1/webhooks/{id}/rotate-secret
→ 200 {"id": 42, "secret": "<nuevo>", "rotated_at": "2026-09-14T10:00:00+00:00"}
```

Mismo alcance que `PATCH` y `DELETE`: el webhook tiene que pertenecer a la
organización activa (`?organization_id=` opcional; por defecto, la personal) y
el principal necesita permiso de escritura en ella. Con API key, el scope es
`admin`, como el resto de `/webhooks`. La rotación queda en el registro de
auditoría como `webhook.secret_rotated`.

**El secret anterior deja de valer en el mismo instante.** No hay periodo de
gracia ni doble firma: la entrega siguiente ya sale firmada con el nuevo.
Orden recomendado para no perder eventos:

1. `PATCH /api/v1/webhooks/{id}` con `{"active": false}` (opcional; las
   entregas que fallen la verificación entrarían en reintento igualmente).
2. `POST /api/v1/webhooks/{id}/rotate-secret` y carga el `secret` de la
   respuesta en el receptor.
3. `POST /api/v1/webhooks/{id}/ping` para comprobar que el receptor verifica
   con el nuevo — el ping sale con las mismas cabeceras que una entrega real.
4. `PATCH` con `{"active": true}`.

Un webhook anterior a la derivación de secretos (RFC 049, secret en claro en
la base de datos) sale de la rotación ya derivado: es la «rotación manual»
que aquel RFC dejaba pendiente.

### Cómo se guarda

La rotación no introduce columnas. La derivación original
(`HMAC(clave_maestra, "webhook-v1:{id}")`) es determinista y por eso no se
podía rotar: la rotación añade **material aleatorio por webhook**, guardado en
la misma columna `secret` dentro del sentinel (`derived:v2:<material>`), y lo
mete en el contexto de derivación (`"webhook-v2:{id}:{material}"`). El material
solo no firma nada —hace falta la clave maestra, que sigue fuera de la base de
datos—, así que la garantía de RFC 049 se conserva. Helpers en
`shared/crypto.py`; el `UPDATE` en `db/repositories/webhooks.py::WebhookRepository.rotate_secret`.
