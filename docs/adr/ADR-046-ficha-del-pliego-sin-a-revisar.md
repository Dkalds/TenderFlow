---
id: ADR-046
title: "La ficha del pliego enseña lo confirmado y calla lo dudoso; el anuncio manda"
status: accepted
date: 2026-12-30
deciders: "Daniel Kalitovics"
related:
  - "[[ADR-044-modelos-de-ia-que-se-relevan-solos]]"
tags: [adr]
---

# ADR-046 — La ficha del pliego, sin «a revisar»

- **Estado:** aceptado
- **Fecha:** 2026-12-30
- **Implementa:** `services/rag/segundo_lector.py`, `services/rag/contraste_oficial.py`,
  `services/rag/valor_en_cita.py`, `services/rag/ficha_vigente.py`, `services/calidad_fichas.py`,
  `services/rag/fact_sheet.py` y la migración `v240_fichas_relectura`.

---

## Contexto

De las 1.563 fichas con hechos, 1.171 decían «a revisar» el 2026-12-30. Nadie las revisaba,
y un aviso que sale en tres de cada cuatro no distingue nada. Para saber si la extracción
acertaba hacía falta que una persona leyera diez pliegos, y no se hizo.

## Decisión

1. **Lo dudoso lo lee otro modelo.** Es dudoso un hecho cuya cita no aparece en el pliego, y
   todos los de una respuesta cortada. Un modelo apto para fichas y de otra familia lee las
   páginas citadas y las de al lado, sin saber qué dijo el primero. Entra lo que los dos
   leen igual, con la cita del segundo: las mismas cifras y la misma negación. Donde solo
   difieren en cómo lo clasifican, el campo queda sin decir. Lo demás se descarta.
2. **Sin segundo lector no se da nada por cerrado.** Lo dudoso no se enseña y la ficha queda
   en la lista de relectura; una respuesta cortada es un fallo del proveedor y se reintenta.
   Mientras `llm_modelos` esté vacía, antes del primer examen, entra lo que tiene la cita
   comprobada, también de una respuesta cortada, y esa ficha se relee después.
3. **Con el titular degradado, todo es dudoso.** Cierra lo que dejó pendiente
   [ADR-044](ADR-044-modelos-de-ia-que-se-relevan-solos.md). Si entonces no hay segundo
   lector, la ficha no se hace: espera, y la anterior sigue como estaba.
4. **Una lectura nueva no pierde lo que ya se sabía.** Con la misma pregunta, los criterios,
   garantías y solvencias guardados que siguen citados en el pliego de hoy y que la nueva no
   repite ni corrige se añaden a ella; de las demás familias, solo si la nueva las deja
   vacías. Con una pregunta nueva no: pudo venir a quitarlos. Salvo en lo que dejó
   incompleto: lo que quedó en duda sin confirmar, o todo si la respuesta se cortó. Es un
   fallo, y sigue la guardada, si no deja ningún hecho que enseñar o si trae menos criterios
   y con otro reparto, que juntos pasarían de 100.
5. **El anuncio manda, al leer.** El peso del precio o el porcentaje de una garantía que
   contradice al anuncio no se enseña: el dato oficial ya está encima, con su fuente. Se
   quita en `services/rag/ficha_vigente.py`, por donde pasan todos los que leen la ficha, y
   no de la tabla: si el órgano rectifica, el hecho vuelve. Ante la duda, se queda.
   Excepción: las consultas SQL del MCP interno leen la tabla, sin contrastar. Lo dice la
   descripción de `tender_fact_sheets` en su catálogo, que remite a `ficha_licitacion`.
6. **Lo que falta se dice.** El apartado vacío pone «No localizado con certeza en el pliego»
   y enlaza al documento. La etiqueta «Revisar» desaparece.
7. **`needs_review` sigue en el contrato y no se emite.** En la tabla marca las que toca
   releer; la API las da como `extracted`, porque sus hechos ya pasaron la comprobación de
   la cita.
8. **Las fichas «a revisar» y las fallidas se releen solas**, 20 por noche y por fecha de
   cierre. Las vencidas, solo si alguien las abre, y una vez cada vez que se abren. Entre
   dos lecturas de la misma pasan tres días y a la tercera que falla se deja; los fallos del
   proveedor no cuentan. Las que rehace una pregunta nueva esperan siete tras un fallo. La relectura no empieza sin segundo lector y para al gastar la mitad del
   presupuesto de IA del mes: la otra mitad es del asistente.
9. **La calidad se mide cada semana contra el anuncio**: qué parte de los pesos oficiales
   trae la ficha, en total y por pregunta y modelo, y qué hechos lo contradicen. Solo mide:
   no toca ninguna ficha. El modelo entra por su examen (ADR-044).
   Una pregunta nueva se deja en `PREGUNTA_CANDIDATA`. El titular contesta el mismo día, y
   sobre los mismos pliegos, con ella y con la vigente; solo entra si acierta al menos lo
   mismo.

10. **La cita manda sobre el dato, también al leer** (revisión del 2026-12-31). Que la cita
    esté en el pliego no prueba que diga lo que dice el campo. Dos varas, en
    `services/rag/valor_en_cita.py`:
    - En la ficha se vacía solo el campo que su cita **contradice**: trae cifras de lo
      mismo, y ninguna es esa ni sale de ellas. El hecho y la cita siguen, y la tabla
      guarda lo leído. Ante la duda, el dato se queda: también si la cita lleva un número
      en catalán, gallego o euskera que no se sabe leer entero. Las unidades sí se
      reconocen en las cuatro lenguas, en ese módulo y para todos los que las usan.
    - El go/no-go y el simulador de precio solo usan una cifra que **esté** en la cita. Si
      no está, el requisito queda «desconocido» y el simulador usa el peso publicado, calla
      el corte técnico o no calcula. Un campo vacío no es «no se pide»: si la cita trae una
      cifra de lo mismo, el requisito también queda «desconocido». De las normas que
      nombra un requisito (ISO, UNE, ENS, CMMI) hacen falta todas, salvo que las una con «o».
      «ISO 9001, ISO 14001 o EMAS» se puede leer de dos maneras: solo se cumple con lo que
      vale en las dos, y si no, queda «desconocido». Si el requisito aclara que basta una
      («al menos una de las siguientes», «indistintamente»), vale cualquiera. Una norma dicha dos veces en el mismo
      texto es una, con el nivel o la edición que se declara.
    - Una tecnología solo etiqueta el expediente si su cita también la nombra. La que puso
      una lectura anterior se corrige al releer la ficha, no antes: lo que esa relectura no
      sostiene se retira, y la pasada siguiente le quita la etiqueta.
    - Excepción: el Investigador filtra, cuenta y ordena por la tarifa por hora en SQL, sobre
      la tabla. Enseña la leída, con enlace a su página, aunque la cita la contradiga;
      quitarla al pintar dejaría páginas y totales que no cuadran con el filtro.

## Alternativas

**Dar por dudoso todo hecho cuya cifra no esté en la cita.** Descartado: de 25 lecturas
correctas perdía 12 («1,5 millones», «treinta y seis meses», el valor en un cuadro).
Vaciar solo lo contradicho no pierde ninguna de ellas.

**Volver a preguntar al mismo modelo.** Descartado: se equivoca dos veces igual.

**Enseñar lo dudoso con otra etiqueta.** Descartado: es lo que había.

**Los diez pliegos leídos a mano.** Descartado como requisito: depende de una persona. Las
herramientas siguen en `scripts/` para quien quiera mirar algo que el anuncio no publica.

## Consecuencias

- Salen menos hechos que antes y hay más apartados vacíos. Se prefiere a enseñar uno falso.
- El segundo lector hace una sola llamada. Lo que cita páginas que no caben se descarta.
- El contraste es estrecho a propósito: expedientes sin lotes, y un único precio o garantía
  en el pliego frente a uno solo en el anuncio, con textos que no hablen de otra cosa. Un
  «criterios mediante fórmulas, 75» no contradice a un precio de 60. La solvencia no se
  contrasta.
- Leer una ficha con un precio o una garantía contrastables lee también el anuncio: 6
  consultas por lote de fichas, hasta 11 si hay un aviso de TED.
- La medida ve los pesos de los criterios, no toda la ficha: que baje avisa, que no baje no
  prueba que lo demás esté bien. El examen de la pregunta tampoco mira la de documentación
  por sobres, así que cambiar esa sigue siendo un cambio de código sin examen.
- La cita prueba la cifra; a qué se refiere se lee en el documento, que está enlazado.
- Si de un pliego no se confirma nada, la ficha queda fallida, no vacía: vacía diría que el
  pliego no pide nada.
- Cada ficha puede costar una llamada más ([COSTES](../COSTES.md) §5.1), y `pliegos.yml`
  puede durar hasta 215 minutos. La relectura es su última fase: si algo se corta, es ella.

## Revisión 2027-01-01: los criterios se leen aparte

La pasada general pide 18 familias a la vez y resumía los criterios en uno solo sin peso.
En 90 fichas `tender-facts-v10` al azar (383 pesos oficiales), un tercio de los pesos se
perdía con la página delante; por no elegir la página, un 7 %.

- **Los criterios de adjudicación tienen su llamada**, con sus páginas, como la
  documentación por sobres y a la vez que ella. Sustituyen enteros a los de la general:
  juntar dos lecturas repetiría criterios con otro nombre. Quedan los de la general si la
  llamada falla, si reparte menos puntos o si pasa de 100: ahí estaban los 29 pesos
  equivocados de esas 90 fichas, un bloque contado con sus partes o porcentajes de dentro
  de un bloque. Un peso de esta llamada que su cita no trae se queda sin valor: la pregunta
  lo pide, y alguno lo ponía el modelo para llegar a 100. Con la respuesta general cortada no se sustituye nada: sigue el punto 2.
- **Sin varios lotes, pasar de 100 es contar algo dos veces.** Antes de comparar se quita el
  total de cada bloque y se dejan sus partes: el criterio que suma lo que los demás de su
  grupo (juicio de valor o fórmulas), o algo más si falta alguna. El precio nunca es un
  total, y se para en cuanto deja de pasar de 100. Si la general sigue pasando, gana la que
  quede más cerca de 100, aunque a la dedicada le falte una parte, si trae al menos
  la mitad: 92 bien leídos valen más que 192, y 50 más que 150. Al releer con la misma versión, una así no
  sustituye a la guardada, tampoco a una sin pesos.
- **Con varios lotes también se quita el total de un bloque**, pero solo si lo que queda son
  los 100 puntos de unos criterios comunes, menos lo que falte por leer: si cada lote puntúa
  distinto, suman 100 cada uno. De las 42 fichas con varios lotes que pasaban de 100 el
  2027-01-01, cambia una, y era un bloque contado con sus partes. Probado con 562 repartos
  distintos por lote sacados de los anuncios, quita de más en uno si se leen enteros y en 20
  de 8.764 lecturas a medias (0,2 %): con solo los pesos, esas no se distinguen.
- **El contraste mira también el juicio de valor cuando la ficha no nombra el precio.** Si
  reparte los 100 puntos y el juicio no cabe al lado del precio publicado, no se enseña: son
  notas de dentro de la evaluación técnica. En AENA esa nota es un mínimo para pasar y el
  precio vale 100. El mínimo se queda, sin su peso, y no se quita nada si el anuncio publica
  alguno de esos pesos. Estas fichas también leen el anuncio al abrirse, y en esto se amplían
  el punto 5 y lo que «Consecuencias» dice del contraste. El 2027-01-01 afecta a una de las 222 fichas abiertas con un
  único precio en el anuncio y sin lotes.
- **Un umbral eliminatorio no se pierde en el cambio:** si los nuevos no traen ninguno, el
  de antes se queda, sin su peso.
- **Sobre el punto 4:** si la lectura nueva ya reparte los 100 puntos, de los criterios
  guardados solo se rescatan esos umbrales. Lo demás sería un resumen de los mismos.
- **Sobre el punto 9:** cambiar esa pregunta es, como la de documentación, un cambio de
  código que se mide antes. El examen de modelos sigue con la pregunta general: así su nota
  se compara con las guardadas.
- **La medida semanal se queda corta por lo que el pliego desglosa:** la pregunta pide cada
  criterio y no el bloque, y un 40 del anuncio repartido en 25 y 15 cuenta como no
  encontrado. No se corrige sumando: al cruzar las 622 fichas con el anuncio de otra, el
  reparto cuadraba tantas veces como con el suyo (25 frente a 27).
- La versión del extractor no cambia, para no releer en masa las fichas ya hechas. Las
  guardadas mejoran cuando se releen por otro motivo. La medida semanal las mezcla bajo la
  misma versión: para ver este cambio hay que mirar las fichas por fecha.

## Revisión 2027-01-02: un documento que llega después rehace la ficha

Una ficha se hacía con lo leído hasta ese día. Si luego se leía un anexo —muchas veces el que
trae los criterios— no se rehacía: el 2027-01-02, en 44 expedientes en plazo.

- **Se rehace si el documento puede darle algo:** es otro pliego, o un anexo que habla de cómo
  se puntúa. No cuenta uno con el mismo contenido que otro ya leído, ni un acta. De esos 44
  quedan 30, dos de ellos repetidos de otro anuncio.
- **Solo en lo que admite ofertas,** en el lote nocturno, con sus topes y detrás de lo que
  nadie ha leído todavía. La excepción es lo abierto que nadie sigue: ahí rehacer una de
  tecnología va antes que leer una que no lleva ninguna. Con el lote corto de la segunda mitad
  del mes, esas últimas pueden cerrar sin que nadie las lea.
- **El extra y la relectura paran también con la mitad del día gastada,** y no solo con la del
  mes: el gasto de los trabajos nocturnos consta ahora donde lo ve el asistente.
- **Una vez por documento.** Rehecha, su fecha pasa a ser posterior. Si falla, espera y se
  deja al tercer fallo, como cualquier otra. Lo ya confirmado no se pierde: rige el punto 4.
- **La condición del punto 8 no cambia, lo que cambia es dónde se lee:** el gasto del mes
  consta también en Postgres (`gasto_ia_diario`), que GitHub Actions sí alcanza.
