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
| `lento` | aprobó, pero solo sirve como segundo lector del consenso de etiquetado |
| `descartado` | suspendió, tarda demasiado, no contesta o ya no existe (lo dice `motivo`); se vuelve a probar a la semana, o al día siguiente si la tarea no tiene ninguno apto |

Cuando una tarea cambia de modelo, llega un correo a `ALERT_EMAIL_TO` («Cambia el modelo de IA: …»)
con el de antes, el de ahora y por qué. Es solo un aviso: el cambio ya está hecho. Si dice que
ninguno aprueba, mirar la sección siguiente. Un correo que no sale se reintenta en la pasada del día
siguiente: lo último avisado está en `registros_mantenimiento`, tipo `modelos_avisados`.

Si no contesta ninguno de los modelos conocidos, el problema es de NVIDIA y no se descarta a nadie.

## Si la pasada sale en rojo

| Qué dice `corte` en el registro | Qué hacer |
| --- | --- |
| `falta NVIDIA_API_KEY` o `NVIDIA rechaza la clave` | Renovar la clave en NVIDIA y actualizar el secreto `NVIDIA_API_KEY` en GitHub y en Render. Es del propietario |
| `no hay casos de prueba` | La base no tiene bastantes pliegos con respuesta oficial: mirar `pliegos.yml` y `casos_lectura` / `casos_fichas` en `db/repositories/modelos_llm.py` |
| ninguno, y `sin_titular` no está vacío | Se probó todo y nada aprueba. La tarea sigue con el modelo configurado o el siguiente de NVIDIA que conteste; se vuelve a probar cada día. Si dura, falta una familia en `llm/catalogo.py` |
| `NVIDIA no contesta` o `NVIDIA no dio su catálogo…` | Además hay una tarea sin modelo apto. Es una caída de NVIDIA: se reintenta cada día y la issue se cierra sola |
| `sin tiempo…` o `presupuesto…` | Además hay una tarea sin modelo apto y hoy no se estrenó ninguno: no avanza. Mirar cuánto gasta el resto antes de las 05:43 y cuánto tarda cada examen |

Sin una tarea vacía, ninguno de esos cortes es un fallo: la pasada siguiente continúa. `la IA
está apagada` no lo es nunca: alguien la apagó en Ops › Ejecuciones.

## La ficha del pliego

Lo que el primer modelo deja en duda lo confirma otro `apto` de otra familia
([ADR-046](../adr/ADR-046-ficha-del-pliego-sin-a-revisar.md)). Con el titular marcado como
degradado, lo confirma todo.

| Qué se ve | Qué pasa |
| --- | --- |
| `documentos_relectura_sin_segundo_lector` en el log de `pliegos.yml` | No hay dos familias aptas para `fichas`, o el examen aún no ha corrido (`llm_modelos` vacía). Las fichas nuevas se hacen; las «a revisar» y las fallidas no se releen. Se arregla solo cuando apruebe otra |
| «No hay segundo lector» en el log `fact_sheet_segundo_lector_fallido` | La ficha se guarda sin lo dudoso y marcada para releerla |
| Fichas fallidas con «el segundo lector no contestó» | La respuesta salió cortada y nadie pudo confirmarla. Se reintenta sola sin gastar intentos; la guardada no se toca |
| «La lectura nueva trae menos criterios y con otro reparto» en el log | No se pudo juntar con la guardada, que se conserva. A la tercera se deja |
| `fact_sheet_hechos_rescatados` en el log | La lectura nueva se dejó hechos que la guardada tenía y siguen en el pliego; se han añadido |
| Un job de «Reprocesar» con `conservada: true` en su resultado | La lectura nueva falló y sigue la ficha que había. El motivo está en el log |
| La relectura aplaza fichas con tiempo de sobra | Se ha gastado la mitad de `LLM_BUDGET_USD_DAILY` o de `LLM_BUDGET_USD_MONTHLY`. Sigue al día o al mes siguiente |
| `pliegos.yml` corta la fase de fichas con «no hay segundo lector que lo confirme» | Además el titular está degradado: no se hacen fichas nuevas y las guardadas siguen igual hasta que haya otro apto |
| El informe mensual marca la medida de las fichas | Bajó más de 5 puntos de una semana a otra. `por_lector` dice con qué pregunta y modelo; `contradicciones`, qué hechos chocan con el anuncio (no se enseñan, pero siguen guardados) |

```sql
SELECT registrado_at, ok, datos FROM registros_mantenimiento
WHERE tipo = 'calidad_fichas' ORDER BY registrado_at DESC LIMIT 8;
```

**Cambiar la pregunta.** No se edita la vigente: se escribe la nueva en `PREGUNTA_CANDIDATA`
(`services/rag/fact_sheet.py`) con la versión siguiente y se despliega. La pasada diaria
examina con el titular la nueva y la vigente sobre los mismos pliegos, hasta 24 lecturas; si
no caben ese día, se repite entero al siguiente. Si acierta al menos lo mismo, entra y las
fichas se rehacen por lotes. Si no, queda registrada como suspendida y no se usa.

## Repetir un examen

*Run workflow* prueba solo lo que toca. Para forzar un modelo, se envejece su fila; la pasada
siguiente lo prueba:

```sql
UPDATE llm_modelos SET evaluado_at = now() - interval '8 days' WHERE modelo = '<modelo>';
```

## Cambiar cómo se puntúa

En el mismo cambio se mueve la fecha de la tarea en `PUNTUA_DESDE` (`services/modelos_llm.py`)
a un momento posterior al último examen hecho con el código viejo. Con una fecha anterior, sus
notas pasarían por nuevas; con una futura, se repetiría todo cada día hasta que llegue. Desde la
pasada siguiente se repite el examen de todos sus modelos, en varios días si no cabe en uno. El
titular sigue hasta que se repite el suyo, y entonces empieza de cero la referencia con la que
se le marca como degradado.

Un modelo mejor que el titular no entra si le saca 5 puntos o menos: no es un fallo.

## Admitir una familia nueva

Leer su licencia, comprobar que permite el uso comercial sin exigir mostrar su marca, y añadirla
a `FAMILIAS` en `llm/catalogo.py` con la forma de pedirle que no razone. El resto es solo.
