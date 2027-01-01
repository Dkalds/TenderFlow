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
  `scheduler/jobs/nivel1.py`, la migración `v241_examen_nivel1` y `nivel1.yml`. Las etiquetas
  de tecnología: `services/muestra_tecnologias.py`, `services/tecnologias_auto.py` y
  `services/sap_sin_mencion.py`.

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

### Las etiquetas de tecnología

10. **La muestra de 100 la leen los mismos dos lectores, cada semana**, sobre el pliego y sin
    ver el anuncio ni las etiquetas. Entra un contrato por órgano, y un órgano una vez cada 13
    semanas: así cada voto es de un órgano distinto y la cota no se infla con una plantilla
    repetida. Lo que revisó una persona vale más que los lectores. No cabe el pliego entero:
    van delante las menciones de las palabras que se juzgan, y de lo que el pliego nombra y no
    se enseña no se pregunta. Una semana con menos de 50 contratos no cuenta como hecha.
11. **La pregunta es otra, y pide su propio control**: 40 tecnologías de fabricante que el
    título y el pliego nombran, donde deben decir que sí, y 40 que no salen en ningún sitio,
    donde deben decir que no. El listón es el del punto 2. Hasta aprobarlo no deciden nada. Si
    una pareja lo suspende, la siguiente lee la semana desde el principio; se avisa cuando no
    queda ninguna.

    **Las nombradas que falten se buscan** (2027-01-01). La primera muestra trajo 3 en 83
    contratos: al azar, los 40 tardarían unos tres meses, lo que dura la ventana, y el aprobado
    iría y vendría. Salen de los órganos de esa semana a los que la muestra no llegó, entre los
    contratos que ya llevan una tecnología de fabricante por su anuncio: así ninguno cuenta dos
    veces para una pareja. Solo cuentan para el control. Qué es una nombrada, lo que se pregunta
    y el listón no cambian. Lo que solo nombre una palabra de fabricante ya apagada no se busca.
12. **Una palabra de serie se apaga** con 16 órganos y la cota **alta** del IC95 de su precisión
    por debajo de 0,70: ni siendo generosos acierta lo que se le pide. **Vuelve** cuando la cota
    baja llega a 0,70. En medio no se toca. Si falla en los títulos se apaga en todas partes; si
    solo falla en los pliegos, solo allí, y la que se recupera en los títulos vuelve solo a ellos
    mientras en los pliegos siga fallando. Cinco por semana como mucho, las peores primero.
    Apagada, se sigue midiendo como si estuviera puesta.

    **La cuenta se corrige por el error de los lectores.** Una pareja apta puede no ver uno de
    cada cinco contratos en los que la tecnología sí se compra: con ella, una palabra que acierta
    el 80 % mediría 0,64 y se apagaría siendo buena. La clase «nombrada» del control mide esa
    parte, y cada cota se divide por ella: por su extremo bajo para apagar y por el alto para
    encender, así que un control con pocos casos frena las dos cosas. Se eligió esto y no
    exigir más control porque un listón de 0,95 dejaría casi siempre sin lectores, y aun así
    restaría algún punto. Lo que no se corrige es el fallo contrario, decir que sí a una mención
    de pasada: hace parecer mejor a la palabra, o sea que se queda puesta.
13. **Lo que diga una persona manda**: la palabra que alguien pone, vuelve a poner o retira queda
    en `manual` y no se toca más. La etiqueta que alguien confirmó en una licitación tampoco se
    borra al rehacer las suyas.
14. **SAP se quita sin IA** si no lo nombran ni el anuncio, con sus lotes, ni el pliego. En duda
    se deja: sin pliego técnico leído, con otro documento sin leer, con una página escaneada, en
    blanco o ilegible, o cortado por el tope de páginas. Cada documento responde por sí mismo:
    uno con poco texto para sus páginas, o con varias que solo traen el mismo pie, es un
    escaneado que se firmó después, y deja en duda a la licitación entera.

En el registro se llama `nivel1` y no `sap_classifier`, como decía el
[plan](../plans/2026-09-27-clasificacion-tres-niveles.md): con el mismo nombre, volver a la
versión anterior habría servido un modelo que contesta otra pregunta.

## Alternativas

**Esperar a las etiquetas humanas.** Descartado: es lo que tuvo parado el modelo tres meses.

**Preguntar por el anuncio y no por el pliego.** Descartado: el modelo se entrena con el
anuncio y con etiquetas que otro modelo sacó del anuncio; se equivocarían juntos.

**Servir a una parte de los usuarios primero.** Descartado: la puntuación se guarda por
licitación, no por persona.

**Apagar una palabra porque su cota baja no llega.** Descartado: con pocos casos no llega
ninguna, y se apagarían las que no se han medido.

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
- Solo se miden las palabras que juntan 16 órganos en 13 semanas de 100 contratos. Las raras
  no se apagan solas nunca.
- El control de la pregunta de tecnologías prueba los casos claros, no una mención de pasada,
  que es donde más pueden fallar los lectores.
- Una palabra apagada en los títulos deja de admitir anuncios, así que su vuelta se mide sobre
  los que entraron por otra vía, que suelen acertar más. Puede encenderse y apagarse cada varios
  meses.
- Apagar una palabra en los pliegos vuelve a puntuar solo aquellos donde sale. Encenderla, o
  cambiar la lista en el código o en `/ops`, los vuelve a puntuar todos: con 7.891 (2026-12-30) y
  unos 300 por noche, 26 noches. Lo que entra nuevo va delante y el repaso sigue por la señal más
  antigua, así que otro cambio a mitad no lo devuelve al principio.
- `licitaciones.tecnologia` sale de las palabras del anuncio y solo se reescribe al reingerir:
  ni el apagado ni el control de SAP corrigen esa columna en lo ya guardado.
