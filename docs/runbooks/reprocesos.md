# Reprocesos nocturnos

Cuando mejora una regla (qué criterio es de precio, qué lleva etiqueta SAP, qué
formatos se leen…), lo nuevo entra ya bien y lo guardado se queda como estaba.
`.github/workflows/reprocesos.yml` lo pone al día cada noche a las 01:52 UTC, sin
que nadie lance nada. El código está en `scheduler/reprocesos.py`.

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
| `etiquetas-galicia` | cambia cómo se separan el estado y el órgano en el RSS de Galicia |
| `nucleo-tipado` | cambia cómo se traduce una fecha o un importe a su columna nueva; además se repite solo, como mucho cada semana, si la medición diaria encuentra filas que no coinciden |
| `empresas` | cambia cómo se normaliza o se empareja una empresa y eso daría ficha a adjudicaciones que siguen sin empresa; no revisa las ya enlazadas |
| `reproceso-lotes` | cambia cómo se lee el lote de una adjudicación |
| `reproceso-ted` | cambia el enlace TED-PLACSP; además se repite solo, como mucho cada semana, si hay avisos de TED con más de 72 h sin su expediente |
| `rectificaciones-ted` | cambia qué versión de una convocatoria rectificada es la vigente |
| `adscripcion-organos` | cambia cómo se deduce el ministerio o el sector de un organismo |

Al estrenarse cuentan como hechos los que ya se habían corrido a mano en
producción. `empresas` espera a que termine `separar-empresas`: antes enlazaría
contratos a fichas que todavía mezclan empresas.

## Reparaciones protegidas

`separar-empresas` cambia de ficha contratos ya guardados. Va por
`scheduler/reparacion_protegida.py`, que ocupa el sitio del OK previo
([ADR-043](../adr/ADR-043-reparaciones-sin-ok-previo.md)):

- La primera noche ensaya con el 1 %. Si falla más de una de cada diez, lo deshace
  y lo repite la noche siguiente; al segundo ensayo malo queda descartada y llega el
  correo «Reparación de datos descartada».
- Cada lote se comprueba antes de confirmarse. Una ficha que no pasa se aparta y se
  reintenta otra noche, una vez.
- Hay un tope por noche, también si se relanza el mismo día.
- Todo lo que cambia queda 30 días en `diario_reparaciones`. *Run workflow* con
  `deshacer` lo revierte, también lo de versiones anteriores, y no repara más. Funciona
  con `REPROCESOS_ENABLED=false`. Las fichas que cambiaron después se quedan como están.
  Si el run se corta por tiempo, repetilo: sigue por donde iba. Un run en rojo con
  `reparacion_nada_que_deshacer` es que no había nada, o ya pasaron los 30 días.

**Si llega «Reparación de datos descartada»**, los datos están como antes. Los
eventos `reparacion_lote_fallido` del log dicen qué comprobación falló; necesita
código y subir la versión.

## Volver a pasar uno sin cambiar el código

El mismo **Run workflow** con `rehacer`. Todos son idempotentes. Si el run avisa
«Turno cedido a la ingesta», no apuntó nada: repetilo cuando termine la pasada.

## Convivencia con la ingesta

Escribe con el grupo de concurrency `scrape` ([ADR-012](../adr/ADR-012-plano-unico-orquestacion.md)),
donde solo cabe un run en cola y el que llega reemplaza al que esperaba. Por eso
el job `puerta` mira antes, fuera del grupo, y no entra si hay ingesta en curso o
en cola. Una vez dentro lo vuelve a mirar entre trozos, como mucho cada minuto, y
suelta el turno; un trozo de los que bajan un ZIP mensual tarda de 4 a 15 min.

Si la web de PLACSP va lenta (el 2026-12-30 tardó 36 min en un ZIP), la descarga se
corta a los 50 min de pasada y ese mes se repite entero la noche siguiente. No es un
error, salvo que lleve 3 días sin avanzar: entonces llega el correo de abajo.

GitHub atrasa a veces la pasada de las 00:23 y esa noche no corre nada. Si pasan
26 h sin un run, `rescate-turnos.yml` lo relanza. Con una migración pendiente corre
un commit anterior ([ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)),
cuyas versiones son menores que las guardadas, y no reprocesa.

Su último paso relee un mes de la cola de fallos: [dlq-replay.md](dlq-replay.md).

## Apagarlo

Variable de repositorio `REPROCESOS_ENABLED=false`. Lo pendiente se retoma al
quitarla. Apaga también la relectura nocturna de la cola de fallos.

## Si llega «Reproceso automático interrumpido»

Un trozo lanzó una excepción o no pudo bajar su ZIP; los demás reprocesos siguieron. La noche siguiente
lo reintenta desde el mismo punto. Un bloqueo de la BD se arregla así; si el
correo se repite, el error va en el correo y necesita código.

## Lo que sigue a mano, y por qué

En `operaciones-datos.yml`, salvo el último:

- `purga-pscp` borra filas.
- `partir-adjudicatarios-pscp`, `backfill-fechas-ts`, `backfill-adj-normalizado`,
  `historico-agregadas` y `alertas-por-defecto` son de una sola vez.
- `reingesta-pscp` relee la fuente entera, no lo guardado, y tarda más de dos
  horas. El dataset trae una fila por fase: cortada a mitad, deja fases viejas a
  la vista y el cursor de la fuente atrás.
- `scrape-bulk.yml` relee meses enteros de PLACSP, no lo guardado: de 20 min a dos
  horas por mes. No pisa lo que el ATOM ya trajo más nuevo.
