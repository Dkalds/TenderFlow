---
tags: [runbook, operacion, migracion]
---

# Runbook — mover las lecturas de «Seguir» a `follows`

**Qué hace este runbook:** cierra la migración de [ADR-031](../adr/ADR-031-seguimiento-unificado.md),
que unifica favoritos, empresas vigiladas y descartes del radar en una sola
tabla. La parte aditiva está hecha desde v130; lo que queda es **mover las
lecturas** y, después, retirar los nueve endpoints antiguos.

**Quién lo ejecuta:** los pasos 0 a 2, nadie: los hace solo el paso
`cambios_solos` de la pipeline (`scheduler/jobs/cambios_solos.py`). El paso 3
exige una RFC con fecha.

**Estado (2026-12-30):** la escritura doble lleva funcionando desde v130 y la
paridad se mide en cada pasada (paso `follows_paridad`). Las 22 mediciones a cero
de la serie anterior (`follows_paridad_faltan`) no miraban la organización ni los
descartes de más: la cuenta de 14 días empieza con la serie nueva.

---

## Por qué no se ha hecho ya

ADR-031 §B fija el orden y el motivo: *«retirar antes de la paridad convierte
un bug de backfill en pérdida de datos del usuario»*. Cada fila que esté en
`watchlist_items`, `watchlist_empresas` o `radar_dismissals` y **no** esté en
`follows` es un seguimiento que desaparece de la pantalla el día que la lectura
cambie de sitio. No da error, no sale en ningún log: simplemente ya no está.

Por eso la condición no es «el backfill corrió» sino «cero diferencias medidas
contra producción», y por eso el número se mide a diario en vez de cuando
alguien se acuerda.

## 0. Leer el número (30 segundos)

Ya está medido. El paso `follows_paridad` de la pipeline lo escribe una vez al
día en `ops_events`:

```sql
SELECT ts::date AS dia, value AS diferencias, detail
FROM ops_events
WHERE event_type = 'follows_paridad_diferencias'
ORDER BY ts DESC
LIMIT 30;
```

| Qué ves | Qué significa |
|---|---|
| `diferencias = 0` 14 días seguidos | La condición de ADR-031 §B se cumple: la lectura se mueve sola (paso 1). Un día sin medición no rompe la racha; dos seguidos, sí. |
| `diferencias > 0` | La lectura no se mueve o, si ya se había movido, vuelve sola a las tablas antiguas. Ir a «Si hay diferencias». |
| Sin filas, o la última de hace más de dos días | El paso no mide: `cambios_solos` sale en error con «Sin medir». Mirá `follows_paridad_medicion_fallida` y `pipeline_post_ingestion` en el log de la pasada. |

El número suma las filas que faltan en `follows` y los descartes que sobran. Una
fila guardada en otra organización o con otra visibilidad cuenta como que falta:
las pantallas filtran por las dos. `detail` desglosa por tabla de origen, que es
lo que dice si el hueco es de favoritos, de empresas o de descartes.

Para ver **qué** filas son (con `user_key` y `target_id`, que el evento no
guarda a propósito), hay que correr la herramienta a mano contra la base:

```
python scripts/check_follows_paridad.py --detalle 20
```

### Si hay diferencias

**La misma pareja sale en «sin reflejar» y en «sin origen».** La fila está en los dos
sitios con otra organización u otra visibilidad. El backfill no la toca: hay que
ver quién la movió en uno solo. Manda la tabla de origen, que es la que se ha
leído siempre; las filas antiguas sin organización las reclama
`claim_legacy_rows` en las dos cuando la persona entra.

**Faltan filas.** El backfill de v130 es idempotente: reejecutarlo es seguro y
es lo primero que hay que probar. Si tras reejecutarlo siguen faltando, **no es el backfill**:
es la escritura doble, y hay un camino de alta que no pasa por ella. Buscar en
`db/repositories/watchlist.py`, `db/watchlist_empresas.py` y
`db/radar_dismissals.py` — los tres tienen la escritura doble al lado del alta;
lo que falta será un cuarto sitio que escribe en esas tablas sin pasar por su
repositorio.

**Sobran descartes.** Bloquean igual: con la lectura movida, el Radar escondería
una licitación que la persona ya restauró. Es una restauración que no llegó a
`follows`; el camino está en `db/radar_dismissals.py`.

**Los favoritos y las empresas que sobran no bloquean.** Son casi siempre
borrados anteriores a la escritura doble que nadie propagó. Se revisan, pero no
impiden migrar: lo peor que hacen es que el usuario vea reaparecer algo que quitó
hace meses.

## 1. Mover las lecturas (la flag `follows_lectura`)

Con la flag encendida, la API decide qué sigue cada persona leyendo `follows`
(`db/repositories/follows.py`, «Lectura desde `follows`»), y la web ya usa un
solo control (`web/src/hooks/use-seguimiento.ts`). La enciende y la apaga
`cambios_solos`, y la API lo nota en un minuto, sin desplegar.

Para llevarla a mano hay dos formas, y ninguna la deshace el proceso:

- Administración → Feature flags. Vuelve a decidir él cuando la flag queda como
  la había dejado. Para que no la encienda, se deja **activa con el despliegue al
  0 %**: apagada sin más es como está de serie, y la encendería al cumplir la racha.
- `FOLLOWS_LECTURA=true` o `false` en el entorno, que manda sobre la flag.
  Cambiarla en Render redespliega la API.

## 2. Ventana de observación

Con las lecturas movidas, la escritura doble **sigue puesta**: las tablas
antiguas siguen recibiendo, así que la vuelta atrás es apagar la flag y nada
más. La excepción es un favorito o una empresa creados por `POST /follows`, que la
web no usa: no tienen fila en la tabla antigua y dejarían de verse. Dejarla al menos un ciclo de facturación antes del paso 3.

El paso `follows_paridad` sigue corriendo y ahora mide la dirección contraria
de lo mismo: si aparecen diferencias **después** de mover la lectura, es que la
escritura doble se rompió y los usuarios están viendo una foto vieja. Con la
primera, la lectura vuelve sola a las tablas antiguas y llega el correo «Función
apagada sola».

## 3. Retirar los endpoints antiguos (RFC)

ADR-031 §B punto 3 y la política de deprecación de
[api-design.md](../api-design.md): ventana de 90 días, cabeceras `Deprecation`
y `Sunset`, y RFC con fecha. Son nueve endpoints; el ADR deja la fecha
explícitamente sin decidir.

Sólo después de esto se puede quitar la escritura doble y, con ella, las tres
tablas de origen.

---

## Qué NO hace el paso automático

`scheduler/jobs/follows_paridad.py` **mide y nada más**. No reescribe
`follows`, no repara huecos y no mueve ninguna lectura, y hay un test que lo
fija (`tests/test_follows_paridad_job.py`). La tentación de «ya que lo he
detectado, lo arreglo» convertiría el número en una tautología —siempre cero,
porque el propio medidor lo pone a cero— y ADR-031 se quedaría sin la señal que
pide.
