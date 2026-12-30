---
id: ADR-045
title: "El clasificador «es TI» se examina, se entrena, se activa y se retira solo"
status: accepted
date: 2026-12-30
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-026-caminos-de-lectura-y-precedencia-tecnologica]]"
  - "[[ADR-041-plano-de-datos-corre-la-generacion-de-la-bd]]"
  - "[[ADR-042-entrega-automatica-tras-ci]]"
  - "[[ADR-044-modelos-de-ia-que-se-relevan-solos]]"
tags: [adr]
---

# ADR-045 — El clasificador «es TI» se activa solo

- **Estado:** aceptado
- **Fecha:** 2026-12-30
- **Revisa:** quién decide que un modelo de clasificación entra en servicio. Hasta hoy, una
  persona, con etiquetas puestas a mano. [ADR-042](ADR-042-entrega-automatica-tras-ci.md) no
  cambia: trata del código, y lo que carga los modelos sigue fuera de las dependencias que se
  fusionan solas. Lo que se extiende a los modelos es su principio: lo que se comprueba y se
  puede deshacer no espera a nadie.
- **Implementa:** `services/examen_nivel1.py`, `services/ml/nivel1_ciclo.py`,
  `scheduler/jobs/nivel1.py`, la migración `v241_examen_nivel1` y `nivel1.yml`.

---

## Contexto

El modelo de nivel 1 tenía el entrenamiento y el gate escritos desde octubre y ninguna
etiqueta con la que juzgarlos: nadie las puso. Mientras, el binario SAP de mayo seguía
puntuando. Aprendió «lleva alguna palabra clave», así que no veía nada que las palabras
clave no vieran, y daba por encima del umbral a la mayoría de lo que puntuaba (D55).

## Decisión

1. **El examen lo ponen los pliegos.** Dos modelos de familias distintas
   ([ADR-044](ADR-044-modelos-de-ia-que-se-relevan-solos.md)) leen el pliego técnico, sin
   CPV, anuncio, órgano ni lo que dijo el clasificador. Hay respuesta si coinciden y cada uno
   cita el objeto literalmente. Lo demás no entra y se cuenta.
2. **Antes de creerles se les controla** con 40 pliegos de cada clase cuyo CPV no deja duda.
   La cota inferior del IC95 de su acuerdo tiene que llegar a 0,80 en las dos. Se leen todos
   antes de juzgar, y no son los que sirvieron para elegirlos. Una pareja que no aprueba no
   cuenta, ni lo que haya leído: avisa y se prueba con la siguiente, y si no queda ninguna
   avisa cada noche. Las etiquetas humanas ya no bloquean; se siguen midiendo.
3. **Un 10 % de las convocatorias no entrena nunca.** Lo decide un hash del título sin
   mayúsculas, tildes, cifras ni signos, así que las repeticiones de un anuncio caen del mismo
   lado. Es la misma clave con la que el entrenamiento las agrupa. El examen sale solo de ahí.
4. **Cada ejemplo pesa lo que su estrato en la población** que ve el producto: los negativos
   que se sembraron para entrenar no cuentan. Se leen más casos de la zona difícil (CPV 48/72
   sin palabra clave), pero las cifras son las de la población.
5. **El gate no cambia**: 60 ejemplos en el holdout, 10 de cada clase en la zona difícil, y
   batir a «solo palabras clave» y a «solo CPV 48/72» con la cota del IC95 sobre cero. **Para
   volver a examinarse hacen falta casos nuevos**: el holdout tiene que haber crecido un 25 %
   desde el último intento, además de pasar una semana (30 días con una versión sirviendo).
   Repetir el mismo examen cada semana acabaría aprobando por azar; así, mientras crece de 60 a
   600 casos caben once intentos, y no uno por semana.
6. **Se publica y se registra sin activar, y espera siete días en sombra.** Después repite el
   gate con el examen de ese día, tiene que mejorar a la versión que sirva y no perder ya con
   una regla fija según el punto 7. El diseño ponía la sombra antes de publicar: el runner no
   guarda ficheros, así que sin publicar no hay qué puntuar al día siguiente. Una que pasa el
   gate y no se puede servir (no está publicada, o las librerías ya no la leen) no empieza la
   sombra ni se espera: la pasada sale en rojo y se entrena otra cuando toque, sin pedirle
   casos nuevos.
7. **`ml_vigilancia` la retira** si falla claramente más que la anterior o que la mejor de las
   dos reglas del gate, en los 300 casos del examen publicados más tarde. A cada lado de la
   regla se le da la parte de «sí» que tiene en esos casos: el Brier castiga más un «no»
   rotundo equivocado que un 0,5 en todo, y comparadas tal cual, un modelo que no dice nada les
   ganaría. Solo se vuelve a una versión que llegó a servir. Sin versión, `ml_proba` se vacía.
8. **El binario SAP deja de entrenarse y de servirse.** `ml_proba` pasa a ser P(es TI). Que
   algo sea SAP lo dicen las palabras clave, el etiquetado diario y el pliego.
9. **Sin dos lectores aptos no se lee nada** y lo servido sigue igual. Tampoco se lee con medio
   presupuesto de IA gastado, el del día o el del mes: el resto es del asistente y las fichas.

En el registro se llama `nivel1` y no `sap_classifier`, como decía el
[plan](../plans/2026-09-27-clasificacion-tres-niveles.md): con el mismo nombre, volver a la
versión anterior habría servido un modelo que contesta otra pregunta.

## Alternativas

**Esperar a las etiquetas humanas.** Descartado: es lo que tuvo parado el modelo tres meses.

**Preguntar por el anuncio y no por el pliego.** Descartado: el modelo se entrena con el
anuncio y con etiquetas que otro modelo sacó del anuncio; se equivocarían juntos.

**Servir a una parte de los usuarios primero.** Descartado: la puntuación se guarda por
licitación, no por persona.

## Consecuencias

- Solo se examina lo que tiene pliego técnico legible. Qué parte es de cada fuente queda en
  cada versión y en el informe mensual; lo que no lo tiene no está medido.
- El control de «ajenos» sale de unos 188 pliegos. Con 40 leídos, la cota pide 37 aciertos si
  siempre coinciden.
- Puede tardar meses en activarse, o no hacerlo: hacen falta diez «no» en la zona difícil del
  holdout, y ahí casi todo es informática. Mientras, no se sirve ningún modelo, que es lo que
  el producto ya enseñaba (D55).
- Para entrenar, las etiquetas diarias tienen que coincidir en un 90 % con el examen en la mitad
  de la reserva que elige umbrales, con 16 «sí» y 16 «no» como poco. El listón no baja: el
  etiquetado diario dedica a esos expedientes hasta medio lote, así que los «no» llegan con el
  tiempo. Si en 14 pasadas seguidas falta lo mismo, la pasada sale en
  rojo; al examen se le espera mientras siga juntando casos.
- La ingesta ya no puntúa ni rescata con el binario: lo que tiene CPV 48/72 sin palabra clave
  entra como `cpv_ti_universe`.
- La espera por casos nuevos no quita todo el azar: cumplida la sombra, el gate se repite cada
  noche con lo que se haya leído, aunque solo sobre una versión que ya lo pasó una vez.
- Con menos de 100 casos no se juzga a la versión servida.
- Vigilar con el examen ve si cambian los expedientes con pliego, no el resto.
