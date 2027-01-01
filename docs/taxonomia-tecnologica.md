# Taxonomía tecnológica

Qué labels de tecnología reconoce Outvey, de qué tipo es cada uno y por
qué existe. La fuente de verdad es `config/keywords.py` (`TECHNOLOGY_KEYWORDS`,
`TECH_CATEGORIAS`, `TECH_LABEL_TIPO`, `TECH_DEFINICIONES`); este documento
explica el criterio, no lo sustituye. Decisión de producto (D40,
2026-09-14): Outvey es un radar tecnológico para integradores TI, y la
taxonomía se ensancha dentro de TI, por categorías además de fabricantes, no
hacia otros sectores.

## Dos tipos de label

| Tipo | Qué nombra | Ejemplo de título que casa |
|---|---|---|
| `fabricante` | Productos y módulos de un vendor concreto | «Mantenimiento SAP S/4HANA» |
| `categoria` | Qué se compra, sin decir de quién | «Implantación de un ERP» |

Los dos tipos conviven en el mismo dict porque todo consumidor del diccionario
—`scraper.filters` (ingesta), `services.ml.tech_classifier` (multi-etiqueta),
`services.tech_signal` (pliegos), `services.analytics.tecnologias`
(analítica), `services.llm_tech_labeling` (vocabulario cerrado del LLM)—
itera sus claves sin distinguirlas. `TECH_LABEL_TIPO` es donde se distingue
cuando hace falta (UI, documentación, este fichero).

`TECH_DEFINICIONES` resume en una frase lo que cubre cada label y viaja en la
pregunta del etiquetado por LLM: con el nombre solo, el modelo lee
`DESARROLLO` como desarrollo nuevo y deja sin etiqueta el mantenimiento de una
aplicación a medida, que sus keywords sí cubren. Cada definición resume su
lista de keywords y la fila de las tablas de abajo; si cambia una, cambian las
tres.

## Labels

### Fabricantes

| Label | Etiqueta UI | Motivo |
|---|---|---|
| `SAP` | SAP | La práctica fundacional del producto; única con gating de ingesta por defecto (`ML_TECH_GATING_PRACTICES`). |
| `SALESFORCE` | Salesforce | CRM cloud dominante en administración autonómica y sanidad; práctica habitual del integrador objetivo. |
| `ORACLE` | Oracle | Base de datos y ERP (EBS, Fusion, PeopleSoft) presentes en la mayoría de grandes organismos. |
| `MICROSOFT` | Microsoft Dynamics / Azure | Dynamics, Power Platform, Azure y 365: el vendor más transversal del sector público español. |
| `SERVICENOW` | ServiceNow | ITSM de referencia en administraciones grandes; contratos de licencias y evolutivos recurrentes. |
| `WORKDAY` | Workday | HCM cloud; nicho pequeño pero de importe alto (universidades, entes instrumentales). |
| `IBM` | IBM | Maximo, Cognos, WebSphere, DB2, AS/400: parque instalado enorme y contratos de mantenimiento largos. |
| `OPENTEXT` | OpenText | Gestión documental y ECM (Documentum, Content Server) en organismos con archivo electrónico maduro. |
| `UNIT4` | Unit4 | ERP (Agresso) frecuente en universidades y fundaciones públicas. |
| `META4` | Meta4 | Nóminas y RRHH (PeopleNet) muy extendido en ayuntamientos y CCAA. |
| `SOPRA` | Sopra | Sopra HR (HR Access, Pleiades) y Sopra Banking; también aparece como integrador en pliegos SAP. |
| `SAGE` | Sage | ERP de gama media (X3, 200, Despachos) en entes locales y sociedades públicas. |
| `INFOR` | Infor | ERP industrial (LN, M3, CloudSuite, Baan) en empresas públicas y puertos. |

### Categorías (2026-09-14, ampliado 2026-09-27)

| Label | Etiqueta UI | Motivo |
|---|---|---|
| `ERP` | ERP (genérico) | El pliego pide «un ERP» o «un sistema de gestión económico-financiera» sin nombrar vendor; antes ese expediente no tenía label aunque fuese el negocio central del integrador. |
| `CRM` | CRM (genérico) | Igual que ERP para la relación con el cliente o el ciudadano: plataformas de atención ciudadana, contact center, CRM sin marca. |
| `CLOUD_INFRA` | Infraestructura, cloud y redes | Nube, IaaS/PaaS/SaaS, contenedores, virtualización, CPD, almacenamiento, backup y redes de datos (electrónica de red, cableado estructurado, wifi): la capa que el integrador vende junto a cualquier producto. |
| `CIBERSEGURIDAD` | Ciberseguridad | SOC, SIEM, EDR, ENS, auditorías y pentest: la línea de contratación TI que más crece y que no cabía en ningún fabricante. |
| `DATOS_IA` | Datos e IA | BI, cuadros de mando, data warehouse/lake, IA y aprendizaje automático: demanda nueva que llega sin marca (o con marca que no está en la lista). |
| `DESARROLLO` | Desarrollo de software | Desarrollo a medida, mantenimiento evolutivo, factoría de software, apps y APIs: el grueso del CPV 72 no nombra ningún producto. |
| `GIS` | GIS y geoinformación | Sistemas de información geográfica, IDE, geoportales y visores: vertical propia de administración local y autonómica. |
| `SANIDAD_DIGITAL` | Sanidad digital | Historia clínica electrónica, receta electrónica, HIS/PACS, telemedicina: el mayor comprador TI autonómico habla con este vocabulario. |
| `ADMIN_ELECTRONICA` | Administración electrónica | Sede, registro y firma electrónicos, tramitación, interoperabilidad, gestores de expedientes, archivo electrónico: obligación legal (Ley 39/2015) que genera contratación constante. |
| `RRHH_NOMINA` | RRHH y nómina | Sistema o aplicación de nóminas, gestión de recursos humanos, portal del empleado, sin fabricante nombrado: una nómina no es un ERP, y quien la busca no quiere que se le mezcle con la gestión económico-financiera. |
| `GESTION_DOCUMENTAL` | Gestión documental | Gestor documental, sistema o plataforma de gestión documental, ECM, Alfresco o Nuxeo: la custodia y el flujo de documentos digitales, no la tramitación del expediente que los contiene. |
| `PUESTO_TRABAJO` | Puesto de trabajo y soporte | Ordenadores de sobremesa y portátiles, equipos y material informático, microinformática, CAU, service desk, ofimática: el hardware y el soporte del usuario final. |

### Migración de keywords (D2, 2026-09-27)

Las diez keywords de nóminas y RRHH (`sistema de nóminas`, `software de
nóminas`, `sistema de gestión de recursos humanos`, …) salen de `ERP` y pasan
a `RRHH_NOMINA`; las cinco de gestor documental (`gestor documental`,
`sistema de gestión documental`, …) salen de `ADMIN_ELECTRONICA` y pasan a
`GESTION_DOCUMENTAL`. Una fila cuya única señal fuera una de estas keywords
**cambia de familia** la próxima vez que se reingiera (resiembra +
reclasificación), no retroactivamente: lo ya persistido con `ERP` o
`ADMIN_ELECTRONICA` por esa keyword no se reescribe solo. Ver «Efectos de
cambiar la semilla» más abajo.

## Frontera de TI (D1)

Qué cuenta como TI, antes de decidir a qué familia pertenece (2026-09-27):

- **Dentro**: software (licencias, SaaS, desarrollo, mantenimiento de
  aplicaciones), servicios TI (soporte, CAU, outsourcing, consultoría TI),
  infraestructura (cloud, hosting, CPD, redes de datos, virtualización,
  servidores, almacenamiento, backup), ciberseguridad, datos/BI/IA,
  administración electrónica, sanidad digital, GIS y hardware de puesto.
- **Fuera**: formación sobre herramientas (salvo dentro de una implantación),
  suscripciones a contenidos (revistas, bases de datos bibliográficas o
  clínicas), telefonía de voz, publicidad y eventos, y obra civil o
  climatización del CPD.
- Los contratos menores ya adjudicados siguen siendo TI.

## Lenguas cooficiales

La PSCP (Catalunya) publica en catalán, Euskadi en euskera y Galicia en
gallego. La interfaz está solo en castellano; las otras lenguas se cubren en el
dato, con el diccionario y el filtro (D44, 2026-09-14). Con un diccionario solo en
castellano, «desenvolupament de
programari», «software garapena» o «desenvolvemento de software» no casaban
con nada, y eso explicaba parte del 0,46 % de positivos de PSCP (ver
`docs/IMPROVEMENT_BACKLOG.md`, ítem del corpus PSCP).

Cada categoría lleva, además del castellano, las formas en catalán, euskera y
gallego **cuando difieren**; el gallego coincide a menudo con el castellano y
entonces no se repite. Los fabricantes no lo necesitan: «SAP» se escribe igual
en los cuatro idiomas.

Dos particularidades:

- **Euskera**: el sustantivo se declina («zibersegurtasun zerbitzuak» frente a
  «zibersegurtasuna»). Para los términos que encabezan compuestos se lista la
  forma determinada y la raíz. No se intenta cubrir toda la declinación; es un
  suelo, y la tabla `tecnologias_keywords` admite añadir formas desde
  `/ops` (Etiquetado › Diccionario).
- **Catalán**: la ela geminada va con punto volado (`intel·ligència`). El filtro
  compila con `re.escape`, así que el punto es literal y los límites de palabra
  siguen funcionando.

## Criterio de precisión

- **Sintagmas antes que palabras sueltas.** «datos», «software», «seguridad»
  o «contenedores» a secas casan con todo (incluidos contenedores de basura);
  solo entran dentro de una frase («analítica de datos», «plataforma de
  contenedores»).
- **Acrónimos cortos sí**, porque `services.tecnologias_diccionario.patrones`
  compila con límites de palabra: `erp` no casa dentro de «interpretación» ni
  `gis` dentro de «registro». `services/ml/classifier_pipeline._keyword_fallback_score`
  (tier `rules` del clasificador) aplica el mismo criterio desde el 2026-09-14.
- **Sin duplicados entre labels.** Una keyword pertenece a un único label; el
  test `tests/test_taxonomia_tecnologica.py` fija el conjunto de excepciones
  intencionales (hoy vacío).
- **Los términos que no empiezan (o no acaban) en letra llevan otro límite.**
  El patrón de siempre era `\b(kw1|kw2|…)\b`, y con él **`.net` no podía casar
  nunca**: `\b` antes de un punto exige un carácter de palabra pegado, así que
  sólo casaba dentro de otra palabra (`asp.net`) y jamás en «plataforma .NET»,
  que es como aparece en los pliegos. La keyword estaba en el diccionario desde
  su primera versión sin clasificar nada, y sólo se vio al escribir el test que
  compila cada término contra sí mismo (2026-09-15).

  Desde entonces el patrón lo construye `config.keywords.patron_de_keywords`,
  que pone `\b` donde el término empieza o acaba en carácter de palabra y una
  aserción negativa donde no. Lo usan el diccionario vigente
  (`services.tecnologias_diccionario.patrones`), el filtro del scraper y el
  test, para que arreglar un caso lo arregle en los tres. El punto se excluye a
  la izquierda a propósito: `.net` sigue sin casar dentro de `asp.net`, que es
  un producto distinto con su propia entrada.
- **Fuera lo que no es TI** aunque lo parezca: «teleasistencia» (servicio
  social), «gestión documental» a secas (custodia física), «página web» a secas
  (aparece en descripciones como «consultar en la página web»).

## Términos que se añaden y se retiran solos (2026-12-26)

El paso `tecnologias_auto` del cierre (`services/tecnologias_auto.py`, una vez por
semana, sin llamadas al LLM) amplía el diccionario con lo que el LLM vio y las
palabras no. Se apaga con la variable de repositorio `TECNOLOGIAS_AUTO_ENABLED=false`;
un término suelto se retira como se dice abajo.

- **De dónde salen**: secuencias de una a tres palabras de los títulos que el LLM
  etiquetó con una tecnología y las reglas no.
- **Cómo se miden**: contra todos los títulos leídos, contando **órganos** y no
  títulos, para que la plantilla repetida de un organismo no cuente treinta
  veces. Si una persona revisó el expediente, manda ella.
- **Cuándo entran** (`origen = 'auto'`): al menos 16 órganos, cota inferior del
  IC95 de la precisión ≥ 0,80, al menos 5 expedientes que hoy nadie etiqueta y no
  más de 300 en 90 días. Cinco altas por semana como mucho.
- **Cuándo salen**: si la cota baja de 0,70.
- **Lo demás** queda como fila `auto` inactiva, con su `medida` y la regla que lo
  descartó (`auto:precision_insuficiente`, `auto:volumen_excesivo`).

La precedencia de [ADR-026](adr/ADR-026-caminos-de-lectura-y-precedencia-tecnologica.md)
no cambia: un término automático es una keyword más. Con tres límites, porque su
precisión se midió en títulos de anuncios ya admitidos: **se suma** a la semilla o
a la tabla y nunca la sustituye, ni quita una etiqueta que sostiene una palabra
puesta a mano; no admite un aviso cuyo CPV lo contradice (ni en los RSS o TED, que
filtran por palabra); y no puntúa el texto de los pliegos, así que un alta tampoco
obliga a volver a puntuarlos. Nunca toca una fila `manual`; las de serie, solo como
dice el apartado siguiente.

**Revertir uno**: la ficha de la palabra en `/ops` (Etiquetado › Diccionario), con
la lista de serie o con la copia editable, o `DELETE /api/v1/tecnologias/keywords`.
Pasa a ser `manual` inactivo y no vuelve a proponerse, ni solo ni dentro de una
frase más larga. Quitarlo no borra la etiqueta de lo ya ingerido. Recuperarlo a
mano (`PUT`) copia antes la semilla a la tabla si aún no se había sembrado. El
rastro está en `audit_log` con actor `auto:<regla>`, unos
minutos después: lo firma la API, que tiene la clave.

```sql
SELECT tecnologia, keyword, activa, medida FROM tecnologias_keywords
 WHERE origen = 'auto' ORDER BY activa DESC, updated_at DESC;
```

*Medido en producción el 2026-12-26, antes de la primera pasada*: las palabras
puestas a mano aciertan de media un 84 % contra la misma lectura. De los
candidatos probados pasarían «microsoft» (178 de 184 órganos) y «fortinet» (16 de
16); no «office» (31 de 37), «servidores» (54 de 67) ni «autocad» (14 de 17).

## Palabras de serie que se apagan solas (2026-12-30)

Cada semana dos modelos leen el pliego de 100 contratos y dicen qué tecnologías se
contratan de verdad (`services/muestra_tecnologias.py`,
[ADR-045](adr/ADR-045-clasificador-ti-se-examina-y-activa-solo.md)). Con las últimas 13
semanas, `tecnologias_auto` juzga cada palabra donde se midió:

- **Se apaga** con 16 órganos o más y la cota alta del IC95 por debajo de 0,70. Si falla en
  los títulos, en todas partes; si solo falla en el texto de los pliegos, solo allí
  (`medida.donde`: `todo` o `pliego`). Cinco por semana como mucho.
- **Vuelve** cuando la cota baja llega a 0,70: apagada se sigue midiendo. Si en los pliegos
  sigue fallando, vuelve solo a los títulos.
- **El error de los lectores se descuenta** de las dos cotas (`medida.acierto_lectores`), para
  no cargárselo a la palabra.
- **Si los lectores no aprueban su control**, no se mueve nada.
- **Alguien manda más**: volver a añadir la palabra, o retirarla, la deja en `manual` y ya no
  se toca. Copiar la lista de serie a la tabla no enciende lo apagado.

En `tecnologias_keywords` es una fila `auto` inactiva, o la propia fila `semilla` si la
lista ya se copió, con la cuenta en `medida`. La consulta está en el
[runbook](runbooks/clasificador-ti.md#ver-cómo-va).

Lo que la palabra ya había puesto: las etiquetas de `ml_tecnologias` que solo sostenía el
pliego se quitan cuando el pliego se vuelve a puntuar, y solo se vuelven a puntuar los que la
llevan; `tecnologia` solo se reescribe al reingerir.

## Cuántas etiquetas lleva una licitación (2026-10-30)

El detalle llegó a enseñar muchas más etiquetas de las que nadie había
predicho. Causas y reglas que las acotan, todas con test:

- **El bloque «Tecnologías» enseña lo que cada fuente predice**, no lo que
  puntúa (`GET /licitaciones/{id}/tecnologias`). El clasificador guarda una
  fila por etiqueta con probabilidad > 0 —casi todas, con una regresión
  logística— y antes cada una salía con la insignia «ML». Ahora entran el
  título, las filas de ML con `probabilidad >= threshold_aplicado` y las
  señales de pliego (`keywords`, `llm`) con `score >= PLIEGO_TECH_MIN_SCORE`.
- **Keywords ambiguas** (`config.keywords.KEYWORDS_AMBIGUAS`, antes solo en la
  puerta de ingesta): «cpd», «backup», «api», «mantenimiento correctivo»,
  «cuadro de mando»… no ponen etiqueta propia en una fila que ya tiene una
  keyword firme (`etiquetas_con_senal_firme`, en PSCP, PLACSP, TED y los RSS
  regionales). La excepción es «sap» a secas: con CPV 48/72 conserva su
  etiqueta, porque ahí rara vez es un código de material («Licencias del ERP
  SAP» es `ERP,SAP`; 2026-12-24). En TED cuenta también el de la descripción:
  de los avisos guardados ese día solo cambiaba dos, los dos de SAP. Si todo lo casado es ambiguo, decide el CPV como antes. El tier
  `rules` del clasificador les da score 0 salvo que el CPV sea 48/72. Una
  keyword entra en la lista por un ejemplo real; los candidatos salen de
  `scripts/medir_etiquetas_tecnologia.py resumen`.
- **Señal de pliegos** (`services/tech_signal.score_documents`): lo que solo
  aparece en el pliego administrativo no etiqueta; un término cuenta como
  mucho tres menciones; si todos los términos son ambiguos no hay etiqueta; y
  una categoría necesita dos términos firmes distintos (un fabricante, uno).
  En un pliego, además de las ambiguas, es ambiguo el vocabulario de
  tramitación (`KEYWORDS_DE_TRAMITACION`: «firma/factura/licitación
  electrónica», «sede electrónica», «esquema nacional de seguridad», el
  portal de transparencia o de datos abiertos, y sus formas cooficiales), que
  cualquier pliego repite; en el título sigue contando, porque ahí nombra lo
  que se compra.
- **Cuál es la principal** (2027-01-01): `ml_tech_principal` es la de más peso en el resumen, y
  lo que solo dice el pliego entra entre 0,5 y 0,7. Suele quedar por debajo de lo que el LLM leyó
  en el anuncio y de lo que ve el clasificador, que conservan su score. Entre palabras del
  pliego, a igual score gana la tecnología con más términos. Con 90 contratos etiquetados a
  ciegas, de 20 aciertos a entre 64 y 67. Lo ya fundido conserva su peso anterior hasta que se
  rehaga.
- **Modelo sin respaldo** (`TechnologyClassifier._corroborar`, 2026-10-31):
  una etiqueta de un tier ML que pasa su umbral solo se sirve si el texto trae
  alguna keyword suya o el CPV es 48/72. El modelo aprendió de keywords sobre
  esa población y fuera de ella extrapola: con la CPV 32 en el universo ponía
  CLOUD_INFRA a teléfonos de sobremesa y CIBERSEGURIDAD al alquiler de una grúa
  de cámara.
- **El LLM descarta** (2026-12-25, `etiqueta_vetada_por_llm`): si el LLM dice que
  una licitación no es de tecnología, el modelo no le pone ninguna etiqueta; si
  dice que sí, solo las que nombró el LLM (aunque dudara) o las keywords del
  anuncio. Lo que confirmó una persona no se quita nunca. El merge
  deshace las que ya estaban (`services.tech_signal.deshacer_etiquetas_vetadas`):
  ese día sobraban 209 y 253.
- **Con qué se entrena** (2026-12-25): las filas que nadie etiquetó no cuentan
  como negativas, y validación y prueba salen solo de lo que juzgó una persona
  o el LLM. El modelo servido se reajusta con todas.
- **SAP sin que nadie lo nombre** (2026-12-30, `services/sap_sin_mencion.py`): si no
  sale ni en el anuncio, con sus lotes, ni en el pliego, el clasificador no la pone y el
  paso diario `sap_sin_mencion` quita la que hubiera. Con un documento sin leer, a medias,
  escaneado o mal extraído no se toca, y lo que confirmó una persona se queda.
- **Medir**: la precisión por fuente sale en el informe mensual, de la muestra que leen
  dos modelos cada semana. `scripts/medir_etiquetas_tecnologia.py` da el reparto de
  etiquetas por licitación en cada vista y una muestra para mirar casos concretos.

Lo ya guardado se corrige poco a poco: el cambio de `VERSION_MATCHER` hace que la
señal de pliegos se vuelva a puntuar entera (unas 300 por noche en `pliegos.yml`, que
corta a los 600 s; lo nuevo va delante), y las filas de `licitacion_tecnologia_score` fundidas desde señales que ya no pasan las
deshace el merge, 300 por pasada. Para no esperar,
`.github/workflows/etiquetas-tecnologia.yml` lo hace a demanda: `medir` (solo lectura) y `recalcular` (re-puntúa, por tramos y de uno
en uno, las licitaciones con señal de pliego fundible de otra versión y, solo
cuando no queda ninguna, `precompute_ml_tecnologias(force=True)` +
`merge_doc_signals`).
`tecnologia` solo se reescribe al reingerir.

## Módulos SAP

`GET /analytics/tecnologias` da también los módulos SAP (S/4HANA, FI, Ariba…), que
desde el 2027-01-01 no enseña ninguna pantalla. Se buscan en el título y solo en lo etiquetado como SAP: «financiero» es keyword de
SAP FI y casaría con cualquier asesoramiento financiero. Una licitación que
nombra dos módulos cuenta en los dos.

## Efectos de cambiar la semilla

- **`filter_version` cambia solo**: es el hash del contenido del diccionario
  (`services/tecnologias_diccionario._hash_de`). La serie analítica «por
  tecnología» se corta en la fecha de la resiembra, y los conteos de antes y
  después no son comparables (ADR-014; nota en
  `docs/frontend-data-invariants.md`).
- **Añadir aquí no basta para producción**: hay que resembrar
  (`POST /api/v1/tecnologias/keywords/sembrar` o, en `/ops`, Etiquetado › Diccionario). La siembra es
  idempotente y no reactiva lo que alguien desactivó a mano.
- **Clasificador multi-etiqueta**: las categorías nacen sin positivos, así que
  `train` las deja en el tier `rules` (keywords con umbral propio) hasta que el
  feedback humano o el etiquetado LLM las alimente. Un modelo serializado antes
  del cambio conserva sus trece labels hasta que se reentrena.
- **Gating de ingesta**: no cambia. `ML_TECH_GATING_PRACTICES` sigue nombrando
  qué labels aceptan un expediente; añadir una categoría al diccionario no la
  convierte en criterio de aceptación.

## Cómo añadir un label

1. Entrada en `TECHNOLOGY_KEYWORDS` (lista en minúsculas, sintagmas, con las
   formas ca/eu/gl si difieren).
2. Entrada en `TECH_CATEGORIAS` (etiqueta UI), en `TECH_LABEL_TIPO` y en
   `TECH_DEFINICIONES` (una frase para el LLM). El módulo falla al importar si
   los cuatro mapas no declaran los mismos labels.
3. Fila en la tabla de arriba con su motivo en una línea.
4. `tests/test_taxonomia_tecnologica.py` verde (≥ 5 keywords, sin duplicados,
   detección sobre títulos reales).
5. Resembrar en cada entorno.
