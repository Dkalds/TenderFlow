# Runbook: Model Rollback

**Propósito**: volver a una versión anterior de un modelo cuando la nueva empeora, y saber
cuándo una versión puede activarse.

**Responsable**: el mantenedor.
**Cuándo**: alerta `[drift:warn]` o `[drift:crit]` (`scheduler/drift_monitor.py`), aviso de
`model_artifacts_canary`, aviso de la revisión de modelos predictivos o feedback negativo.

Todos los modelos de `model_versions` se revierten con [la misma operación](#a-mano). El de «es
TI» (`nivel1`) tiene además [su runbook](clasificador-ti.md). El clasificador SAP binario se
retiró el 2026-12-30 ([ADR-045](../adr/ADR-045-clasificador-ti-se-examina-y-activa-solo.md)): sus
filas de `model_versions` siguen, y ningún proceso las carga.

---

## Ver versiones del modelo disponibles

```bash
python - <<'EOF'
from db.model_registry import list_versions

for fila in list_versions("baja_model", limit=10):
    activa = "← ACTIVO" if fila["is_active"] else ""
    print(
        f"  v{fila['version']} | {fila['trained_at']} | "
        f"{fila['sha256'][:12]} | {fila['path']} {activa}"
    )
EOF
```

## `ModelArtifactMismatch`: el registro y la Release no coinciden

**Síntoma**: el paso `ml_scoring` del cierre falla con `ModelArtifactMismatch` (evento
`model_artifact_sha256_mismatch_post_download`, con `expected` y `actual`), o llega el aviso
del paso `model_artifacts_canary` («model_versions y las Releases divergen»), con el modelo,
la versión, los dos hashes y la Release.

**Qué significa**: la versión activa de `model_versions` registra un sha256 (`expected`) y el
asset publicado con ese nombre tiene otro (`actual`). Ningún proceso puede servirla. Lo
publicado se ve así:

```bash
gh api repos/Dkalds/Outvey/releases \
  --jq '.[] | .tag_name as $t | .assets[] | [$t, .name, .digest, .updated_at] | @tsv'
```

**Cómo se llega**: con un `activate_version` a mano sobre una versión sin artefacto publicado,
o sustituyendo el asset a mano. El camino normal no puede: todo entrenamiento registra inactivo, y
`scheduler.jobs.ml_predicciones.activar_predictivo` coteja el sha256 con la Release antes de
activar.

**Salidas**, por orden de preferencia:

1. **El artefacto registrado existe todavía** (el job sigue en curso o lo guardaste): subilo a
   la Release `ml-models` con el nombre registrado (`basename` del `path`, p. ej.
   `baja_model-<sha12>.pkl`) y no toques la BD.
2. **Hay otra versión con su artefacto publicado**: activala con [la operación](#a-mano).
3. **Ninguna de las dos**: dejá el modelo sin versión activa, con `<modelo>:base` en esa misma
   operación.

`model_artifacts_canary` deja de avisar en la siguiente pasada de `scrape-daily`.

## Recalcular `ml_proba`

`ml_proba` es la probabilidad de «es TI» de la versión activa de `nivel1`. La ingesta deja vacías
las filas nuevas, la pasada diaria las puntúa y `nivel1.yml` las rehace todas la noche siguiente a
un cambio de versión. Para no esperar:

```bash
gh workflow run operaciones-datos.yml -f operacion=rescore-ml-proba
```

Desde Actions y no desde un checkout: el score depende de las versiones de scikit-learn y numpy
de `requirements.txt`. Sin versión activa no puntúa nada.

## Criterio de promoción: cuándo una versión puede activarse

Rige también antes de revertir «porque el nuevo va peor».

- **Clasificador de informática** (`nivel1`): lo decide `services/ml/nivel1_eval.py` con el examen
  que ponen los pliegos: 60 ejemplos en el holdout, 10 de cada clase en CPV 48/72 sin palabra
  clave, y batir a «solo palabras clave» y a «solo CPV 48/72» con la cota inferior del IC95 sobre
  cero. Se repite tras siete días en sombra ([clasificador-ti.md](clasificador-ti.md)).
- **Modelos predictivos** (`baja_model`, `retencion_model`): lo decide
  `services.ml.promotion.evaluar_promocion_predictiva`, con las condiciones de la tabla
  siguiente.

El veredicto y sus números quedan en `notes` y en `metrics_json` de cada versión, también de las
rechazadas:

```bash
python - <<'EOF'
from db.model_registry import list_versions

for fila in list_versions("baja_model"):
    metricas = fila.get("metrics") or {}
    print(f"v{fila['version']}  activa={fila['is_active']}")
    print(f"  {fila.get('notes')}")
    print(
        f"  mejora={metricas.get('mejora_sobre_baseline')} "
        f"dispersion={metricas.get('dispersion_entre_folds')} "
        f"margen_exigido={metricas.get('margen_exigido')}"
    )
EOF
```

### Condiciones de los modelos predictivos

Se activa una versión cuando se cumplen **todas**. La decisión la toma la revisión automática
(«Activar un modelo predictivo», más abajo); activar a mano pide las mismas.

| Modelo | Condición (todas) | De dónde sale |
| --- | --- | --- |
| `baja_model` | `mae_baseline − mae_p50 ≥ mae_p50_std_folds × MIN_IMPROVEMENT_OVER_FOLD_DISPERSION` (1.0) | `evaluar_promocion_predictiva` |
| | mediana centrada: `sobre_p50` y `bajo_p50` ≤ 0,55 | `baja_model.motivos_mediana` |
| | colas del intervalo por lado: `fallo_*` ≤ 0,15 y `fallo_*_con_empates` ≥ 0,05 | `baja_model.motivos_cobertura` |
| | con versión activa: `mejora_sobre_activa` ≥ 0 en el mismo bloque de validación | `baja_model._comparar_con_activa` |
| `retencion_model` | `pr_auc − pr_auc_baseline ≥ pr_auc_std_folds × 1.0` (baseline = el mejor de prevalencia y antigüedad) | `evaluar_promocion_predictiva` |
| | `pr_auc > prevalencia + 0,15` (`PR_AUC_MARGEN`) y `ece < ece_max`: 0,08 (`ECE_MAX`), o lo que un modelo bien calibrado solo supera 1 de cada 20 veces si la validación es pequeña (~0,14 con 106 filas) | `retencion_model.py`, RFC 20260611-2 |
| | pares solo con la ventana de sucesión cerrada (`ventana_cerrada`) | `retencion_labels._corte_de_datos` |
| | validación por vencimiento y solo con desenlaces que se sabían al empezar el tramo | `retencion_model._conocidos_antes` |
| Los dos | sin dispersión medida **no se activa**: una mejora sin error asociado no se distingue del ruido | `evaluar_promocion_predictiva` |

Decisiones que siguen rigiendo:

- **Sin mínimo relativo para la baja.** El RFC pedía batir al baseline un 10 % y el propietario lo
  retiró el 2027-01-02. Validando solo con los contratos que de verdad se puntúan, v9 a v12 ganan
  entre un 3,5 y un 4 %, unas cuatro veces su dispersión, y ninguna podía sustituir a la v8, que
  acierta lo mismo y deja el 58 % de las bajas reales por encima de p50.
- **Ese 10 % sigue para enseñar la mediana como cifra** (`MEJORA_PARA_CIFRA`, en
  `services.ml.vigilancia.version_con_cifra`; campo `p50_fiable` de `prediccion-baja`), y se
  decide solo: la versión activa lo ganó al entrenarse y lo confirma al menos una medida
  posterior, la del último entrenamiento que se comparó con ella (`mae_p50_activa` frente a
  `mae_baseline_activa`) o la vigilancia (`n` ≥ 100), sin que ninguna lo baje. Si no, se enseñan
  los contratos parecidos y el intervalo. Los entrenamientos hasta la v12 no registran
  `mae_baseline_activa`, así que no confirman nada.
- **No volver a la cobertura total del intervalo** (`cobertura_intervalo_80`, la del RFC): el
  28 % de las bajas de PLACSP son exactamente 0 y caen sobre `p10 = 0`, así que hasta el
  intervalo perfecto cubre más del 80 %. Por lo mismo, el offset conformal es uno por extremo.
- **No comparar métricas de retención entre etiquetas distintas.** Las de la v7 y anteriores
  salían infladas por la validación, y desde la v10 la sucesora se reconoce por el título: ni la
  etiqueta ni la prevalencia son las de la v9 y anteriores.
- **`retencion_model` v9 y anteriores: no activar**, aunque en la fila de la v9 ponga
  `promocionable`: aprendieron de etiquetas provisionales (v2–v7) o de sucesoras mal emparejadas
  (v8 y v9). La v10 tampoco pasa: su mejora sobre la antigüedad sola (0,060) no llega a la
  dispersión (0,080).

Evidencia fuera de la validación, en el resumen de `ml-scoring`:

- **Antes de activar una versión de baja**, la fila «Candidato en sombra»: el batch diario puntúa
  la versión registrada más nueva que la activa (`predicciones_baja_sombra`; se apaga con
  `ML_BAJA_SOMBRA=false`) y da su `mae_p50` sobre lo ya adjudicado, la de lo servido en los
  mismos expedientes (`mejora`) y los motivos de cola. Con `n` ≥ 30, `mejora` positiva y sin
  motivos, la decisión tiene evidencia fuera de la validación.
- **Después de activar una de retención**, la fila «Calibración de retención»: compara lo
  predicho antes de la renovación (`predicciones_retencion_historico`) con quién se quedó el
  contrato. Con menos de 100 desenlaces sale `sin_datos`. Avisa si la tasa prevista se aparta de
  la real o si el modelo no ordena mejor que el azar.

### Artefactos y quién los carga

Cada versión se publica en la Release de tag fijo `ml-models` con un nombre derivado de su
contenido (`baja_model-<sha256[:12]>.pkl`, `nivel1-<sha256[:12]>.pkl`), así que ninguna pisa a otra
y revertir es solo cambiar la versión activa. Las filas anteriores a ese cambio, con nombre fijo,
se buscan por nombre entre las 30 Releases más recientes. La Release `ml-models` la crean
`ml-entrenar.yml` y `nivel1.yml`, nunca como *latest*: no hace falta crearla a mano.

Todos se cargan por `services.ml.model_artifacts.resolve_version_artifact` o
`resolve_active_artifact`, que cotejan el sha256; el canary (`model_artifacts_canary`) compara el
`digest` del asset con el registrado, sin descargar.

### Auditoría del emparejamiento de retención

Si cambia el emparejamiento de `services/ml/retencion_labels.py`, se audita otra muestra con
`python scripts/audit_retencion.py` (se pide una precisión ≥ 90 % sobre 50 pares) y el resultado
se anota aquí. El vigente, del 2026-12-26 sobre la BD real:

- **47 aciertos, 1 fallo y 4 dudosos de 52** (90 % contando los dudosos como fallos), en una
  muestra que no intervino al elegir los criterios. Se sacó con una consulta equivalente, no con
  el código, y la juzgó un modelo leyendo los títulos, no una persona.
- **No emparejar solo por órgano, CPV-4 y fechas**: así solo 14 de 48 pares claros eran la
  renovación. La sucesora tiene que parecerse en el título (`UMBRAL_TITULO`), y se descarta lo que
  no se puede decidir: órganos con más de 50 candidatas, basados de un acuerdo marco o SDA,
  contratos paralelos con el mismo título y sucesoras sin ganador identificado.
- Un vencimiento sin sucesora clara no cuenta como pérdida: se estima quién conserva el contrato
  **si se vuelve a licitar**. En la muestra lo conserva el incumbente en 44 de 52.

## Ver modelos en disco

```bash
python - <<'EOF'
import pathlib
models_dir = pathlib.Path("data/models")
for f in sorted(models_dir.glob("*.pkl")):
    print(f"  {f.name}  ({f.stat().st_size / 1024:.1f} KB)")
EOF
```

## Activar un modelo predictivo

**Se hace solo** (`scheduler.jobs.ml_vigilancia`; las reglas, en `services/ml/vigilancia.py`).
`baja_model` y `retencion_model` se revisan al empezar cada `ml-scoring`, una vez al día, y al
publicar el reentrenamiento mensual. Lo que se cambie al empezar el scoring se sirve en esa misma
pasada; lo que se cambie tras entrenar, en la siguiente. Hay como mucho un cambio por modelo y
revisión:

| Qué hace | Cuándo | Firma |
| --- | --- | --- |
| Activa la versión más nueva | Pasó su gate; se comparó con la activa y no es peor; la Release publica su sha256; carga con el código actual; es posterior a la activa y a toda versión retirada | `auto:gate_superado` |
| Vuelve atrás: falla más | En ≥ 100 desenlaces reales, el baseline o la versión anterior habrían fallado menos: más de 3 errores estándar y más de un 5 % | `auto:empeora` |
| Vuelve atrás: aprendió otra cosa | Su prevalencia de validación dista más de 0,20 (y de 3 errores estándar) de la última entrenada, que tiene ≥ 100 pares: la etiqueta cambió | `auto:objetivo_cambiado` |
| Vuelve atrás: no se puede servir | El código retiró o reordenó alguna de sus features (añadir una no la invalida), librerías incompatibles, o la Release se lee y no publica su artefacto | `auto:no_servible` |

- **A dónde vuelve.** A la versión anterior que llegó a servir y está publicada; si no hay, al
  baseline. Que sirvió lo dice `metrics_json.activaciones`, que se anota desde el 2026-12-26: a una
  relevada antes solo se vuelve a mano. Cuando la retira por fallar más, solo a la que ganó la comparación: si esa no se puede
  servir y el baseline falla más que la activa, sigue la activa y avisa.
- **Con GitHub caído no cambia nada**: avisa y lo reintenta en la pasada siguiente.
- **No oscila.** Una versión retirada por fallar más no se reactiva sola: de ahí se sale con una
  entrenada después. Las otras dos retiradas sí se deshacen: la que no se podía servir, cuando se
  puede; la que aprendió otra cosa, si el entrenamiento siguiente vuelve a coincidir con ella.
- **Manda la persona.** Lo que alguien retira a mano no se reactiva solo, y lo que alguien activa
  a mano no se retira: se avisa a diario mientras haya motivo. Solo lo sustituye una versión más
  nueva que supere las condiciones de la primera fila.
- **Cuánto tarda la realidad.** Baja, semanas; retención, meses, porque el desenlace es la
  siguiente licitación del contrato: hasta reunir 100 solo actúan las dos últimas reglas. El drift
  (PSI) avisa y no revierte: dice que cambió la entrada, no que otra versión acertaría más.
- **Contra qué compara.** El scoring guarda, sin servirlo, lo que habrían dicho el baseline
  (versión 0) y la versión anterior, en `predicciones_baja_sombra` y
  `predicciones_retencion_historico`. Sin `ML_BAJA_SOMBRA` no hay comparación de baja. La última
  medida está en `metrics_json`, `vigilancia`.
- **Dónde se ve.** Fila «Versiones servidas» del resumen de `ml-scoring`, un aviso por cada
  cambio, y la regla (o `manual`) y el motivo en `metrics_json`, `activaciones`. Qué administrador
  activó algo por la API está en `audit_log` (`model.activated`):

```sql
SELECT version, is_active, metrics_json::jsonb -> 'activaciones' AS cambios
FROM model_versions WHERE name = 'retencion_model' ORDER BY version DESC;
```

- **Apagarlo**: variable de repositorio `ML_PRED_AUTO_ACTIVATE=false`. Se sigue midiendo y no se
  cambia nada.
- **`nivel1`** pasa por la misma revisión cada noche, con dos diferencias: se activa tras siete días
  en sombra, y se compara sobre el examen ([clasificador-ti.md](clasificador-ti.md)).
- **Lo que no cubre.** `baja_model_lote` no se entrena solo ni se revisa.

### A mano

`baja_model`, `baja_model_lote`, `retencion_model` y `nivel1` se activan, o se revierten a una
versión anterior, con la operación `activar-predictivo` de **Actions → «Operaciones manuales de datos»**:

```bash
gh workflow run operaciones-datos.yml -f operacion=activar-predictivo \
  -f modelo_version=<modelo>:<versión>            # solo comprueba
gh workflow run operaciones-datos.yml -f operacion=activar-predictivo \
  -f modelo_version=<modelo>:<versión> -f aplicar=true
```

Solo activa una versión que su gate dio por promocionable, cuyo artefacto publica la Release con
el sha256 registrado y que carga con el layout de features actual
(`scheduler.jobs.ml_predicciones.activar_predictivo`). El resumen del run dice la versión
anterior: el rollback es la misma operación con ella. La sirve la pasada siguiente de
`ml-scoring.yml`, y vigilarla es cosa de quien la activó. Activar fuera de criterio sigue siendo
`activate_version` a mano.

Para **retirar** la versión activa sin poner otra, `modelo_version` = `modelo:base` (p. ej.
`retencion_model:base`). Lo ya puntuado sigue a la vista hasta el scoring siguiente; para no
esperar, `gh workflow run ml-scoring.yml`. La revisión automática no la reactiva, pero se puede
volver a activar a mano.

## Activar por la API

Para cuando Actions no contesta. `POST /models/{name}/activate/{version}` cambia la versión activa
en la base, **sin cotejar la Release ni el gate**; los procesos la leen al cargar el modelo.

```bash
curl -fsS -X POST \
  -H "X-API-Key: $ADMIN_API_KEY" \
  "$API_BASE_URL/api/v1/models/$MODELO/activate/$TARGET_VERSION"
```

Exige un administrador (`require_admin`): vale su sesión, o una API key con scope `admin` cuyo
dueño lo sea. La consola no tiene botón para esto, así que emití la key antes de necesitarla:

```bash
# `--user-id` es obligatorio en prod/staging: una API key sin propietario se
# rechaza (una persona no puede fragmentarse en identidades por credencial).
python -m scripts.rotate_api_keys --name rollback-ops --user-id <TU_USER_ID> --scopes admin
```

El token se imprime una sola vez y no es recuperable: guardalo en el gestor de secretos, no en el
historial del shell.

## Modelo ONNX de embeddings (búsqueda por significado)

No se entrena aquí ni pasa por `model_versions`: es `paraphrase-multilingual-MiniLM-L12-v2`
exportado a ONNX, el mismo que calcula `documento_vectores`, y la API lo usa para codificar la
consulta de `POST /search/semantic` (`services/embeddings_onnx.py`). Sin él, la búsqueda degrada a
texto (`source=fts`/`like`).

**Dónde entra.** `docker/Dockerfile.api` lo descarga en el build con
`scripts/descargar_modelo_embeddings.py`: commit fijo del repo de Hugging Face y sha256 de cada
fichero, sin modo «sin verificar». Render pasa como build args estas variables del servicio
`tenderflow-api`; sin `EMBEDDINGS_ONNX_REVISION` no se descarga nada, que es como se construyen el
CI, el worker y el MCP.

| Variable | Qué es | Valor verificado (2026-10-25) |
| --- | --- | --- |
| `EMBEDDINGS_ONNX_REVISION` | Commit (40 hex) de `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | `e8f8c211226b894fcb81acc59f3b34ba3efd5f42` |
| `EMBEDDINGS_ONNX_SHA256_MODELO` | sha256 de `onnx/model.onnx` en ese commit (470.301.610 bytes) | `10f7a088420252b26caf819236ca2c9d2987afd0fc06fec7553b542a5655a05a` |
| `EMBEDDINGS_ONNX_SHA256_TOKENIZADOR` | sha256 de `tokenizer.json` | `2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8` |
| `EMBEDDINGS_ONNX_SHA256_CONFIG` | sha256 de `sentence_bert_config.json` | `70f4448f31320443fe3557cacea5abf2dcc4915dda8c80646bec9f3bb0aa5a1f` |

Estos valores están cotejados contra la API de Hugging Face y contra los vectores que guardó el
pipeline (coseno 1,00000; [sli-slo.md](../sli-slo.md) § 8). El test de paridad con
sentence-transformers no se ha ejecutado: necesita el extra `[ml]`.

**Encenderlo en producción (propietario):**

1. En Render, servicio `TenderFlow` (la API) → *Environment*: añadir las cuatro variables de la tabla.
   No van en `render.yaml`: el Blueprint no gobierna el servicio y `check_env_parity` exigiría
   declararlas también en `.env.example`.
2. *Manual Deploy → Clear build cache & deploy*. En el log del build tiene que salir
   `descargar_modelo_embeddings: sentence-transformers/…@e8f8c211… en /modelos/embeddings`; si
   sale «sin revisión», las variables no llegaron como build args.
3. Encender la flag `busqueda_semantica` en Ops › Accesos y claves → Feature flags, primero solo para tu
   correo; cuándo abrirla a todos lo dice el [backlog](../IMPROVEMENT_BACKLOG.md). En el código está
   apagada por defecto; su estado en producción lo lleva [sli-slo.md](../sli-slo.md) § 8. Sin ella
   la búsqueda es solo por texto. Encendida para todos, cada domingo
   `.github/workflows/busqueda-semantica.yml` compara las dos y la apaga si empeora la lista;
   abierta solo para algunos, no la toca.
4. Comprobar en los logs `semantic_search.ok` con `semantica=servida` y `source=rrf` en alguna
   búsqueda. `semantica=sin_motor` significa que el modelo no está en la imagen (paso 2);
   `sin_aporte` en todas, que no hay fragmentos embebidos o pgvector no responde. Vigilar
   `fusion_ms` contra el presupuesto de [sli-slo.md](../sli-slo.md) § 8 y el RSS tras la primera
   búsqueda.

**Cambiar de revisión.** El commit sale de la pestaña *Files and versions* del repo (no `main`: una
rama puede cambiar entre dos builds). Los sha256 de `model.onnx` y `tokenizer.json` aparecen en la
página de cada fichero; el de `sentence_bert_config.json` es el `sha256sum` del fichero bajado de
ese mismo commit. Después, en una máquina con el extra `[ml]` y el modelo de sentence-transformers
en caché:

```bash
python scripts/descargar_modelo_embeddings.py --destino /tmp/emb \
    --revision <commit> --sha256-modelo <hex> --sha256-tokenizador <hex> --sha256-config <hex>
EMBEDDINGS_ONNX_DIR=/tmp/emb pytest tests/test_embeddings_onnx_paridad.py -rs
```

Los cuatro valores van también en `.github/workflows/busqueda-semantica.yml`, que mide el modelo
que se sirve; un test falla si no son los de la tabla.

El test exige coseno ≥ 0,999 frase a frase; si se salta, dice por qué, y un salto no es un verde.

**Memoria.** Son ~470 MB residentes, cargados en la primera búsqueda. La API corre en `standard`
(2 GB); no lo actives en un servicio de 512 MB.

**Qué NO usa este modelo.** La afinidad del Radar, el ranking de fragmentos del RAG y el embebido
de pliegos del worker codifican cientos o miles de textos por petición y siguen exigiendo
sentence-transformers (`services.embeddings.embeddings_masivos_disponibles`). Los similares y el
predecesor de la ficha (≤ 100 títulos) sí lo usan.

**Revertir.** Para la búsqueda del Investigador basta con apagar la flag `busqueda_semantica`: la
siguiente búsqueda ya es por texto, sin desplegar. Para soltar el modelo entero (también los
similares de la ficha y la memoria), declarar `EMBEDDINGS_ONNX_DIR` **vacía** en el entorno del
servicio; borrarla no basta, porque la define la imagen.
