# Cobertura regional de contratación

## La regla, que no cambia

**Los feeds regionales nunca se suman como cuota de mercado ni como censo.**
Son cobertura de *descubrimiento*: cada uno tiene su propia ventana, su propio
filtro y su propio universo, y sumarlos produce un número que parece un censo
sin serlo. El panel de SLA muestra la fuente y su universo; la página pública
`/cobertura` no publica ninguna cifra agregada, y su ausencia es deliberada.

Los conectores regionales usan `run_connector`: IDs namespaceados, upsert
idempotente, DLQ por aviso y estado de salud/frescura en
`source_ingestion_health`.

## Dónde vive el alcance de cada fuente

En `shared/fuentes.py`, dentro de `REGISTERED_SOURCES`. Cada
`RegisteredSource` declara su `nombre`, su `alcance` (qué universo cubre y qué
no), su `estado` (`activa` | `opcional` | `fuera_de_alcance`) y el
`max_lag_hours` a partir del cual se considera atrasada.

Este documento tenía una tabla con esos mismos datos para tres de las fuentes.
La tabla es lo que T7 retira: había siete fuentes registradas y tres filas
aquí, y nada fallaba por la diferencia. El alcance vive donde vive el
inventario que el healthcheck ya consume, y de ahí sale por dos caminos:

- `GET /api/v1/publico/cobertura` — el contrato público (`api/routes/publico.py`).
- `/cobertura` — la página que lo pinta (`web/src/app/(publico)/cobertura/`).

## Lo que queda fuera (D16, 2026-09-06)

También se declara en `shared/fuentes.py`, en `FUERA_DE_ALCANCE`:
contratos menores, BOE y los portales autonómicos no integrados. Cada entrada
lleva su motivo, la decisión que lo fijó y la fecha, y la vía de entrada es una
petición escrita — no un descubrimiento propio ni una fecha comprometida.

Un ámbito excluido **no** se registra como `RegisteredSource`: no tiene módulo,
ni SLA, ni fila de salud, y el healthcheck lo reclamaría cada seis horas como
una fuente muerta.

## Sindicaciones 1044 y 1143 de PLACSP (2026-10-12; agregadas encendida el 2026-11-04)

Para revisar D16 con algo concreto delante, el dueño decidió escribir ya dos
conectores sobre sindicaciones de PLACSP y no encenderlos hasta decidir. Los dos
están registrados como `opcional`. **Agregadas se encendió el 2026-11-04**, por
decisión del dueño y sin el `make medir-solape` que D42 pedía antes: los avisos
TED de la Comunidad de Madrid, Euskadi y otras plataformas autonómicas llegaban
sin pliegos ni detalle, y esta sindicación es la única vía abierta a ese
contenido. Su URL es el valor por defecto (`off` la apaga) y
`DOCUMENT_ALLOWED_HOSTS` admite desde ese día los pliegos de
`www.contratacion.euskadi.eus` y `contratos-publicos.comunidad.madrid`. La
exclusión de «Portales autonómicos no integrados» sigue, acotada a lo que esos
portales no agregan. **Menores sigue apagada**: su variable va vacía, escribe
`disabled` y no descarga nada, y su exclusión sigue vigente. Cómo se enciende o
se apaga cada una: [runbooks/fuentes-opcionales.md](runbooks/fuentes-opcionales.md).

- **`placsp_agregadas`** — `sindicacion_1044/PlataformasAgregadasSinMenores.atom`:
  lo que las plataformas autonómicas vierten en PLACSP por agregación, sin
  contratos menores. Es la vía para ver los portales «no integrados» sin un
  conector por portal. Mismo parseo, misma puerta tecnológica y mismo universo
  (`technology_observed`) que el feed principal: son oportunidades. Contra lo
  que ya entra, tres capas que ya existían: `id_externo` namespaceado
  (`placsp_agregadas:<expediente>`) que no pisa ninguna fila, el dedupe por
  expediente natural + órgano + CPV4 que corre tras cada lote (la canónica es
  la de PLACSP si existe; si no, la publicada antes), y la clave canónica de la
  superficie pública. La regla dura de este documento sigue en pie: que una
  plataforma llegue por agregación no la convierte en censo.
- **`placsp_menores`** — `sindicacion_1143/contratosMenoresPerfilesContratantes.atom`:
  contratos menores de los perfiles alojados en PLACSP, filtrados por la misma
  puerta tecnológica. **No son oportunidades** y el modelado lo garantiza sin
  migración: estado siempre cerrado, sin plazo, universo propio
  (`placsp_contratos_menores_observed`, fuera de `UNIVERSOS_TECNOLOGICOS`) y sin
  etiqueta `tecnologia` (la evidencia queda en `raw_keywords`). Con eso no
  entran en el Radar, el listado, la superficie pública, los KPIs ni la
  población del clasificador. Lo que aportan son adjudicaciones y empresas:
  quién gana qué y a quién.

Las dos URL se verificaron el 2026-10-24 (GET 200, ATOM CODICE) y las fixtures
de los tests son recortes reales; `--check --dump` sigue siendo el primer paso
al encender cualquiera desde una máquina nueva.

## TACRC: retirada (2026-12-31)

Las resoluciones del Tribunal Administrativo Central de Recursos Contractuales ya no se
ingieren. Su buscador exige una comprobación de que quien consulta es una persona, y lo
que se leía sin ella eran 19 resoluciones del Pleno que no casaban con ningún
expediente. `/cobertura` la declara fuera de alcance; el detalle está en el
[RFC](rfc/2026-12-31-rfc-retirada-tacrc.md).

## Cómo medir el solape antes de abrir un conector (2026-09-14)

D16 se decidió sin saber cuánto de la contratación TI de Madrid, Andalucía y
la Comunidad Valenciana llega ya a PLACSP por agregación (`estado = 'AGR'`) o
por publicación directa. Ese número existe ahora:

```bash
make medir-solape                                   # últimos 12 meses, las tres CCAA de D16
python scripts/medir_solape_agregados.py --meses 24 --ccaa Aragón --json
```

Contra `DATABASE_URL` (solo lectura), imprime por CCAA el total de expedientes,
los del universo tecnológico, cuántos de esos son avisos agregados y por qué
conector entró cada uno; y para cada CCAA de interés, los quince órganos con
más expedientes TI y su mezcla de fuentes. El SQL vive en
`db/repositories/cobertura.py` y usa el mismo predicado de universo que la
superficie pública y la analítica, así que la cifra es comparable con el resto
del producto.

**Cómo se lee.** Un porcentaje alto de agregados en una CCAA sin conector
propio significa que su portal ya vierte en PLACSP y un conector aportaría
poco; un porcentaje bajo con órganos grandes ausentes de la lista es la señal
contraria. D16 se revisa con ese número anotado en el ítem del backlog, no con
una intuición. La regla dura de arriba no cambia: los feeds regionales siguen
sin sumarse como censo.

## Dominios de documentos por fuente (2026-09-14)

`DOCUMENT_ALLOWED_HOSTS` —la allowlist SSRF de `scraper/document_fetcher.py`—
deja de ser un literal aislado: cada `RegisteredSource` declara
`dominios_documentos`, y `dominios_documentos_por_defecto()` los une para las
fuentes que no están fuera de alcance. Un test exige que el valor por defecto
de settings coincida con esa unión. Cuando un conector empiece a emitirlos,
declara su dominio en el inventario y el test dirá qué falta en la allowlist.

Desde el 2026-10-02 emiten referencias tres fuentes (`scraper/documentos_plataforma.py`):

- **PLACSP** (`contrataciondelestado.es`): las del CODICE de cada entry
  (`scraper/codice_parser.py`) y, para los avisos TED cuyo expediente el ATOM
  descarta por el filtro de tecnología, las de esa entry descartada.
- **TED** (`ted.europa.eu`): el PDF del anuncio, para las convocatorias sin
  pareja en otra fuente. TED no publica pliegos; su BT-15 enlaza la página del
  comprador, no el adjunto.
- **PSCP** (`contractaciopublica.cat`): los pliegos de la ficha JSON pública de
  cada publicación. La ficha declara además su anuncio TED, y los dos se emparejan
  si comparten órgano, título o valor estimado.

La ficha HTML de PLACSP no se usa: su `robots.txt` es `Disallow: /` y no sirve
los documentos a un User-Agent que se identifique como bot.

Desde el 2026-11-09 se suma una cuarta:

- **Junta de Andalucía** (`www.juntadeandalucia.es`), a través de las agregadas
  de PLACSP: su CODICE no trae referencias, pero la ficha pública del Perfil de
  Contratante que enlaza cada fila lista sus pliegos en el JSON con el que la
  pinta su web (`scraper.documentos_plataforma.documentos_de_andalucia`). Solo
  de las convocatorias vigentes: adjudicado, el expediente ya no los enseña.
  Un aviso TED emparejado con la agregada lee esos pliegos.

Y desde el 2026-11-19, la pasada de TED va ella misma al portal del comprador
(`TedConnector.pliegos_en_origen`), sin esperar a que otra fuente traiga el
expediente y una pasada posterior lo empareje. El aviso casi nunca enlaza el
expediente —enlaza la portada del portal o el perfil—, así que se resuelve por
lo que sí lo identifica:

- **Junta de Andalucía**: por el número de expediente del aviso (BT-22), en el
  mismo buscador (`documentos_de_andalucia_por_expediente`). El comprador lo
  teclea en el DOUE sin los ceros que lleva en el portal (`CONTR 2026 185738`
  frente a `CONTR 2026 0000185738`): se compara por tramos y solo vale un
  único expediente publicado y, si el aviso enlaza un perfil, de ese perfil. Sin
  perfil solo se busca la numeración corporativa (`CONTR …`): la de cada órgano
  (`3/2026`) se repite de uno a otro.
- **Navarra** (`hacienda.navarra.es`): por el `cod` del anuncio, que es la
  `url` de su agregada en PLACSP —que llega sin documentos— y a veces la del
  propio aviso (`documentos_de_navarra`). La página pública del anuncio lista
  los adjuntos con su descarga directa.

Medido ese día contra los portales, con las 46 convocatorias TED vigentes sin
pliegos: 15 los reciben en esa única pasada (9 de Navarra, 6 de Andalucía). Las
otras 31 no tienen camino abierto: PLACSP y la Comunidad de Madrid lo excluyen
en su `robots.txt` (`Disallow: /`; `/contratos?` y `/medias/`), y Euskadi,
Galicia, La Rioja, la PSCP por perfil y el portal de la Comisión no dan el
expediente por su número en una petición.

Desde el 2026-12-31 un aviso TED encuentra también a su pareja por el valor estimado,
cuando el comprador numera distinto en cada sitio
([ADR-026](adr/ADR-026-caminos-de-lectura-y-precedencia-tecnologica.md)). Eso quita el
duplicado, pero solo trae pliegos si la pareja los tiene. De las filas agregadas de la
base tenían ese día pliego administrativo o técnico 1.572 de 1.700 en Cataluña, 758 de
853 en Euskadi, 339 de 353 en Madrid, 61 de 624 en Andalucía, 10 de 194 en Navarra y
ninguna en Galicia (222) ni en La Rioja (25).

Los pliegos que registra los descarga y extrae la misma pasada, ya cerrada
(`scraper.documentos_plataforma.descargar_pliegos`), el administrativo y el
técnico por delante de los anexos y con presupuesto de tiempo: lo que no cabe
lo recoge la pasada siguiente (`ted_con_pliegos_en_cola`), cuatro horas después,
o antes el lote nocturno. El portal que tarda en contestar cede el turno dentro
de su clase —sus pliegos detrás de los pliegos de los demás, sus anexos detrás
de los otros anexos—, para no gastar el presupuesto de todos. Un PDF escaneado vuelve a `pending` en vez de
quedar `sin_texto`, porque la ingesta no tiene OCR y el lote nocturno sí; por lo
mismo, un ZIP se deja entero para la noche.

**Galicia y Euskadi no emiten referencias, y no por olvido.** Su conector
descarga solo el RSS, sin un solo enlace a pliegos o anexos. Cada `item` de
Galicia trae título, enlace a la ficha, fecha y una descripción en prosa
(estado, órgano, tipo, importe, plazos); el de Euskadi, mucho menos (abajo). Los
documentos viven en la ficha HTML de cada licitación, que el conector no pide:
traerlos exigiría una petición por ficha, revisar su `robots.txt` y una fixture
real. Queda anotado en el backlog (P3 «Referencias a documentos desde Galicia y
Euskadi»).

## Criterios, solvencia y lotes de TED (desde el 2026-12-25)

La Search API de TED no da los criterios con su peso, la solvencia por lote ni
la garantía; el XML eForms del aviso sí. `TedConnector.leer_condiciones` lo lee
con la pasada cerrada y lo guarda en las tablas que ya usa PLACSP
(`licitacion_criterios_adjudicacion`, `licitacion_solvencia`,
`licitacion_garantias`, `lotes`) y en `licitaciones.procedimiento`.

- **De dónde sale el XML.** La dirección de cada aviso (`/es/notice/<n>/xml`) la
  contesta el WAF con un reto de JavaScript. Se baja el paquete diario que TED
  publica para descarga masiva (`/packages/daily/<año><número del Diario>`, unos
  25 MB), en flujo y sin tocar disco. `data.ted.europa.eu` no aporta más: es el
  mismo aviso en RDF, y tampoco tiene los pliegos.
- **Un expediente sin condiciones propias enseña las de su aviso TED**
  emparejado, con su procedencia (`CondicionesOficiales.fuente = "ted"`). Se leen
  al vuelo, no se copian: las de PLACSP mandan siempre que existan, y nunca se
  mezclan las dos.
- **Lo que TED no publica:** el umbral de la solvencia. Da el tipo y un rótulo
  («Cifra anual de negocio»), así que ni el checklist de go/no-go ni los indicios
  la usan, y el primero sigue con la ficha del pliego. El importe de un lote es su valor estimado y no se
  guarda como presupuesto base (ADR-032).

Medido ese día con los 291 avisos vigentes: 237 traen criterios (206 con
porcentaje), 207 solvencia, 12 garantía y 49 varios lotes. Los 54 sin criterios
no los publican en el aviso.

## Criterios, solvencia y lotes de la PSCP (desde el 2026-12-26)

El dataset de Socrata no los da; la ficha JSON que ya se pide para los pliegos,
sí. `scraper.pscp_anuncio.leer_anuncio` los lee de la fase del anuncio, sin otra
petición, y `completar_documentos_pscp` los guarda en las mismas tablas que
PLACSP y TED (`CondicionesOficiales.fuente = "pscp"`).

- **Del dataset** salen además `procediment` y `tipus_tramitacio`, traducidos a
  su código CODICE, `denominacio` como descripción y `durada_contracte` como
  duración o fechas. El dataset trae una fila por lote y la licitación guarda un
  solo plazo: con lotes se guarda lo que digan igual todos (inicio, fin o duración,
  cada uno por su lado) y lo demás queda vacío. Medido el 2026-12-31 sobre las 8.641
  filas canónicas con CPV 48/72, adjudicadas, resueltas o en ejecución desde 2023 y
  sin fin ni duración: 8.634 siguen en el dataset. De ellas, 8.001 no tienen lotes y
  traen un plazo legible, que llena la relectura; en 338 los lotes coinciden en todo y
  en 26, solo en el fin. Las otras 269 no lo traen legible o se contradicen.
- **Se reescriben solo cuando faltan o la fuente cambió la fila**
  (`condiciones_al_dia`): su fecha de lectura entra en el sellado del go/no-go.
- **La solvencia de la PSCP no siempre trae el umbral.** Muchos órganos escriben
  «consultar PCAP», y una cifra sin moneda por debajo de 3.000 no se toma por un
  importe (son trabajos, veces el presupuesto o un año). El checklist de go/no-go
  usa la económica si cifra el volumen de negocios; la técnica, y la económica sin
  esa cifra, solo si el pliego no da nada de su familia.
- **La adjudicación lleva su lote** (`numero_lot` de su fila) desde el 2026-12-30,
  así que la oportunidad abierta sobre un lote ve que se adjudicó. Las anteriores lo
  reciben con `relectura-pscp`: el 2026-12-31 lo tenían 2 de 88.796.
- **El marco de un contrato basado** (`marco_ref`) sale de la misma ficha, en la fase
  que esté. Si sus lotes citan marcos distintos, queda vacío. El dataset dice que es un
  basado, pero no de cuál.
- **El importe de un lote** es su presupuesto de licitación sin IVA. Los textos se
  guardan en catalán, como los publica el órgano.
- **El atraso** (expedientes cerrados antes de esa fecha) lo leen dos pases:
  `relectura-pscp`, sola los sábados, para los campos del dataset, y `python -m
  scripts.backfill_documentos_pscp --aplicar`, que lanza el propietario, para las
  condiciones. Las convocatorias vigentes no los
  necesitan para las condiciones: entran en la pasada diaria.

Medido el 2026-12-25 con 66 fichas reales: 59 traen criterios (50 con el peso del
precio), 59 solvencia (16 con el volumen de negocios cifrado), 55 garantía y 9
varios lotes.

## El RSS de Euskadi (medido el 2026-12-01)

Hasta esa fecha no ingirió ni una fila: el conector solo reconocía ids `?N=` o
`ID:` y los enlaces de Euskadi son
`…/contenidos/anuncio_contratacion/<carpeta>/es_doc/index.html`. Lo que da el
feed, y por tanto lo único que se guarda:

- **Id**: la carpeta (`expcm553288`), la misma en `es_doc` y `eu_doc`.
- **Título, enlace y fecha**: `pubDate` RFC 822 en UTC. La `description` repite
  el título; no hay órgano, importe, estado ni plazo.
- **Tipo de contrato**: una de las `<category>` (`Servicios`, `Suministros`…).
  Las demás son organismos sin orden fijo (a veces el departamento va antes que
  la unidad, a veces después), así que no se elige órgano entre ellas.

**Ventana**: 50 avisos, que el martes 2026-12-01 a mediodía cubrían 2,5 h de
publicaciones (una sola medición); el parámetro `r01PageSize` no pasa de 50 y
no se encontró paginación. El conector corre en cada pasada del carril diario
(`scrape-daily.yml`, cada 4 h, que GitHub retrasa de una a cuatro horas): en
horas de mucha publicación, lo que cae entre dos pasadas fuera de esa ventana no
se ve. Sin medir cuánto se pierde.

**La mayoría son contratos menores**, fuera del alcance declarado (D16): 9 de 10
fichas muestreadas ese día dicen «Contrato menor: Sí», con prefijos de carpeta
de todo tipo (`expcm`, `exposakisap`, `expjaso`, `expgeedu`), y 28 de los 50
avisos eran menores de un mismo ayuntamiento. El RSS no lo distingue: ni la
`description` ni las categorías lo dicen, solo la ficha. Ninguna agregada lleva
carpeta `expcm`, coherente con que la sindicación de agregadas no trae menores.
Por eso el conector pide la ficha (en `www.contratacion.euskadi.eus`, cuyo
`robots.txt` no la excluye) de cada aviso que pasa el filtro tecnológico, y solo
para leer su fila «Contrato menor»: si dice «Sí» lo descarta, y si no la
encuentra el aviso va a la DLQ. Ese día fue una petición por pasada, y ninguna
fila: el único aviso TI era un menor.

**El mismo anuncio llega por las agregadas de PLACSP**, días después (mediana de
2 días en noviembre de 2026) y con órgano, importe, CPV y expediente: 682 de
682 agregadas vascas llevan la carpeta en su URL. Como el RSS no da órgano ni
expediente, ni `detect_duplicates` ni las reemisiones pueden casarlas;
`services.dedupe.detect_duplicados_euskadi` las empareja por la carpeta tras la
pasada de cualquiera de las dos fuentes y deja la agregada como canónica.
