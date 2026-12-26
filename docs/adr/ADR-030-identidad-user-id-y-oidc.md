---
id: ADR-030
title: "La identidad interna es `user_id`; los proveedores OIDC son intercambiables"
status: accepted
date: 2026-09-06
deciders: "Daniel Kalitovics"
superseded_parcialmente_por: "[[ADR-037-correo-acreditado-y-vinculacion-por-proveedor]]"
related:
  - "[[ADR-015-identidad-tenderflow]]"
  - "[[ADR-022-frontera-de-persistencia]]"
tags: [adr]
---

# ADR-030 — La identidad interna es `user_id`; los proveedores OIDC son intercambiables

- **Estado:** aceptado — **§C revisado** por
  [ADR-037](ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md): el
  correo de un proveedor solo cuenta si el proveedor lo acredita (Entra con
  `xms_edov`), y dos proveedores con el mismo correo ya no son por eso el mismo
  `users.id`.
- **Fecha:** 2026-09-06
- **Relacionado:** [ADR-015](ADR-015-identidad-tenderflow.md) (identidad del
  *producto*, no del usuario), [ADR-022](ADR-022-frontera-de-persistencia.md)
- **Implementa:** S1.2 y S1.4 de
  [docs/plans/2026-09-plan-arquitectura-v2.md](../plans/2026-09-plan-arquitectura-v2.md),
  T4 de ese mismo plan, y fija la regla de propiedad del dato que
  C2.2 del [plan complementario](../plans/2026-09-plan-arquitectura-v2-complementario.md)
  necesita para borrar una organización

---

## Contexto

Hoy conviven dos identificadores de usuario:

- **`users.id`**, la clave real, que usan sesiones, membresías y auditoría.
- **`user_key`**, la clave opaca `sha256(email o key_hash)[:16]` que
  `shared/identity.user_key_from_email` deriva y que usan `watchlist_items`,
  `watchlist_rules`, `user_profiles`, `competitive` y compañía.

`user_key` se eligió cuando no había tabla de usuarios y la única identidad era
el email de una API key. Hoy tiene tres consecuencias:

1. **Cambiar de email pierde los datos.** Un usuario que cambia de correo
   estrena `user_key` y con él favoritos, reglas, vistas y descartes.
2. **El borrado GDPR es por derivación**, no por clave. `services/gdpr.py`
   documenta el bug que costó descubrirlo.
3. **Colisiona con OAuth.** El mismo humano entrando por Google y por
   contraseña puede resolver a dos claves si el email difiere en mayúsculas o
   en alias.

En paralelo, el login OAuth está cableado a Google dentro de
`api/routes/auth.py`: los `client_id`, el documento de descubrimiento y el
mapeo de claims viven en el flujo, no en una tabla. Añadir Microsoft Entra ID
—que un partner ya pidió— significaría duplicar el flujo entero.

---

## Decisión

### A. `users.id` es la identidad interna. `user_key` está en retirada

Toda tabla con dato de usuario tiene o tendrá `user_id INTEGER REFERENCES
users(id)`. La migración es en tres tiempos, y este ADR fija los tres:

| Fase | Qué | Dónde |
|---|---|---|
| 1 | Ratchet: la lista de ficheros que usan `user_key` solo encoge; `user_key_from_email` marcada `@deprecated` | S1.4 |
| 2 | Columna `user_id` + backfill por email + **lectura dual**. **Hecho 2026-09-14 (v129)**: las nueve tablas que faltaban reciben la columna (FK `ON DELETE SET NULL`, índice), el backfill es SQL puro (`sha256(lower(btrim(email)))` reproduce `user_key_from_email`; equivalencia probada en `tests/test_user_id_cambio_email_integration.py`), y los repositorios leen por `user_id` —o por `user_key` sólo en las filas sin resolver— y escriben las dos columnas. Las PK/UNIQUE tecleados por `user_key` siguen ahí: los upserts localizan la fila por identidad antes de insertar. | T4 |
| 3 | `user_key` deja de escribirse; GDPR anonimiza por id; el ratchet llega a cero. **Empezada 2026-09-18 (v135)**: `user_profiles` y `radar_dismissals` pasan a PK por `user_id` (backfill previo y `RAISE` si alguna fila queda sin id o duplicada; la PK vieja queda como índice único de transición); `user_profiles` deja de escribir `user_key`; `radar_dismissals` la sigue escribiendo mientras `user_notifications` y `follows` se tecleen por ella; `log_event` recibe al autor como `actor`; ratchet 69 → 63. La retirada de `user_key` del webhook `watchlist_rule.matched` va por [RFC con ventana](../rfc/2026-09-18-rfc-retirar-user-key-payload-watchlist-rule-matched.md). **Segunda tanda 2026-10-25 (v162)**: `user_notifications` se teclea por `(user_id, licitacion_id, type)` (índice único parcial; el `UNIQUE` por clave se conserva para las filas sin id y para el código anterior durante el despliegue) y `insert_user_notification` deja de escribir `user_key` cuando conoce el id, así que ningún productor de alertas deriva ya la clave del correo; `shared.identity.actor_del_principal` es la convención única del autor en `audit_log` (id en texto; antes `webhooks`, `feedback` y `me` tenían tres copias, una con el correo); ratchet 59 → 53. `user_id NOT NULL` en esa tabla espera a que `watchlist_items` deje de admitir favoritos sin id. **Tercera tanda 2026-10-26 (v165)**: `notification_reads`, `user_event_prefs` y `saved_filters` con el mismo patrón —índice único parcial por `(user_id, notification_id | event_type | name)`, el `UNIQUE` por clave conservado como árbitro de las filas sin id— y sus escritores (`db/notifications.py`, `db/saved_filters.py`) dejan de escribir `user_key` cuando conocen el id; las marcas de lectura duplicadas por id se fusionan en la migración (son la misma marca), las preferencias y vistas duplicadas la abortan. Ratchet sin cambios (53): los ficheros que tocan esas tablas siguen leyendo en dual. `follows` y `pending_digests` esperan a `watchlist_*`: `follows` se cruza con sus tablas de origen por `user_key` (lecturas `*_desde_follows` y la paridad que es el gate de ADR-031) y `pending_digests` no tiene clave de usuario que re-teclear y su `user_key` alimenta el enlace de baja. | T4 |

La lectura dual de la fase 2 no es opcional: el backfill por email no puede
resolver el 100 % (API keys sin usuario, filas huérfanas), y una lectura que
solo mire `user_id` perdería en silencio lo que no resolvió.

### B. El proveedor de identidad es dato, no código

Los proveedores viven en una tabla (`google`, `microsoft`), cada uno con su
documento de descubrimiento OIDC. PKCE, `nonce` y `state` son idénticos para
todos; `access_grants` y la allowlist por dominio aplican igual.
`users.oauth_provider` guarda con cuál entró.

Un proveedor nuevo es una fila y un secreto, no un flujo nuevo.

**Solo OIDC.** SAML y SCIM quedan fuera de forma explícita: el
aprovisionamiento automático espera a que exista una organización que lo pida.

### C. Un email es un humano, normalizado antes de comparar

El email se normaliza (minúsculas, sin espacios) antes de resolver identidad,
en el único sitio donde se resuelve. Dos proveedores que devuelven el mismo
email normalizado son el mismo `users.id`.

> **Revisado por [ADR-037](ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md)
> (2026-10-23):** la última frase ya no rige. Una identidad no se vincula a una
> cuenta que entra con otro proveedor solo porque el correo coincide, y el
> correo de un proveedor solo cuenta si el proveedor lo acredita.

### D. Dato personal y dato corporativo tienen dueños distintos

Esta es la regla que el borrado de organización (C2.2) y el export GDPR
necesitan, y hasta hoy no estaba escrita:

| Clase | Ejemplos | Dueño | Al borrar el usuario | Al borrar la organización |
|---|---|---|---|---|
| **Personal** | perfil de scoring, favoritos, reglas, notas privadas, notificaciones, sesiones, API keys personales | el usuario | se anonimiza o se borra | sobrevive (se queda con el usuario) |
| **Corporativo** | oportunidades, comentarios, tareas, capacidades de la organización, plantillas go/no-go, API keys de organización | la organización | **sobrevive**, con el autor anonimizado | se borra con ella |
| **Auditoría** | `audit_log` | la plataforma | se conserva con actor anonimizado | se conserva |

Motivo: una oportunidad trabajada por tres personas no es dato personal de la
que se va, y borrarla al darse de baja destruiría trabajo de la organización.
Simétricamente, borrar la organización sí se lleva su dato corporativo, porque
sin ella no tiene dueño.

> **Precisado (2026-12-26, v203):** la persona tiene un perfil de scoring **por
> organización**, y la PK de `user_profiles` es `(user_id, organization_id)`. Con
> la PK de v135, solo `user_id`, guardar en una organización borraba el perfil de
> la otra. Sigue siendo dato personal: el export y el borrado de la cuenta los
> recorren todos. Al borrar una organización se borra el perfil que cada miembro
> tenía en ella —la FK es `ON DELETE CASCADE` desde v64— y sobreviven los demás.
> Los favoritos, reglas, vistas y avisos guardados en ella tienen la misma FK y
> hoy caen igual, en contra del «sobrevive» de la tabla: queda por decidir si
> cambia la FK o la regla. Quien solo **sale** de la organización no pierde el
> perfil: queda privado y lo recupera si vuelve.

> **Implementado para las API keys de organización (2026-12-26):** toda clave
> activa necesita un `user_id` (v183), así que la de una organización lleva el de
> un responsable, que pasa a otra persona cuando sale. Semántica completa en su
> [RFC](../rfc/2026-12-26-rfc-claves-de-organizacion.md).

`audit_log` registra actor y objetivo **sin copiar emails**: guarda ids. Un log
de auditoría que replica el dato personal que el borrado eliminó no es un log,
es una copia.

---

## Consecuencias

**A favor.** Cambiar de email deja de perder datos. El borrado GDPR es un
`DELETE`/`UPDATE` por clave, no una derivación. Un proveedor OIDC nuevo cuesta
una fila. El borrado de organización tiene una regla que no hay que inventar
caso a caso.

**En contra.** La fase 2 es una migración larga con lectura dual, y durante
ella hay dos caminos de lectura vivos. El ratchet de fase 1 es lo que impide
que esa ventana se haga permanente.

**Riesgo.** El backfill por email no resuelve el 100 %. Mitigación: lectura
dual mientras el ratchet no esté en cero, y un test de cambio de email que
comprueba que favoritos, reglas, vistas, descartes, notificaciones y
oportunidades sobreviven.
