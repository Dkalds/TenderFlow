---
id: ADR-014
title: "Integridad analítica del frontend"
status: accepted
date: 2026-06-22
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-007-services-domain-layer]]"
  - "[[ADR-013-jerarquia-materializaciones-analiticas]]"
tags: [adr]
---

# ADR-014 — Integridad analítica del frontend

* **Estado:** Aceptado
* **Fecha:** 2026-06-22
* **Deciders:** Daniel Kalitovics
* **Relacionados:** [ADR-007](ADR-007-services-domain-layer.md) (capa de servicios de dominio), [ADR-013](ADR-013-jerarquia-materializaciones-analiticas.md) (jerarquía de
  materializaciones analíticas), AGENTS.md §3.8 (frontend siempre vía API)
* **RFC origen:** meta-RFC de integridad analítica del frontend (2026-06-16, en el historial de git)

## Contexto

Un barrido página-por-página del dashboard (25 RFCs `2026-06-16-rfc-ux-*`) no
encontró bugs aislados sino **5 patrones sistémicos** que se repiten porque el
frontend asume responsabilidades que son del backend:

1. **Dato sintético presentado como real** — el cliente deriva granularidad o
   relaciones que el backend no entregó (heatmap Mes×Estado por producto de
   marginales; conteos diarios = serie semanal ÷ 7; "CCAA cubiertas" =
   `concentracion_top3 × 17`; aristas de grafo por "comparten CCAA").
2. **Agregación cliente sobre sample/lista parcial etiquetada como total** —
   sumar `?limit=500` o el top-50 y presentarlo como total del dataset.
3. **Estado de usuario en `localStorage` cuando necesita servidor** — reglas y
   frecuencias de alerta que ningún job puede leer → las alertas nunca se envían.
4. **Hardcode que rompe en despliegue** — `GRAFANA_URL="http://localhost:3001"`,
   `LOCAL_FLAGS`, `MOCK_USERS`.
5. **Señales infrautilizadas y falta de drill-down** — datos disponibles que no se
   usan para priorizar/accionar.

El invariante **§3.8** ("frontend siempre vía API") es necesario pero
insuficiente: una página puede consumir la API y aun así **fabricar** la analítica
que la API no le dio. Hace falta el corolario y un guardarraíl verificable.

## Decisión

Adoptar tres **invariantes de integridad analítica del frontend**, extensión
operativa de §3.8, y hacerlos **verificables en CI** (no solo documentados).

1. **El frontend no fabrica analítica.** Cross-tabs, grafos, agregados, totales y
   series temporales se calculan en **backend** sobre el dataset completo (distinct
   donde aplique). El frontend renderiza y compone; nunca deriva granularidad,
   relaciones ni totales que el endpoint no entregó. Si un valor es estimado, la UI
   lo etiqueta como "estimado" o lo oculta — nunca lo presenta como real.
2. **El estado de usuario es server-side.** Reglas, alertas, destacados y vistas
   guardadas persisten en servidor; `localStorage` solo caché/migración one-shot.
3. **Sin hardcode que el backend/entorno deben proveer.** Listas (flags, usuarios),
   URLs (Grafana) y datos vienen de API/config; prohibido `MOCK_*`/`LOCAL_*`/
   `localhost` en datos renderizados commiteados.

### Guardarraíles

* **Doc canónico:** [docs/frontend-data-invariants.md](../frontend-data-invariants.md)
  (3 invariantes, 5 anti-patrones con ejemplos reales, patrón correcto de
  Tecnologías, checklist de PR) + sección en `web/AGENTS.md`.
* **Check de CI:** [scripts/check_frontend_invariants.py](../../scripts/check_frontend_invariants.py)
  escanea `web/src/**` y detecta las 5 categorías. Corre en **modo aviso**
  (no bloqueante) y se endurece a **error por categoría** a medida que las páginas
  se migran (precedente: el lint progresivo del frontend). Allowlist por línea con
  `fdi-allow`.
* **El patrón correcto** ya existe en la página de Tecnologías (cross-tabs reales
  `cross_organo`/`cross_geo`) y es el modelo a replicar.

### Consecuencias

* **Positivas:** una herramienta de inteligencia deja de mostrar dato fabricado;
  el guardarraíl evita la reaparición del patrón; el grueso del trabajo es backend
  aditivo (agregados/grafos) reutilizando servicios ya existentes.
* **Coste:** cada página de Patrón 1/2 requiere exponer un agregado/cross-tab/grafo
  real (cambio de DTO aditivo, §3.5) y regenerar el cliente OpenAPI; las páginas se
  migran una a una con tests para no romperlas.

## Alternativas consideradas

| Alternativa | Motivo de descarte |
|---|---|
| Solo arreglar los 25 RFCs por página | Sin guardarraíl, el patrón reaparece en la página 26 |
| Lint duro (error) desde el día 1 | Bloquea hasta migrar 5+ páginas; se prefiere warning→error progresivo |
| No hacer nada sistémico | Deuda recurrente; dato falso en una herramienta de inteligencia |

## Cumplimiento

* `make check-frontend-invariants` (o `python scripts/check_frontend_invariants.py`).
* Wiring al job `frontend` de `.github/workflows/ci.yml`: **pendiente de OK humano**
  (AGENTS.md §6 — edición de workflows), añadir como paso en modo aviso.

## Revisión 2026-12-31: filtrar en el navegador un conjunto entero

Licitaciones enseña en cada columna cómo se reparte lo que está en plazo, y ese
reparto cambia mientras se arrastra un filtro. Pedírselo al servidor en cada gesto
son decenas de consultas y una pantalla que va por detrás de la mano.

`GET /licitaciones/en-plazo` entrega el conjunto **completo** (790 filas en
producción el 2026-12-31) y el navegador lo filtra, lo cuenta, lo ordena y lo
agrupa. No contradice el invariante 1, que prohíbe derivar lo que el endpoint no dio:
aquí da todas las filas, y contar las que casan es exacto. Vale solo si:

1. **La respuesta no se recorta.** Sin `limit`, sin página y sin tope callado. Un
   conjunto que no quepa en una respuesta se cuenta en el servidor.
2. **Se cuentan filas entregadas, nada más.** El Score, los duplicados y qué está en
   plazo los decide el servidor. No se suman importes; el de un grupo es la mediana de
   los que lo publican.
3. **Lo que la lista no lleva lo busca el servidor**: el texto libre y la etiqueta
   preguntan qué ids casan, y sobre esos se sigue filtrando.

El histórico no cumple la primera, y sigue paginado, filtrado y contado en el servidor
hasta que la pantalla use lo que da la revisión siguiente.

## Revisión 2027-01-01: las cerradas, también enteras

Las cerradas se miran en otra tabla, paginada en el servidor: con otros filtros, sin
repartos y sin las columnas de las abiertas. Para que sean la misma, el navegador necesita
también ese conjunto entero.

`GET /licitaciones/fuera-de-plazo` da todo el universo del listado menos lo que está en
plazo: unas 46.000 licitaciones el 2027-01-01. Cumple las tres condiciones de arriba, y
además:

1. **Dice lo que no trae.** No lleva los avisos agregados (`AGR`, unos 70.000): juntan
   contratos ya hechos, nunca fueron una licitación. La pantalla que lo use tiene que decirlo.
2. **Se rehace con la ingesta**, que lo deja hecho y comprimido: lo que cambia entre medias
   (un pliego leído, un duplicado resuelto) entra en la siguiente. No lleva nada de quien
   pregunta: ni Score, ni seguimiento.
3. **Va por columnas**, con cada texto repetido una sola vez. Fila a fila serían 50 MB; así,
   unos 5 comprimidos, que se piden solo al ver las cerradas.

Crece unas 13.600 al año. Cuando pase de 10 MB comprimidas, se parte por años.

## Revisión 2027-01-01: apartar un contrato de una suma

El Investigador deja apartar de una suma el contrato que más pesa, para ver cuánto queda
sin él. Las tres condiciones de la revisión anterior siguen; esta acota la segunda, que
no deja sumar importes: **restar de un total del servidor filas que también dio el
servidor** sí vale, porque la resta no depende de las filas que falten. Solo si:

1. **El total es el de la API**, nunca la suma de las filas que hay en pantalla.
2. **Cada fila trae lo que pone en ese total**, ya calculado: `importe` en los puntos de
   `POST /investigador/criba`, uno por contrato y año.
3. **Se ve que es una cuenta aparte**: la pantalla nombra lo apartado y lo devuelve con un
   clic. No se guarda ni se exporta como si fuera la respuesta.

Sin años, el resultado es exacto. Por años llegan los mayores de cada uno, y un contrato
adjudicado en varios puede no estar entre ellos en todos: en ese año no se resta. Lo que
sobra, por cada apartado, es como mucho lo del menor de los que llegan. La comparación entre
los dos últimos años solo se dice si eso no la cambia; si la cambia, se dice en qué año se
quita solo lo que se dibuja.

Una media no cumple la primera, porque quitarle una fila no es restar: no se ofrece.
