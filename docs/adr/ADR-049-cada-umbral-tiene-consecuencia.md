---
id: ADR-049
title: "Cada umbral de verdad del dato tiene una consecuencia, y solo se afloja solo si cambió el corpus"
status: accepted
date: 2026-12-30
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-032-semantica-del-importe-y-maestro-de-organos]]"
  - "[[ADR-043-reparaciones-sin-ok-previo]]"
tags: [adr]
---

# ADR-049 — Verdad del dato: cada fallo tiene consecuencia

- **Estado:** aceptado
- **Fecha:** 2026-12-30
- **Implementa:** `services/verdad_dominio.py`, `services/recalibracion_verdad.py`,
  `db/domain_truth_audit.py` y la definición de par comparable de `db/sql_fragments.py`.

---

## Contexto

La auditoría mandaba el mismo correo cada día desde al menos el 2026-10-01, con tres
umbrales superados, y nadie lo leía. Los límites eran de antes de purgar el censo
catalán, dos de las tres medidas contaban lo que no era, y recalibrar pedía a alguien.

Uno de los tres sí escondía un error a la vista. La medida de la baja comparaba una
fórmula que ninguna pantalla usaba ya, pero siguiendo el cálculo hasta la pantalla
aparecieron casos en los que una adjudicación parcial se medía contra el presupuesto
entero, y salían bajas del 50 al 90 % que nadie había ofertado.

## Decisión

**1. Cada umbral declara qué pasa al superarse**, y un test falla si no lo hace:

- *reparar*: el nombre de una reparación de `shared/reparaciones.py`. Las relecturas de
  PLACSP y PSCP se repiten una vez por violación;
- *excluir*: la regla de `db/sql_fragments.py` que deja esas filas fuera de la cifra;
- *vigilar*: por qué no se puede hacer otra cosa.

**2. Se avisa una vez por cambio**: al superarse, si se dobla (un porcentaje, también al
recorrer la mitad de lo que le falta hasta 100), al llevar tres días de vuelta y al
recalibrarse hacia arriba. Solo cuenta el aviso cuyo correo salió; si no, se repite al día
siguiente. Una sección que no se pudo medir avisa cada día, porque es un control apagado.

**3. Los límites se recalibran solos, pero no igual en las dos direcciones.** Una semana
mejor que lo calibrado lo baja siempre. Subirlo exige todo esto:

- el umbral solo vigila, y es una foto de la realidad (con margen), no un objetivo;
- quedan como mucho el 80 % de las filas que había la última vez que estaba en rango;
- las filas malas no son más que en el mejor día en rango, ninguno desde entonces;
- una semana con el total estable y sin subir más de un 10 % desde el mejor día: las
  filas malas, desde que empezó a caer el corpus; el porcentaje, desde la caída.

Una purga quita filas y no crea filas malas. Un dato que empeora sí las crea, aunque el
corpus también cambie. Tras subir se olvida el corpus de antes, para que la misma purga
no justifique un segundo ajuste. Ante la duda no se sube: un aviso de más cuesta menos
que un fallo tapado.

**4. Qué adjudicación tiene baja.** Solo la que se puede comparar con todo su
presupuesto. Quedan fuera:

- las que comparten contrato o lote con otra de importe distinto o sin importe;
- las que no dicen su lote en un expediente que publica dos o más. Con uno solo, la
  fuente lo omite y es ese;
- las que no dicen su lote y cuyo importe es el estimado o el adjudicado, no la base;
- las de TED y los avisos agregados;
- las que no llegan al 5 % del presupuesto (precios unitarios) o lo superan en la mitad.

La regla vive en `db/sql_fragments.py` y vale para toda baja que se enseña. Por fila es
`VALID_PAIR_LOTE`: órganos, empresas, mercado, competidores, parecidos, competencia
esperada, «Contra mí» y la alerta de baja temeraria. Por contrato entero es
`bajas_por_lote_sql`, que suma las parciales: investigador, «Baja real» de la ficha,
mayores contratos y re-licitación. El glosario del asistente da la misma en SQL.

Dos usos no la enseñan y se apartan en un punto cada uno:

- el modelo de baja cuenta el contrato con alguna adjudicación sin importe por lo que
  consta. Son 64 de 37.700, y quitarlos no compensa otra regla en su consulta;
- el simulador no admite un total por encima del presupuesto, porque estima ofertas, y
  suma los importes repetidos: una UTE o un acuerdo marco suelen salir de su muestra.

Concreta el punto B de
[ADR-032](ADR-032-semantica-del-importe-y-maestro-de-organos.md): no cambia qué importe
se lee.

**5. De la baja se vigila cuántas adjudicaciones deja fuera**, no su media, que se mueve
con el mercado. Si una fuente deja de decir el lote, la base o el importe, crece esa
proporción. Sin ninguna comparable vale 100 %.

## Alternativas

**Recalibrar con la última semana siempre que se supere.** Descartado: taparía cualquier
degradación que dure siete días.

**Avisar cada día hasta que alguien lo arregle.** Es lo que había.

**Sumar las parciales para darles baja.** Descartado para las cifras por empresa: la suma
es del contrato, y a cada una le daría una baja que no ofertó.

## Consecuencias

- **Cambian cifras que ve el usuario**: la baja media baja y se calcula sobre menos
  contratos; algunas empresas y algunos expedientes dejan de tener baja. En producción
  (2026-12-30), de 28.861 adjudicaciones y un 13,65 % a 27.528 y un 11,84 %: queda fuera
  el 4,62 %.
- Un defecto que añada cada día menos filas malas de las que quita una purga se tomaría
  por el corpus nuevo. El aviso lleva las cifras de los dos días para que se vea.
- Un umbral que se supera y se queda así avisa una sola vez. Lo que sigue fuera lo dice
  cada mes el informe mensual, y siempre la consola.
- El estado vive en `registros_mantenimiento` (tipo `umbral_verdad`), sin migración. Un
  valor escrito en el código con la misma fecha o posterior manda sobre el guardado.
