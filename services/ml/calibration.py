"""Calibración del modelo de baja en producción (closed-loop).

``drift.py`` cubre el drift de *features* (PSI entrada). Falta cerrar el loop
sobre el *resultado*: ¿el intervalo p10-p90 que servimos cubre de verdad las
bajas que luego se observan? Un intervalo "80%" bien calibrado debe contener
~80% de las bajas reales; una cobertura muy por debajo significa que el modelo
es sobreconfiado y los intervalos engañan al usuario.

Las predicciones se materializan mientras la licitación está *abierta*
(``score_predicciones_baja`` solo puntúa abiertas) y la fila persiste en
``predicciones_baja``. Cuando esa licitación se adjudica, ya tenemos par
predicción↔realidad sin guardar nada nuevo: este monitor lo explota.

Mismo contrato que el monitor de drift: computa, loguea structured y alerta
por el canal existente; fail-open (nunca bloquea el scoring).

El SQL vive en ``db.repositories.ml_dataset`` (ADR-022) y comparte la regla de
denominador con el target de entrenamiento: cobertura y MAE se miden sobre la
misma magnitud que el modelo aprende.

Dos regímenes de serving, no uno
--------------------------------
``predicciones_baja`` mezcla filas que sirvió el **modelo** (``model_version``
no nulo) con las que sirvió el **baseline** (nulo, cuando no hay versión activa
o el artefacto no se pudo resolver). Cada uno conformaliza su intervalo por su
cuenta, así que un promedio conjunto no describe a ninguno: depende de en qué
proporción se sirvió cada uno. Peor, atribuye al modelo lo que hizo el baseline
—una alerta que manda a reentrenar a quien no tiene modelo activo—.

Por eso el resultado trae ``por_regimen`` y la severidad se decide sobre el
régimen que ``regimen_servido()`` dice que está en producción hoy
(:func:`_regimen_a_juzgar`). Los campos de primer nivel siguen siendo el
agregado: es lo que el usuario tiene servido, venga de donde venga, y es lo que
mantiene comparable :func:`comparar_mae_p50` entre granularidades.

Dos granularidades, un solo default
-----------------------------------
Desde v86 el monitor sabe medir a dos granularidades: por **expediente** (lo
que se sirve hoy) y por **lote** (la unidad sobre la que se puja de verdad).
La segunda existe porque sustituir el modelo agregado por uno por lote está
condicionado a comprobar antes que su ``mae_p50`` mejora -- y esa comprobación
necesitaba una regla para medirlo. :func:`comparar_mae_p50` la ejecuta.

Lo que **no** hace este módulo es decidir: ``granularidad="expediente"`` sigue
siendo el default en todas las entradas (job nocturno, endpoint, DTO), y solo
esa granularidad alerta. Alertar por la granularidad que no se sirve sería
despertar a alguien por un número que ningún usuario ve.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, TypeAdapter

from db.repositories.ml_dataset import MedidaCalibracion, MlDatasetRepository
from db.repositories.predicciones import PrediccionesRepository
from observability.logging import get_logger
from services.precalculo import Precalculo

if TYPE_CHECKING:
    from services.ml.retencion_labels import Desenlace

log = get_logger(__name__)

# Cobertura nominal del intervalo servido (p10..p90 = 80%).
_COBERTURA_NOMINAL = 0.80
# Mínimo de pares resueltos para que la cobertura sea informativa.
_MIN_EVALUADAS = 30
# En retención el desenlace es un sí o un no y cambia de manos ~1 de cada 7 (44
# de 52 retenidos, 2026-12-26): con 30 pares habría cuatro o cinco pérdidas.
_MIN_EVALUADAS_RETENCION = 100
# La cobertura empírica puede degradarse hasta estos puntos antes de alertar.
_COBERTURA_WARN = 0.65  # < nominal - 0.15
_COBERTURA_CRIT = 0.50  # < nominal - 0.30
# Lo que la mediana y la cola superior pueden desviarse de su nominal antes de
# avisar. Con pocos pares manda el ruido de muestreo (dos errores estándar).
_TOLERANCIA_FRACCION = 0.05

Granularidad = Literal["expediente", "lote"]

# Granularidad servida hoy. Cambiarla es exactamente la decisión que el backlog
# condiciona a que `comparar_mae_p50()` muestre mejora: no se toca sin esa
# medida sobre datos reales.
GRANULARIDAD_SERVIDA: Granularidad = "expediente"

# La medición que enseña la pantalla: cruza cada predicción con su adjudicación
# (3,6 s en producción, 2026-12-25). Qué régimen se sirve hoy no va aquí: cambia
# al activar un modelo, sin ingesta de por medio.
CALIBRACION_BAJA = Precalculo(
    "ml_calibracion_baja",
    TypeAdapter(MedidaCalibracion),
    lambda: MlDatasetRepository().calibracion_baja(),
)

# Cómo se nombra en una alerta el régimen al que se atribuye la degradación.
# La redacción importa: "el modelo de baja degradado" mandaba a reentrenar a
# quien en realidad no tenía ningún modelo activo que reentrenar.
_ETIQUETA_REGIMEN = {
    "modelo": "el modelo de baja",
    "baseline": "el baseline histórico de baja (no hay modelo activo)",
    "total": "el intervalo de baja servido",
}


def _redondear(bloque: dict[str, Any]) -> dict[str, Any]:
    """Redondea un bloque de métricas del repositorio conservando los ``None``.

    ``None`` y ``0.0`` no son lo mismo aquí: el primero es "este régimen no ha
    servido ningún par evaluable", el segundo sería "cubre el 0%".
    """
    return {
        clave: (round(float(valor), 4) if isinstance(valor, float) else valor)
        for clave, valor in bloque.items()
    }


def _regimen_a_juzgar(
    regimen: str | None,
    por_regimen: dict[str, dict[str, Any]],
    cobertura_total: float,
) -> tuple[str, float]:
    """Sobre qué cifra se decide la severidad, y cuál es esa cifra.

    La degradación que importa es la del régimen que se está sirviendo **ahora**.
    Juzgar la mezcla histórica tiene dos fallos simétricos: una tanda vieja de
    predicciones del baseline arrastra a un modelo recién activado que está
    bien, y —lo que de verdad ocurrió— una degradación del baseline se anuncia
    como "el modelo está descalibrado" cuando no hay modelo ninguno.

    Cae al total cuando el régimen servido todavía no reúne ``_MIN_EVALUADAS``
    pares propios: con menos, su cobertura es ruido, y el total al menos
    describe algo que se sirvió de verdad.
    """
    bloque = por_regimen.get(regimen or "", {})
    if bloque.get("n", 0) >= _MIN_EVALUADAS and bloque.get("cobertura") is not None:
        return regimen or "total", float(bloque["cobertura"])
    return "total", cobertura_total


def _motivos_sesgo(bloque: Mapping[str, float | None]) -> dict[str, str]:
    """Desvíos que la cobertura total no ve: mediana descentrada y cola superior.

    Un intervalo puede cubrir su 80 % y fallar siempre hacia el mismo lado: con
    masa en 0 por abajo sobra cobertura, y tapa que por arriba falte. Quien puja
    con un p50 corto pierde, así que el aviso no puede esperar a que la
    cobertura baje del umbral.

    La mediana se juzga por la fracción de bajas a cada lado de p50, no por el
    error medio firmado: la baja es asimétrica y ese error sale positivo incluso
    con la mediana exacta.
    """
    n = int(bloque.get("n") or 0)
    motivos: dict[str, str] = {}
    if n < _MIN_EVALUADAS:
        return motivos
    for clave, medida, nominal, texto in (
        ("p50_corto", "sobre_p50", 0.5, "bajas por encima de p50"),
        ("p50_largo", "bajo_p50", 0.5, "bajas por debajo de p50"),
        ("cola_superior", "fallo_superior", (1 - _COBERTURA_NOMINAL) / 2, "bajas sobre p90"),
    ):
        observado = bloque.get(medida)
        tolerancia = max(_TOLERANCIA_FRACCION, 2 * math.sqrt(nominal * (1 - nominal) / n))
        if observado is not None and observado > nominal + tolerancia:
            motivos[clave] = f"{observado:.0%} de {texto} vs {nominal:.0%} nominal"
    return motivos


def comprobar_calibracion_baja(
    granularidad: Granularidad = GRANULARIDAD_SERVIDA,
    *,
    medido: MedidaCalibracion | None = None,
) -> dict[str, Any]:
    """Cobertura empírica del intervalo p10-p90 vs bajas realizadas.

    Devuelve cobertura (fracción dentro de [p10, p90]), MAE de p50 y sesgo
    (error medio firmado: positivo => el modelo infraestima la baja real).
    Fail-open: cualquier error se loguea y no propaga.

    Args:
        granularidad: ``"expediente"`` (default, lo que se sirve) o ``"lote"``.
            Con ``"lote"`` cada lote adjudicado es un par y el resultado añade
            ``n_prediccion_por_lote`` -- cuántos de esos pares se evaluaron
            contra una predicción propia del lote en vez de contra la del
            expediente. Mientras el serving sea agregado ese contador es 0 y lo
            medido es "el modelo actual visto a granularidad de lote".
        medido: la medición ya hecha (:data:`CALIBRACION_BAJA`), para no
            repetirla en una pantalla. Sin ella se mide ahora, que es lo que
            hace el job diario: es el que alerta.
    """
    try:
        # La baja realizada se calcula con la MISMA regla de denominador que el
        # target de entrenamiento (``db.repositories.ml_dataset``): es lo que
        # hace comparable esta cobertura empírica con la nominal. Mientras esta
        # query dividía entre ``l.importe`` y el entrenamiento usaba el
        # presupuesto del lote, se medía una magnitud distinta de la entrenada y
        # la cobertura no significaba nada.
        repo = MlDatasetRepository()
        if medido is None:
            medido = (
                repo.calibracion_baja()
                if granularidad == "expediente"
                else repo.calibracion_baja_por_lote()
            )
        # Se consulta también sin datos suficientes: "aún no hay señal, y lo que
        # se está sirviendo mientras tanto es el baseline" es más útil que un
        # "sin_datos" pelado.
        regimen = repo.regimen_servido()

        n = int(medido["n"])
        if n < _MIN_EVALUADAS or medido["cobertura"] is None:
            log.info(
                "ml_calibracion_skip",
                reason="pocas_evaluadas",
                n=n,
                granularidad=granularidad,
                regimen_servido=regimen,
            )
            return {
                "status": "sin_datos",
                "n": n,
                "granularidad": granularidad,
                "regimen_servido": regimen,
            }

        cobertura = round(float(medido["cobertura"]), 4)
        mae = round(float(medido["mae"] or 0.0), 4)
        sesgo = round(float(medido["sesgo"] or 0.0), 4)

        por_regimen = {
            nombre: _redondear(bloque)
            for nombre, bloque in (medido.get("por_regimen") or {}).items()
        }
        juzgado, cobertura_juzgada = _regimen_a_juzgar(regimen, por_regimen, cobertura)

        if cobertura_juzgada < _COBERTURA_CRIT:
            severity = "crit"
        elif cobertura_juzgada < _COBERTURA_WARN:
            severity = "warn"
        else:
            severity = "ok"
        sesgos = _motivos_sesgo(medido if juzgado == "total" else por_regimen[juzgado])
        if sesgos and severity == "ok":
            severity = "warn"

        resultado: dict[str, Any] = {
            "status": severity,
            "n": n,
            "cobertura": cobertura,
            "cobertura_nominal": _COBERTURA_NOMINAL,
            "mae_p50": mae,
            "sesgo_p50": sesgo,
            "granularidad": granularidad,
            "regimen_servido": regimen,
            "severidad_sobre": juzgado,
            "cobertura_juzgada": cobertura_juzgada,
            "motivos": list(sesgos.values()),
            "por_regimen": por_regimen,
        }
        if granularidad == "lote":
            resultado["n_prediccion_por_lote"] = int(medido.get("n_prediccion_por_lote") or 0)

        # Solo la granularidad servida alerta: una degradación medida por lote
        # describe un modelo que nadie está viendo todavía, y una alerta que no
        # corresponde a nada que el usuario vea es ruido de guardia.
        if severity != "ok" and granularidad == GRANULARIDAD_SERVIDA:
            log.warning("ml_calibracion_degradada", **resultado)
            try:
                from observability.alerts import COOLDOWN_MONITOR_DIARIO_S, notify

                detalle = "; ".join(
                    [
                        f"cubre {cobertura_juzgada:.0%} vs {_COBERTURA_NOMINAL:.0%} nominal",
                        *sesgos.values(),
                    ]
                )
                notify(
                    "warn" if severity == "warn" else "error",
                    f"Calibración degradada: {_ETIQUETA_REGIMEN[juzgado]} {detalle}",
                    f"n={n} mae_p50={mae} sesgo_p50={sesgo} regimen_servido={regimen}",
                    # La misma cobertura baja de ayer era un WARN diario. La
                    # clave lleva lo que cambia el diagnóstico —severidad,
                    # régimen servido, régimen juzgado y qué se desvió— para que
                    # una escalada o activar un modelo avisen al momento.
                    dedup_key=":".join(
                        ["ml_calibracion_baja", severity, regimen or "na", juzgado, *sesgos]
                    ),
                    cooldown_s=COOLDOWN_MONITOR_DIARIO_S,
                )
            except Exception:  # canal de alertas opcional
                log.debug("ml_calibracion_alert_channel_unavailable")
        elif severity != "ok":
            log.info("ml_calibracion_degradada_no_servida", **resultado)
        else:
            log.info("ml_calibracion_ok", **resultado)

        return resultado
    except Exception as e:  # fail-open como el monitor de drift
        log.warning("ml_calibracion_check_failed", error=str(e), granularidad=granularidad)
        return {"status": "error", "error": str(e), "granularidad": granularidad}


def comparar_mae_p50() -> dict[str, Any]:
    """Mide ``mae_p50`` a las dos granularidades y devuelve la comparación.

    Es el gate que el backlog impone antes de sustituir el modelo agregado por
    uno por lote: *si no mejora, se documenta y se queda el agregado*. Esta
    función **no sustituye nada** -- ni cambia :data:`GRANULARIDAD_SERVIDA`, ni
    escribe, ni activa versiones. Solo produce el número que hace falta para
    tomar la decisión, que sigue siendo humana.

    ``delta_mae_p50`` es ``lote - expediente``: negativo significa que medir por
    lote da menos error. ``comparable`` es False cuando alguna de las dos
    granularidades no reunió ``_MIN_EVALUADAS`` pares o falló -- comparar un MAE
    con un ``None`` y quedarse con el que existe es como se justifican los
    cambios que empeoran las cosas.
    """
    expediente = comprobar_calibracion_baja("expediente")
    lote = comprobar_calibracion_baja("lote")

    mae_exp = expediente.get("mae_p50")
    mae_lote = lote.get("mae_p50")

    # `mae_p50` solo existe cuando la granularidad reunió pares suficientes;
    # en "sin_datos"/"error" la clave no está y el delta no se puede calcular.
    delta: float | None = (
        round(mae_lote - mae_exp, 4)
        if isinstance(mae_exp, float) and isinstance(mae_lote, float)
        else None
    )
    comparable = delta is not None
    mejora = delta < 0 if delta is not None else None

    if not comparable:
        recomendacion = "sin_datos_suficientes"
    elif mejora:
        recomendacion = "candidato_a_sustituir"
    else:
        recomendacion = "mantener_agregado"

    resultado = {
        "expediente": expediente,
        "lote": lote,
        "comparable": comparable,
        "delta_mae_p50": delta,
        "mejora_lote": mejora,
        # Incluso "candidato_a_sustituir" es una lectura, no un cambio: el
        # esquema ya admite filas por lote (v140), pero materializarlas es
        # `ML_BAJA_POR_LOTE` y servirlas por defecto es una decisión humana
        # que no se toma desde un monitor (ver scripts/comparar_baja_por_lote.py,
        # que añade el backtest sobre los mismos lotes).
        "recomendacion": recomendacion,
    }
    log.info(
        "ml_calibracion_comparacion_granularidad",
        comparable=comparable,
        delta_mae_p50=delta,
        recomendacion=recomendacion,
        n_expediente=expediente.get("n"),
        n_lote=lote.get("n"),
        n_prediccion_por_lote=lote.get("n_prediccion_por_lote"),
    )
    return resultado


def calibracion_sombra(puntuado: Mapping[str, object] | None = None) -> dict[str, object]:
    """Calibración del candidato en sombra contra la realidad, y contra lo servido.

    ``puntuado`` es lo que devolvió el batch (``{version, filas}`` o
    ``{version, error}``); se incluye para que el resumen diga a la vez qué se
    puntuó hoy y cómo va lo puntuado antes. Mide la versión más reciente con
    pares resueltos. ``motivos`` aplica el gate de colas del entrenamiento
    (:func:`services.ml.baja_model.motivos_cobertura`) a lo observado, y
    ``mejora_sobre_servido`` compara MAE sobre los mismos expedientes.

    Es una lectura: no activa nada. Fail-open como los demás monitores.
    """
    from services.ml.baja_model import motivos_cobertura

    base: dict[str, object] = dict(puntuado or {})
    try:
        medidas = MlDatasetRepository().calibracion_baja_sombra()
    except Exception as e:  # fail-open: sin la tabla (v174) o sin conexión
        log.warning("ml_calibracion_sombra_failed", error=str(e))
        return {**base, "status": "error", "error": str(e)}
    if not medidas:
        return {**base, "status": "sin_candidato" if not base else "sin_datos"}
    ultima = medidas[-1]
    n = int(ultima["n"] or 0)
    resultado: dict[str, object] = {
        **base,
        "version_medida": int(ultima["model_version"]),
        "n": n,
    }
    if n < _MIN_EVALUADAS:
        return {**resultado, "status": "sin_datos"}
    # Con n >= _MIN_EVALUADAS los AVG nunca son NULL; el `or 0.0` es para mypy.
    colas = {
        "fallo_inferior": float(ultima["fallo_inferior"] or 0.0),
        "fallo_inferior_con_empates": float(ultima["fallo_inferior_con_empates"] or 0.0),
        "fallo_superior": float(ultima["fallo_superior"] or 0.0),
        "fallo_superior_con_empates": float(ultima["fallo_superior_con_empates"] or 0.0),
    }
    mae = float(ultima["mae"] or 0.0)
    mae_mismos = ultima.get("mae_mismos_pares")
    mae_servido = ultima.get("mae_servido")
    resultado.update(
        cobertura=round(float(ultima["cobertura"] or 0.0), 4),
        mae_p50=round(mae, 4),
        mae_servido=None if mae_servido is None else round(float(mae_servido), 4),
        mejora_sobre_servido=(
            round(1.0 - float(mae_mismos) / float(mae_servido), 4)
            if mae_mismos is not None and mae_servido
            else None
        ),
        motivos=motivos_cobertura(colas),
        **{clave: round(valor, 4) for clave, valor in colas.items()},
    )
    resultado["status"] = "ok" if not resultado["motivos"] else "warn"
    log.info("ml_calibracion_sombra", **resultado)
    return resultado


def calibracion_retencion(
    desenlaces: Collection[Desenlace],
    *,
    regimen: Literal["modelo", "baseline"],
    version: int | None = None,
) -> dict[str, object]:
    """¿Acierta la retención que se sirvió? Lo predicho frente al desenlace.

    De cada contrato cuenta la última versión que lo puntuó **antes** de
    adjudicarse su sucesora: la de después ya la conocía. El histórico guarda la
    primera predicción de cada versión, no cómo se mueve de una noche a otra. Solo entran las del
    régimen que se sirve hoy, por lo mismo que en :func:`_regimen_a_juzgar`, y
    ninguna posterior a ``version``, la servida: serían de una versión retirada.

    Los desenlaces son los decididos, y una sucesión rápida se decide antes que
    una lenta: los primeros meses la muestra está cargada de las rápidas.

    Avisa si la tasa prevista se aparta de la observada, o si el orden no
    distingue a quien renueva de quien no. Fail-open como los demás monitores.
    """
    from sklearn.metrics import average_precision_score

    try:
        por_clave = {(d.licitacion_id, d.empresa_id): d for d in desenlaces}
        servidas: dict[tuple[str, int], float] = {}
        historico = PrediccionesRepository().historico_retencion(
            sorted({lic for lic, _ in por_clave})
        )
        # La versión más nueva pisa a las anteriores. No por fecha: el batch anota
        # a la vez la activa y lo que habría dicho la anterior.
        for fila in sorted(historico, key=lambda f: f["model_version"]):
            clave = (fila["licitacion_id"], fila["empresa_id"])
            desenlace = por_clave.get(clave)
            if (
                desenlace is not None
                and (fila["model_version"] > 0) == (regimen == "modelo")
                and (version is None or fila["model_version"] <= version)
                and fila["computed_at"][:10] < desenlace.fecha_sucesor
            ):
                servidas[clave] = fila["prob_retencion"]

        n = len(servidas)
        if n < _MIN_EVALUADAS_RETENCION:
            return {"status": "sin_datos", "regimen": regimen, "n": n}
        probas = list(servidas.values())
        reales = [por_clave[clave].label for clave in servidas]
        prevista, observada = sum(probas) / n, sum(reales) / n
        # Sin las dos clases el PR-AUC no mide nada.
        pr_auc = average_precision_score(reales, probas) if 0 < sum(reales) < n else None

        motivos: list[str] = []
        error_estandar = math.sqrt(sum(p * (1 - p) for p in probas)) / n
        if abs(prevista - observada) > max(_TOLERANCIA_FRACCION, 2 * error_estandar):
            motivos.append(f"retiene el {observada:.0%} y se predijo el {prevista:.0%}")
        if pr_auc is not None and pr_auc <= observada:
            motivos.append(f"PR-AUC {pr_auc:.2f}, no ordena mejor que el azar ({observada:.2f})")
        resultado: dict[str, object] = {
            "status": "warn" if motivos else "ok",
            "regimen": regimen,
            "n": n,
            "prevista": round(prevista, 4),
            "observada": round(observada, 4),
            "pr_auc": None if pr_auc is None else round(float(pr_auc), 4),
            "motivos": motivos,
        }
        if not motivos:
            log.info("ml_calibracion_retencion", **resultado)
            return resultado
        log.warning("ml_calibracion_retencion_degradada", **resultado)
        from observability.alerts import COOLDOWN_MONITOR_DIARIO_S, notify

        notify(
            "warn",
            f"Retención: {'; '.join(motivos)}",
            f"n={n} regimen={regimen}",
            dedup_key=f"ml_calibracion_retencion:{regimen}",
            cooldown_s=COOLDOWN_MONITOR_DIARIO_S,
        )
        return resultado
    except Exception as e:  # fail-open: sin la tabla (v201) o sin conexión
        log.warning("ml_calibracion_retencion_failed", error=str(e))
        return {"status": "error", "regimen": regimen, "error": str(e)}


# ---------------------------------------------------------------------------
# DTO para GET /predicciones/calibracion (plan Pliegos+RAG, F11)
# ---------------------------------------------------------------------------


_EstadoPublico = Literal["ok", "degradado", "insuficiente"]


def _estado_publico(cobertura_juzgada: float | None) -> _EstadoPublico:
    """Estado de la **cobertura**, que es lo que la pantalla explica.

    Un ``warn`` por mediana o cola superior (:func:`_motivos_sesgo`) es para el
    operador: con la cobertura en su sitio, «degradado» diría al usuario que el
    intervalo cubre menos de lo que indica, y no es verdad.
    """
    # Sin cifra juzgada ("sin_datos" o "error") no hay señal fiable todavía.
    if cobertura_juzgada is None:
        return "insuficiente"
    return "degradado" if cobertura_juzgada < _COBERTURA_WARN else "ok"


class CalibracionRegimenDTO(BaseModel):
    """Calibración de uno de los dos regímenes de serving por separado.

    Existe porque la cifra agregada no distingue "el modelo activo se degradó"
    de "no hay modelo y el baseline nunca prometió esta cobertura", y son dos
    acciones distintas: reentrenar frente a activar. ``estado="insuficiente"``
    es lo normal en el régimen que no se está sirviendo.
    """

    estado: _EstadoPublico
    cobertura: float | None = None
    mae_p50: float | None = None
    sesgo_p50: float | None = None
    n_evaluadas: int = 0


class CalibracionPorLoteDTO(BaseModel):
    """Calibración medida sobre lotes en vez de sobre expedientes.

    Bloque **de diagnóstico**, no la cifra que se sirve: mientras el batch no
    materialice filas por lote (``ML_BAJA_POR_LOTE``, v140),
    ``n_prediccion_por_lote`` vale 0 y esto es el modelo agregado evaluado a
    granularidad de lote. Ese número es precisamente el baseline contra el que
    hay que comparar un futuro modelo por lote, y por eso viaja en el contrato:
    sin él, un lector no puede distinguir "el modelo por lote va mejor" de "aún
    no hay modelo por lote".
    """

    estado: _EstadoPublico
    cobertura: float | None = None
    mae_p50: float | None = None
    sesgo_p50: float | None = None
    n_evaluadas: int = 0
    n_prediccion_por_lote: int = 0


class CalibracionBajaDTO(BaseModel):
    """Vista simplificada de 3 estados para la UI (calidad-datos).

    ``comprobar_calibracion_baja()`` distingue 5 estados internos
    (``ok|warn|crit|sin_datos|error``) para logging/alertas; el contrato
    público solo necesita "todo bien / degradado / no hay datos aún" — el
    matiz warn-vs-crit es ruido para el usuario, no una decisión que tome.

    Los campos de primer nivel siguen describiendo la granularidad **servida**
    (expediente). ``por_lote`` es aditivo y opcional: ausente salvo que se pida
    explícitamente, de modo que el consumidor actual ve exactamente la misma
    respuesta que antes de v86.
    """

    estado: _EstadoPublico
    cobertura: float | None = None
    cobertura_nominal: float = _COBERTURA_NOMINAL
    mae_p50: float | None = None
    sesgo_p50: float | None = None
    n_evaluadas: int = 0
    granularidad: Granularidad = GRANULARIDAD_SERVIDA
    # Qué está produciendo hoy los intervalos. Sin esto la UI no puede decir si
    # "degradado" significa un modelo que se torció o un baseline que nunca
    # tuvo garantía de cobertura, que es lo que el usuario necesita saber para
    # decidir cuánto fiarse del rango que tiene delante.
    regimen_servido: Literal["modelo", "baseline"] | None = None
    modelo: CalibracionRegimenDTO | None = None
    baseline: CalibracionRegimenDTO | None = None
    por_lote: CalibracionPorLoteDTO | None = None


def _regimen_dto(bloque: dict[str, Any] | None) -> CalibracionRegimenDTO | None:
    """Adapta un bloque de ``por_regimen`` al contrato público.

    ``None`` cuando el régimen no aparece en la medición (p. ej. el resultado
    llegó por el camino ``sin_datos``/``error``, que no lo desglosa). Un régimen
    que sí aparece pero sin pares suficientes se expone como ``insuficiente``:
    es información, no ausencia de ella.
    """
    if bloque is None:
        return None
    n_evaluadas = int(bloque.get("n") or 0)
    cobertura = bloque.get("cobertura")
    estado: _EstadoPublico
    if n_evaluadas < _MIN_EVALUADAS or cobertura is None:
        estado = "insuficiente"
    elif cobertura < _COBERTURA_WARN:
        estado = "degradado"
    else:
        estado = "ok"
    return CalibracionRegimenDTO(
        estado=estado,
        cobertura=cobertura,
        mae_p50=bloque.get("mae"),
        sesgo_p50=bloque.get("sesgo"),
        n_evaluadas=n_evaluadas,
    )


def calibracion_baja_dto(incluir_lote: bool = False) -> CalibracionBajaDTO:
    """Adapta ``comprobar_calibracion_baja()`` al contrato público de 3 estados.

    Args:
        incluir_lote: si además se mide y se adjunta el desglose por lote. Por
            defecto no, porque duplica el coste de la agregación y el bloque es
            diagnóstico: el usuario de calidad-datos decide sobre lo que se
            sirve, y lo que se sirve es el agregado.
    """
    leido = CALIBRACION_BAJA.leer()
    raw = comprobar_calibracion_baja(medido=leido[1] if leido else None)

    por_lote: CalibracionPorLoteDTO | None = None
    if incluir_lote:
        crudo_lote = comprobar_calibracion_baja("lote")
        por_lote = CalibracionPorLoteDTO(
            estado=_estado_publico(crudo_lote.get("cobertura_juzgada")),
            cobertura=crudo_lote.get("cobertura"),
            mae_p50=crudo_lote.get("mae_p50"),
            sesgo_p50=crudo_lote.get("sesgo_p50"),
            n_evaluadas=int(crudo_lote.get("n", 0)),
            n_prediccion_por_lote=int(crudo_lote.get("n_prediccion_por_lote", 0)),
        )

    por_regimen = raw.get("por_regimen") or {}
    regimen = raw.get("regimen_servido")
    return CalibracionBajaDTO(
        estado=_estado_publico(raw.get("cobertura_juzgada")),
        cobertura=raw.get("cobertura"),
        mae_p50=raw.get("mae_p50"),
        sesgo_p50=raw.get("sesgo_p50"),
        n_evaluadas=int(raw.get("n", 0)),
        regimen_servido=regimen if regimen in ("modelo", "baseline") else None,
        modelo=_regimen_dto(por_regimen.get("modelo")),
        baseline=_regimen_dto(por_regimen.get("baseline")),
        por_lote=por_lote,
    )
