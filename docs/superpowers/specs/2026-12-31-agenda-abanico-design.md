# Una sola Agenda, dibujada como un abanico: diseño

- **Fecha:** 2026-12-31
- **Estado:** aprobado por el propietario el 2026-12-31. Entregas 1 y 2, hechas; la
  vista de la 2 la sustituye desde el 2027-01-01
  [la agenda día a día](2027-01-01-agenda-dia-a-dia-design.md). Falta la 3, los meses en
  Renovaciones, que habrá que replantear sin el abanico
- **Maqueta:** canvas de Claude Design
  [«Agenda y Renovaciones · propuesta»](https://claude.ai/artifact/HzSrwdQLTBmrBNnfstW3zt)
  (privado, del propietario). Manda en lo visual; donde discrepe de este documento
  en comportamiento o en cifras, manda este
- **Relacionado:** CU-08, CU-42, CU-43 y CU-49; ADR-014 (el frontend no fabrica
  cifras), ADR-022 (SQL en `db/`), [DESIGN.md](../../../DESIGN.md)

## 1. Qué se quiere y por qué

**Lo pedido.** Agenda y Mercado › Renovaciones «más o menos dicen lo mismo», una
va por fuera y la otra dentro de Mercado, y confunde. El propietario quiere una
sola pantalla, más accesible, más visual y con menos texto. Descartó la segunda
maqueta (un mar) por parecerse a la del Resumen.

**Por qué se solapan hoy.** La Agenda lista todos los contratos vivos de la
cartera, aunque acaben dentro de tres años; Renovaciones lista los contratos del
mercado que vencen, con los propios marcados. El mismo contrato sale en las dos
con palabras parecidas, y la que invita a actuar está dos niveles más abajo.

**Metas**

1. Un solo sitio para «qué viene»: lo que tengo que hacer y lo que podría ganar.
2. Que se entienda de un vistazo cuándo hay algo y cuánto pesa, sin leer.
3. Que nada de lo que hoy se puede hacer en las dos pantallas se pierda.
4. Que ningún enlace guardado, de la campana o de un correo se rompa.

**No son metas:** cambiar qué es un compromiso o cómo se ordena, salvo lo
anticipado (§4.1); tocar Cartera, el Resumen u Órganos (que tiene su propio
diseño).

**Sería un fracaso** aunque funcione: un dibujo bonito que esconda un plazo, o
que obligue a abrir la lista para saber qué hacer hoy.

## 2. Enfoques considerados

**Dónde vive cada cosa**

| | A. Todo en una lista | B. Renovaciones se queda en Mercado, con enlaces | **C. Agenda con dos pestañas** |
|---|---|---|---|
| A favor | Una sola pantalla | Casi no se toca nada | Un sitio, dos preguntas claras |
| En contra | Miles de contratos ajenos entierran lo tuyo | Sigue el lío que se quería quitar | Hay que mover una vista y sus enlaces |

**De dónde salen las burbujas**

| | A. De las 200 filas que ya se piden | **B. Del resumen que ya existe, ampliado** | C. Una ruta nueva que junte todo |
|---|---|---|---|
| A favor | Sin tocar la API | Cifras exactas por mes; se beneficia del precálculo y la caché que ya hay | Una sola petición |
| En contra | Sin filtros vencen unos 3.500 contratos en seis meses: el dibujo mentiría | Una consulta más en el resumen | Mezcla datos propios con mercado y pierde la caché compartida |

**Elegidos: C y B.** El reparto y el dibujo los eligió el propietario sobre las
maquetas; de dónde sale el dato es decisión técnica de quien escribe esto.

## 3. Cómo queda

### 3.1 Pestañas y enlaces

- **Agenda** (`/mi-pipeline`, el slug no cambia) tiene dos vistas: **Pendiente**
  (`vista=agenda`, la de entrada; la clave se conserva por los enlaces y la serie
  de uso) y **Renovaciones** (`vista=renovaciones`).
- **Mercado** pierde Renovaciones y se queda con el análisis.
- Siguen entrando, con sus filtros intactos: `/renovaciones`,
  `/mercado?vista=renovaciones&…`, `/mi-pipeline?vista=horizonte` y
  `/pipeline-alertas`. Hoy `/mi-pipeline?vista=renovaciones` reenvía a Mercado:
  ese reenvío se quita **en el mismo cambio** que añade el contrario, o se
  perseguirían en bucle.
- Los avisos y correos nuevos enlazan ya a la Agenda (`Segmento.ruta`).
- La barra de ámbito ofrece en cada pestaña los filtros que ofrece hoy cada
  pantalla.

### 3.2 Pendiente

**Qué entra.** Lo de hoy, menos los contratos propios que aún no piden nada: uno
solo sale si su ventana de relicitación está abierta o se abre en 30 días; si ya
tiene la renovación preparada, cuando le quedan 30 días o menos; o si no tiene
fecha de fin. Es lo que ya dice el tramo que manda la API (`banda`): se dejan de
pintar los contratos en `despues`. El resto está a un clic, en «Todos tus contratos».

**Las tiras**, de izquierda a derecha:

| Tira | Contenido | Aspecto |
|---|---|---|
| Atrasado | Lo vencido y, en un segundo bloque, «Por cerrar» con «Retirar las N» | Rojo pálido; solo si hay algo |
| Hoy | Lo de hoy | Amarillo |
| 15 días, uno por tira | Lo de ese día | Verde, de oscuro (cerca) a claro (lejos); los días vacíos, una lámina con su número |
| 16–30 | Lo de esos días, con su fecha en cada fila | Lámina, o tira si hay algo |
| Más adelante | Lo que queda a más de 30 días | Igual; solo si hay algo |
| Sin fecha | Lo que no tiene fecha y, en un segundo bloque, las presentadas a la espera | Blanca con borde discontinuo; solo si hay algo |

- Se entra con abierto el primer día con algo de hoy en adelante; si no hay
  ninguno, Atrasado; si tampoco, Hoy con «Nada para hoy» y lo siguiente que venga.
- **Tira cerrada:** día de la semana, número y hasta tres rótulos en vertical con
  su marca. Con más, «+N». Si en su ancho no caben los rótulos, solo las marcas.
- **Marcas:** círculo, una oferta (más grande, más importe); anillo, sin decidir;
  cuadrado, tarea o plazo del pliego; visto, presentada; flechas, contrato por
  renovar. El significado va también en el nombre accesible, nunca solo en la
  forma o el color.
- **Tira abierta:** el número gigante, el día, «En N días» y las fichas de sus
  compromisos con una sola acción sólida, que es la que ya decide
  `agenda-accion.tsx`. Las demás acciones de hoy siguen en la ficha.
- **Muchos en un día:** hasta tres, fichas enteras. Desde el cuarto, filas de una
  línea debajo; pulsar una la convierte en ficha. La tira se desplaza por dentro y
  no crece. Dice cuántos son («8 cosas este día»).
- **Lo que cuelga de una oferta** (tareas y plazos del pliego del mismo día) va
  dentro de la ficha de esa oferta, como hoy en la lista. Un plazo del pliego sin
  fecha va con su oferta, no en «Sin fecha».
- **Contratos por renovar:** no van en una tira sino en una cinta debajo, desde que
  se abre la ventana de relicitación **hasta que acaba el contrato**. Así uno al que
  le quedan dos meses y nadie ha preparado sigue a la vista, con «acaba el 12 de
  febrero», y no como tarea vencida ni como si el plazo hubiera pasado. Pulsarla
  enseña su ficha con la acción de hoy. Primero el que antes acaba; se ven tres y
  «N más» despliega el resto. Los que no tienen fecha de fin van en «Sin fecha».
- **Lo anticipado** (§4.1) va en la misma cinta, y en «Más adelante» si su ventana
  aún no se ha abierto.

**Alrededor**

- Los contadores de hoy son las fichas de arriba, solo los que tienen algo. Pulsar
  uno atenúa lo demás y abre el primer día que lo tenga. Los enlaces del Resumen
  (`?filtro=`) entran con esa ficha puesta. Conservan el importe en juego de la
  semana y el aviso de agenda parcial.
- Abajo: leyenda, «Todos tus contratos», «Por triar N», «Solo míos» y «Ver en lista».
- **«Ver en lista»** (`?lista=1`) enseña la lista y el inspector de hoy, con sus
  atajos de teclado. «Por triar» abre esa lista en su carril (`?carril=triaje`).
- El calendario suscrito pasa a botón de icono con nombre accesible.

### 3.3 Renovaciones

- **Cabecera:** «156 contratos, 80,9 M €», la ficha «8 con riesgo de cambio» (que
  enciende esas burbujas y dice en su pista cuánto importe suman), la ventana (3,
  6, 12 o 24 meses) y «Avisarme», que abre la regla con los filtros puestos, como
  hoy. Sin filtros, explica que hay que acotar primero.
- **Una tira por mes natural**, la primera con lo que queda del mes en curso y en
  amarillo. A 24 meses, una por trimestre.
- **Dentro, un contrato es una burbuja:** más grande, más importe; amarilla, riesgo
  del 35 % o más; con anillo, tuyo o ya anticipado. Una que no quepa entera se
  corta por el borde de la tira con su importe escrito. Un contrato con varios
  adjudicatarios es **una** burbuja.
- **Solo caben las mayores.** Sin filtros vencen unos 500 contratos al mes: se
  dibujan los 40 de más importe y la tira lo dice («los 40 mayores de 506»). El
  recuento y el importe son siempre los de todos.
- **Mes abierto:** el título, sus cifras y la ficha del contrato elegido (cuándo
  vence y si la fecha es publicada o calculada, órgano, riesgo con la marca del
  35 %, importe, quién lo tiene). De entrada, el de más importe que no sea tuyo.
- **«Anticipar»** crea la oportunidad y avisa con «Ver en Pendiente», sin sacar a
  nadie de la pantalla. Hoy salta a la oportunidad. «Ver en Pendiente» la deja
  señalada en su sitio.
- **«Quién tiene más en juego»:** las diez empresas de hoy, en fichas que
  encienden sus burbujas. Sustituye a la gráfica de barras.
- **«Las mejores para anticipar»:** las ocho primeras de la tabla de hoy, una por
  contrato. «Ver la lista» abre la tabla entera con su buscador y la frase que dice
  qué universo cubre.

### 3.4 Móvil, movimiento y accesibilidad

- En móvil el abanico se tumba: las mismas tiras apiladas, que se despliegan. En
  Renovaciones la lista va debajo.
- Cada tira con algo es un botón con `aria-expanded` y un nombre que dice el día y
  lo que hay. Las vacías no entran en el tabulador. Las flechas mueven entre tiras.
- Las burbujas no se recorren una a una con el teclado: con la tira abierta, sus
  contratos se eligen también desde una lista con nombre accesible.
- Con movimiento reducido, abrir no anima.
- **Tema oscuro:** la rampa se invierte, como la de puntuación: lo cercano es lo
  que más brilla. Los colores son tokens de `globals.css` medidos por
  `contraste-tokens.test.ts`.
- **DESIGN.md** cambia: hoy el amarillo solo puede salir en el marco. Se añade la
  excepción de la Agenda (hoy, sin decidir y riesgo de cambio) y el componente.

### 3.5 Estados

- **Cargando:** las tiras con su ancho final, sin saltos al llegar los datos.
- **Sin nada pendiente:** el abanico entero vacío, Hoy abierto y el paso siguiente
  que hoy ofrece la lista (abrir el Radar).
- **Ventana sin vencimientos** o filtros sin resultados: los mensajes y botones de
  hoy (ampliar la ventana, quitar los filtros), en el sitio del abanico.
- **Error:** el panel de error con reintento; en Renovaciones los filtros siguen a
  la vista. Si falla solo el resumen, la tabla sigue en pie.

## 4. Lo que cambia en la API

### 4.1 Lo anticipado deja de parecer perdido

«Anticipar» abre la oportunidad sobre el contrato que vence, que ya está
adjudicado. La agenda ve una adjudicación y la manda a «Por cerrar», donde se
propone «No nos presentamos» y donde «Retirar las N» se la llevaría por delante sin
vuelta atrás. Ya pasa hoy, y el flujo nuevo llevaría a la gente directa ahí.

**Regla:** si la oportunidad se abrió cuando la adjudicación ya constaba en Outvey,
no es un plazo perdido sino una renovación anticipada. Su fecha es la ventana de
relicitación del contrato, calculada como la de los contratos propios; no cuenta en
«por cerrar» ni entra en la retirada en bloque; y cuenta en «sin próxima acción»
mientras nadie le ponga una. Se deduce del dato, así que arregla también las ya
creadas. Si el contrato no tiene fecha de fin, va en «Sin fecha».

El Resumen y el asistente leen la misma agenda y dejan de darla por perdida.

### 4.2 El abanico de meses

`GET /competitive/renovaciones/resumen` gana campos; ninguno cambia ni se quita:

- `totales.contratos`, `totales.importe`, `totales.con_riesgo` y
  `totales.importe_con_riesgo`: por contrato y sin repetir.
- `tramos`: uno por mes (por trimestre a más de 12 meses) con `desde`, `hasta`,
  `contratos`, `importe`, `con_riesgo`, `sin_importe` y `mayores`, hasta 40
  contratos con lo que pide la ficha del §3.3 y los identificadores de sus empresas.

**Por qué totales nuevos.** Los de hoy suman filas de adjudicación, y la fuente
repite el importe entero en cada empresa de una UTE o de un acuerdo marco. Medido
en producción el 2026-12-31, a seis meses y sin filtros: 4.193 filas y 1.607 M €
donde hay 3.529 contratos y 1.124 M €. En Ciberseguridad, 304 filas y 81,9 M €
frente a 156 y 80,9 M €. `contratos_venciendo` e `importe_en_juego` se conservan
porque son contrato publicado; la pantalla deja de leerlos.

Reglas del dato:

- La ventana y los filtros son los que ya comparten el listado y los avisos
  (`_ventana_sql`, `_filtros_sql`). La suma de los tramos es el total.
- El importe de un contrato suma sus lotes, contando una vez cada importe distinto
  de un lote: la regla de `bajas_por_lote_sql`. Sin IVA.
- Su riesgo es el mayor de sus adjudicatarios; «lo tiene», el de más importe «y N
  más». Un acuerdo marco va rotulado como tal (CU-36).
- Con varias fechas de fin, cuenta en el mes de la primera y solo en ese.
- Un contrato sin importe cuenta en el recuento y no se dibuja; `sin_importe` dice
  cuántos son.
- `tramos` es obligatorio en el modelo: así lo precalculado con la forma anterior
  no vale y se recalcula, en vez de enseñar un abanico vacío hasta la ingesta.
- La consulta se mide contra producción sin filtros a 24 meses antes de integrar.

Lo «tuyo o anticipado» se sigue marcando en el navegador cruzando con la cartera y
las oportunidades, como hoy: es una marca por contrato y no una cifra.

## 5. Entregas

Cada una queda completa en producción y no necesita la siguiente.

1. **Una sola Agenda.** Las dos pestañas, los enlaces y redirecciones, los
   contratos que dejan de repetirse y lo anticipado en su sitio (§4.1). Con el
   aspecto de hoy. Quita ya el solape.
2. **El abanico de días** en Pendiente, y la lista detrás de «Ver en lista».
3. **El abanico de meses**: los campos nuevos de la API y Renovaciones.

## 6. Cómo se comprueba

- **Enlaces:** cada ruta vieja del §3.1 llega a su sitio con sus filtros, y ninguna
  vuelve al punto de partida.
- **Lo anticipado:** una oportunidad abierta antes de la adjudicación sigue en «Por
  cerrar»; una abierta después, no, y «Retirar las N» no la toca.
- **Pendiente:** ningún compromiso de la API se queda sin tira o cinta, salvo los
  contratos a más de 30 días (prueba con todas las clases y tramos); el número de cada ficha de arriba es el de lo que deja
  encendido; un día con doce cosas; ninguna cosa.
- **Tramos:** contra Postgres, que suman el total, que un marco con 46
  adjudicatarios cuenta uno y con su importe una sola vez, que respetan los filtros
  y qué pasa sin importe.
- **Recorridos:** se amplían los de la oportunidad en la Agenda y el de
  adaptación a móvil, y CU-08, CU-42 y CU-43 dicen dónde vive cada cosa.
- **A la vista:** las dos pestañas a 1440, 1200 y 390 px, en claro y en oscuro,
  con datos de sobra y sin datos, antes de cada commit de `web/`.

## 7. Lo que queda a quien lo construya

El algoritmo que apila las burbujas (el de la maqueta sirve de punto de partida),
los anchos mínimos de cada tira, cómo se reparten los componentes y si la
redirección desde Mercado se declara en `next.config.ts` o en la página.
