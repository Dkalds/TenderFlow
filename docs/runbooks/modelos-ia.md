# Modelos de IA: prueba y relevo

`.github/workflows/modelos-ia.yml` corre cada día a las 05:43 UTC. Pregunta a NVIDIA si los
modelos en uso siguen ahí, prueba los que llevan una semana sin probarse y cambia el que haga
falta. Nadie tiene que elegir modelo. El porqué está en
[ADR-044](../adr/ADR-044-modelos-de-ia-que-se-relevan-solos.md).

La primera vez hay que probarlos todos y puede tardar varios días: cada pasada trabaja 70
minutos y la siguiente sigue por donde quedó. Hasta que una tarea tiene titular usa el modelo
configurado, como antes.

## Ver qué hay

```sql
SELECT tarea, modelo, estado, round(medida::numeric, 2) AS medida, latencia_s, motivo,
       evaluado_at, titular_desde
FROM llm_modelos ORDER BY tarea, titular_desde NULLS LAST, medida DESC NULLS LAST;
```

El [informe mensual](observability-alerts.md) trae el titular de cada tarea, si acierta menos
que el que tuvo antes y si hay dos familias para el consenso.

| Estado | Qué significa |
| --- | --- |
| `apto` | aprobó el examen y contesta a tiempo |
| `lento` | aprobó, pero solo sirve como segundo lector del consenso |
| `descartado` | suspendió, tarda demasiado, no contesta o ya no existe (lo dice `motivo`); se vuelve a probar a la semana, o al día siguiente si la tarea no tiene ninguno apto |

Si no contesta ninguno de los modelos conocidos, el problema es de NVIDIA y no se descarta a nadie.

## Si la pasada sale en rojo

| Qué dice `corte` en el registro | Qué hacer |
| --- | --- |
| `falta NVIDIA_API_KEY` o `NVIDIA rechaza la clave` | Renovar la clave en NVIDIA y actualizar el secreto `NVIDIA_API_KEY` en GitHub y en Render. Es del propietario |
| `no hay casos de prueba` | La base no tiene bastantes pliegos con respuesta oficial: mirar `pliegos.yml` y `casos_lectura` / `casos_fichas` en `db/repositories/modelos_llm.py` |
| ninguno, y `sin_titular` no está vacío | Se probó todo y nada aprueba. La tarea sigue con el modelo configurado o el siguiente de NVIDIA que conteste; se vuelve a probar cada día. Si dura, falta una familia en `llm/catalogo.py` |
| `NVIDIA no contesta` o `NVIDIA no dio su catálogo…` | Además hay una tarea sin modelo apto. Es una caída de NVIDIA: se reintenta cada día y la issue se cierra sola |
| `sin tiempo…` o `presupuesto…` | Además hay una tarea sin modelo apto y hoy no se estrenó ninguno: no avanza. Mirar cuánto gasta el resto antes de las 05:43 y cuánto tarda cada examen |

Sin una tarea vacía, ninguno de esos cortes es un fallo: la pasada siguiente continúa.

## Repetir un examen

*Run workflow* prueba solo lo que toca. Para forzar un modelo, se envejece su fila; la pasada
siguiente lo prueba:

```sql
UPDATE llm_modelos SET evaluado_at = now() - interval '8 days' WHERE modelo = '<modelo>';
```

## Admitir una familia nueva

Leer su licencia, comprobar que permite el uso comercial sin exigir mostrar su marca, y añadirla
a `FAMILIAS` en `llm/catalogo.py` con la forma de pedirle que no razone. El resto es solo.
