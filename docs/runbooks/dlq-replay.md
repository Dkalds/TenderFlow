# Runbook: DLQ Replay

**Propósito**: Entender qué hace sola la Dead Letter Queue (`failed_extractions`)
y qué necesita un cambio de código: cuando un aviso no se sabe leer.

**Cuándo**: Alerta `DLQ: …` (ver abajo) o degradación del pipeline.

---

## Ver estado actual de la DLQ

La consola de administración (tarjeta «Gestión de DLQ», `GET /admin/dlq`)
enseña las entradas abiertas y agotadas con su resumen. Desde un shell:

```bash
python - <<'EOF'
from db.dlq import count_unresolved, unresolved_error_summary
print(f"Abiertas: {count_unresolved()}")
for r in unresolved_error_summary():
    print(f"  {r['error_type']:30s} n={r['n']:4d}  abiertas={r['abiertas']}  agotadas={r['agotadas']}")
EOF
```

## Cómo se reintenta

`scheduler.dlq_retry.retry_failed_extractions` corre como paso post-ingesta
de cada carril y como job del scheduler. El carril diario excluye los meses
`bulk_YYYYMM` y `placsp_watched_company_awards_bulk_YYYYMM`, que tardan de 20 a
60 min cada uno: de esos, `reprocesos.yml` relee uno por noche
([reprocesos.md](reprocesos.md)) y, si no hay ninguno, usa esa hora para la relectura
mensual de PLACSP. Lo hace sin escribir sobre un expediente cuya versión
guardada sea posterior a la del ZIP. Si el ZIP tarda más de 20 min en bajar, la
relectura se corta y el mes sigue pendiente. En esas dos fuentes el corte se apunta
con ámbito `fetch` y como error de red: si se agota, vuelve solo a la cola.

Una pasada que solo lee una parte del mes se apunta aparte, para que su verde no
cierre el fallo del mes entero: `ted_bulk_YYYYMM` (los expedientes que espera TED;
al reintentarla se buscan solo esos) y `cpv_<prefijos>_bulk_YYYYMM` (el backfill de
una familia de CPV; se relee el mes entero).

Para lanzarlo a mano:

```bash
python -c "from scheduler.dlq_retry import retry_failed_extractions as r; print(r())"
```

Agrupa las entradas vencidas por conector y hace **una** pasada por fuente; el
resultado de esa pasada vale para todas sus entradas. Una entrada sale del
ciclo así:

- **Resuelta**: la pasada fue bien y no volvió a registrar ese mismo fallo.
- **Agotada tras `DLQ_MAX_RETRIES`**: la pasada siguió fallando. Avisa con la
  alerta ERROR «entrada agotada sin resolver» solo si el error pide código; los
  de red, los de la BD y los de esquema los atiende la sección siguiente.
- **Agotada en el primer ciclo, con su causa** (alerta WARN):
  - «fuente que no se puede reintentar»: la fuente no tiene dispatch o está
    apagada (sindicación sin URL).
  - «avisos que el reintento no vuelve a leer»: ver la sección siguiente.
  - «avisos que vuelven a fallar al releerlos»: el reproceso del mes volvió a
    registrar el mismo fallo de parseo o persistencia.

Para devolver a la cola o cerrar una entrada concreta, usá «Reintentar» y
«Descartar» en la consola (`POST /admin/dlq/{id}/reintentar|descartar`): dejan
rastro en `audit_log`.

El aviso `dlq_above_threshold` del healthcheck cuenta solo las abiertas
(`info.dlq_abiertas`); las agotadas van en `info.dlq_agotadas`.

## Qué pasa con las agotadas

Desde el 2026-12-26, el paso `dlq_agotadas` del cierre (`scheduler/dlq_agotadas.py`)
decide cada una en cada pasada, por este orden:

| Regla | Cuándo | Qué hace |
| --- | --- | --- |
| `pasada_posterior` | falló una pasada entera y una posterior de esa fuente fue bien (el cursor no avanza si falla, así que releyó el tramo) | la cierra |
| `expediente_presente` | falló un aviso y su expediente se volvió a escribir después, sin repetir el fallo | la cierra |
| `irrecuperable` | pasaron `DLQ_DESCARTE_DIAS` (30) desde el primer fallo | la descarta, con un aviso WARN por pasada que agrupa todas |
| `esquema_al_dia` | faltaba una columna o una tabla y la BD ya tiene la revisión del código | la devuelve a la cola |
| `causa_pasajera` | error de red o de BD, o tramo del feed saltado, un día después de agotarse | la devuelve a la cola |

Las demás esperan a que se corrija el código o se cumpla el plazo. Cada decisión
deja en `audit_log` un `dlq.discarded` o `dlq.requeued` con actor `auto:<regla>`,
que firma la API unos minutos después. Solo se cierra el registro del fallo, nunca un dato: si el fallo vuelve, entra una
entrada nueva. Una cerrada no se reabre; para traer su dato, reprocesá el mes.

De las 62 agotadas del 2026-12-26, a las 62 les corresponde `pasada_posterior`: se
cierran en la primera pasada con este código, sin hacer nada.

Se apaga con la variable de repo `DLQ_DESCARTE_DIAS=0`; con otro número cambia el
plazo. Mientras esté apagado avisan todas al agotarse, y se pueden descartar por
lotes con `python scripts/descartar_dlq_agotadas.py --antes-de 2026-10-01` (cuenta
sin escribir si no se pasa `--aplicar`).

### Si llega «entradas descartadas sin recuperar el dato»

El correo dice fuente, ámbito y error. Con ámbito `parse`, `licitacion` o
`adjudicacion` puede faltar un aviso, parte de lo que trae o una de sus
adjudicaciones: seguí la sección siguiente. Si el `payload_ref` es una fecha o un
fichero, no se pudo leer la clave del expediente ni comprobar si entró después:
buscalo antes de reprocesar nada. Con ámbito `fetch`, la fuente lleva un mes sin una
sola pasada buena, y el healthcheck ya lo dice.

## Avisos que no parsearon o no persistieron (`scope="parse"` / `"licitacion"` / `"adjudicacion"`)

`run_connector` registra un aviso que no parsea con `scope="parse"` y uno que la
base rechaza por su contenido (una fecha que no existe, un texto que no cabe en su
índice) con `scope="licitacion"`. El upsert enruta una adjudicación que viola un
constraint (CHECK de fecha, FK a `licitaciones`, NOT NULL) o trae un valor fuera de
rango con `scope="adjudicacion"` (RFC dlq-violaciones-integridad-upsert). En los
tres casos `payload_ref` localiza el aviso y se recorta a 500 caracteres: en
`parse`, la clave de su expediente si se pudo leer (en contratos menores y consultas
de PLACSP, siempre el `<updated>`); en `licitacion`, su `id_externo`, o la clave de
la modificación en los avisos de modificación de TED; para adjudicaciones,
`licitacion_id:nif:importe_adjudicado`.

Un aviso rechazado no frena a su fuente: el lote se repite aviso por aviso, los
demás se guardan y el cursor avanza. También si venía solo y el error es de su valor
(una fecha, un número o un texto que no caben en su columna). Si la base rechaza todos
los de un lote de dos o más y la pasada no había guardado ningún otro, falla entera con
`scope="fetch"` y el cursor no se mueve, porque ahí el problema no es un aviso. Con las
modificaciones de TED la regla es la misma. De un aviso rechazado puede haberse escrito
una parte: la licitación va antes que sus lotes y sus adjudicaciones.

Su reintento depende de la fuente:

- **Fuentes incrementales** (ATOM, sindicaciones, TED, PSCP, RSS): leen hacia
  delante desde su cursor, que ya dejó atrás el aviso. Reintentarlas no lo
  relee, así que la entrada **se agota en su primer ciclo** con la alerta
  «avisos que el reintento no vuelve a leer». Reencolarla desde la consola la
  vuelve a agotar. Se cierra sola cuando el expediente vuelve a entrar, si su
  `payload_ref` es la clave del expediente.
- **Meses** (`bulk_YYYYMM`, `placsp_watched_company_awards_bulk_YYYYMM`): el
  reproceso relee el mes entero. Si el aviso entra, la entrada se resuelve; si
  vuelve a fallar, se agota con «avisos que vuelven a fallar al releerlos».

Inspeccionarlas (abiertas y agotadas):

```bash
python - <<'EOF'
from db.dlq import get_failure, list_exhausted, list_unresolved
for f in list_unresolved(limit=200) + list_exhausted(limit=200):
    if f["scope"] in ("parse", "licitacion", "adjudicacion"):
        r = get_failure(f["id"]) or {}
        print(f"  {f['id']:5d} {f['fuente']:20s} {str(r.get('payload_ref')):40s} {f['error_type']}")
EOF
```

Causa raíz típica de `licitacion` y `adjudicacion`: un valor que el parser deja
pasar y su columna no admite. Tras corregir la causa, el remedio es reprocesar el
mes del aviso (el `DELETE`-then-insert del upsert y el `UNIQUE` lo hacen
idempotente). Cuando la fila entra limpia, descartá la entrada desde la consola o,
para un lote:

```bash
python - <<'EOF'
from db.dlq import mark_matching_resolved
n = mark_matching_resolved("placsp", scope="adjudicacion")
print(f"Marcados como resueltos: {n}")
EOF
```

No hay replay filtrado por tipo de error.
