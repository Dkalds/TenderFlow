---
rfc: 2026-12-31-retirada-tacrc
title: "Retirada de las resoluciones del TACRC: conector, avisos, pantallas y `GET /resoluciones`"
issue: "(sin issue: la pidió el propietario el 2026-12-31)"
author: agent:claude-code
date: 2026-12-31
status: partially-implemented
evidence: "Fase 1 en el árbol: sin conector ni avisos ni pantallas, y `[DEPRECADO 2027-04-01]` en api/routes/resoluciones.py. La fase 2, borrar la ruta y retirar la tabla, es a partir del 2027-04-01."
retirada_propuesta: 2027-04-01
related:
  - "[[ADR-047-ampliar-contraer-y-ensayar]]"
  - "[[2026-12-30-rfc-borrar-lo-retirado]]"
---

## Contexto

El conector leía el índice del Pleno del Tribunal Administrativo Central de Recursos
Contractuales. Estado de producción el 2026-12-31:

- 19 resoluciones guardadas en `resoluciones_recurso`, ninguna enlazada a un expediente.
- 0 filas de tipo `recurso` en `contrato_eventos` y 0 documentos de esa fuente: ni la
  pestaña «Recursos», ni el aviso, ni el PDF adjunto han enseñado nunca nada.

El tribunal dicta unas 1.900 resoluciones al año. Las demás solo se encuentran con su
buscador, que exige Cloudflare Turnstile, una comprobación de que quien consulta es una
persona. No se esquiva, y no hay un listado abierto que la sustituya. El propietario
decidió quitar la funcionalidad entera.

## Por qué necesita un RFC

`GET /api/v1/resoluciones` es contrato público (`api/contrato_publico.py`) y quitarla es
incompatible (AGENTS.md §5). Borrar `resoluciones_recurso` no tiene vuelta atrás.

## Decisión

**Fase 1 — 2026-12-31.** Se borra todo menos la ruta y el esquema:

- El conector, su paso en `scrape-daily.yml` y en `daily_atom`, `TACRC_INDEX_URL` y el host
  `www.hacienda.gob.es` de la lista de descargas por defecto.
- El tipo de evento `licitacion.recurso`, con su campana, su correo, su webhook y su
  ajuste. Es la única parte del contrato público que se quita sin los 90 días de aviso:
  nunca se emitió, así que nadie pierde una entrega. Un webhook que ya lo tuviera sigue
  funcionando con sus demás eventos; crear uno con él, o enviarlo al editar la lista de
  eventos, devuelve 422.
- La pestaña «Recursos» del inspector y su bloque en la ficha y en la oportunidad.
- El subtipo `recurso` de las novedades del Resumen.

`GET /resoluciones` responde lo mismo que antes, con lo ya guardado, y envía `Deprecation`,
`Sunset: Thu, 01 Apr 2027 00:00:00 GMT` y el `Link` a este RFC. No tiene sucesora.

`/cobertura` declara la fuente «Fuera de alcance» (`shared/fuentes.py`), para que quien la
buscara sepa que ya no está y por qué.

**Fase 2 — a partir del 2027-04-01**, en un PR con la etiqueta `api-breaking` que cite este
RFC:

- Se borran `api/routes/resoluciones.py`, `db/resoluciones.py` y sus líneas en
  `api/contrato_publico.py`, `api/superficie_congelada.txt` y
  `tests/fixtures/rutas_clave_organizacion.txt`.
- La tabla se renombra a `retirada_resoluciones_recurso` y se borra a los 30 días, con el
  camino de [ADR-047](../adr/ADR-047-ampliar-contraer-y-ensayar.md) y el
  [RFC de borrar lo retirado](2026-12-30-rfc-borrar-lo-retirado.md).

## Qué se conserva

- `"tacrc"` en `Origen` (documentos): lo fija el `CHECK` de una migración ya integrada.
- Las filas de `ingestion_cursors` y `source_ingestion_health`: son historial, y la
  frescura de fuentes y el healthcheck saltan las que están fuera de alcance.
- Las de `failed_extractions`. Si alguna quedara abierta al desplegar, la siguiente pasada
  de `scheduler/dlq_retry.py` la cierra sin avisar.

## Alternativas descartadas

- **Dejar el índice del Pleno.** Son 19 resoluciones doctrinales que no casan con ningún
  expediente del corpus: una pestaña siempre vacía.
- **Apagar la fuente y conservar el código.** Deja pantallas, avisos y un ajuste que
  prometen algo que no puede ocurrir.
- **Borrar la ruta hoy.** Es lo que el contrato público no permite sin aviso.

Si el tribunal publica un listado abierto, el conector se recupera del historial de git:
`git log --diff-filter=D -- scraper/connectors/tacrc.py`.
