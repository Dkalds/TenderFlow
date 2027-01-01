# Clasificador de informática («es TI»)

`.github/workflows/nivel1.yml` corre cada día a las 02:08 UTC. Dos modelos de NVIDIA leen
pliegos reservados, con eso se examina el clasificador, y el clasificador se entrena, se activa
o se retira solo. Nadie tiene que etiquetar ni activar nada. El porqué está en
[ADR-045](../adr/ADR-045-clasificador-ti-se-examina-y-activa-solo.md); quién elige a los dos
lectores, en [modelos-ia.md](modelos-ia.md).

| Paso | Qué hace | Qué no hace |
| --- | --- | --- |
| `examen` | Controla a los lectores (80 pliegos, una vez por pareja) y lee hasta 60 pliegos más por noche | Sin dos lectores no lee; si no aprueban el control, prueba con la pareja siguiente |
| `tecnologias` | Sigue con la muestra semanal de etiquetas: 100 contratos, uno por órgano, hasta completarla. Después lee los que falten para el control de los lectores (`controles` en el log) | No apaga palabras: lo hace el paso semanal `tecnologias_auto` de la ingesta ([reglas](../taxonomia-tecnologica.md#palabras-de-serie-que-se-apagan-solas-2026-12-30)) |
| `entrenar` | Entrena si el examen da para juzgar, hay etiquetas que coincidan con él, ha crecido un 25 % desde el último intento y ha pasado una semana (30 días si ya hay versión sirviendo). Sube el artefacto si pasa el gate | No activa |
| `revisar` | Puntúa en sombra, compara la versión servida, activa a los siete días o retira, y pone `ml_proba` al día | Con `ML_PRED_AUTO_ACTIVATE=false` no cambia de versión |

## Ver cómo va

El [informe mensual](observability-alerts.md) trae cuántos pliegos hay con respuesta, qué falta
para poder juzgar, qué pareja lee, qué versión sirve y qué parte de cada fuente tiene pliego.

```sql
-- Qué pasó cada noche: `corte` dice qué paró la lectura, y `detalle` por qué no se entrenó.
SELECT ts, event_type, value AS leidos, detail FROM ops_events
WHERE event_type IN ('nivel1_examen', 'nivel1_entrenar') ORDER BY ts DESC LIMIT 14;

-- El control de cada pareja: hacen falta 40 leídos por clase, y 37 aciertos si siempre coinciden.
SELECT lectores, clase, count(*) AS leidos,
       count(*) FILTER (WHERE lectura_a = lectura_b) AS coinciden,
       count(*) FILTER (WHERE lectura_a = lectura_b AND lectura_a = (clase = 'ti')) AS aciertan
FROM examen_nivel1 WHERE completa AND clase IS NOT NULL GROUP BY 1, 2;

-- Las versiones, por qué no pasó cada una y quién la activó o retiró.
SELECT version, is_active, trained_at, notes, metrics_json::jsonb -> 'activaciones' AS cambios
FROM model_versions WHERE name = 'nivel1' ORDER BY version DESC;

-- La muestra de etiquetas, por semana y pareja. `control`: [leídos, con acuerdo, aciertos], y
-- hacen falta 40 leídos por clase en la ventana de 13 semanas. `completa`: están los 100
-- casos, o no quedan órganos que leer, y se han buscado los controles que faltaban; con menos
-- de 50 casos la semana no cuenta.
SELECT periodo, ok AS completa, datos -> 'casos' AS casos, datos -> 'fuentes' AS fuentes,
       datos -> 'control' AS control
FROM registros_mantenimiento WHERE tipo = 'muestra_tecnologias' ORDER BY periodo DESC;

-- Las palabras de serie que se han apagado o encendido solas, con su medida.
SELECT tecnologia, keyword, activa, medida, updated_at FROM tecnologias_keywords
WHERE medida ->> 'decision' IS NOT NULL ORDER BY updated_at DESC;
```

`examen.cuentas` de `metrics_json` dice cuántos casos quedaron fuera porque los lectores no
coincidieron y cuántos porque una persona contradijo al pliego.

## Si la pasada sale en rojo

| Qué dice | Qué hacer |
| --- | --- |
| `falta NVIDIA_API_KEY` o `NVIDIA rechaza la clave` | Renovar la clave ([modelos-ia.md](modelos-ia.md)). Es del propietario |
| `faltan N pliegos de control de la clase…` | No hay bastantes pliegos con CPV inequívoco y texto legible. Mirar `pliegos.yml` y `casos_lectura` en `db/repositories/modelos_llm.py` |
| `suspenden=[…]` | Esa pareja no aprueba el control de CPV inequívoco y ya se ha probado con la siguiente. Mirar en qué falla con la consulta de arriba. Si se repite cada noche con `ninguna pareja aprueba el control…`, no quedan parejas: hace falta un modelo nuevo ([modelos-ia.md](modelos-ia.md)) |
| «Leer etiquetas de tecnología» en rojo, con `avisar=True` | Las parejas de `suspenden` no aprueban el control de esa pregunta y no queda otra que probar: mirar la clase que falla con la consulta de arriba. Mientras, no se apaga ni se enciende ninguna palabra, y sale en rojo cada noche. Se arregla cuando [modelos-ia.md](modelos-ia.md) cambie un lector o cuando salgan de la ventana las semanas malas |
| `Lleva 14 pasadas sin poder entrenar por lo mismo` | El motivo va delante. `no hay etiquetas para entrenar`: si se comparan pocas, mirar si corre `llm_tech_labeling`; si faltan «no», esperar, y si no llegan ampliar la reserva; si aciertan poco, mirar el modelo que etiqueta. El listón no se baja. Vuelve a avisar a las 14 pasadas |
| `la vN activa no carga…` o `no se encuentra la vN activa` | Se sirve una versión que no se puede leer: lo nuevo se queda sin puntuar y el paso `ml_scoring` de la ingesta falla igual. Mirar su fichero en la Release `ml-models`, o retirarla ([a mano](#cambiar-de-versión-a-mano)) |
| `la vN pasó el gate y su artefacto está «sin_publicar»…` | Falló la subida a la Release; el fichero murió con el runner. No hay que hacer nada con la vN: a la semana se entrena otra. Mirar por qué falló el paso que publica |
| `la vN pasó el gate y no se puede cargar…` | Cambió scikit-learn. A la semana de entrenarse la vN se entrena otra con la versión nueva |
| `la vN pasó el gate y no se pudo leer la Release…` o `…no se pudo bajar` | GitHub no contestó. Si sigue al día siguiente, mirar la Release `ml-models` |
| `sombra de la vN: error…` | El modelo no puntúa. El log trae la causa en `nivel1_sombra_failed` |
| `la revisión de versiones falló` | El log trae la causa en `ml_vigilancia_failed`. Se sigue sirviendo lo mismo y se reintenta la noche siguiente |

No es un fallo, y sale en verde: que no haya dos lectores aptos, que NVIDIA no conteste, que se
acabe el tiempo o la mitad del presupuesto del día o del mes, o que el modelo suspenda.

## Cambiar de versión a mano

Con la operación de los modelos predictivos ([model-rollback.md](model-rollback.md#a-mano)):

```bash
gh workflow run operaciones-datos.yml -f operacion=activar-predictivo \
  -f modelo_version=nivel1:<versión> -f aplicar=true     # nivel1:base la retira sin poner otra
```

`ml_proba` se corrige la noche siguiente. Para no esperar, si queda una versión activa:
`gh workflow run operaciones-datos.yml -f operacion=rescore-ml-proba`. Lo que una persona activa
no se retira solo: avisa cada día mientras haya motivo.

## Apagarlo

- Que no cambie de versión: variable de repositorio `ML_PRED_AUTO_ACTIVATE=false`. Afecta también
  a los modelos de baja y retención.
- Que no lea ni entrene: `gh workflow disable nivel1.yml`. Lo servido se queda como esté y deja de
  vigilarse. Tampoco se lee la muestra de etiquetas.
- Que no se apaguen palabras: variable de repositorio `TECNOLOGIAS_AUTO_ENABLED=false`. Una
  suelta se recupera volviendo a añadirla en `/ops` (Etiquetado › Diccionario).
