# Reprocesos nocturnos

Cuando mejora una regla (qué criterio es de precio, qué lleva etiqueta SAP, qué
formatos se leen…), lo nuevo entra ya bien y lo guardado se queda como estaba.
`.github/workflows/reprocesos.yml` lo pone al día cada noche, sin que nadie lance
nada. Su turno es el de las 01:52 UTC; lo encola el vigía de la API entre las 02:12 y las
02:25 ([Cuándo corre](#cuándo-corre)). El código está en `scheduler/reprocesos.py`.

## Cómo funciona

Cada reproceso lleva una `version`. La última completada se guarda en
`ingestion_cursors`, en la fila `reproceso_<nombre>`. Si la del código es mayor, la
pasada nocturna aplica la regla a lo guardado por trozos, guarda por dónde va y
sigue la noche siguiente hasta terminar. Sin nada pendiente, acaba en segundos.

Cada regla lleva una huella de su código: el de las funciones por las que se entra
y todo lo que estas usan de `scraper`, `services`, `shared` y `config`, constantes
incluidas. Quien la cambie verá fallar `tests/test_unit_reprocesos.py`, con el valor nuevo de la huella y la pregunta que
tiene que contestar: si cambia lo que se escribe, sube también `version`.

| Reproceso | Cuándo se sube su versión |
| --- | --- |
| `criterio-precio` | cambia qué criterio es precio o cómo se lee su peso |
| `universo-negativos` | cambia la marca de los negativos sembrados para el modelo SAP |
| `reetiquetar-sap` | cambia qué señal basta para la etiqueta SAP |
| `reencolar-documentos` | se aprende a leer un formato, o cambia el lector de PDF |
| `importe-tipo-pscp` | cambia la base que se deduce de un importe adjudicado |
| `separar-empresas` | cambia cómo se reparte una ficha que mezcla empresas |
| `otro-sector` | cambia qué CPV principal deja un aviso fuera del radar, o qué lo salva |
| `etiquetas-galicia` | cambia cómo se separan el estado y el órgano en el RSS de Galicia |
| `nucleo-tipado` | cambia cómo se traduce una fecha o un importe a su columna nueva; además se repite solo, como mucho cada semana, si la medición diaria encuentra filas que no coinciden |
| `empresas` | cambia cómo se normaliza o se empareja una empresa y eso daría ficha a adjudicaciones que siguen sin empresa; no revisa las ya enlazadas |
| `reproceso-lotes` | cambia cómo se lee el lote de una adjudicación |
| `reproceso-ted` | cambia el enlace TED-PLACSP; además se repite solo, como mucho cada semana, si hay avisos de TED con más de 72 h sin su expediente |
| `rectificaciones-ted` | cambia qué versión de una convocatoria rectificada es la vigente |
| `adscripcion-organos` | cambia cómo se deduce el ministerio o el sector de un organismo |
| `pago-administraciones` | cambia cómo se lee el periodo medio de pago que publica Hacienda; además se repite solo cada semana, con los cinco últimos meses, porque trae datos nuevos en vez de arreglar los guardados |
| `fechas-ts` | cambia cómo se traduce una fecha a su columna con zona; además se repite solo, como mucho cada semana, si la medición diaria encuentra filas que no coinciden |
| `nombres-normalizados` | cambia cómo se normaliza el nombre o el NIF de un adjudicatario |
| `historial-importe` | cambia qué diferencia de importe es solo redondeo |
| `eventos-plazo` | cambia qué evento de plazo es un dato que faltaba y no una prórroga |
| `pscp-huerfanas` | cambia qué ficha de PSCP se da por retirada |
| `avisos-modificacion` | cambia qué fila de TED es un aviso de modificación y no una licitación |
| `buscar-actas` | nunca por versión: pide la ficha de cada expediente adjudicado en la PSCP, Euskadi o Andalucía de la que aún no se sabe quién se presentó (`scraper/actas_plataforma.py`). Releer las ya leídas es subir `EXTRACTION_VERSION` en `services/puntuaciones_acta.py` |
| `relectura-placsp`, `relectura-ted`, `relectura-pscp` | el lector guarda un campo nuevo que hay que traer al histórico; no llevan huella, lo decide quien cambia el lector. Las de PLACSP y PSCP además se repiten una vez cuando la auditoría de verdad del dato da por malo lo que arreglan ([ADR-049](../adr/ADR-049-cada-umbral-tiene-consecuencia.md)) |

Los nombres de los que arreglan un dato mal guardado están en `shared/reparaciones.py`,
que cualquier capa puede importar para citarlos.

Al estrenarse cuentan como hechos los que ya se habían corrido a mano en
producción. `empresas` espera a que termine `separar-empresas`: antes enlazaría
contratos a fichas que todavía mezclan empresas. `avisos-modificacion` espera a
`relectura-ted`, que es quien dice qué avisos son de modificación.

## Reparaciones protegidas

Las que cambian de sitio o quitan datos ya guardados van por
`scheduler/reparacion_protegida.py`, que ocupa el sitio del OK previo
([ADR-043](../adr/ADR-043-reparaciones-sin-ok-previo.md)):

| Reparación | Qué hace | Qué se comprueba en cada lote, además de que los contratos y los importes siguen igual |
| --- | --- | --- |
| `separar-empresas` | reparte entre varias una ficha que mezcla empresas | cada contrato acaba en una ficha, y ninguna queda vacía |
| `historial-importe` | borra las filas de historial que solo guardan redondeo, y sus eventos | ningún evento cita una fila borrada |
| `eventos-plazo` | borra las «prórrogas» que solo eran un plazo que faltaba | cada evento borrado no tenía valor anterior |
| `pscp-huerfanas` | saca del radar las fichas que PSCP ya no publica | siguen en la base, y ya no se enseñan |
| `avisos-modificacion` | saca del radar los avisos de modificación de TED guardados como licitación | lo mismo |
| `otro-sector` | saca del radar los avisos de PLACSP y TED cuyo CPV principal es de otro sector, salvo que el título (en TED, también la descripción) diga que se compra informática, hayan entrado por otro CPV 48 o 72, alguien los siga, los revisara como tecnología o recibiera un aviso de ellos, o tengan detrás o delante, como duplicada, una fila que se queda | lo mismo |

- La primera noche ensaya con el 1 %. Si falla más de una de cada diez, lo deshace
  y lo repite la noche siguiente; al segundo ensayo malo queda descartada y llega el
  correo «Reparación de datos descartada».
- Cada lote se comprueba antes de confirmarse. Una fila que no pasa se aparta y se
  reintenta otra noche, una vez.
- Hay un tope por noche, también si se relanza el mismo día.
- Todo lo que cambia queda 30 días en `diario_reparaciones`. *Run workflow* con
  `deshacer` lo revierte, también lo de versiones anteriores, y no repara más. Funciona
  con `REPROCESOS_ENABLED=false`. Las filas que cambiaron después se quedan como están.
  Si el run se corta por tiempo, repetilo antes de que pasen esos 30 días: sigue por
  donde iba (el historial de importe entero son varios), pero ya no comprueba si falta
  algo en el diario. Lo borrado del historial y de los eventos no caduca. Un run en rojo
  con `reparacion_caducada` es que parte del diario se purgó antes de empezar a deshacer:
  no ha tocado nada, porque lo dejaría a medias. Con `reparacion_nada_que_deshacer`, que
  no quedaba nada.
- **Deshacer `otro-sector` no basta.** Las filas vuelven al radar, pero la ingesta sigue
  descartando sus anuncios, así que se quedarían sin cambios de plazo ni adjudicación. Hay
  que revertir también la regla (`es_de_otro_sector`, en `scraper/puerta_tecnologica.py`).

**Si llega «Reparación de datos descartada»**, los datos están como antes. Los
eventos `reparacion_lote_fallido` del log dicen qué comprobación falló; necesita
código y subir la versión.

## Relecturas de la fuente

Un campo que el lector no guardaba solo llega volviendo a leer el anuncio. Lo hace
`scheduler/relecturas.py`, sin diario, porque escribe el upsert de siempre:

| Relectura | Cuándo corre | Qué lee cada vez |
| --- | --- | --- |
| `relectura-placsp` | la misma noche, en la hora de la cola de fallos y si esta no gastó el turno | un ZIP mensual, de 2025-01 al mes en curso |
| `relectura-ted` | con los demás reprocesos | por la API: primero, de una vez, solo los avisos de modificación de 2024-11 a 2026-05; después, todo, un mes por pasada desde 2026-06, que es desde cuando la base tiene TED |
| `relectura-pscp` | los sábados, entre las 22:12 y las 22:25 UTC, en `relectura-pscp.yml` | todo |

- **No meten expedientes que la base no tenga**, ni avisan de ellos: corrigen lo guardado,
  no amplían el corpus. Cuántos faltan, y de qué mes, sale en el informe mensual
  («Expedientes que la fuente publica y no están en la base»); el evento
  `relectura_ausentes` del log nombra veinte.
- **Escriben al terminar de leer.** Si se cortan leyendo, la base se queda como estaba. El
  cursor de la ingesta diaria no se mueve nunca.
- **Cada mes de PLACSP se mide antes y después** con las cifras de
  `scripts/verificar_reingesta.py`. Si aparecen defectos que no había, se para y llega
  «Relectura de la fuente descartada».
- **Lo que no se puede corregir se queda como estaba** y sale en el informe mensual
  («Expedientes y filas que la relectura leyó y no pudo corregir»): los expedientes de PSCP
  con varias filas sin lote y la misma marca, donde nada dice cuál vale, y los avisos o
  adjudicaciones que fallan. No van a la cola de fallos: están en el log, en
  `relectura_repetidos`, `relectura_ilegible` y `upsert_row_dropped`.
- El intento se apunta antes de empezar. Un mes que no se lee entero (se agota el tiempo,
  TED falla) o del que no llega ni una fila (PLACSP no publica el ZIP, o manda otra cosa)
  se repite la noche siguiente, y tras dos intentos se salta. PSCP tiene dos intentos: si
  ninguno acaba, el siguiente la descarta sin leer. Los dos pueden caer en el mismo fin de
  semana, si el del sábado acaba en rojo y el `schedule` tardío hace de reintento. Lo dice el
  informe mensual.
- `rehacer` empieza otra vez desde el primer mes. Con `relectura-pscp` solo la deja
  pendiente: corre el sábado, o al lanzar `relectura-pscp.yml`.
- **Un lote que PSCP deja de publicar** lo retira `relectura-pscp`, que lee el expediente
  entero. La ingesta diaria solo sustituye los lotes que le llegan: puede traer unos un día
  y otros otro. Del ganador que se guardó sin decir su lote solo quita el del mismo NIF; si
  no lo tiene, sale dos veces hasta esa relectura.
- Mientras corre PSCP, la ingesta de las 00:23 espera a que acabe. Se corta antes de las
  4 h para no coincidir con dos pasadas: solo cabe una en cola.

## Volver a pasar uno sin cambiar el código

El mismo **Run workflow** con `rehacer`. Todos son idempotentes. Si el run avisa
«Turno cedido a la ingesta», no apuntó nada: repetilo cuando termine la pasada. El vigía
relanza el turno, pero sin `rehacer`.

## Cuándo corre

GitHub arranca su `schedule` entre 6 y 7 h tarde (del 2026-12-27 al 2027-01-01, entre las
07:51 y las 08:56 UTC), encima de la pasada de ingesta de las 08:23. Por eso a su hora lo
encola el [vigía de turnos](observability-alerts.md#32-el-vigía-de-turnos), y el
`schedule` que llega después termina sin repetir nada, salvo que aquel run fallara.

| Cómo acabó el run | ¿Turno hecho? |
| --- | --- |
| En marcha, o `reprocesos` en verde | sí, aunque soltara el sitio ya dentro: lo que falte, todo si fue nada más entrar, sigue la noche siguiente. También cuenta un `deshacer` lanzado esa noche |
| `puerta` en verde y `reprocesos` omitido, con el aviso «Turno cedido a la ingesta» | no: el vigía lo encola otra vez |
| En rojo | no se relanza; lo reintenta el `schedule` tardío, si llega y no hay ingesta |
| Apagado con `REPROCESOS_ENABLED=false` | sí: no se relanza |

El vigía no lo encola mientras haya ingesta en curso o en cola, ni con menos de 110 min
hasta la siguiente pasada de `scrape-daily.yml`. Un turno cedido o perdido corre, por
tanto, después de la pasada que lo impidió, y una sola vez.

Si el vigía no está, `rescate-turnos.yml` lo relanza pasadas 26 h sin un run que no
cediera, con las mismas esperas.

`relectura-pscp.yml` funciona igual con su turno semanal: lo encola entre las 22:12 y las
22:25 del sábado. Si cede, lo relanza cuando no haya nada en marcha ni una pasada a menos de
15 min, también otro día de la semana, y la pasada que le toque espera a que acabe.
`rescate-turnos.yml` lo relanza a los 9 días. Si una ingesta llega en el minuto que tarda en
prepararse, ya pasada la puerta, suelta el sitio y espera al sábado siguiente: entonces lanzalo a mano.

## Convivencia con la ingesta

Escribe con el grupo de concurrency `scrape` ([ADR-012](../adr/ADR-012-plano-unico-orquestacion.md)),
donde solo cabe un run en cola y el que llega reemplaza al que esperaba. Por eso
el job `puerta` mira antes, fuera del grupo, y no entra si hay ingesta en curso o
en cola. Una vez dentro lo vuelve a mirar entre trozos, como mucho cada minuto, y
suelta el turno; un trozo de los que bajan un ZIP mensual tarda de 4 a 15 min. El último
paso lo mira solo al empezar: releer un mes entero son de 20 a 60 min, y una pasada de
ingesta que llegue entonces espera en la cola a que acabe. Encolado a su hora, el run
termina, si agota todos sus topes, hacia las 05:00; el vigía encola la pasada de las 04:23
entre las 04:43 y las 04:56, así que esperaría unos 15 min, y hasta 35 si GitHub la trae puntual.

`relectura-pscp.yml` tampoco entra con este workflow en marcha. La noche del sábado va ella
primero: si a las 02:12 sigue, o corre aún la pasada de ingesta que esperaba por ella, los
reprocesos aguardan a las dos y corren el domingo, normalmente tras la de las 04:23.

Si la web de PLACSP va lenta (el 2026-12-30 tardó 36 min en un ZIP), la descarga se
corta a los 50 min de pasada y ese mes se repite entero la noche siguiente. No es un
error, salvo que lleve 3 días sin avanzar: entonces llega el correo de abajo.

Con una migración pendiente corre un commit anterior ([ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)),
cuyas versiones son menores que las guardadas, y no reprocesa.

Su último paso relee un mes de la cola de fallos ([dlq-replay.md](dlq-replay.md)) o, si
no hay ninguno, el siguiente de `relectura-placsp`.

## Apagarlo

Variable de repositorio `REPROCESOS_ENABLED=false`. Lo pendiente se retoma al
quitarla. Apaga también la relectura nocturna de la cola de fallos y la de PSCP.

## Si llega «Reproceso automático interrumpido»

Un trozo lanzó una excepción o no pudo bajar su ZIP; los demás reprocesos siguieron. La noche siguiente
lo reintenta desde el mismo punto. Un bloqueo de la BD se arregla así; si el
correo se repite, el error va en el correo y necesita código.

## Lo que sigue a mano, y por qué

En `operaciones-datos.yml`, `historico-agregadas` y `releer-fichas`, que son de una sola
vez. La segunda gasta IA (unos 0,012 USD nocionales por ficha): con `aplicar` encola
`cuantas` (10) y la API las lee, una cada 5 minutos; sin él las cuenta y enseña el antes y
el después de las ya pedidas. La siguiente tanda sigue donde quedó.

`backfill-fechas-ts`, `reingesta-pscp` y `scrape-bulk.yml` hacen a mano lo que ya hacen
solos los reprocesos. Quedan para no esperar a la noche o para acotar los meses.
