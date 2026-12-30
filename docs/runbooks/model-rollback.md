# Runbook: Model Rollback

**Propósito**: volver a una versión anterior de un modelo cuando la nueva empeora, y saber
cuándo una versión puede activarse.

**Responsable**: el mantenedor.
**Cuándo**: alerta `[drift:warn]` o `[drift:crit]` (`scheduler/drift_monitor.py`), aviso de
`model_artifacts_canary`, aviso de la revisión de modelos predictivos o feedback negativo.

Para revertir `sap_classifier` en producción: [ver las
versiones](#ver-versiones-del-modelo-disponibles), [activar la
anterior](#marcar-versión-anterior-como-activa-en-bd), [hacer que la API la
sirva](#hacer-que-la-api-sirva-la-versión-nueva) y [recalcular
`ml_proba`](#recalcular-ml_proba). Los predictivos van por [su propia
operación](#a-mano).

---

## Ver versiones del modelo disponibles

```bash
python - <<'EOF'
from db.model_registry import list_versions

for fila in list_versions("sap_classifier", limit=10):
    activa = "← ACTIVO" if fila["is_active"] else ""
    print(
        f"  v{fila['version']} | f1={fila['metrics'].get('f1')} | {fila['trained_at']} | "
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
gh api repos/Dkalds/TenderFlow/releases \
  --jq '.[] | .tag_name as $t | .assets[] | [$t, .name, .digest, .updated_at] | @tsv'
```

**Cómo se llega**: con un `activate_version` a mano sobre una versión sin artefacto publicado,
o sustituyendo el asset a mano. El camino normal no puede: `sap_classifier` se entrena solo en
`ml-entrenar.yml` (el paso semanal `sap_active_learning` lo lanza, no entrena), el gate
(`services.ml.promotion.promote_if_better`) registra siempre inactivo, y lo único que activa es
`python -m scheduler.jobs.ml_training_run activar --version N`, después de cotejar el sha256
con la Release.

**Salidas**, por orden de preferencia:

1. **El artefacto registrado existe todavía** (el job sigue en curso o lo guardaste): subilo a
   la Release `ml-models` con el nombre registrado (`basename` del `path`, p. ej.
   `sap_classifier-<sha12>.pkl`) y no toques la BD.
2. **Hay otra versión con su artefacto publicado**: `activate_version`, como en «Marcar versión
   anterior como activa en BD».
3. **Ninguna de las dos**: dejá el modelo sin versión activa. Los consumidores vuelven al
   artefacto de nombre fijo (`sap_classifier.pkl` de `v1.0.0-models`).

   ```bash
   python - <<'EOF'
   from db.model_registry import deactivate, get_active

   print("desactivadas:", deactivate("sap_classifier"))
   print("activa ahora:", get_active("sap_classifier"))
   EOF
   ```

   Desactivar no relanza ningún entrenamiento. Si querés un modelo nuevo,
   `gh workflow run ml-entrenar.yml -f modelo=sap`.

Después, la siguiente pasada de `scrape-daily` puntúa lo que quedó pendiente
(`ml_proba IS NULL`) y `model_artifacts_canary` deja de avisar. Las filas ya puntuadas
conservan el score anterior: ver «Recalcular `ml_proba`».

## `ml-entrenar.yml` (modelo `sap`) falló después de «Train model»

El orden es: entrenar y pasar el gate → verificar que hay artefacto → subirlo a la Release
`ml-models` → comprobar que lo publicado es lo registrado → activar → recalcular `ml_proba`.

**Un fallo a partir de «Train model» no cambia lo que se sirve.** El asset lleva el sha256 en
el nombre, así que no pisa ninguno, y la versión nueva queda registrada e inactiva.

- **Falló «Verify model artifact»** (`promoted=true` sin `artefactos`): el gate dio por bueno al
  candidato pero no dejó fichero. Es un fallo de código; el log de «Train model» dice dónde
  quedó el artefacto (`promotion.artefacto_publicado`).
- **Falló la subida**: relanzá el workflow, o subí a mano a `ml-models` el `.pkl` y el
  `.sha256` que lista el output `artefactos` (si el runner aún los tiene) y activá como en el
  punto siguiente.
- **Falló «Activar la versión publicada»**: el asset ya está en `ml-models` y el resumen del
  run dice por qué no se activó. Si fue un fallo pasajero de la API de GitHub, se activa a mano
  con la versión que emitió «Train model» y un token que pueda leer la Release. Hace las mismas
  comprobaciones que el workflow:

  ```bash
  GITHUB_TOKEN="$(gh auth token)" python -m scheduler.jobs.ml_training_run activar --version <N>
  ```

## Recalcular `ml_proba`

La pasada diaria solo puntúa las filas con `ml_proba IS NULL`. Cuando cambia el modelo servido
sin que nadie entrene (un rollback, una versión retirada, un recálculo a medias), hay que
reescribirlas todas:

```bash
gh workflow run operaciones-datos.yml -f operacion=rescore-ml-proba
```

Desde Actions y no desde un checkout: el score depende de las versiones de scikit-learn y numpy
de `requirements.txt`. `ml-entrenar.yml` (modelo `sap`) ya lo hace al activar.

## Criterio de promoción: cuándo una versión puede activarse

Rige también antes de revertir «porque el nuevo va peor».

- **Clasificador SAP** (`sap_classifier`): lo decide `services/ml/promotion.py` contra el golden
  set humano. Bloquea por `recall_no_keyword`: un modelo que no pesca nada que las keywords no
  pesquen no aporta sobre `matches_sap()`, que es gratis. Exige un holdout de 60 ejemplos; si el
  humano no llega, lo completan las etiquetas `llm_consenso` mientras reproduzcan las humanas,
  con métricas aparte (`golden_consenso_*`), y lo que suspende la parte humana sigue bloqueando
  ([etiquetado-ti.md](etiquetado-ti.md#cómo-funciona-solo)). También rechaza si hay versión
  activa y no puede medirla.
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
| | mejora relativa en MAE ≥ 10 % (`MEJORA_MINIMA_RELATIVA`) | `baja_model.py`, RFC 20260611-2 |
| | colas del intervalo por lado: `fallo_*` ≤ 0,15 y `fallo_*_con_empates` ≥ 0,05 | `baja_model.motivos_cobertura` |
| | con versión activa: `mejora_sobre_activa` > 0 en el mismo bloque de validación | `baja_model._comparar_con_activa` |
| `retencion_model` | `pr_auc − pr_auc_baseline ≥ pr_auc_std_folds × 1.0` (baseline = el mejor de prevalencia y antigüedad) | `evaluar_promocion_predictiva` |
| | `pr_auc > prevalencia + 0,15` (`PR_AUC_MARGEN`) y `ece < ece_max`: 0,08 (`ECE_MAX`), o lo que un modelo bien calibrado solo supera 1 de cada 20 veces si la validación es pequeña (~0,14 con 106 filas) | `retencion_model.py`, RFC 20260611-2 |
| | pares solo con la ventana de sucesión cerrada (`ventana_cerrada`) | `retencion_labels._corte_de_datos` |
| | validación por vencimiento y solo con desenlaces que se sabían al empezar el tramo | `retencion_model._conocidos_antes` |
| Los dos | sin dispersión medida **no se activa**: una mejora sin error asociado no se distingue del ruido | `evaluar_promocion_predictiva` |

Decisiones que siguen rigiendo:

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
contenido (`baja_model-<sha256[:12]>.pkl`, `sap_classifier-<sha256[:12]>.pkl`), así que ninguna
pisa a otra y revertir es solo `activate_version`. Las filas anteriores a ese cambio, con nombre
fijo, se buscan por nombre entre las 30 Releases más recientes. **No crees la Release
`ml-models` a mano** (UI o token personal): dispararía `release-sdk.yml`. La crea
`ml-entrenar.yml` con su propio token.

| Proceso | Cómo resuelve `sap_classifier` |
| --- | --- |
| Ingesta (`scraper/pipeline.py`) y `precompute`/rescore de `ml_proba` | `SAPClassifier.resolve_artifact()` y después `SAPClassifier.load(ruta)` |
| API (cola de feedback) | `api.model_cache` → `resolve_active_artifact` |
| Canary (`model_artifacts_canary`) | `digest` del asset con el nombre registrado, sin descargar |

`resolve_artifact()` coteja el sha256 de la versión activa; si no cuadra lanza
`ModelArtifactMismatch`, que la ingesta registra como `pipeline.ml_clf_artifact_mismatch` y sigue
sin modelo. **Sin versión activa** cae al `sap_classifier.pkl` de nombre fijo
(`v1.0.0-models`, sha256 `5ddcc0ee…`), servido **sin cotejar**. No borres ese asset: es a lo que
se vuelve al desactivar. La API sin versión activa busca el `data/models/sap_classifier.pkl`
local.

### Ampliar el golden del clasificador SAP

El gate del `sap_classifier` es tan bueno como `tests/fixtures/golden_set.jsonl`, y con 27
ejemplos no sostiene ni el umbral ni `recall_no_keyword`. Ampliarlo es trabajo humano: **no se
fabrican etiquetas** ni se rellenan con reglas o con el LLM, porque el golden juzga a esas
fuentes.

1. **Muestrear** (solo lectura). Con acceso a la BD:

   ```bash
   ENV=prod PYTHONPATH="$PWD" python -m scripts.sample_golden_candidates \
       --n 400 --out data/etiquetado/candidatos_golden_sap.jsonl
   ```

   Sin acceso directo, exportar desde quien lo tenga (misma consulta que
   `LicitacionRepository.get_unlabelled_candidates`) y muestrear el export:

   ```bash
   psql "$DATABASE_URL" -c "\copy (SELECT l.id_externo, l.titulo, l.descripcion, l.cpv, l.importe, l.organo_contratacion, l.ml_proba FROM licitaciones l LEFT JOIN ml_feedback f ON l.id_externo = f.expediente AND f.source NOT LIKE 'reporte:%' WHERE f.expediente IS NULL ORDER BY l.fecha_publicacion DESC LIMIT 5000) TO 'export.csv' CSV HEADER"
   python -m scripts.sample_golden_candidates --desde export.csv --n 400 \
       --out data/etiquetado/candidatos_golden_sap.jsonl
   ```

   Si `ml_proba` viene en todas las filas del export se usa para estratificar;
   si no, se puntúa con el modelo de `data/models/` (o se muestrea sin banda).
   `data/` no se versiona: el fichero de candidatos no va al repo.

2. **Etiquetar** en la terminal: `python -m scripts.revisar_golden_candidates
   data/etiquetado/candidatos_golden_sap.jsonl`. `1` es SAP, `0` no, `d` dudoso (sale de la
   cola; `--dudosos` lo vuelve a enseñar), `s` saltar, `q` salir. Guarda tras cada respuesta y
   se reanuda donde quedó. **No** enseña `keyword_match` ni la probabilidad del modelo, para no
   anclar.

3. **Anexar y medir**: `--anexar` añade lo etiquetado al golden (nunca nulos, dudosos ni ids
   repetidos); `--estado` dice si cumple (≥ 60 por mitad y ≥ 30 positivos sin keyword en holdout)
   y, con un modelo en `data/models/`, el intervalo bootstrap del umbral. Por debajo de 0,10 de
   ancho p5-p95 lo da por estable (orientativo, no entra en el gate); con 27 ejemplos era 0,26.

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

## Verificar la primera pasada de `ml-entrenar.yml` (modelo `sap`)

Pendiente del dueño: ninguna pasada ha llegado aún a publicar y activar una versión. La del
2026-11-22 la rechazó el gate, y no saldrá sin un golden más grande; el estado está en el
[backlog](../IMPROVEMENT_BACKLOG.md). Con un token que pueda lanzar workflows y leer Releases, y
`.env` apuntando a producción:

```bash
# 1. Lanzar y esperar.
gh workflow run ml-entrenar.yml -f modelo=sap
RUN="$(gh run list --workflow=ml-entrenar.yml --limit 1 --json databaseId --jq '.[0].databaseId')"
gh run watch "$RUN"

# 2. El resumen del run. Si el gate rechazó, lo dice con los motivos y sale
#    en verde a propósito: no hay nada más que comprobar. Si pasó, tiene que
#    listar «Asset: `sap_classifier-<sha12>.pkl`» y «Versión activada».
gh run view "$RUN"

# 3. El asset está en `ml-models` con nombre por contenido.
gh release view ml-models --json assets \
  --jq '.assets[] | select(.name | startswith("sap_classifier-")) | [.name, .digest] | @tsv'

# 4. La versión activa apunta a ese asset y registra ese sha256.
python - <<'PY'
from pathlib import Path
from db.model_registry import get_active
a = get_active("sap_classifier")
print(a and (a["version"], Path(a["path"]).name, a["sha256"]))
PY
```

Lo de 3 y 4 tiene que coincidir: mismo nombre y `digest` = `sha256:<sha256>`. Después, en la
siguiente pasada de `scrape-daily`, `model_artifacts_canary` y `ml_scoring` en `ok` (o en Ops ›
Ejecuciones):

```sql
SELECT payload_json, estado, updated_at
FROM jobs
WHERE tipo = 'paso_pipeline'
  AND (payload_json LIKE '%model_artifacts_canary%' OR payload_json LIKE '%ml_scoring%')
ORDER BY updated_at DESC
LIMIT 6;
```

y en el log de la ingesta, `pipeline.ml_clf_loaded` con la ruta `sap_classifier-<sha12>.pkl`. Si
lo lanza el paso semanal se ve igual, tras el aviso «reentrenamiento del clasificador SAP
lanzado».

## Ver modelos en disco

```bash
python - <<'EOF'
import pathlib
models_dir = pathlib.Path("data/models")
for f in sorted(models_dir.glob("*.pkl")):
    print(f"  {f.name}  ({f.stat().st_size / 1024:.1f} KB)")
EOF
```

## Rollback al modelo anterior

Solo para un checkout local que sirve desde `data/models/` sin registro. En producción el
rollback es «Marcar versión anterior como activa en BD».

```bash
python - <<'EOF'
import pathlib, shutil
models_dir = pathlib.Path("data/models")

current = models_dir / "sap_classifier.pkl"
backups = sorted(models_dir.glob("sap_classifier_*.pkl"))

if not backups:
    print("ERROR: No hay backup de modelo disponible.")
else:
    restore = backups[-1]
    # Guardar el actual como .broken
    if current.exists():
        current.rename(str(current) + ".broken")
    shutil.copy2(restore, current)
    print(f"Rollback completado: {restore.name} → sap_classifier.pkl")
EOF
```

## Verificar modelo restaurado

Por el mismo camino que la ingesta. Con `GITHUB_TOKEN` exportado si el artefacto no está en
local.

```bash
python - <<'EOF'
from services.ml.sap_classifier import SAPClassifier
artefacto = SAPClassifier.resolve_artifact()
print("artefacto:", artefacto)
clf = SAPClassifier.load(artefacto)
test_texts = [
    "Migración SAP S/4HANA",
    "Suministro de material de oficina",
]
for t in test_texts:
    is_sap, conf = clf.predict(t)
    print(f"  {'SAP' if is_sap else 'NO':3s} ({conf:.2%}) — {t[:60]}")
EOF
```

## Marcar versión anterior como activa en BD

Con la función del registro y no con un `UPDATE` a mano: cambia solo las filas de ese modelo y
deja constancia.

Mirá antes el `path` de la versión con «Ver versiones del modelo disponibles». Si su basename
lleva el sha256 (`sap_classifier-<sha12>.pkl`), su asset sigue en `ml-models` y activarla basta.
Si es `sap_classifier.pkl`, el asset con ese nombre puede ser de otra versión: comprobalo antes
con el `gh api` de «`ModelArtifactMismatch`».

```bash
python - <<'EOF'
import sys
from db.model_registry import activate_version, get_active

target_version = int(sys.argv[1] if len(sys.argv) > 1 else input("Versión a activar: "))
if activate_version("sap_classifier", target_version):
    print(f"Modelo v{target_version} activo: {get_active('sap_classifier')}")
else:
    print(f"No existe la versión {target_version} para 'sap_classifier'.")
EOF
```

Después, [hacé que la API la sirva](#hacer-que-la-api-sirva-la-versión-nueva) y [recalculá
`ml_proba`](#recalcular-ml_proba).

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
| Vuelve atrás: no se puede servir | Layout de features distinto, librerías incompatibles, o la Release se lee y no publica su artefacto | `auto:no_servible` |

- **A dónde vuelve.** A la versión anterior que pasó su gate y está publicada; si no hay, al
  baseline. Cuando la retira por fallar más, solo a la que ganó la comparación: si esa no se puede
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
- **Lo que no cubre.** `sap_classifier` lo activa su propio entrenamiento y volver atrás es manual
  (sección anterior). `baja_model_lote` no se entrena solo ni se revisa.

### A mano

`baja_model`, `baja_model_lote` y `retencion_model` se activan, o se revierten a una versión
anterior, con la operación `activar-predictivo` de **Actions → «Operaciones manuales de datos»**:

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

## De dónde sale `$ADMIN_API_KEY`

Los `curl` de abajo la necesitan. `POST /models/{name}/activate/{version}` exige un administrador
(`require_admin`): vale su sesión, o una API key con scope `admin` cuyo dueño lo sea. La consola
no tiene botón para esto, así que emití la key antes de necesitarla:

```bash
# `--user-id` es obligatorio en prod/staging: una API key sin propietario se
# rechaza (una persona no puede fragmentarse en identidades por credencial).
python -m scripts.rotate_api_keys --name rollback-ops --user-id <TU_USER_ID> --scopes admin
```

El token se imprime una sola vez y no es recuperable: guardalo en el gestor de secretos, no en el
historial del shell.

> Sin la key: con `is_active` ya cambiado en la BD, basta con esperar a que venza
> `API_MODEL_CACHE_TTL_SECONDS` (5 min por defecto) o reiniciar el servicio desde el dashboard de
> Render.

## Hacer que la API sirva la versión nueva

Cambiar `is_active` en la BD **no basta**: el proceso de la API cachea el clasificador. El
endpoint activa la versión e invalida la caché del proceso que atiende la petición:

```bash
# Preferida — invalida la caché del proceso que atiende la petición.
# Requiere API key con scope admin.
curl -fsS -X POST \
  -H "X-API-Key: $ADMIN_API_KEY" \
  "$API_BASE_URL/api/v1/models/sap_classifier/activate/$TARGET_VERSION"
```

Si hay varios workers, cada uno recarga al vencer `API_MODEL_CACHE_TTL_SECONDS`. Para un corte
inmediato en todos, reiniciá el servicio desde el dashboard de Render.

Verificá que la versión servida es la esperada:

```bash
curl -fsS -H "X-API-Key: $ADMIN_API_KEY" \
  "$API_BASE_URL/api/v1/models/sap_classifier" | python -m json.tool
```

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

1. En Render, servicio `tenderflow-api` → *Environment*: añadir las cuatro variables de la tabla.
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
