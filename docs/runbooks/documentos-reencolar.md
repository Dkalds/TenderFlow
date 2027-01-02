# Reencolar documentos cuyo formato ya se lee

Cuándo: cada vez que `scraper/document_fetcher.py` aprende un formato (la
última, 2026-12-25: Excel `.xlsx`). Desde el 2026-12-26 es automático: quien
añade el formato sube la versión de `reencolar-documentos` en
`scheduler/reprocesos.py` (un test lo exige) y la pasada nocturna reencola los
formatos, los fallos de pypdf y los rechazos del cortafuegos
([reprocesos.md](reprocesos.md)). Lo de abajo sirve para contar antes o para no
esperar a la noche; con `--aplicar` escribe en producción y lo lanza el
propietario (AGENTS.md §6).

## Por qué hace falta

`unsupported` es un estado terminal a propósito
(`DocumentosRepository.mark_unsupported`): reintentar con el mismo extractor
daría lo mismo y se comería el lote nocturno. Nada lo saca de ahí solo. Lo
mismo pasa con las filas que, antes de `v103`, caían en `error` con el detalle
`content-type no soportado: …`.

El caso grande es el DOCX que PLACSP mandaba con el tipo mal escrito
(`application/vnd.openxmlformatsofficedocument…`, sin guion): ~2.140 filas
medidas el 2026-10-23 (1.007 `unsupported` y 1.131 `error`), más 48 ODT, 2 ODS
y 215 ZIP. Desde 2026-09-28 el formato lo decide la firma del contenido, así
que esas filas ya se leen en cuanto vuelven a `pending`. El 2026-12-25 seguían
ahí unos 2.100 DOCX, 217 ZIP y 44 OpenDocument, y se suman 429 XLSX.

## Qué toca y qué no

`make reencolar-documentos` (`scripts/reencolar_documentos_no_soportados.py`,
SQL en `DocumentosRepository.reencolar_formatos_soportados`) devuelve a
`pending`, con `error_detail` vacío:

- filas `unsupported`, y
- filas `error` cuyo detalle empieza por `content-type no soportado:`,

**solo** si su `content_type` es uno de los que el extractor declara
(`supported_content_types()`), comparado sin guiones ni parámetros. No toca:
XML, HTML, RTF, `.doc`, `.xls`, RAR (siguen sin leerse), los PDF que fallaron
al leerse (su `error` no es de formato; ver más abajo) ni las descargas
fallidas (esas las revive el propio lote, `revivir_descargas_fallidas`).

## Desde GitHub

`operaciones-datos.yml` con `operacion: reencolar-documentos` cuenta lo de los
formatos y los fallos de pypdf; con `aplicar`, lo reencola. No hace falta tener
el `DATABASE_URL` a mano.

## Pasos

1. Con un `DATABASE_URL` de producción **con permiso de escritura**, contar
   primero (no escribe nada):

   ```bash
   make reencolar-documentos
   ```

   Sale una línea por `(status, content_type)`. Si el total no se parece a lo
   de arriba, parar y mirar por qué antes de seguir.

2. Reencolar:

   ```bash
   make reencolar-documentos APLICAR=1
   # o: python scripts/reencolar_documentos_no_soportados.py --aplicar --json
   ```

3. Comprobar que la siguiente cuenta da 0 (es idempotente) y dejar que el lote
   nocturno de `pliegos.yml` los drene. Van detrás en `list_pendientes`
   (newest-first y sin plazo abierto casi todos), a razón del lote diario, así
   que tardan varias noches. Los anexos (`additional`) esperan además a que
   bajen los PCAP y PPT pendientes, que van antes desde el 2026-11-09: pueden
   tardar meses. El resumen del job lo cuenta por formato
   (`documentos_por_formato` en `/analytics/quality`).

## Qué esperar

- Muchos DOCX antiguos acabarán en `error` con `descarga fallida:` en vez de
  `extracted`: el token de las URI de PLACSP caduca (~82 % de las antiguas no
  responde). Los que tengan binario guardado (`blob_key`) se extraen del
  almacén sin volver a PLACSP. No es una regresión: es lo que se puede
  recuperar.
- Un ZIP que no contenga nada legible vuelve a `unsupported` con el detalle
  «ZIP sin documentos procesables».
- Un ZIP hostil (ratio de compresión, tamaño por entrada) termina en `error`,
  no en `unsupported`.

## Reencolar los PDF que pypdf no supo leer

Hasta el 2026-12-25 los PDF se leían con pypdf, que no abría los cifrados sin
contraseña de apertura, paraba en 250 páginas y daba por malo el documento
entero si fallaba una. pypdfium2 los lee. Lo que ya se extrajo bien no se toca.

```bash
make reencolar-documentos FALLOS_PYPDF=1            # cuenta, no escribe
make reencolar-documentos FALLOS_PYPDF=1 APLICAR=1  # reencola
```

Medido el 2026-12-25: **375 filas** (177 cifrados, 73 corruptos, 64 por tiempo y
61 por páginas). De 20 probados, 13 se leen, uno va al OCR y seis no eran PDF:
esos vuelven a `error`.

## Lanzar el lote a mano

`pliegos.yml` lanzado a mano sin rellenar nada hace lo mismo que programado: el lote de
10.000 (`PLIEGO_FETCH_BATCH`), hasta su tope de reloj. Para una prueba corta, escribir un
número menor en `fetch_batch`. Entre las 09:37 UTC y la pasada del día no: esa prueba
contaría como la pasada.

## Lo que PLACSP no deja descargar

PLACSP sirve los documentos por dos enlaces. Los de `/wps/wcm/` los rechaza su
cortafuegos («Request Rejected»): el último extraído es del 2026-11-02. Medido
el 2026-12-25: 17.856 `pending`, 6.217 de ellos pliegos, y solo dos tienen copia
por el otro enlace. Tienen circuito propio (`placsp_wcm_breaker`) para no parar
al resto; cada noche se prueban unos pocos, así que bajarán solos si PLACSP los
abre. Las actas de la mesa guardadas hasta el 2027-01-02 van todas por ese enlace:
las baja solo el job `puntuaciones_acta`, que las vuelve a pedir una vez por pasada,
y la ficha dice que esa acta no se pudo leer. La lectura de todo el mercado no las
elige; sí las que lleguen por el otro enlace. Contarlos:

```sql
SELECT status, count(*), max(fetched_at_ts) FROM documentos
WHERE uri LIKE '%/wps/wcm/%' AND retirado_at IS NULL GROUP BY 1;
```

## Reencolar los ZIP que se quedaron sin turno de OCR

Los escaneados de un ZIP comparten `DOCUMENT_OCR_TIMEOUT_SECONDS` (600 s). El que no
llega a empezar deja la fila con «sin turno de OCR» en `error_detail`, con lo demás del
ZIP ya leído. Volver a leerlos se lanza a mano:

```bash
make reencolar-documentos SIN_TEXTO=1            # cuenta, no escribe
make reencolar-documentos SIN_TEXTO=1 APLICAR=1  # reencola
```

Con el mismo tiempo lo normal es que se queden otra vez en el mismo sitio. Antes de la
pasada, subí la variable de repo `DOCUMENT_OCR_TIMEOUT_SECONDS` (por ejemplo, a 1200) y
devolvela después a su valor: si `pliegos.yml` se alarga hasta su tope, lo que se corta es
la relectura de fichas, que va la última. Un ZIP que vuelva a quedarse sin turno sigue
marcado y no entra solo en la cola.

Mientras espera, el documento sigue en su estado y la ficha y el asistente usan lo ya
leído: la petición es solo el prefijo «relectura pedida;» en `error_detail`. Lo relee el
lote nocturno, delante de los demás pendientes y dentro del mismo `PLIEGO_FETCH_BATCH`. El
texto se sustituye solo si la relectura trae más y ninguna entrada sale más corta. Si no:

- sin OCR en el runner, con el OCR ocupado o con la plataforma sin responder (conexión
  fallida o tiempo agotado), sigue en la cola para la noche siguiente. El OCR va de uno en
  uno: varios ZIP pueden tardar varias noches;
- con cualquier otro final (un error HTTP, un enlace caducado, una página HTML, un ZIP
  roto, un OCR que falla), sale de la cola tal como estaba y se puede volver a pedir.

La cuenta suma los escaneados de antes del 2026-09-08, cuando el runner no tenía OCR: esos
no tienen texto y vuelven a `pending`.

## Fuera de alcance

El OCR de escaneados no se amplía con esto: los demás PDF «sin texto extraíble» no
se reencolan, porque el coste por página del OCR sigue sin medir (S8.3, ítem
S8 de [IMPROVEMENT_BACKLOG.md](../IMPROVEMENT_BACKLOG.md)).

## Reencolar lo que era un rechazo del cortafuegos

Del 2026-11-03 al 15 el cortafuegos de PLACSP contestó casi todas las descargas
con un 200 y una página «Request Rejected» de 245 bytes, y el WAF de TED
contesta el PDF del anuncio con un 202 vacío. El fetcher guardaba eso como el
documento: `unsupported` por `text/html`, sin reintento. Desde #738 y #759 son
un fallo de descarga que se reintenta solo; las filas de antes no.

```bash
make reencolar-documentos RECHAZADOS=1            # cuenta, no escribe
make reencolar-documentos RECHAZADOS=1 APLICAR=1  # reencola
```

Toca solo las filas `unsupported` con ese detalle exacto y hasta 300 bytes
(`DocumentosRepository.reencolar_rechazos_del_cortafuegos`): un HTML que
alguien publicó de verdad pesa miles y se queda como está. Medido el
2026-11-19 con la misma condición: **1.854 filas**, 1.515 de PLACSP y 339 de
TED; si la cuenta no se parece, parar y mirar por qué.

**Ejecutado en producción el 2026-11-19** (14:08 UTC): 1.854 filas a `pending`,
y la cuenta siguiente da 0. Se aplicó la misma sentencia por el conector de
Supabase, porque la sesión que lo hizo no tenía salida de red a Postgres; todas
llevan `updated_at = 2026-11-19T14:08:42.252743+00:00`, que es con lo que se
localizan si hubiera que revisarlas.

Qué esperar: 1.081 de las de PLACSP son de expedientes con el plazo abierto y
van delante en `list_pendientes`, entre ellas el pliego administrativo de 80
convocatorias TED vigentes; el resto baja cuando le toque y parte acabará en
`error` por enlace caducado. Los anuncios TED volverán a `error` mientras su
WAF siga retando al bot, ahora con reintento mientras el plazo esté abierto.
