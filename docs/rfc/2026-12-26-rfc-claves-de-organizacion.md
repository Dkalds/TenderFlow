---
rfc: 2026-12-26-claves-de-organizacion
title: "Claves de API de la organización: una integración del equipo no depende de quien la montó"
issue: "(sin issue: revisión de /ajustes pedida por el propietario el 2026-12-26)"
author: agent:claude-code
date: 2026-12-26
status: implemented
evidence: "api/routes/organization_api_keys.py, api/scopes.py (ScopeDeOrganizacion), shared/tenant_context.py (limitar_a_organizacion), db/repositories/api_keys.py (traspasar_claves_de_organizacion), tests/test_escenario_claves_de_organizacion.py"
related:
  - "[[ADR-030-identidad-user-id-y-oidc]]"
---

## Contexto

Hasta hoy toda clave de API creada desde la aplicación era personal. Se apaga
cuando su dueño cambia la contraseña, la recupera o borra la cuenta, y actúa con
su acceso a **todas** sus organizaciones. Para una integración con el CRM eso
falla de dos maneras: se cae el día que quien la montó cambia de contraseña o se
va, y alcanza organizaciones que no tienen nada que ver.

ADR-030 §D ya decía que las «API keys de organización» son dato corporativo:
sobreviven a su autor y se borran con la organización. `api_keys` tiene las
columnas `organization_id` y `created_by`, pero ninguna ruta las escribía ni la
autenticación las leía. Este RFC decide su semántica. No hay migración.

## Decisión

### 1. Quién

Las crean, listan, rotan y revocan el propietario y los administradores de la
organización, en Equipo › Integraciones, con sesión reciente (la misma
reautenticación que las claves personales). Crear, rotar y revocar quedan en el
rastro de la organización. Una organización personal no las tiene: ahí la clave
personal ya cumple.

| Operación | Ruta |
|---|---|
| Listar | `GET /api/v1/organizations/{id}/api-keys` |
| Crear | `POST /api/v1/organizations/{id}/api-keys` |
| Rotar | `POST /api/v1/organizations/{id}/api-keys/{key_id}/rotate` |
| Revocar | `DELETE /api/v1/organizations/{id}/api-keys/{key_id}` |

Con clave de API, esas rutas piden `organizations:manage`, que una clave de
organización no puede tener: no se administra a sí misma.

### 2. Qué alcanza

- **Permisos de una lista cerrada** (`ScopeDeOrganizacion`): leer licitaciones,
  análisis, competidores, empresas, datos, exportaciones y oportunidades, y
  escribir oportunidades. Nada de la cuenta de nadie ni de administración, y no
  existe `*`.
- **Una sola organización.** La autenticación ata la petición a la organización
  de la clave (`limitar_a_organizacion`) y `resolve_organization` rechaza
  cualquier otra, aunque el responsable pertenezca a varias.
- **Sin rutas personales.** Las que caen bajo un permiso permitido pero leen por
  persona responden 403: el calendario propio, lo nuevo «desde mi última visita»,
  los descartes del Radar, las empresas vigiladas, y la puntuación y su propuesta
  de pesos, que usan el perfil de cada uno. La lista es `_RUTAS_PERSONALES`, en
  `api/scopes.py`, y `tests/test_unit_rutas_clave_de_organizacion.py` falla ante
  una ruta nueva alcanzable que nadie haya clasificado.
- **Sin coste, documentos de la oferta ni biblioteca.** `/pursuits/{id}/costes`,
  `/pursuits/{id}/kit/documentos/…` y `/organizations/{id}/documentos` responden 403 a cualquier clave, también a las
  personales: solo con sesión (`solo_con_sesion`, en `api/scopes.py`). Llegaron
  después que las claves, y `pursuits:read` se concedió sin contar con el margen ni
  con los datos de quien firma. Por lo mismo, `/organizations/{id}/settings` les
  devuelve `datos_licitador` vacío, y lo que escriban no lo toca.
- **Como un miembro.** La clave no hereda el rol de su responsable. Con
  `pursuits:read` sí ve los nombres y correos de los miembros de su organización,
  igual que cualquiera de ellos.

### 3. De quién es

Toda clave activa necesita un `user_id` (v183). En una clave de organización es
su **responsable**, no su dueño; `created_by` guarda quién la creó y no cambia.

| Qué pasa | Clave personal | Clave de organización |
|---|---|---|
| Cambia o recupera la contraseña | se apaga | sigue |
| Sale del equipo o pierde el rol de gestión | sigue | pasa a otro propietario, o a un administrador si no queda ninguno |
| Borra o le anonimizan la cuenta | se apaga | igual que la fila anterior |
| No queda nadie que la gestione | — | se apaga |
| Se borra la organización | sigue | se borra con ella |

El traspaso ocurre en la misma transacción que la baja. Quien se fue pudo
quedarse con una copia del secreto, así que la lista lo avisa y propone rotarla.
No se rota sola: cortaría la integración, que es lo que se quería evitar.

**Límite conocido:** lo que escribe la integración (comentarios, oportunidades,
exportaciones) queda a nombre del responsable, porque toda escritura lleva un
`user_id`. Tras un traspaso, lo nuevo sale a nombre de la persona que la heredó.
Distinguir a la máquina de la persona pide una columna de autoría en cada tabla;
se hará si un cliente lo necesita para auditar.

### 4. Caducidad

La misma política que las personales: un año como máximo, y no hay claves
perpetuas. La sustituta de una rotación dura lo mismo que la original.

## Alternativas descartadas

- **Un usuario de servicio por organización.** Cuenta como persona en miembros,
  cuotas y RGPD, y habría que excluirlo de cada listado.
- **`user_id` nulo en estas claves.** Rompe la restricción de v183 y toda ruta
  que lee el principal; pide migración y no aporta aislamiento que no dé ya el
  límite por organización.
- **Apagarlas al irse su autor.** Es el fallo de partida.

## Compatibilidad

Aditivo: las claves personales y sus rutas no cambian. `GET /me/keys` deja fuera
las de organización, que antes no existían.

## Verificación

`tests/test_escenario_claves_de_organizacion.py` recorre crear, usar, no
alcanzar otra organización ni rutas personales, traspasar, rotar y revocar.
