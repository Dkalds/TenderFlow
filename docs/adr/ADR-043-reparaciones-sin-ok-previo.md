---
id: ADR-043
title: "Una reparación masiva de datos se aplica sola si ensaya, se comprueba y se puede deshacer"
status: accepted
date: 2026-12-30
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-012-plano-unico-orquestacion]]"
  - "[[ADR-041-plano-de-datos-corre-la-generacion-de-la-bd]]"
  - "[[ADR-042-entrega-automatica-tras-ci]]"
tags: [adr]
---

# ADR-043 — Reparaciones de datos sin OK previo

- **Estado:** aceptado
- **Fecha:** 2026-12-30 (revisado el mismo día: ver «Revisión» al final)
- **Implementa:** `scheduler/reparacion_protegida.py`, `db/diario_reparaciones.py`,
  la migración `v234_diario_reparaciones` y las entradas `rehacer` y `deshacer` de
  `reprocesos.yml`.

---

## Contexto

Las reparaciones que reparten o borran datos ya guardados esperaban a que el
propietario las lanzase: un recuento, una copia reciente, y después aplicar. La
separación de las empresas que un NIF enmascarado había juntado estuvo así desde el
2026-12-26: 13.263 de 51.692 fichas (2026-12-30), y con ellas la cola de empresas
dudosas parada desde el 2026-10-06.

Ese OK no protegía mucho. Quien lo daba veía un recuento, no si cada fila quedaba
bien, y la única vuelta atrás era restaurar la base entera.

## Decisión

Una reparación masiva corre sola en la pasada nocturna, sin OK previo, si va por
`scheduler/reparacion_protegida.py`. Eso exige:

1. **Diario.** Mientras repara, unos disparadores anotan en `diario_reparaciones`
   cada fila que crea, cambia o borra, con su contenido previo. La aplicación y la
   ingesta no lo activan y no dejan rastro.
2. **Ensayo.** La primera noche solo toca el 1 %, repartido por toda la lista. Si
   falla más de una de cada diez, lo deshace y repite la noche siguiente. Al
   segundo ensayo malo la reparación queda **descartada**, avisa por correo y no
   vuelve a tocar nada hasta que suba su versión.
3. **Comprobación propia.** Cada lote se comprueba dentro de su transacción contra
   lo que anotó el diario. Si no pasa, no queda nada escrito, se repite fila a fila
   y solo se aparta la culpable, con otro intento otra noche.
4. **Tope por noche** (3.000 fichas en la de empresas), para que un defecto que se
   vea al día siguiente alcance a una parte.
5. **Vuelta atrás.** `deshacer` devuelve cada fila a como estaba, sea cual sea la
   versión que la cambió. Una ficha que cambió después (alguien la corrigió, la
   ingesta le puso su NIF) se queda entera como está, con las que intercambiaron
   contratos con ella: devolverle solo una parte la mezclaría otra vez.

Una que no pueda cumplirlo —porque borra algo irrecuperable o no tiene cómo
comprobarse— sigue necesitando el OK, y un RFC si el borrado es irreversible
(AGENTS.md §5).

## Alternativas

**Un correo con el recuento y un botón.** Descartado: es el mismo paso manual, y el
recuento no dice si cada fila queda bien.

**Restaurar una copia si sale mal.** Descartado: se lleva también lo que la
ingesta y los usuarios escribieron desde entonces.

**Anotar los cambios desde el código de cada reparación.** Descartado: lo que se
olvidase no se podría deshacer. El disparador anota también los borrados en cascada.

## Consecuencias

- El diario guarda hasta 30 días datos que pueden ser personales (NIF de autónomos,
  nombres). Está cerrado a la API de datos de Supabase y oculto en el servidor MCP.
  Pasado ese plazo ya no se puede deshacer; las filas borradas sin datos personales
  no caducan, salvo las etiquetas de tecnología (segunda revisión, al final).
- Una reparación grande tarda varias noches: la de empresas, el ensayo y otras cinco.
- `v234` añade funciones y disparadores a tablas en uso, así que no es aditiva: hay
  que aplicarla una vez con `migrate.yml` ([ADR-042](ADR-042-entrega-automatica-tras-ci.md)).
  Hasta entonces corre el código anterior y no se repara nada.
- Lo que no se pudo arreglar lo cuenta el informe mensual.
- Una reparación con las comprobaciones mal escritas pasaría el ensayo. El tope y
  los 30 días de diario acotan el daño; no lo evitan.

## Revisión 2026-12-30: tablas sin disparador

Las reparaciones de historial, eventos y filas fuera del radar escriben en
`contrato_eventos`, `licitaciones_history`, `licitacion_tecnologia_score` y
`licitaciones`, que no tienen disparador del diario. En esas cuatro, y solo en esas, lo
anota la misma sentencia que escribe: `borrar` y `cambiar`, en
`db/diario_reparaciones.py`.

Contradice la alternativa que arriba se descartó, y se acepta porque aquí no aplica su
motivo: de lo que se borra no cuelga ninguna clave foránea (lo exige
`tests/test_reparaciones_datos.py`), así que no hay cascada que se pierda, y sin corrida
activa la sentencia falla entera en vez de escribir sin anotar. A cambio, la ingesta no
paga un disparador en `licitaciones`, la tabla que más escribe, y no hace falta otra
migración no aditiva. Una reparación que borre de una tabla con cascadas sigue
necesitando el disparador.

## Revisión 2026-12-30: deshacer es todo o nada

Sacar una fila del radar la cambia y borra su etiqueta de tecnología. A los 30 días la
purga se llevaba el cambio y conservaba el borrado, así que `deshacer` devolvía la
etiqueta a una fila que seguía fuera, y terminaba en verde.

Ahora la etiqueta caduca a la vez que el cambio (se vuelve a calcular), y cada reparación
guarda cuántos cambios anotó: si el diario tiene menos, `deshacer` no toca nada y falla
con `reparacion_caducada`. El historial y los eventos se siguen pudiendo deshacer siempre:
sus reparaciones solo borran, y eso no caduca.

La comprobación vale para empezar. Un deshacer que se corta a mitad se termina
repitiéndolo, y entonces no se vuelve a comprobar, porque la purga se lleva lo ya deshecho
y su falta no dice nada. Si se deja a medias más de 30 días desde la reparación, lo que
quedaba de los cambios que caducan se queda reparado.
