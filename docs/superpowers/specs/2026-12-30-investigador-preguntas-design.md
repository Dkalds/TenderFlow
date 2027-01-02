# Investigador que responde preguntas — diseño

- **Fecha:** 2026-12-30
- **Estado:** aprobado por el propietario el 2026-12-30. Construidas las
  cuatro entregas del §9; la 2, la 3 y la 4, tras la flag `investigador_preguntas`, apagada
- **Relacionado:** CU-23 (preguntar al Investigador), ADR-026 (precedencia de la
  señal tecnológica), ADR-032 (importes y maestro de órganos), ADR-022 (SQL en
  `db/`), [RFC del asistente por MCP](../../rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md)
  (descarta el SQL escrito por un LLM para clientes)

## 1. Qué se quiere y por qué

**Lo pedido:** que el Investigador entienda relaciones y no palabras sueltas.
Que se le pueda preguntar «licitaciones de SAP en defensa con una bajada
superior al 20 %», «las de este órgano» o «las últimas con una tarifa X», y no
solo por una tecnología.

**Qué pasa hoy.** `services/investigador/consulta.py::interpretar` reconoce con
reglas lugar, importe, fechas, plazo, procedimiento y algunos órganos. El resto
son palabras que se buscan en el texto: del ejemplo anterior salen «sap»,
«defensa», «bajada», «superior» y «20%».

**Metas**

1. Responder con contratos o cifras reales a preguntas que combinen los filtros
   del §4, escritas como se habla.
2. Enseñar siempre qué se ha entendido, y poder corregirlo sin reescribir.
3. Distinguir lo comprobado de lo dudoso, y decir qué parte de los datos cubre.
4. Seguir la conversación: «¿y solo en Madrid?».

**No son metas:** consulta libre (SQL escrito por la IA) en la pantalla;
preguntas sobre datos de la propia organización; ofertas de empresas que no
ganaron o salarios, que ninguna fuente publica; un proveedor de IA nuevo.

**Sería un fracaso** aunque funcione: una lista con aspecto seguro que esté mal,
o un cero que oculte que falta el dato.

## 2. Lo que se midió antes de diseñar

Prueba desechable del 2026-12-30: 30 preguntas contra producción (solo lectura)
con el modelo que ya usa el producto. Cuenta como acierto traer al menos el 90 %
de lo que debía salir, con al menos un 90 % de resultados admisibles.

| Variante | Aciertos | Mediana | Máximo |
|---|---|---|---|
| Reglas actuales (leyendo lo que entienden, sin ejecutar) | ~6 | – | – |
| B. La IA escribe el SQL | 17 | 21 s | 55 s |
| C. La IA rellena filtros | 22 | 9 s | 40 s |
| C + filtros de ministerio y sector | 27 | 6 s | 46 s |

**Límites:** las preguntas y las respuestas de referencia las escribió quien
diseñó los filtros; una sola pasada por pregunta; los organismos de cada
ministerio y sector, a mano; y las cifras suponen que solo cuenta la etiqueta
sacada del texto (§5.2).

Tres problemas son de los datos, no de la IA:

- **Organismos.** «SAP en sanidad» encontró 1 de 128: el nombre no dice que un
  organismo sea sanitario. Pero el anuncio sí. En las muestras de
  `tests/fixtures/`, `cac:ParentLocatedParty` trae la cadena completa («D.G.
  CESTIC → Secretaría de Estado de Defensa → Ministerio de Defensa → ADMINISTRACIÓN
  GENERAL DEL ESTADO»), y `cbc:ActivityCode`, la actividad (los servicios de salud
  llevan 7; el CESTIC, 2). `scraper/codice_parser.py` no lee ninguno.
- **Etiquetas.** Para «SAP» hay 1.344 contratos etiquetados por el texto y 114
  solo por el modelo automático (376 M€, uno de ellos un centro de datos de 50 M€);
  ninguno de esos 114 nombra SAP en el anuncio. Entre los primeros se cuelan otras
  «SAP»: apartamentos de verano, publicidad.
- **Bajas.** En «SAP en defensa», solo 1 de los 11 contratos de software
  adjudicados tiene un presupuesto que sepamos sin IVA. Y dividir cada
  adjudicación entre el presupuesto total, cuando hay varias sin lote, da un 94 %
  donde la baja real es casi cero.

## 3. Enfoques considerados

| | A. Más reglas y filtros | B. La IA escribe el SQL | **C. La IA rellena una ficha de filtros** |
|---|---|---|---|
| Alcance | Solo frases previstas | Cualquiera | Las combinaciones del §4 |
| Fiabilidad | Alta en lo previsto | 17 de 30, con errores que no se ven | 22-27 de 30, y lo entendido se enseña |
| Seguridad | – | Choca con el RFC del MCP | La consulta la escribimos nosotros |

**Elegido: C.** El propietario pidió este diseño el 2026-12-30 tras ver la
prueba. El plan inicial dejaba la consulta libre para «el resto»; sale de esta
versión por la fiabilidad y por el RFC. Lo que no quepa en la ficha se dice, y
se cuenta para saber qué filtro añadir después.

## 4. Cómo funciona

```
frase + frases anteriores
   → IA: elige una de tres salidas (primero sin razonar, 1 o 2 s; la petición que
     no contesta en 4 s se corta y se repite, con 8 s; si lo que devuelve no es válido, otra
     vez razonando). A los 3 s sin respuesta, o antes si falla, se pregunta también a
     otro modelo de NVIDIA, razonando y sin las frases anteriores si hay ficha. Gana el
     primero que conteste
       buscar(ficha)      → validar → SQL propio → resultado con cobertura
       sin_datos(motivo)  → «Eso no se publica» + motivo
       no_cubierto(qué)   → «Todavía no sé filtrar por eso» + búsqueda por palabras
   → si la IA falla o tarda más de 20 s: búsqueda por palabras de hoy, avisando
```

La búsqueda por palabras la hace la pantalla: el endpoint responde `palabras` con el
motivo y el cliente llama a `POST /search/semantic`. `no_cubierto` lleva un asunto
de una lista cerrada, para contar qué se pide sin guardar la frase.

**La ficha** (Pydantic, estricta; rechaza campos desconocidos):

| Grupo | Campos |
|---|---|
| Qué | `tecnologias` (lista cerrada del diccionario), `texto`, `cpv` |
| Quién compra | `ministerio`, `sector` (listas cerradas), `organos`, `organos_excluir` |
| Quién gana | `empresas` |
| Dónde | `ccaa`, `provincia` |
| Situación | admite ofertas, en evaluación, adjudicada, anulada |
| Dinero | presupuesto, adjudicado, baja %, tarifa €/hora y perfil (mín. y máx.) |
| Fechas | publicación, adjudicación, fin de plazo de ofertas, vencimiento y duración del contrato |
| Competencia | ofertas recibidas, peso del precio, procedimiento |
| Qué devuelve | listado, ranking de empresas o de órganos (por contratos o importe), recuento, suma adjudicada, suma de presupuesto; baja, importe adjudicado y ofertas recibidas, de media; por año opcional |
| Orden | recientes, importe, baja, plazo, vencimiento |

Reglas fijas:

- **La IA no escribe SQL ni ve resultados.** Recibe la frase, hasta cinco frases
  anteriores, **la ficha vigente** (con los chips que la persona haya quitado), la
  fecha y los vocabularios. Si la ficha y las frases no coinciden, manda la ficha:
  quien quitó «Defensa» no la recupera al preguntar «¿y solo en Madrid?». Ningún
  texto de pliegos o anuncios entra en este paso.
- **El código corrige lo que la IA rellena mal a ratos**, mirando la frase: un lugar puesto
  de organismo («Andalucía»), y lo que nadie ha pedido (fechas, desglose por años, un
  recuento o una suma en vez del listado, solo las abiertas). Lo que ya estaba en pantalla
  se respeta. Va por palabras: ante la duda se deja lo que dijo la IA.
- **Lo que la ficha no mira se dice.** Una lista sin la condición que se pidió parece
  buena y está mal. El código busca en la frase una lista cerrada de condiciones sin
  filtro (requisitos del pliego, UTE, pymes, lotes, cuota…) y la respuesta avisa de las
  que trae. También por palabras: lo que no esté en la lista no se avisa. De las frases
  anteriores solo se recuerda lo que no tiene ningún filtro; lo demás se ha podido quitar.
- **Una pregunta completa empieza de cero.** «Proyectos SAP de prestaciones
  sociales» tras «SAP en defensa» no es SAP en defensa: a la IA le llega sola, sin
  ficha ni frases anteriores. Lo decide el código por cómo empieza y qué nombra la
  frase; la IA, con la ficha delante, copiaba sus filtros aunque se le dijera que
  no. En la duda, la frase afina lo que hay en pantalla.
- **Publicada no quiere decir abierta.** Si la frase habla de publicación y no de
  plazo, el código quita «admite ofertas»: a ratos la IA lo añade por su cuenta y el
  recuento salía de menos.
- **Los nombres los resuelve la base, no la IA.** Órganos y empresas se buscan
  sin tildes y por palabras completas («INTA» no casa con «Quintanar»), tanto en
  el nombre canónico como en el publicado: NTT Data tiene 60 contratos en la
  prueba y por el canónico solo salían 15. Si un nombre no casa con nada, se dice.
  Un órgano incluye lo que cuelga de él (§5.1): sin eso, «universidades» pierde los
  rectorados cuyo nombre no lo dice.
- **Fecha por defecto** cuando la frase no la concreta: adjudicación para lo que
  hable de ganar, adjudicar o baja; publicación para lo demás.
- **Una fuente de cada regla.** Bajas, vencimientos y duplicados salen de
  `db/sql_fragments.py`; no se reescriben.
- **Duplicados, según ADR-026 §D23:** los listados esconden también los
  pendientes de revisar; las cifras y rankings solo quitan los confirmados. Si por
  eso la cifra y su lista no cuadran, se dice cuántos posibles repetidos hay.
- **Atajo:** una sola palabra o un número de expediente va directo a la búsqueda
  de hoy, sin IA.
- **Razonamiento encendido.** Sin él responde en 1,6 s, pero contesta con
  listados a preguntas que no tienen dato.

**Pieza por pieza**

| Pieza | Sitio | Hace |
|---|---|---|
| Ficha y vocabularios | `shared/dto/` | El contrato entre IA, API y web |
| Llamada con herramientas | `llm/` | Función nueva, sin streaming, con el mismo proveedor, presupuesto (`BudgetGuard`) y métricas |
| Traducción | módulo nuevo en `services/investigador/` | Frase → ficha validada; caché por frase, frases anteriores, ficha vigente, día y versión del catálogo |
| Consulta | `db/repositories/` | Ficha → SQL parametrizado → filas, total, dudosos y cobertura |
| API | `POST /api/v1/investigador/preguntar` | Acepta una frase **o** una ficha ya corregida (sin IA) |
| Pantalla | `/investigador`, la misma | §6 |

El endpoint es nuevo porque responde también rankings y cifras: meterlos en
`POST /search/semantic` cambiaría un contrato público. Ese se queda como está y
es la búsqueda por palabras.

## 5. Los datos que hacen falta

### 5.1 De quién depende cada organismo

- El parser lee la cadena de `ParentLocatedParty` y todos los `ActivityCode`. Se
  guarda **por organismo**, no por contrato, en una tabla nueva (migración
  aditiva). Comprobado el 2026-12-30 en el feed oficial: 384 de 384 anuncios la
  traen, y los 93 estatales llegan a su ministerio.
- **Ministerio** = todo lo que cuelga de él en esa cadena, incluidas sus
  sociedades. Una tabla de alias une los nombres que ha tenido («Hacienda y
  Función Pública»). La pantalla enseña qué organismos entraron.
- **Sector:** manda el nombre del organismo, también cuando solo dice el servicio que
  presta (Metro, una autoridad portuaria, las aguas de una ciudad); luego el código de actividad, si
  declara uno solo concreto; y después la cadena («Consejería de Sanidad»). La
  cadena no va antes porque en los 401 anuncios medidos se equivocaba en los tres
  en que discrepa (el servicio de empleo de Extremadura cuelga de Educación). Hay
  organismos que declaran muchos códigos (el Ayuntamiento de Ronda, diez, entre
  ellos salud) y entrarían en todos los sectores: quien declara varios sin nombre
  ni cadena que lo aclaren queda sin clasificar. Los códigos son los de la lista
  oficial `ContractingAuthorityActivityCode-2.10`.
- **PSCP** (Cataluña) no trae la cadena, pero sí departamento y ámbito
  (`nom_departament_ens`, `nom_ambit`). TED y los RSS no traen
  nada, y los contratos de PLACSP anteriores a octubre de 2021 identifican al
  organismo por su NIF: los tres se cruzan por el nombre exacto, si lleva a un solo
  organismo y la comunidad no lo contradice.
- **Histórico.** Los contratos de PLACSP y agregadas ya guardan el identificador
  oficial de su organismo (44.871 de 44.871), y PSCP da los suyos en una consulta.
  Lo completa el reproceso nocturno que ya existe, leyendo los ZIP mensuales y
  escribiendo **solo** la tabla nueva: nadie tiene que lanzarlo.
- Un organismo sin dato **no** se descarta en silencio: el resultado dice cuántos
  contratos de los demás filtros quedan sin clasificar.

### 5.2 Tecnología: comprobada o posible

- **Comprobada:** etiqueta del texto (`tecnologia`) sostenida por una palabra
  inequívoca; o por una ambigua («SAP») cuando el CPV es de informática **o** el
  título habla de software (licencias, aplicación, ERP, módulo, implantación,
  máster…). El título y los CPV de equipos (302, 5032) solo valen para SAP: con el
  302 entrarían los cables Lightning como Salesforce.
- **Posible:** el resto de etiquetas del texto y las puestas solo por el modelo
  automático (`ml_tecnologias`).
- **Por qué no basta el CPV**, que era la primera idea: de los 138 contratos «SAP»
  sin CPV de informática, leídos uno a uno el 2026-12-30, unos 110 son SAP de
  verdad («suministro de 800 licencias SAP»). Los falsos son film de embalar,
  apartamentos o locales de ADIF.
- Se decide al consultar, con lo ya guardado (`raw_keywords`, `cpv`, `titulo`): no
  hace falta columna nueva.
- Las posibles van aparte y **no suman** en cifras ni rankings. No se corrigen en
  masa las etiquetas guardadas ni cambia ADR-026: es el criterio de esta pantalla.

### 5.3 Baja: confirmada o dudosa

- **Confirmada:** presupuesto que consta sin IVA, comparado lote con lote; o, sin
  lotes, una única adjudicación. En los dos casos, de una sola empresa.
- **Dudosa:** no consta si el presupuesto lleva IVA, o hay varias empresas o
  importes; se compara la **suma** de los importes distintos. Dos empresas con el
  mismo importe pueden ser una UTE o un acuerdo marco: la fuente no lo dice.
- **No se calcula** si el presupuesto lleva IVA, es un valor estimado (todo TED y
  parte de PSCP) o el adjudicado es un precio unitario (`SUELO_PRECIO_UNITARIO`).
- La baja media y los rankings por baja usan solo confirmadas.
- La **suma de presupuesto** cuenta solo la base sin IVA declarada y dice cuántos
  contratos quedan fuera por no declararla (ADR-032).

### 5.4 Tarifa por hora: leída del pliego

Sale de `rate_cards`, en las fichas que la IA extrae de los pliegos: es la tarifa
**máxima** de cada perfil y solo existe si el pliego se ha leído (unas 1.560
fichas; 84 con tarifa). Cada resultado lo dice y enlaza a la cita del pliego. La
cobertura se expresa sobre los pliegos leídos, nunca sobre todas las licitaciones.

## 6. Qué ve la persona

Con la pregunta real del propietario y los datos de hoy:

```
┌──────────────────────────────────────────────────────────────┐
│ sácame licitaciones de SAP en defensa con bajada > 20 %   [→]│
├──────────────────────────────────────────────────────────────┤
│ He entendido:                                                │
│ [SAP ×] [Ministerio de Defensa y sus organismos ×]           │
│ [Baja superior al 20 % ×]            Buscar como palabras    │
│                                                              │
│ Ningún contrato confirmado · 1 dudoso                        │
│ La mayoría de estos contratos no dice si su presupuesto      │
│ lleva IVA, así que su baja es orientativa.                   │
│                                                              │
│ DUDOSOS                                                      │
│ ISDEFE · Apoyo en procesos SAP (2018)          Baja 68 %     │
│   219.000 € → 70.400 €. No consta si lleva IVA.              │
│                                                              │
│ LOS MÁS CERCANOS                                             │
│ INTA · Mantenimiento SAP 2020-2022             Baja 14 %     │
└──────────────────────────────────────────────────────────────┘
```

- **Lo entendido** son los chips de hoy, ampliados. Quitar uno repite la consulta
  sin llamar a la IA. «Ministerio de Defensa» se despliega y enseña los
  organismos incluidos.
- **Rankings y cifras** se enseñan como tabla o número, con enlace a los
  contratos que hay detrás.
- **Los más cercanos** solo salen si no hay ningún confirmado y el filtro es
  numérico (baja, tarifa, importe): hasta cinco, sin ese filtro.
- **Conversación:** la siguiente frase parte de la anterior; «Nueva pregunta»
  empieza de cero.
- **Cobertura**, en una línea y solo cuando recorta: «Hemos leído 1.560
  pliegos; 84 traen precio por hora».
- **Mientras espera** (2-20 s): «Leyendo tu pregunta…» y la salida «Buscar como
  palabras».
- **Se conserva** lo de CU-23. La alerta se ofrece si la regla guarda todos los
  filtros; si no, dice cuáles no. El asistente (`/ask`) y sus cifras reciben la
  misma ficha, para que no contradigan la lista.
- **Decidido al construirla:**
  - La alerta se ofrece siempre que la regla guarde al menos un filtro, y dice cuáles
    no guarda. Avisa de lo nuevo que se publique: no de lo ya adjudicado. Del organismo
    casa el nombre, no los que dependen de él; del CPV, el principal; y de la tecnología,
    solo la etiqueta del texto.
  - El asistente lee los primeros contratos de la lista, no los que más se parezcan a
    su pregunta; las cuentas son de todos. Con expedientes marcados, responde de esos.
  - La conversación entera (frase, frases anteriores y ficha) va en la dirección:
    «atrás», recargar y compartir el enlace dan la misma pantalla.
  - El ámbito de la barra no se aplica a las preguntas, y la caja lo dice.
  - Una suma, media o ranking sin contratos con los que calcularse no dice que no
    los haya: lleva a los que cumplen.
  - Una suma adjudicada o una baja media abre solo los contratos que entraron en la
    cuenta (en la suma, también los avisos agregados, que la cifra ya dice que no
    cuenta). Una fila de ranking se abre por el nombre y puede traer más (lo que
    cuelga del organismo, empresas de nombre parecido): la pantalla lo dice.
  - «Mayor baja» solo se ofrece si ya se pregunta por la baja, porque ese orden
    aparta los contratos con una baja dudosa.
  - Tras «eso no se publica» o un fallo, los filtros de antes siguen a la vista,
    porque la frase siguiente parte de ellos.
  - Si la IA no responde o el presupuesto se agotó, se busca por palabras y se
    avisa. Un expediente o una sola palabra van a esa búsqueda sin aviso.

## 7. Seguridad, privacidad y coste

- La ficha se valida y el SQL va parametrizado sobre tablas de mercado. La
  consulta corre con el límite de tiempo de la analítica.
- **Cambio para el registro de tratamientos:** hoy llega al proveedor de IA el
  texto de `/ask`; pasaría a llegar también el del buscador. La pantalla lo dice y
  «Buscar como palabras» no lo envía. El registro lo actualiza el propietario
  antes de abrirlo a clientes.
- El texto de la pregunta no va a logs ni a telemetría: solo salida elegida,
  campos usados, tiempo y número de resultados.
- Las instrucciones no llevan el glosario de la prueba, que explicaba cómo escribir
  SQL y era casi todo su gasto (~8.000 tokens). Si el examen baja, vuelve. Con el
  presupuesto agotado se cae a la búsqueda por palabras. Una respuesta no válida y su
  repetición se cobran las dos, y también la del modelo que llega segundo; una llamada
  cortada por plazo no se anota, porque el proveedor no dice cuánto gastó.

## 8. Cómo se sabe que funciona

- **Examen:** las 31 preguntas del anexo pasan a `tests/eval/` en el PR 2, cada
  una con su referencia escrita como condición SQL y no como lista de contratos. Se
  lanza a mano contra producción en solo lectura: la referencia y la respuesta se
  calculan en el mismo momento, y así no caduca. CI no llama a la IA: prueba fichas
  grabadas, el SQL sobre Postgres y las degradaciones. Desde el 2027-01-02 son 38,
  con las de CPV, duración, medias, UTE, pymes y desiertas, y se lanza desde GitHub:
  `operaciones-datos.yml` con `operacion: examen-investigador`.
- **Cómo puntúa:** listados, con la regla del §2 y contando solo lo comprobado;
  cifras, con un 1 % de margen; rankings, los cinco primeros en su orden; preguntas
  sin dato, si lo dice. En las de organismos, la referencia es la lista hecha a
  mano, revisada; la respuesta usa el dato de la fuente.
- **Para encenderlo a clientes:** al menos 26 de 31 (32 de 38) en cada una de las tres
  pasadas, con organismos reales y no con la lista hecha a mano; ninguna pregunta
  sin dato contestada con un listado; mediana de 8 s o menos.
- Se añaden preguntas del equipo cuando las haya: pesan más que las nuestras.
- Tras una flag, primero para el propietario. Apagarla devuelve la pantalla de
  hoy.

## 9. Orden de entrega

| PR | Contenido | Sirve por sí solo |
|---|---|---|
| 1 | Organismos: parser, migración, ingesta e histórico ([plan](../plans/2026-12-30-investigador-1-organismos.md)) | Empieza a acumular el dato |
| 2 | Ficha, consulta y endpoint con la IA, tras la flag; examen ([plan](../plans/2026-12-30-investigador-2-preguntas.md)) | Se puede medir de verdad |
| 3 | Pantalla: chips, dudosos, cifras y conversación; CU-23 | El propietario lo usa |
| 4 | Asistente y alertas con la misma ficha | Se abre a clientes |

El PR #996 (separar empresas mezcladas) toca los nombres de empresa: el 2 se
escribe sobre lo que quede de él.

## 10. Queda a criterio de quien lo construya

Forma de las tablas de organismos, nombres internos, texto exacto de las
instrucciones a la IA, componentes visuales (con el skill `impeccable`) y formato
de la caché.

**Decisiones mías, a revisar por el propietario:** dejar fuera la consulta libre;
que un ministerio incluya a sus sociedades (RTVE cuelga de Hacienda); que las
etiquetas del modelo no sumen; que un organismo con varias actividades y sin cadena
quede sin sector; el corte de 20 s; y el listón de 26 de 31.

## Anexo: las preguntas del examen

1. licitaciones SAP en defensa
2. licitaciones SAP en sanidad
3. sácame licitaciones de SAP con una bajada superior al 30%
4. contratos de ciberseguridad adjudicados en 2026 con más de un 40% de baja
5. sácame las licitaciones del INTA
6. licitaciones del Ayuntamiento de Madrid publicadas en 2026
7. últimas licitaciones con una tarifa de más de 60 €/hora
8. licitaciones donde paguen al jefe de proyecto más de 50 euros la hora
9. qué contratos de Salesforce ha ganado Accenture
10. quién gana los contratos SAP en defensa
11. top 5 empresas en ciberseguridad por importe adjudicado en 2026
12. contratos de Oracle que vencen en los próximos seis meses
13. cuántas licitaciones de SAP se han publicado en 2026
14. cuál es la baja media en ciberseguridad este año
15. licitaciones abiertas de más de 1 millón en Andalucía
16. contratos SAP de 2026 en los que solo se presentó una empresa
17. qué organismos compran más Salesforce
18. contratos que ganó Indra en el Banco de España en 2025
19. licitaciones de ciberseguridad que cierran en los próximos 15 días
20. licitaciones abiertas donde el precio pese menos del 40%
21. licitaciones de SAP anuladas en 2025 y 2026
22. adjudicaciones a NTT Data de más de 500.000 euros en 2026
23. qué ofertas presentó Indra que no ganó (sin dato)
24. cuánto cobra un programador en Deloitte (sin dato)
25. licitaciones para migrar a S/4HANA
26. compara cuánto se ha licitado de SAP en 2025 y en 2026
27. ¿y en universidades? (tras la 1)
28. ¿y solo en Madrid? (tras la 4)
29. licitaciones del Ministerio de Hacienda de más de 500.000 euros publicadas en 2026
30. cuánto se ha gastado Renfe en SAP
31. sácame licitaciones de SAP en defensa con una bajada superior al 20%
