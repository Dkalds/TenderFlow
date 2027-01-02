---
id: ADR-044
title: "Los modelos de IA se prueban con casos de respuesta conocida y se relevan solos"
status: accepted
date: 2026-12-30
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-012-plano-unico-orquestacion]]"
  - "[[ADR-041-plano-de-datos-corre-la-generacion-de-la-bd]]"
tags: [adr]
---

# ADR-044 — Modelos de IA que se relevan solos

- **Estado:** aceptado
- **Fecha:** 2026-12-30
- **Implementa:** `llm/catalogo.py`, `services/bateria_modelos.py`,
  `services/modelos_llm.py`, `scheduler/jobs/modelos_ia.py`, la migración
  `v237_llm_modelos` y `modelos-ia.yml`.

---

## Contexto

NVIDIA ha retirado seis veces en cinco meses el modelo en uso, a veces sin sacarlo del
catálogo. Cada relevo fue una persona probando candidatos y un cambio de código. Entre
tanto, los trabajos por lotes caían al siguiente modelo de una lista escrita a mano, sin
que nadie hubiera medido si acertaba.

El propietario decidió además que no entra ningún otro proveedor de IA. Otras familias
de modelos sí: el catálogo de NVIDIA las sirve con la misma clave.

## Decisión

1. **Lista cerrada de familias, en código.** Un modelo nuevo se puede estrenar solo si es
   de una familia de `llm/catalogo.py`. Añadir una exige haber leído su licencia.
2. **Cada modelo hace un examen por tarea** y queda `apto`, `lento` o `descartado` en
   `llm_modelos`. Las respuestas correctas no las pone una persona ni otro modelo:
   - *etiquetado*: lee el pliego técnico, con los CPV borrados, y dice si es de
     informática. La respuesta es el CPV oficial. Hasta 20 casos de cada clase, y no menos
     de 12; aprueba con el 85 % de cada una.
   - *fichas*: extrae los pesos de los criterios. La respuesta son los del anuncio
     oficial. Hasta 12 expedientes, y no menos de 6; aprueba con la mitad de los pesos. Los
     modelos en uso sacaban de 0,48 a 0,56 el 2026-12-30 contando también pliegos que no
     escriben los pesos; el examen solo usa los que sí, así que se espera más.
3. **Un titular por tarea.** Lo quita uno que acierte más, nunca uno que acierte igual o
   menos. Si NVIDIA lo retira o suspende, entra el mejor que quede, aunque acierte menos;
   la tarea queda marcada como degradada si la diferencia pasa de 5 puntos. Uno que no
   contesta queda descartado solo si contesta algún otro modelo conocido; si no, el
   problema es de NVIDIA y no se toca a nadie. Si era apto, antes se le pregunta otra vez
   a los cinco minutos.
4. **Los dos lectores del consenso son de familias distintas.** Dos de la misma familia
   se equivocan juntos. Sin segunda familia no se crean etiquetas nuevas; lo demás sigue.
5. **Cambiar de modelo no rehace lo ya etiquetado.** Solo lo rehace cambiar la pregunta.
6. **El chat y los resúmenes conservan su cadena** y suman detrás los modelos que
   aprobaron. Los trabajos por lotes usan solo modelos de NVIDIA.
7. `LLM_TECH_LABELING_MODEL` y `PLIEGO_FACTS_MODEL` valen mientras la tarea no tenga
   ningún modelo apto o la base no conteste. En cuanto hay uno, no mandan.

## Alternativas

**Un segundo proveedor de respaldo.** Descartado por el propietario. Si cae NVIDIA entera,
el trabajo de IA espera y reintenta.

**Que un modelo juzgue a otro.** Descartado: premia al que se le parece.

**Seguir con una lista de relevos escrita a mano.** Descartado: caduca sin avisar, y es el
paso manual que se quería quitar.

## Consecuencias

- El examen del etiquetado mide si el modelo sabe leer un pliego, no si acierta cada
  tecnología. El de fichas mide los pesos, no toda la ficha.
- 40 casos no distinguen a dos modelos parecidos: por eso hay margen para la marca de
  degradado y no se cambia por un empate.
- Un modelo sin precio declarado cuenta en el presupuesto al precio más alto de los de
  NVIDIA conocidos. El gasto es nocional: NVIDIA no lo factura. La pasada se para cuando
  el día lleva gastado medio presupuesto, para no dejar sin él al asistente.
- MiniMax queda fuera: su licencia obliga a mostrar «Built with MiniMax» y a notificarles
  el uso comercial.
- La marca de degradado se ve en el registro y en el informe mensual. Mientras dura, un
  dato de la ficha solo se enseña si lo confirman los dos lectores
  ([ADR-046](ADR-046-ficha-del-pliego-sin-a-revisar.md)).

## Revisión 2027-01-02: inventar resta, y por poco no se cambia

El examen de fichas del 2027-01-01 dio 0,74 a un modelo y 0,72 a otro: un peso de 39. Con la
regla del punto 3 se turnarían cada semana por azar. Además solo contaba lo encontrado: un
peso de más no costaba nada.

- **Un peso inventado resta uno encontrado**, sin que un pliego baje de cero. Cambia el punto 2
  para las fichas. No basta con que falte en el anuncio: la pregunta pide cada criterio, y el
  40 del anuncio puede estar en el pliego como 25 y 15. Es inventado el que no está escrito en
  las páginas que cita y, de los demás, los que hay que quitar para no repartir más de 100
  puntos. Por eso el examen deja fuera los expedientes divididos en lotes, que reparten 100
  en cada uno. Leer un bloque y además todas sus partes no es inventar. Si falta alguna, las
  leídas sí restan: el reparto no cuadra, y en producción tampoco vale.
- **Al titular en pie solo lo quita uno que le saque más de 5 puntos**, en las dos tareas.
  Cambia el punto 3. Es el mismo margen de la marca de degradado: dos casos de 40 en el
  etiquetado y un peso sin leer en las fichas. Un peso mal leído cuesta dos, el que falta y el
  inventado, y con 39 pesos ya pasa del margen: quita parte del azar, no todo.
- **Las notas de antes no se comparan con las nuevas.** `PUNTUA_DESDE`, en
  `services/modelos_llm.py`, dice desde cuándo se puntúa así cada tarea. Lo anterior se
  repite desde la pasada siguiente, en varios días si no cabe en uno. Mientras tanto nadie
  quita al titular en pie, y su referencia vuelve a empezar cuando se repite: cuenta como
  elegido ese día. Sin eso saldría degradado por una nota que solo ha cambiado de escala.
- **Se sigue aprobando con la mitad.** La nota es más dura, así que un modelo que aprobaba
  por poco puede suspender. Se acepta: la ficha no debe leerla uno que se inventa pesos.
- **La medida semanal de la ficha no cambia** (punto 9 de
  [ADR-046](ADR-046-ficha-del-pliego-sin-a-revisar.md)): sigue contando lo encontrado, para
  poder compararla con las semanas anteriores.

**Restar todo lo que no esté en el anuncio.** Descartado: castiga al que desglosa, que es lo
que se le pide.
