# Runbook: etiquetar la muestra de «¿es TI?» y «¿es SAP?»

**Propósito**: tener con qué evaluar los clasificadores. Desde el 2026-12-26 dos
lecturas del LLM etiquetan solas la muestra y completan el holdout **si las
etiquetas humanas las avalan**. Etiquetar a mano (§1–§4) ya no es un paso
obligatorio: es lo que calibra ese consenso y lo que manda cuando existe.

**Responsable del etiquetado humano**: el propietario o quien él designe (las
etiquetas son decisiones de producto, no de código).
**Coste**: ver «Qué falta para que cuente».

---

## Cómo funciona solo

El paso `llm_consenso` del cierre (`services/consenso_llm.py`, una vez al día):

1. **Elige la muestra una vez**: los 400 anuncios estratificados de §1 —misma
   consulta, misma semilla—, un refuerzo de hasta 60 que el LLM etiquetó como
   SAP (en la muestra apenas sale ninguno) y todo lo que ya etiquetó una persona.
2. **Lee cada anuncio dos veces**: con dos preguntas distintas y dos modelos de
   familias distintas ([modelos-ia.md](modelos-ia.md)). Sin dos familias que
   aprueben su examen no lee nada, y lo ya leído se sigue midiendo.
   Ninguna lectura recibe `ml_proba`, la tecnología de las reglas ni las keywords
   que casaron: es lo que se evalúa. Tampoco el identificador, porque los del
   golden dicen la respuesta (`g-no-ti-04`).
3. **Si coinciden**, hay etiqueta con origen `llm_consenso` en
   `etiquetas_consenso`. Nunca en `ml_feedback`, nunca `human`, y no entrena.
   **Si no**, la fila no completa nada y el expediente entra en la cola de
   `/ops?vista=etiquetado` como «Dos lecturas del LLM no coinciden», detrás de los
   demás motivos. Nadie está obligado a vaciarla.
4. **Mide el consenso contra las etiquetas humanas** y lo deja en `ops_events`
   (`event_type = 'consenso_llm'`).

Son unas 520 lecturas una sola vez (60 al día, unos 9 días); después el paso solo
lee lo que etiquete alguien y recalcula la calibración. Respeta `LLM_BUDGET_*` y
corta a los `LLM_CONSENSO_BUDGET_S` segundos. Si un modelo deja de contestar pasa
al siguiente servido, y si no hay otro deja la pasada sin gastar intentos.

Se apaga con la variable de repositorio `LLM_CONSENSO_ENABLED=false`. El tamaño del
lote y el tiempo se cambian igual (`LLM_CONSENSO_LOTE`, `LLM_CONSENSO_BUDGET_S`).

### Cuándo cuenta el consenso

Por pregunta (`sap`, `es_ti`), las dos condiciones a la vez:

- al menos 16 ejemplos humanos de cada clase, y
- la **cota inferior del IC95 de Wilson** de la precisión y de la exhaustividad
  contra ellos ≥ 0,80.

Se mira la cota y no el porcentaje porque 9 de 9 es un 100 % y no descarta un
70 %. El 16 sale de ahí: 16 de 16 es el primer pleno con la cota por encima de
0,80, el listón que `medir_acuerdo_llm.py` ya usaba. Ese script aplica las
dos condiciones a `es_ti`, tanto al «sí» como al «no», además de su acuerdo
≥ 0,90, para decidir si las etiquetas del LLM pueden entrenar. Lo que el LLM no
contestó no entrena, y ahí no cuenta.

Un «sí» humano en el que las dos lecturas discrepan cuenta como **no recuperado**:
si no, un consenso que solo acierta los casos fáciles saldría perfecto. Un «no»
humano sin consenso no suma ni resta; cuántos hay se ve en la diferencia entre
`humanas` y `comparables`.

Se recalcula cada vez que se consulta el gate. Si las etiquetas nuevas lo
desmienten deja de contar, y si una versión activa se apoyaba en él, su señal se
retira de la pantalla hasta que vuelva a calibrar.

### Qué puede y qué no puede hacer en el gate

- **Completa** el holdout humano cuando tiene menos de 60 ejemplos. Con 60 o más
  no se consulta.
- Las métricas se guardan **por separado**: `golden_holdout_*` (humano) y
  `golden_consenso_*`.
- **La parte humana sigue bloqueando**: el recall sin keyword, la precisión y la
  pérdida de F1 frente al modelo activo se miran en ella aunque el consenso sea
  perfecto. Sin ningún ejemplo humano no hay promoción.

### Qué falta para que cuente

Medido en producción el 2026-12-26:

| Pregunta | Etiquetas humanas | Situación |
| --- | --- | --- |
| `sap` | hasta 23 sí (golden y revisiones) y más de 40 no | Puede calibrar sin trabajo nuevo, pero solo con pleno: un único «sí» sin recuperar ya deja 22 de 23 (cota 0,79). |
| `es_ti` | 0 sí y 12 no | **No puede calibrar**: faltan al menos 16 «sí» y 4 «no». |

Para `es_ti`, el propietario etiqueta **una vez** en `/ops?vista=etiquetado` los
expedientes con el motivo «Muestra al azar», en el orden en que salen y sin
saltarse los difíciles, hasta tener unos 25 que sí son TI y 5 que no (entre media
hora y una hora). Con pleno acierto bastan 16 «sí»; con un fallo o una discrepancia
hacen falta 25, con dos 33 y con tres 40.

Esa muestra va la primera de la cola desde la primera pasada del consenso y hasta
que haya 60 revisiones. El resto de la cola también calibra, pero está elegida por
dudosa y mide peor de lo que el consenso acierta de verdad.

```sql
-- La última calibración, con el motivo si no cuenta.
SELECT ts, value AS preguntas_aptas, detail FROM ops_events
 WHERE event_type = 'consenso_llm' ORDER BY ts DESC LIMIT 1;
```

### Por qué se cambió la regla

Hasta el 2026-12-26 este runbook prohibía cualquier etiqueta del LLM en la
evaluación. La regla protegía de un golden que midiera al LLM contra sí mismo,
pero la muestra de octubre seguía sin etiquetar y ningún clasificador podía
promocionarse. El propietario aceptó el cambio con las condiciones de arriba: dos
lecturas y no una, aval humano medido, y las cifras de cada parte a la vista.
Queda un riesgo que la calibración no quita: las etiquetas humanas de `sap` no
son una muestra al azar, así que su acuerdo puede no ser el de los estratos raros.

## Reglas que no se negocian

- **Se etiqueta leyendo el anuncio** (título, descripción, CPV, órgano, y el
  pliego si hace falta). El fichero no trae la etiqueta de las reglas, la
  probabilidad del modelo ni la propuesta del LLM, a propósito: el golden es lo
  que va a juzgar a esas tres fuentes.
- **Una fila sin etiqueta no es un negativo.** Si no se puede decidir, se deja
  `es_ti: null` y una `nota`; el import la salta.
- **Una etiqueta del LLM no se hace pasar por humana.** Las del consenso viven en
  su tabla con su origen; `ml_feedback` y `golden_ti.jsonl` son solo de personas.
  Tampoco se fabrican etiquetas con reglas ni se edita `golden_ti.jsonl` a mano:
  sale de `ml_feedback` con `scripts/exportar_golden_ti.py`.
- **Sin etiquetas humanas que lo avalen no se promociona ningún modelo** (gate de
  [model-rollback.md](model-rollback.md#criterio-de-promoción-cuándo-una-versión-puede-activarse)).

## 1. Generar la muestra

> §1–§4 son el camino en bloque, para quien quiera etiquetar la muestra entera.
> Para calibrar basta la pantalla.

Solo lectura contra la BD (usa `connect_read`); con la misma tabla y la misma
semilla sale la misma muestra:

```bash
ENV=prod PYTHONPATH="$PWD" python scripts/muestra_etiquetado_ti.py generar \
    --salida data/etiquetado/muestra_ti.jsonl
```

Por defecto: 400 licitaciones, semilla `etiquetado-ti-2026-10-23`, años con
estrato propio desde 2023. `data/` no se versiona: el fichero no va al repo.

Estratos: fuente (PLACSP, PSCP, TED, otras) x CPV (48, 72, otros) x si casa
alguna keyword x año de publicación. Cuotas por raíz cuadrada del tamaño
(`services.ml.muestra_estratificada.repartir_cuotas`), con al menos una por
estrato. Quedan fuera los duplicados confirmados.

*Medido en producción el 2026-10-23 por el MCP de solo lectura* (misma consulta,
6 s): 86.797 licitaciones candidatas en 71 estratos → 400 seleccionadas, 400
distintas; 158 PLACSP, 218 PSCP, 22 TED y 2 de otras fuentes; 177 con keyword y
223 sin ella; 199 publicadas en 2025–2026 y el resto antes, así que el holdout
temporal del golden (el 50 % más reciente) queda poblado por los dos lados.

## 2. Etiquetar

Cada línea del JSONL es una licitación. Se rellenan cinco campos:

| Campo | Qué poner |
| --- | --- |
| `es_ti` | `true` o `false`; `null` si no se puede decidir. |
| `tecnologia` | Solo si `es_ti` es `true`: la familia principal, una de `TECH_LABELS` (`config/keywords.py`). |
| `tecnologias_secundarias` | Otras familias que el contrato cubre, misma lista. Vacío si no hay. |
| `nota` | Opcional: por qué, sobre todo en los casos de frontera. Máx. 500 caracteres. |
| `etiquetado_por` | Quién etiqueta (iniciales). Se guarda en la nota. |

**Frontera de «TI»** (D1, aprobada):

- **Dentro**: software (licencias, SaaS, desarrollo, mantenimiento de
  aplicaciones), servicios TI (soporte, CAU, outsourcing, consultoría TI),
  infraestructura (cloud, hosting, CPD, redes de datos, virtualización,
  servidores, almacenamiento, backup), ciberseguridad, datos/BI/IA,
  administración electrónica, sanidad digital, GIS y hardware de puesto.
- **Fuera**: formación sobre herramientas (salvo dentro de una implantación),
  suscripciones a contenidos (revistas, bases de datos bibliográficas o
  clínicas), telefonía de voz, publicidad y eventos, y obra civil o
  climatización del CPD.
- **Contratos menores ya adjudicados** siguen siendo TI: si son oportunidad lo
  dicen el estado y el procedimiento, no este clasificador.
- **Casos que D1 no resuelve** (lotes mixtos, TI como accesorio de otra
  cosa): la decisión es de quien etiqueta, y va en la `nota` para poder
  revisarla luego en bloque. No hay regla escrita para ellos todavía.
- **«Tiene keyword pero no es TI»** (p. ej. «SAP» como siglas de otra cosa,
  «red» de saneamiento): `false`. Son los casos que el golden legado no tenía y
  los que más informan.

## 3. Volcar las etiquetas

Con una API key con scope `feedback:write` (`api/scopes.py`) **de una cuenta
administradora** (con otra, `POST /api/v1/feedback` responde 403):

```bash
TENDERFLOW_API_KEY=... python scripts/muestra_etiquetado_ti.py importar \
    --entrada data/etiquetado/muestra_ti.jsonl \
    --api-url https://tenderflow-jrtr.onrender.com
```

- Valida el fichero entero **antes** de mandar nada: un `es_ti` que no sea
  booleano, una familia desconocida o `es_ti: false` con familia paran el
  volcado sin haber escrito ninguna fila.
- Cada etiqueta entra por `POST /api/v1/feedback` como `source='revision_ti'`,
  igual que el formulario de `/ops?vista=etiquetado`, con su evento de
  auditoría. La cabecera `Idempotency-Key` hace que relanzar el import no
  duplique filas; cambiar una etiqueta y relanzar sí añade la nueva (manda la
  más reciente).

## 4. Regenerar el golden y medir

```bash
ENV=prod PYTHONPATH="$PWD" python scripts/exportar_golden_ti.py
ENV=prod PYTHONPATH="$PWD" python scripts/medir_acuerdo_llm.py   # cuando haya señal LLM
```

El primer export congela el corte temporal del holdout en la cabecera de
`golden_ti.jsonl`; los siguientes reparten contra ese corte. El fichero
regenerado se commitea en un PR propio.
