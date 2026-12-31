"""El Radar con un perfil sin guardar: qué es para ti, qué cambia y qué conviene afinar."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta
from functools import lru_cache

import numpy as np
import numpy.typing as npt

from observability.logging import get_logger
from services.analytics._scoring_models import _oportunidades
from services.analytics.para_ti import (
    Encaje,
    Matriz,
    clasificar,
    con_terminos,
    orden_para_ti,
    textos,
)
from services.analytics.scoring import DosPerfiles, ScoringProfile, comparar_perfiles
from services.classification import cpv_nombre
from services.perfil.modelos import (
    BandasParaTi,
    ComunidadParaTi,
    CpvDelPerfil,
    Hallazgo,
    ImporteDeOrgano,
    PalabraConCuenta,
    PalabraDelPerfil,
    PrimeraParaTi,
    PuntoDelPerfil,
    ScoringPreview,
    ScoringPreviewItem,
    Sugerencias,
)
from services.perfil.vocabulario import VOCABULARIO, paso_por_encima
from shared.cache import get_cache
from shared.dates import hoy_peninsular

log = get_logger(__name__)

Filas = npt.NDArray[np.intp]

#: Una palabra «trae de todo» si la llevan más de estas abiertas y más de esta parte de
#: lo que es para ti entra solo por ella.
_AMPLIA_ABIERTAS = 100
_AMPLIA_PARTE = 0.3
#: Una palabra que llevan pocas abiertas: perder una por el importe importa más.
_CONCRETA_ABIERTAS = 20
_MAX_HALLAZGOS = 3
_MAX_SUGERENCIAS = 4
_FICHAS_ABIERTAS = 200
_UN_DIA = 86_400.0


def previsualizar(
    perfil: ScoringProfile, *, user_id: int, organization_id: int, limit: int = 10
) -> ScoringPreview:
    """Cómo quedaría el Radar con ``perfil``, frente al guardado, sin guardarlo."""
    pasadas = comparar_perfiles(perfil, user_id=user_id, organization_id=organization_id)
    if pasadas is None:
        return ScoringPreview()
    df = pasadas.df
    encaje, antes = clasificar(df, perfil), clasificar(df, pasadas.guardado)
    importes = df["importe"].tolist()
    mias = orden_para_ti(pasadas.prueba.score, importes, np.flatnonzero(encaje.para_ti))

    preview = _ranking(pasadas, encaje, antes, limit)
    preview.para_ti = int(mias.size)
    preview.bandas = _bandas(pasadas, mias)
    preview.primeras = _primeras(pasadas, antes, mias[:limit])
    preview.puntos = [
        PuntoDelPerfil(id_externo=i, importe=imp if imp > 0 else None, score=int(s), encaje=e)
        for i, imp, s, e in zip(
            pasadas.prueba.ids, importes, pasadas.prueba.score, encaje.estados, strict=True
        )
    ]
    con_alerta = _palabras_con_alerta(user_id, organization_id)
    preview.palabras = [
        PalabraDelPerfil(
            termino=palabra,
            abiertas=int(encaje.con_palabra[:, k].sum()),
            solo=_solo_por(encaje, k),
            con_alerta=palabra.casefold() in con_alerta,
        )
        for k, palabra in enumerate(encaje.palabras)
    ]
    preview.cpvs = [
        CpvDelPerfil(codigo=c, nombre=cpv_nombre(c), abiertas=int(encaje.con_cpv[:, k].sum()))
        for k, c in enumerate(encaje.cpvs)
    ]
    preview.excluidas = [
        PalabraConCuenta(termino=p, licitaciones=int(encaje.con_excluida[:, k].sum()))
        for k, p in enumerate(encaje.excluidas)
    ]
    comunidades = Counter(
        str(c).strip() if isinstance(c, str) else "" for c in df["ccaa"].iloc[mias].tolist()
    )
    preview.sin_comunidad = comunidades.pop("", 0)
    preview.comunidades = [ComunidadParaTi(ccaa=c, para_ti=n) for c, n in comunidades.most_common()]
    preview.chequeo = _chequeo(pasadas, encaje, preview.palabras, preview.para_ti)
    preview.sugerencias = _sugerencias(pasadas, encaje, user_id)
    log.info(
        "perfil_vista_previa_done",
        total=preview.total_scored,
        para_ti=preview.para_ti,
        organization_id=organization_id,
    )
    return preview


def _ranking(pasadas: DosPerfiles, encaje: Encaje, antes: Encaje, limit: int) -> ScoringPreview:
    """Las primeras del Radar con la prueba y las que hoy lo son y dejarían de serlo."""

    def orden(score: npt.NDArray[np.int64], excluida: npt.NDArray[np.bool_]) -> Filas:
        # Mismo desempate que `get_scoring`: orden estable por score. Lo que lleva una
        # palabra apartada no sale en el Radar: va detrás de todo.
        return np.lexsort((-score, excluida))

    orden_actual = orden(pasadas.actual.score, antes.con_excluida.any(axis=1))
    orden_prueba = orden(pasadas.prueba.score, encaje.con_excluida.any(axis=1))
    # El argsort de una permutación es su inversa: el puesto de cada fila.
    puesto_actual = np.argsort(orden_actual) + 1
    puesto_prueba = np.argsort(orden_prueba) + 1
    primeras = orden_prueba[: min(limit, int((~encaje.con_excluida.any(axis=1)).sum()))]
    dentro = set(primeras.tolist())
    salen = np.array([i for i in orden_actual[:limit].tolist() if i not in dentro], dtype=np.intp)

    def filas(seleccion: Filas) -> list[ScoringPreviewItem]:
        return [
            ScoringPreviewItem.model_validate(
                {
                    **oportunidad.model_dump(include=set(ScoringPreviewItem.model_fields)),
                    "posicion": int(puesto_prueba[i]),
                    "score_actual": int(pasadas.actual.score[i]),
                    "posicion_actual": int(puesto_actual[i]),
                }
            )
            for oportunidad, i in zip(
                _oportunidades(pasadas.df, pasadas.prueba, seleccion),
                seleccion.tolist(),
                strict=True,
            )
        ]

    return ScoringPreview(
        opportunities=filas(primeras),
        salen=filas(salen),
        total_scored=len(pasadas.df),
        afinidad_origen=pasadas.afinidad_origen,
    )


def _bandas(pasadas: DosPerfiles, mias: Filas) -> BandasParaTi:
    cuenta = Counter(pasadas.prueba.bandas[i].lower() for i in mias.tolist())
    return BandasParaTi.model_validate(dict(cuenta))


def _primeras(pasadas: DosPerfiles, antes: Encaje, seleccion: Filas) -> list[PrimeraParaTi]:
    de_antes = orden_para_ti(
        pasadas.actual.score, pasadas.df["importe"].tolist(), np.flatnonzero(antes.para_ti)
    )
    puestos = {fila: puesto for puesto, fila in enumerate(de_antes.tolist(), start=1)}
    return [
        PrimeraParaTi.model_validate(
            {
                **oportunidad.model_dump(include=set(PrimeraParaTi.model_fields)),
                "posicion_actual": puestos.get(i),
            }
        )
        for oportunidad, i in zip(
            _oportunidades(pasadas.df, pasadas.prueba, seleccion), seleccion.tolist(), strict=True
        )
    ]


def _solo_por(encaje: Encaje, palabra: int) -> int:
    """Cuántas de las que son para ti no lo serían sin esa palabra."""
    coincidencias = encaje.con_palabra.sum(axis=1) + encaje.con_cpv.sum(axis=1)
    return int((encaje.para_ti & encaje.con_palabra[:, palabra] & (coincidencias == 1)).sum())


def _chequeo(
    pasadas: DosPerfiles, encaje: Encaje, palabras: list[PalabraDelPerfil], para_ti: int
) -> list[Hallazgo]:
    """Hasta tres cosas que afinar: lo que sobra, lo que se pierde y lo que no trae nada."""
    hallazgos = [
        Hallazgo(codigo="palabra_amplia", termino=p.termino, cuenta=p.solo)
        for p in palabras
        if p.abiertas > _AMPLIA_ABIERTAS and p.solo > para_ti * _AMPLIA_PARTE
    ]
    if (corto := _importe_max_corto(pasadas, encaje, palabras)) is not None:
        hallazgos.append(corto)
    for p in palabras:
        if len(hallazgos) >= _MAX_HALLAZGOS:
            break
        if p.abiertas or p.con_alerta or (cuenta := _salieron_en_un_anio(p.termino)) is None:
            continue
        hallazgos.append(Hallazgo(codigo="palabra_sin_abiertas", termino=p.termino, cuenta=cuenta))
    return hallazgos[:_MAX_HALLAZGOS]


def _importe_max_corto(
    pasadas: DosPerfiles, encaje: Encaje, palabras: list[PalabraDelPerfil]
) -> Hallazgo | None:
    concretas = [k for k, p in enumerate(palabras) if 0 < p.abiertas <= _CONCRETA_ABIERTAS]
    if not concretas:
        return None
    lleva = encaje.con_palabra[:, concretas].any(axis=1)
    fuera = [i for i, e in enumerate(encaje.estados) if e == "importe_max" and lleva[i]]
    if not fuera:
        return None
    importes, organos = pasadas.df["importe"].tolist(), pasadas.df["organo_contratacion"].tolist()
    fuera.sort(key=lambda i: importes[i], reverse=True)
    mayor = fuera[0]
    return Hallazgo(
        codigo="importe_max_corto",
        termino=next(encaje.palabras[k] for k in concretas if encaje.con_palabra[mayor, k]),
        cuenta=len(fuera),
        subir_a=paso_por_encima(importes[mayor]),
        ejemplos=[
            ImporteDeOrgano(
                organo_contratacion=organos[i] if isinstance(organos[i], str) else None,
                importe=importes[i],
            )
            for i in fuera[:2]
        ],
    )


def _salieron_en_un_anio(termino: str) -> int | None:
    """Cuántas casaron en doce meses con la alerta que crearía «Avisarme».

    Se guarda un día por palabra: recorre un año de anuncios y no cambia entre ajuste y
    ajuste del perfil. ``None`` si no se pudo contar: la vista previa sale sin ese dato.
    """
    from db.repositories.watchlist_rules import contar_matches
    from services.watchlist_rules import WatchlistRule, clausulas_publicadas_desde

    cache = get_cache("perfil")
    clave = f"un_anio:{termino.casefold()}"
    if isinstance(guardado := cache.get(clave), int):
        return guardado
    desde = hoy_peninsular() - timedelta(days=365)
    try:
        cuenta = contar_matches(clausulas_publicadas_desde(WatchlistRule(keyword=termino), desde))
    except Exception:
        log.warning("perfil_un_anio_failed", exc_info=True)
        return None
    cache.set(clave, cuenta, ttl=_UN_DIA)
    return cuenta


def _palabras_con_alerta(user_id: int, organization_id: int) -> set[str]:
    from services.watchlist_rules import list_rules

    return {
        regla.keyword.strip().casefold()
        for regla in list_rules(user_id, organization_id)
        if regla.active and regla.keyword
    }


@lru_cache(maxsize=4)
def _vocabulario_en(de_cada_una: tuple[str, ...]) -> Matriz:
    """Qué términos del catálogo lleva cada abierta. Es casi todo lo que cuesta la vista
    previa, y entre un ajuste del perfil y el siguiente no cambia."""
    return con_terminos(de_cada_una, VOCABULARIO)


def _sugerencias(pasadas: DosPerfiles, encaje: Encaje, user_id: int) -> Sugerencias:
    """Palabras que añadir, de lo que la persona abre, y que apartar, de lo que ahora le sale."""
    from db.notifications import titulos_de_fichas_vistas

    puestas = {p.casefold() for p in (*encaje.palabras, *encaje.excluidas)}
    elegibles = [k for k, t in enumerate(VOCABULARIO) if t.casefold() not in puestas]
    libres = [VOCABULARIO[k] for k in elegibles]
    en_abiertas = _vocabulario_en(tuple(textos(pasadas.df)))[:, elegibles]
    vistas = con_terminos(titulos_de_fichas_vistas(user_id, limite=_FICHAS_ABIERTAS), libres)
    mias = en_abiertas[encaje.para_ti]
    abiertas = en_abiertas.sum(axis=0)

    def las_mas(
        cuentas: npt.NDArray[np.int_], ensena: npt.NDArray[np.int_]
    ) -> list[PalabraConCuenta]:
        orden = [k for k in np.argsort(-cuentas, kind="stable").tolist() if cuentas[k] > 0]
        return [
            PalabraConCuenta(termino=libres[k], licitaciones=int(ensena[k]))
            for k in orden
            if ensena[k] > 0
        ][:_MAX_SUGERENCIAS]

    por_visitas, por_mias = vistas.sum(axis=0), mias.sum(axis=0)
    return Sugerencias(anadir=las_mas(por_visitas, abiertas), apartar=las_mas(por_mias, por_mias))
