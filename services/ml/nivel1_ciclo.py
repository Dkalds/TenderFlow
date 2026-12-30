"""El ciclo del modelo de nivel 1: examinar, entrenar, sombra, servir y vigilar (ADR-045).

``services/examen_nivel1.py`` pone las preguntas; aquí se les saca partido:

- :func:`montar_examen`: las respuestas del pliego y las humanas de la reserva, con el
  peso real de cada estrato.
- :func:`entrenar`: entrena con lo que no es de la reserva, pasa el gate de
  ``nivel1_eval`` y registra la versión **sin activar**.
- :func:`puntuar_sombra`: lo que dirían la candidata, la activa y la anterior.
- :func:`motivo_para_no_activar` y :func:`comparar`: lo que consulta
  ``scheduler.jobs.ml_vigilancia``, que es quien activa y retira.
- :func:`sincronizar_ml_proba`: ``licitaciones.ml_proba`` es siempre de la activa.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from db.model_registry import (
    VersionModelo,
    get_active,
    historial,
    list_versions,
    register_version,
)
from db.repositories import examen_nivel1 as repo
from db.repositories import ml_dataset
from db.repositories.ml_dataset import ComparacionServida
from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
from observability.logging import get_logger
from services.examen_nivel1 import consenso, parejas_aptas
from services.ml import vigilancia
from services.ml.acuerdo_llm import AcuerdoLlm, RespuestaLlm, medir_acuerdo
from services.ml.golden_ti import EjemploGoldenTi
from services.ml.model_artifacts import (
    ModelArtifactError,
    estado_publicado,
    rename_to_content_address,
    resolve_version_artifact,
)
from services.ml.nivel1 import (
    DatosInsuficientes,
    FilaNivel1,
    ModeloNivel1,
    ResumenDataset,
    comparar_candidatos,
    dataset_entrenamiento,
    fila_desde_golden,
    partir_para_calibrar,
)
from services.ml.nivel1_eval import (
    BASELINE_CPV,
    BASELINE_KEYWORDS,
    MIN_HOLDOUT,
    MIN_SUBPOBLACION_POR_CLASE,
    Bandas,
    evaluar_nivel1,
    scores_baseline,
)
from services.ml.senal_clasificador import MODEL_NAME
from shared.model_integrity import ArtefactoIncompatible

log = get_logger(__name__)

DIAS_DE_SOMBRA: Final = 7
#: Entre dos entrenamientos: el examen crece cada noche y uno que suspendió ayer puede
#: aprobar la semana que viene. Con una versión sirviendo no hay prisa.
DIAS_ENTRE_ENTRENAMIENTOS: Final = 7
_DIAS_CON_ACTIVA: Final = 30
#: Y cuánto tiene que haber crecido el holdout: de 60 a 600 casos caben once intentos.
CRECIMIENTO_DEL_EXAMEN: Final = 1.25
#: B y A+B necesitan torch, que ni el runner ni la ingesta llevan.
CANDIDATO: Final = "A"
#: Con cuántos expedientes, los más recientes, se vigila a la versión servida.
_RECIENTES: Final = 300
#: Parte de ``ml_proba`` que puede no cuadrar con la activa: títulos corregidos.
_DESFASE_NORMAL: Final = 0.05
_RUTA: Final = Path(__file__).parents[2] / "data" / "models" / f"{MODEL_NAME}.pkl"


# ── El examen ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Examen:
    tune: list[FilaNivel1]
    holdout: list[FilaNivel1]
    golden: list[EjemploGoldenTi]
    #: Qué entró y qué no: sin consenso, contradichos por una persona, repetidos.
    cuentas: dict[str, int]

    def falta(self) -> str | None:
        """Qué le falta al holdout para que el gate pueda decidir."""
        zona = [f for f in self.holdout if f.cpv_ti and not f.tiene_keyword]
        si = sum(f.es_ti for f in zona)
        n = len(self.holdout)
        if n >= MIN_HOLDOUT and min(si, len(zona) - si) >= MIN_SUBPOBLACION_POR_CLASE:
            return None
        return (
            f"el holdout tiene {n} ejemplos de {MIN_HOLDOUT} y, en la zona difícil, {si} "
            f"«sí» y {len(zona) - si} «no» de {MIN_SUBPOBLACION_POR_CLASE}"
        )


def _ponderar(
    filas: Sequence[tuple[str, FilaNivel1]], poblacion: dict[str, int]
) -> list[FilaNivel1]:
    """Cada ejemplo pesa lo que representa su estrato en la población, con media 1."""
    n = Counter(estrato for estrato, _ in filas)
    total = sum(poblacion.get(e, 0) for e in n) or 1
    return [
        replace(f, peso=len(filas) * max(poblacion.get(e, 0), 1) / (total * n[e])) for e, f in filas
    ]


def montar_examen() -> Examen:
    """Lo que hay hoy en la reserva con respuesta."""
    cuentas = Counter[str]()
    mitades: dict[bool, list[tuple[str, FilaNivel1]]] = {True: [], False: []}
    golden: list[EjemploGoldenTi] = []
    vistos: set[str] = set()
    for e in repo.ejemplos(parejas_aptas(repo.controles())):
        pliego = consenso(e["lectura_a"], e["lectura_b"])
        humano = e["humano"]
        if pliego is None and humano is None:
            cuentas["sin_consenso"] += 1
            continue
        if pliego is not None and humano is not None:
            cuentas["humanas_que_coinciden"] += pliego is humano
            if pliego is not humano:
                cuentas["humanas_que_contradicen"] += 1
                continue
        ejemplo = EjemploGoldenTi(
            id_externo=e["id_externo"],
            fuente=e["fuente"],
            fecha=e["fecha_publicacion"] or "",
            titulo=e["titulo"] or "",
            descripcion=e["descripcion"] or "",
            cpv=e["cpv"],
            es_ti=bool(humano if pliego is None else pliego),
            familias=(),
            fabricantes=(),
            etiquetado_por="humano" if pliego is None else "pliego",
            etiquetado_at="",
            split="tune" if e["tune"] else "holdout",
        )
        fila = fila_desde_golden(ejemplo, tiene_keyword=bool((e["tecnologia"] or "").strip()))
        if fila.grupo in vistos:
            cuentas["repetidos"] += 1
            continue
        vistos.add(fila.grupo)
        cuentas["del_pliego" if pliego is not None else "solo_humanas"] += 1
        golden.append(ejemplo)
        if pliego is not None:
            fila = replace(fila, origen="pliego")
        mitades[e["tune"]].append((e["estrato"], fila))
    poblacion = repo.poblacion_por_estrato()
    return Examen(
        tune=_ponderar(mitades[True], poblacion),
        holdout=_ponderar(mitades[False], poblacion),
        golden=golden,
        cuentas=dict(cuentas),
    )


# ── Entrenar ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Entrenamiento:
    detalle: str
    version: int | None = None
    #: Lo que hay que publicar en la Release; vacío si no pasó el gate.
    artefactos: tuple[Path, ...] = ()
    #: Lo que impide entrenar aunque toque. Si se repite noche tras noche hay que mirarlo.
    bloqueos: tuple[str, ...] = ()


def _dias_desde(momento: datetime, ahora: datetime) -> int:
    return (ahora.date() - momento.astimezone(UTC).date()).days


class _SinComprobar(Exception):
    """Hoy no se puede saber si la versión se puede servir."""


def _no_servible(version: VersionModelo) -> str | None:
    """Por qué ``version`` no podría servir aunque acertara, o ``None``."""
    estado = estado_publicado(version)
    if estado is None:
        raise _SinComprobar("no se pudo leer la Release de los modelos")
    if estado != "ok":
        return f"su artefacto está «{estado}» en la Release"
    try:
        modelo = cargar(version)
    except (ArtefactoIncompatible, ModelArtifactError) as exc:
        return f"no se puede cargar: {exc}"
    if modelo is None:
        raise _SinComprobar("su artefacto está publicado y no se pudo bajar")
    return None


def atasco(versiones: Sequence[VersionModelo]) -> str | None:
    """Por qué no va a servir la última entrenada, si pasó el gate y no es por acertar poco.

    Entrenada otra después deja de ser un atasco: el ciclo siguió.
    """
    nueva = vigilancia.candidata(versiones)
    if nueva is None or nueva["version"] != versiones[0]["version"]:
        return None
    try:
        motivo = _no_servible(nueva)
    except _SinComprobar as exc:
        motivo = str(exc)
    return f"la v{nueva['version']} pasó el gate y {motivo}" if motivo else None


def _se_puede_servir(version: VersionModelo) -> bool:
    try:
        return _no_servible(version) is None
    except _SinComprobar:
        # Mañana se vuelve a mirar: entrenar otra relevaría a una que quizá vale.
        return True


def _aun_no_toca(versiones: Sequence[VersionModelo], ahora: datetime) -> str | None:
    if not versiones:
        return None
    nueva = vigilancia.candidata(versiones)
    # Una que no se va a poder servir no se espera: se entrena otra cuando toque.
    if nueva is not None and _se_puede_servir(nueva):
        desde = repo.sombra_desde(nueva["version"])
        if desde is not None and _dias_desde(desde, ahora) < DIAS_DE_SOMBRA:
            return f"la v{nueva['version']} está en sombra"
        activa = next((v for v in versiones if v["is_active"]), None)
        # Entrenar otra ahora la relevaría antes de llegar a servir.
        if motivo_para_no_activar(nueva, activa, ahora=ahora) is None:
            return f"la v{nueva['version']} ya puede activarse"
    espera = (
        _DIAS_CON_ACTIVA if any(v["is_active"] for v in versiones) else DIAS_ENTRE_ENTRENAMIENTOS
    )
    entrenada = datetime.fromisoformat(str(versiones[0]["trained_at"]))
    if entrenada.tzinfo is None:
        entrenada = entrenada.replace(tzinfo=UTC)
    dias = _dias_desde(entrenada, ahora)
    return f"se entrenó hace {dias} días, toca a los {espera}" if dias < espera else None


def _sin_casos_nuevos(versiones: Sequence[VersionModelo], holdout: int) -> str | None:
    """Repetir el mismo examen cada semana acaba aprobando por azar."""
    if not versiones:
        return None
    nueva = vigilancia.candidata(versiones)
    if nueva and nueva["version"] == versiones[0]["version"] and not _se_puede_servir(nueva):
        return None  # la última ya aprobó: lo que falta es una que se pueda servir
    antes = (versiones[0]["metrics"].get("examen") or {}).get("holdout") or 0
    minimo = math.ceil(antes * CRECIMIENTO_DEL_EXAMEN)
    if holdout >= minimo:
        return None
    return (
        f"el holdout tiene {holdout} ejemplos y la v{versiones[0]['version']} se examinó con "
        f"{antes}: hacen falta {minimo}"
    )


def _material(examen: Examen) -> tuple[AcuerdoLlm, list[FilaNivel1], ResumenDataset]:
    """Con qué se entrenaría hoy. Las etiquetas diarias, solo si aciertan en el examen."""
    ids_tune = {f.id_externo for f in examen.tune}
    vigentes = TecnologiaPliegoRepository().respuestas_llm_vigentes(sorted(ids_tune))
    # Sin familias: el pliego solo dice si es informática, y con ellas vacías a un lado
    # la regla suspendería siempre.
    acuerdo = medir_acuerdo(
        [e for e in examen.golden if e.id_externo in ids_tune],
        {i: RespuestaLlm(es_ti=r["es_ti"], familias=frozenset()) for i, r in vigentes.items()},
    )
    filas, dataset = dataset_entrenamiento(
        ml_dataset.filas_etiquetadas_nivel1(), examen.golden, usar_llm=acuerdo.apto
    )
    return acuerdo, filas, dataset


def _faltas(examen: Examen, acuerdo: AcuerdoLlm, filas: list[FilaNivel1]) -> dict[str, str]:
    faltas: dict[str, str] = {}
    if motivo := examen.falta():
        # Puede tardar meses en juntar los casos: solo está parado si dejan de llegar.
        faltas[f"examen con {len(examen.golden)} casos"] = motivo
    try:
        partir_para_calibrar(filas)
    except DatosInsuficientes as exc:
        diarias = "; ".join(acuerdo.motivos) or "aptas"
        faltas["etiquetas"] = (
            f"no hay etiquetas para entrenar ({exc}); las diarias, comparadas con el examen en "
            f"{acuerdo.n_comparables} de {len(examen.tune)} casos: {diarias}"
        )
    return faltas


def que_falta(examen: Examen) -> dict[str, str]:
    """Por qué no se puede entrenar todavía: del examen o de las etiquetas. Vacío si se puede."""
    acuerdo, filas, _ = _material(examen)
    return _faltas(examen, acuerdo, filas)


def entrenar(*, ahora: datetime | None = None) -> Entrenamiento:
    """Entrena si toca y el examen da para juzgar. Registra; no activa ni publica."""
    versiones = list_versions(MODEL_NAME, limit=200)
    if motivo := _aun_no_toca(versiones, ahora or datetime.now(UTC)):
        return Entrenamiento(motivo)
    examen = montar_examen()
    acuerdo, filas, dataset = _material(examen)
    if faltas := _faltas(examen, acuerdo, filas):
        return Entrenamiento("; ".join(faltas.values()), bloqueos=tuple(faltas))
    if motivo := _sin_casos_nuevos(versiones, len(examen.holdout)):
        # Con una versión sirviendo, esperar meses a tener casos es lo normal.
        sirve = any(v["is_active"] for v in versiones)
        return Entrenamiento(motivo, bloqueos=() if sirve else ("casos_nuevos",))

    resultado = comparar_candidatos(filas, examen.tune, examen.holdout, candidatos=(CANDIDATO,))
    informe, modelo = resultado.informe, resultado.modelos.get(CANDIDATO)
    if modelo is None:
        return Entrenamiento(
            f"no se pudo entrenar: {informe.sin_evaluar.get(CANDIDATO)}; etiquetado diario: "
            f"{'; '.join(acuerdo.motivos) or 'apto'}",
            bloqueos=("etiquetas",),
        )

    razon = "; ".join(informe.motivos) or f"pasa el gate: {informe.eleccion}"
    ruta, sha256 = rename_to_content_address(modelo.save(_RUTA))
    version = register_version(
        name=MODEL_NAME,
        path=ruta.relative_to(_RUTA.parents[2]).as_posix(),
        sha256=sha256,
        n_samples=dataset.n_etiquetadas,
        n_feedbacks=dataset.n_humanas,
        notes=razon[:500],
        metrics={
            "promocionable": informe.apto,
            "promotion_reason": razon,
            # El que enseña `/ops`; con su intervalo está en `evaluacion`.
            "pr_auc": round(informe.ap[CANDIDATO].valor, 4),
            "evaluacion": informe.as_dict(),
            "dataset": dataset.as_dict(),
            "examen": {
                **examen.cuentas,
                "tune": len(examen.tune),
                "holdout": len(examen.holdout),
                # Lo que no tiene pliego no se ha medido, y se dice por fuente.
                "cobertura": repo.cobertura(),
            },
            "etiquetado_diario": {
                "apto": acuerdo.apto,
                "acuerdo": acuerdo.acuerdo_es_ti,
                "motivos": list(acuerdo.motivos),
            },
        },
    )
    log.info("nivel1_registrado", version=version, apto=informe.apto, motivo=razon)
    return Entrenamiento(
        f"v{version}: {razon}",
        version,
        (ruta, ruta.with_suffix(".sha256")) if informe.apto else (),
    )


# ── Sombra y servicio ───────────────────────────────────────────────────────


def cargar(version: VersionModelo) -> ModeloNivel1 | None:
    """El modelo de una versión, o ``None`` si no se encuentra su artefacto."""
    ruta = resolve_version_artifact(MODEL_NAME, version["version"])
    return None if ruta is None else ModeloNivel1.load(ruta, sha256=version["sha256"])


def puntuar_sombra() -> dict[int, str]:
    """Puntúa la reserva con las versiones que se comparan. Una que falle no para al resto."""
    versiones = list_versions(MODEL_NAME, limit=200)
    activa = next((v for v in versiones if v["is_active"]), None)
    nueva = vigilancia.candidata(versiones)
    comparables = {
        v["version"]: v
        for v in (activa, nueva, vigilancia.version_anterior(versiones))
        if v is not None
    }
    repo.purgar_sombra(sorted(comparables))
    hecho: dict[int, str] = {}
    for numero, version in comparables.items():
        if version is nueva and estado_publicado(version) != "ok":
            # Los siete días contarían para una que no se va a poder activar.
            hecho[numero] = "no consta publicada"
            continue
        try:
            filas = repo.sin_sombra(numero)
            modelo = cargar(version) if filas else None
            if modelo is not None:
                ids = [str(f["id_externo"]) for f in filas]
                repo.guardar_sombra(numero, list(zip(ids, modelo.puntuar(filas), strict=True)))
                hecho[numero] = f"{len(filas)} puntuados"
            else:
                hecho[numero] = "sin artefacto" if filas else "al día"
        except Exception as exc:
            log.warning("nivel1_sombra_failed", version=numero, error=str(exc), exc_info=True)
            hecho[numero] = f"error: {exc}"
    return hecho


def sincronizar_ml_proba() -> dict[str, int | str]:
    """Deja ``ml_proba`` con lo que dice la versión activa, o vacía si se retiró.

    Se puede repetir: lo que una pasada no acabe lo termina la siguiente. Mientras no se
    haya servido ninguna versión no toca lo que dejó el clasificador anterior, que el
    producto no enseña (``senal_clasificador``).
    """
    from services.ml.classifier_training import precompute_ml_proba

    activa = get_active(MODEL_NAME)
    if activa is not None:
        rehacer = repo.desfase_servido(activa["version"]) > _DESFASE_NORMAL
        hecho = precompute_ml_proba(force=rehacer)
        averia = {"averia": hecho["averia"]} if "averia" in hecho else {}
        return {"puntuadas": hecho["updated"], **averia}
    if not any(historial(v) for v in list_versions(MODEL_NAME, limit=200)):
        return {"vaciadas": 0}
    vaciadas = 0
    while n := ml_dataset.limpiar_ml_proba_fuera_de_poblacion(todas=True):
        vaciadas += n
    return {"vaciadas": vaciadas}


# ── Lo que consulta ml_vigilancia ───────────────────────────────────────────


def _comparacion(
    filas: Sequence[FilaNivel1],
    activa: dict[str, float],
    otra: dict[str, float],
    alternativa: int,
) -> ComparacionServida | None:
    """Brier ponderado de las dos sobre los expedientes que puntuaron ambas."""
    pares = [
        (f.peso, (activa[f.id_externo] - f.es_ti) ** 2, (otra[f.id_externo] - f.es_ti) ** 2)
        for f in filas
        if f.id_externo in activa and f.id_externo in otra
    ]
    if len(pares) < 2:
        return None
    total = sum(w for w, _, _ in pares)
    a, b = (sum(p[0] * p[i] for p in pares) / total for i in (1, 2))
    varianza = sum((w * (x - y - (a - b))) ** 2 for w, x, y in pares)
    return ComparacionServida(
        alternativa=alternativa,
        n=len(pares),
        perdida_activa=a,
        perdida_alternativa=b,
        error_estandar=math.sqrt(varianza) / total,
    )


def _recientes(examen: Examen) -> list[FilaNivel1]:
    """Los expedientes publicados más tarde: es donde se ve que un modelo dejó de acertar."""
    filas = sorted(examen.tune + examen.holdout, key=lambda f: (f.fecha, f.id_externo))
    return filas[-_RECIENTES:]


def _frente_a_las_reglas(
    filas: Sequence[FilaNivel1], puntuado: dict[str, float]
) -> ComparacionServida | None:
    """Frente a la que mejor lo haga de las dos reglas del gate, en estos expedientes.

    Una regla dice sí o no, y el Brier castiga más un «no» rotundo equivocado que un 0,5
    en todo: comparada tal cual, un modelo que no dice nada le ganaría. Así que a cada
    lado de la regla se le da la parte de «sí» que tiene.
    """
    filas = [f for f in filas if f.id_externo in puntuado]
    comparaciones = []
    for baseline in (BASELINE_KEYWORDS, BASELINE_CPV):
        lados = scores_baseline([f.caso for f in filas], baseline)
        peso, si = defaultdict[float, float](float), defaultdict[float, float](float)
        for f, lado in zip(filas, lados, strict=True):
            peso[lado] += f.peso
            si[lado] += f.peso * f.es_ti
        regla = {f.id_externo: si[s] / peso[s] for f, s in zip(filas, lados, strict=True)}
        comparaciones.append(_comparacion(filas, puntuado, regla, vigilancia.BASELINE))
    return min(
        (c for c in comparaciones if c is not None),
        key=lambda c: c["perdida_alternativa"],
        default=None,
    )


def comparar(version: int) -> list[ComparacionServida]:
    """La versión servida frente a la anterior y a la mejor de las reglas del gate.

    Ninguno de los expedientes entrenó a ninguna de las dos.
    """
    filas = _recientes(montar_examen())
    servida = repo.sombra(version)
    comparaciones = [_frente_a_las_reglas(filas, servida)]
    anterior = vigilancia.version_anterior(list_versions(MODEL_NAME, limit=200))
    if anterior is not None:
        otra = repo.sombra(anterior["version"])
        comparaciones.append(_comparacion(filas, servida, otra, anterior["version"]))
    return [c for c in comparaciones if c is not None]


def medir() -> dict[str, object]:
    """Deja escrito cómo le va a la versión servida; ``ml_vigilancia`` decide con ello."""
    activa = get_active(MODEL_NAME)
    if activa is None:
        return {"status": "sin_modelo_activo"}
    return vigilancia.guardar_medida(MODEL_NAME, activa["version"], comparar(activa["version"]))


def motivo_para_no_activar(
    nueva: VersionModelo, activa: VersionModelo | None, *, ahora: datetime | None = None
) -> str | None:
    """``None`` si ``nueva`` puede servir ya; si no, por qué no.

    Cumplida la semana en sombra vuelve a pasar el gate con el examen de hoy, que ha
    crecido desde que se entrenó, y tiene que mejorar a la que se sirve. Tampoco puede
    perder ya con las reglas como para que la vigilancia la retirara la noche siguiente.
    """
    desde = repo.sombra_desde(nueva["version"])
    if desde is None:
        return "aún no ha puntuado en sombra"
    dias = _dias_desde(desde, ahora or datetime.now(UTC))
    if dias < DIAS_DE_SOMBRA:
        return f"lleva {dias} de {DIAS_DE_SOMBRA} días en sombra"
    puntuado = repo.sombra(nueva["version"])
    examen = montar_examen()
    holdout = [f for f in examen.holdout if f.id_externo in puntuado]
    bandas = nueva["metrics"]["evaluacion"]["bandas"][CANDIDATO]
    informe = evaluar_nivel1(
        [f.caso for f in holdout],
        {CANDIDATO: [puntuado[f.id_externo] for f in holdout]},
        {CANDIDATO: Bandas(**bandas)},
    )
    if not informe.apto:
        return f"tras la sombra ya no pasa el gate: {'; '.join(informe.motivos)}"
    reglas = _frente_a_las_reglas(_recientes(examen), puntuado)
    if reglas and vigilancia.mejores_alternativas([reglas], {vigilancia.BASELINE}):
        return "en los expedientes recientes acierta menos que una regla fija"
    if activa is not None:
        c = _comparacion(holdout, puntuado, repo.sombra(activa["version"]), activa["version"])
        if c is None or c["perdida_activa"] >= c["perdida_alternativa"]:
            return f"no mejora a la v{activa['version']}, que es la que se sirve"
    return None
