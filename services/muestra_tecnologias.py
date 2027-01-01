"""La muestra semanal de etiquetas de tecnología, leída por dos modelos (ADR-045).

Cada semana se eligen al azar :data:`CASOS` contratos con pliego técnico leído, uno por
órgano, y los dos lectores de ``services/examen_nivel1.py`` dicen, sin ver el anuncio ni
las etiquetas, cuáles de esas tecnologías se contratan de verdad. Vale lo que dicen los
dos; si una persona ya revisó el contrato, vale lo suyo.

Un órgano entra una vez cada :data:`SEMANAS` semanas, que es lo que dura la ventana: así
cada voto es de un órgano distinto y la cota no se infla con una plantilla repetida.

Con «¿qué se contrata?» los lectores pasan su propio control: tecnologías que el título y
el pliego nombran, donde deben decir que sí, y otras que no salen en ningún sitio, donde
deben decir que no. Hasta que lo aprueban, lo que leen no decide nada, y si lo suspenden
otra pareja lee la semana. Las que nombran salen poco al azar (3 en los primeros 83
contratos): lo que falte se busca en los órganos de la semana a los que la muestra no llegó.

No cabe el pliego entero. Van delante las menciones de las palabras que se juzgan, y de lo
que el pliego nombra y no se llega a enseñar no se pregunta ni cuenta nada.

Solo se guardan recuentos (``registros_mantenimiento``), nunca qué contrato se leyó.
"""

from __future__ import annotations

import random
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any, Final

from config import settings
from config.keywords import (
    TECH_DEFINICIONES,
    TECH_LABEL_TIPO,
    es_ambigua,
    etiquetas_con_senal_firme,
    keywords_presentes,
    patron_de_keyword,
    patron_de_keywords,
)
from db import registros_mantenimiento as registros
from db.repositories import medicion_etiquetas as repo
from db.repositories.documentos import PaginaConCita
from db.repositories.licitaciones import LicitacionRepository
from services import examen_nivel1 as examen
from services import lectura_pliego
from services.direccion import intervalo_wilson
from services.examen_nivel1 import Control, Corte
from services.sap_sin_mencion import legible
from services.tech_signal import score_documents
from services.tecnologias_diccionario import apagados, con_apagados

#: Fuentes de una etiqueta, en el orden en que se enseñan.
FUENTE_TITULO: Final = "titulo"
FUENTE_ML: Final = "ml"
FUENTE_PLIEGO: Final = "pliego"
#: Métodos de pliego que el bloque del detalle enseña con campo propio.
METODOS_PLIEGO: Final = ("keywords", "llm")

CASOS: Final = 100
#: Con menos leídos, la semana no cuenta como hecha: hay unos 185 órganos por semana.
MIN_CASOS: Final = 50
#: Un trimestre: con menos, casi ninguna palabra junta los órganos que hacen falta.
SEMANAS: Final = 13
#: Contratos que se miran de un órgano hasta dar con uno que tenga algo que preguntar.
_POR_ORGANO: Final = 3
_FABRICANTES: Final = sorted(t for t, tipo in TECH_LABEL_TIPO.items() if tipo == "fabricante")

#: ``{"SAP|sap": [aciertos, casos]}``
Votos = dict[str, list[int]]


def _csv(valor: object) -> set[str]:
    return {t.strip() for t in str(valor or "").split(",") if t.strip()}


# Any: fila cruda de la BD, con los JSON de cada fuente ya cargados.
def fuentes_por_etiqueta(fila: Mapping[str, Any], *, min_pliego: float) -> dict[str, list[str]]:
    """``{etiqueta: [fuentes]}`` de lo que hoy se enseña en el detalle."""
    out: dict[str, set[str]] = {tec: {FUENTE_TITULO} for tec in _csv(fila.get("tecnologia"))}
    for s in fila.get("ml_scores") or []:
        prob = float(s.get("probabilidad") or 0.0)
        if prob >= float(s.get("threshold_aplicado") or 0.0):
            out.setdefault(str(s["tecnologia"]), set()).add(FUENTE_ML)
    for p in fila.get("pliego") or []:
        if p.get("method") in METODOS_PLIEGO and float(p.get("score") or 0.0) >= min_pliego:
            out.setdefault(str(p["tecnologia"]), set()).add(FUENTE_PLIEGO)
    return {tec: sorted(f) for tec, f in sorted(out.items())}


@dataclass(frozen=True)
class Caso:
    """Lo que se pregunta de un contrato, y a quién le cuenta cada respuesta."""

    #: Las etiquetas que hoy lleva, con sus fuentes.
    fuentes: dict[str, list[str]]
    #: ``{(donde, tecnologia): palabras}`` que la sostienen, o la sostendrían encendidas.
    terminos: dict[tuple[str, str], list[str]]
    #: Tecnologías cuya respuesta se sabe: ``nombrada`` (sí) y ``ajena`` (no).
    control: dict[str, str]

    @property
    def preguntas(self) -> list[str]:
        etiquetas = {*self.fuentes, *(tec for _, tec in self.terminos)}
        return sorted((etiquetas | set(self.control.values())) & set(TECH_DEFINICIONES))


class Vocabulario:
    """El diccionario entero, con las palabras apagadas: también a esas se las mide."""

    def __init__(self) -> None:
        self.palabras = con_apagados()
        self.patrones = {tec: patron_de_keywords(kws) for tec, kws in self.palabras.items()}
        self.apagados = apagados()

    def caso(self, fila: Mapping[str, Any], paginas: list[PaginaConCita]) -> Caso | None:
        """Qué preguntar de este contrato, o ``None`` si no hay nada que medir."""
        minimo = float(settings.PLIEGO_TECH_MIN_SCORE)
        fuentes = fuentes_por_etiqueta(fila, min_pliego=minimo)
        titulo = str(fila.get("titulo") or "")
        en_titulo = {
            tec: keywords_presentes([titulo], kws)
            for tec, kws in self.palabras.items()
            if self.patrones[tec].search(titulo)
        }
        firmes = etiquetas_con_senal_firme(
            {tec: kws for tec, kws in en_titulo.items() if kws},
            cpv_ti=str(fila.get("cpv") or "").startswith(("48", "72")),
        )
        en_pliego = {
            tec: senal.matched_terms or []
            for tec, senal in score_documents(paginas, (self.patrones, self.palabras)).items()
            if senal.score >= minimo
        }
        terminos: dict[tuple[str, str], list[str]] = {}
        for donde, encontradas in ((FUENTE_TITULO, firmes), (FUENTE_PLIEGO, en_pliego)):
            for tec, kws in encontradas.items():
                # Una palabra encendida responde de las etiquetas que se ven; una apagada,
                # de las que pondría.
                visible = donde in fuentes.get(tec, ())
                if cuentan := [k for k in kws if visible or self._apagada(tec, k, donde)]:
                    terminos[donde, tec] = cuentan
        if not fuentes and not terminos:
            return None
        return Caso(fuentes, terminos, self._control(fila, paginas, en_titulo))

    def ensenar(self, caso: Caso, paginas: list[PaginaConCita]) -> tuple[str, Caso]:
        """El texto para los lectores y lo que con él se les puede preguntar."""
        patrones = {t: self.patrones[t] for t in caso.preguntas if t in self.patrones}
        del_pliego = {
            clave: palabras
            for clave, palabras in caso.terminos.items()
            if clave[0] == FUENTE_PLIEGO
        }
        juzgadas = sorted({k for palabras in del_pliego.values() for k in palabras})
        texto = lectura_pliego.texto_con_menciones(
            paginas, [*map(patron_de_keyword, juzgadas), *patrones.values()]
        )
        entero = unicodedata.normalize("NFC", "\n".join(p["texto"] for p in paginas))
        ocultas = {t for t, p in patrones.items() if p.search(entero) and not p.search(texto)}
        terminos = caso.terminos | {
            clave: [k for k in palabras if patron_de_keyword(k).search(texto)]
            for clave, palabras in del_pliego.items()
        }
        return texto, Caso(
            {t: f for t, f in caso.fuentes.items() if t not in ocultas},
            {(d, t): kws for (d, t), kws in terminos.items() if kws and t not in ocultas},
            {clase: t for clase, t in caso.control.items() if t not in ocultas},
        )

    def _apagada(self, tecnologia: str, palabra: str, donde: str) -> bool:
        estado = self.apagados.get((tecnologia, palabra.lower()))
        return estado == "todo" or (estado == "pliego" and donde == FUENTE_PLIEGO)

    def _control(
        self,
        fila: Mapping[str, Any],
        paginas: list[PaginaConCita],
        en_titulo: Mapping[str, list[str]],
    ) -> dict[str, str]:
        """Solo fabricantes: su nombre no se confunde con una palabra corriente."""
        pliego = "\n".join(p["texto"] for p in paginas)
        todo = "\n".join([str(fila.get("titulo")), str(fila.get("descripcion")), pliego])
        marcas = sorted(t for t in self.patrones if TECH_LABEL_TIPO.get(t) == "fabricante")
        nombradas = [
            t
            for t in marcas
            if self.patrones[t].search(pliego)
            and any(not es_ambigua(k) for k in en_titulo.get(t, ()))
        ]
        ajenas = [t for t in marcas if not self.patrones[t].search(todo)]
        azar = random.Random(str(fila["id_externo"]))  # noqa: S311 - muestreo, no cripto
        return {
            clase: azar.choice(opciones)
            for clase, opciones in (("nombrada", nombradas), ("ajena", ajenas))
            if opciones
        }


def _sumar(votos: Votos, clave: str, acierto: bool) -> None:
    aciertos, total = votos.get(clave, [0, 0])
    votos[clave] = [aciertos + acierto, total + 1]


def _juntar(destino: Votos, otros: Votos) -> None:
    for clave, cuenta in otros.items():
        previa = destino.get(clave, [0] * len(cuenta))
        destino[clave] = [a + b for a, b in zip(previa, cuenta, strict=True)]


@dataclass
class Recuento:
    """Lo leído por una pareja en una semana. Es lo que se guarda."""

    #: El último órgano visto, para seguir por ahí mañana.
    hasta: str = ""
    #: Lo mismo al buscar los casos de control que la muestra no trae.
    hasta_control: str = ""
    casos: int = 0
    sin_respuesta: int = 0
    #: Etiquetas en las que los lectores no coinciden o no se deciden.
    dudosas: int = 0
    etiquetas: Votos = field(default_factory=dict)
    fuentes: Votos = field(default_factory=dict)
    titulo: Votos = field(default_factory=dict)
    pliego: Votos = field(default_factory=dict)
    #: ``{clase: [leidos, con_consenso, aciertos]}``
    control: dict[str, list[int]] = field(default_factory=dict)

    def anotar(
        self, caso: Caso, dicho: Mapping[str, bool | None], humana: str | None = None
    ) -> None:
        """Suma las respuestas de un contrato. ``humana``: el CSV de quien lo revisó."""
        self.casos += 1
        for clase, tec in caso.control.items():
            self.anotar_control(clase, dicho.get(tec))
        verdad = dict(dicho) if humana is None else {t: t in _csv(humana) for t in caso.preguntas}
        for tec, fuentes in caso.fuentes.items():
            es = verdad.get(tec)
            if es is None:
                self.dudosas += 1
                continue
            _sumar(self.etiquetas, tec, es)
            for fuente in fuentes:
                _sumar(self.fuentes, fuente, es)
        for (donde, tec), palabras in caso.terminos.items():
            es = verdad.get(tec)
            if es is not None:
                votos = self.titulo if donde == FUENTE_TITULO else self.pliego
                for palabra in palabras:
                    _sumar(votos, f"{tec}|{palabra.lower()}", es)

    def anotar_control(self, clase: str, respuesta: bool | None) -> None:
        leidos, consenso, aciertos = self.control.get(clase, [0, 0, 0])
        self.control[clase] = [
            leidos + 1,
            consenso + (respuesta is not None),
            aciertos + (respuesta is (clase == "nombrada")),
        ]


@dataclass(frozen=True)
class Ventana:
    """Lo leído en las últimas :data:`SEMANAS` semanas por lectores que aprobaron."""

    #: Contratos leídos en cada semana, contando solo a los lectores que aprobaron.
    casos: dict[str, int]
    #: Por pareja, su control en esta pregunta.
    controles: dict[str, dict[str, Control]]
    total: Recuento

    @property
    def semanas_completas(self) -> list[str]:
        return sorted(semana for semana, casos in self.casos.items() if casos >= MIN_CASOS)

    @property
    def aptos(self) -> list[str]:
        return [p for p, c in self.controles.items() if examen.aprueba(c.values())]

    @property
    def suspensas(self) -> set[str]:
        """Las que ya leyeron todos los controles y no aprobaron."""
        return {
            p
            for p, c in self.controles.items()
            if p not in self.aptos
            and all(x.leidos >= examen.CONTROLES_POR_CLASE for x in c.values())
        }

    @property
    def acierto_lectores(self) -> tuple[float, float]:
        """Entre qué y qué está la parte de lo contratado que los lectores reconocen."""
        _, con_consenso, aciertos = self.total.control.get("nombrada", [0, 0, 0])
        return intervalo_wilson(aciertos, con_consenso)


def _lunes(hoy: date) -> date:
    return hoy - timedelta(days=hoy.weekday())


def ventana(hoy: date | None = None) -> Ventana:
    """Lo que hoy se puede afirmar de las etiquetas y de las palabras."""
    lunes = _lunes(hoy or datetime.now(UTC).date())
    filas = registros.todos(
        registros.MUESTRA_TECNOLOGIAS, desde=str(lunes - timedelta(weeks=SEMANAS - 1))
    )
    por_pareja: dict[str, dict[str, list[int]]] = {}
    for f in filas:
        _juntar(por_pareja.setdefault(f.periodo.split("|", 1)[1], {}), f.datos["control"])
    controles = {
        pareja: {clase: Control(*cuentas.get(clase, [0, 0, 0])) for clase in ("nombrada", "ajena")}
        for pareja, cuentas in por_pareja.items()
    }
    hecha = Ventana({}, controles, Recuento())
    for f in filas:
        semana, pareja = f.periodo.split("|", 1)
        hecha.casos.setdefault(semana, 0)
        if pareja in hecha.aptos:
            hecha.casos[semana] += f.datos["casos"]
            hecha.total.casos += f.datos["casos"]
            hecha.total.dudosas += f.datos["dudosas"]
            for cual in ("etiquetas", "fuentes", "titulo", "pliego", "control"):
                votos: Votos = getattr(hecha.total, cual)
                _juntar(votos, f.datos[cual])
    return hecha


@dataclass
class Pasada:
    """Qué se leyó esta noche."""

    semana: str
    lectores: str | None = None
    casos: int = 0
    #: Casos de la semana, con los de noches anteriores.
    llevamos: int = 0
    #: Contratos leídos solo para el control de los lectores.
    controles: int = 0
    completa: bool = False
    corte: str | None = None
    #: Las parejas que suspenden el control de esta pregunta: lo que leyeron no decide nada.
    suspenden: list[str] = field(default_factory=list)
    #: No queda otra pareja que probar.
    avisar: bool = False


def ampliar(*, seguir: Callable[[], bool], hoy: date | None = None) -> Pasada:
    """Lee lo que falte de la muestra de esta semana.

    Lo que leyó una pareja que suspende no cuenta: la siguiente lee la semana desde el
    principio.
    """
    lunes = _lunes(hoy or datetime.now(UTC).date())
    pasada = Pasada(str(lunes), suspenden=sorted(ventana(lunes).suspensas))
    filas = [
        f
        for f in registros.todos(registros.MUESTRA_TECNOLOGIAS, desde=pasada.semana)
        if f.periodo.split("|", 1)[1] not in pasada.suspenden
    ]
    pasada.llevamos = sum(f.datos["casos"] for f in filas)
    pasada.completa = any(f.ok for f in filas)
    if pasada.completa:
        return pasada
    try:
        lector = examen.pareja_controlada(seguir, examen.Pasada(), salvo=pasada.suspenden)
        pasada.lectores = lector.clave
        _leer_semana(lector, pasada, max((f.datos["hasta"] for f in filas), default=""), lunes)
    except Corte as exc:
        pasada.corte = str(exc)
        # Sin suspensas aquí, ya lo dijo el examen de «¿es TI?», que va delante.
        pasada.avisar = exc.avisar and bool(pasada.suspenden)
    return pasada


def _leer_semana(lector: examen.Lector, pasada: Pasada, hasta: str, lunes: date) -> None:
    periodo = f"{pasada.semana}|{lector.clave}"
    previo = registros.leer(registros.MUESTRA_TECNOLOGIAS, periodo)
    recuento = Recuento(**previo.datos) if previo else Recuento()
    vocabulario = Vocabulario()
    organos = partial(
        repo.expedientes_por_organo,
        semana=pasada.semana,
        tramo=lunes.toordinal() // 7 % SEMANAS,
        tramos=SEMANAS,
        por_organo=_POR_ORGANO,
    )
    # Si la pareja vuelve tras suspender otra, los de su control ya los leyó.
    for turno, ids in organos(despues_de=max(hasta, recuento.hasta_control)):
        if pasada.llevamos >= CASOS:
            break
        lector.comprobar()
        leido = _leer_organo(lector, vocabulario, recuento, ids)
        pasada.casos += leido
        pasada.llevamos += leido
        recuento.hasta = turno
        _guardar(periodo, recuento, ok=False)
    # Detrás del último órgano de la muestra: ninguno cuenta dos veces para una pareja.
    # shortcut: dos parejas aptas sí comparten órganos en `acierto_lectores`, repartirlos
    # si alguna vez conviven.
    desde = max(hasta, recuento.hasta, recuento.hasta_control)
    control = ventana(lunes).controles.get(lector.clave)
    faltan = examen.CONTROLES_POR_CLASE - (control["nombrada"].leidos if control else 0)
    for turno, ids in organos(despues_de=desde, anuncian=_FABRICANTES) if faltan > 0 else ():
        if pasada.controles >= faltan:
            break
        lector.comprobar()
        pasada.controles += _leer_organo(lector, vocabulario, recuento, ids, solo_control=True)
        recuento.hasta_control = turno
        _guardar(periodo, recuento, ok=False)
    pasada.completa = True
    _guardar(periodo, recuento, ok=True)


def _guardar(periodo: str, recuento: Recuento, *, ok: bool) -> None:
    registros.registrar(registros.MUESTRA_TECNOLOGIAS, periodo, ok=ok, datos=asdict(recuento))


def _leer_organo(
    lector: examen.Lector,
    vocabulario: Vocabulario,
    recuento: Recuento,
    ids: list[str],
    *,
    solo_control: bool = False,
) -> bool:
    """Lee el primero de ``ids`` que tenga algo que preguntar. ``True`` si contestaron.

    ``solo_control``: el primero que nombre a un fabricante. Se pregunta lo mismo que en la
    muestra, pero solo cuenta esa respuesta: no se eligió al azar.
    """
    filas = {str(f["id_externo"]): f for f in repo.filas_etiquetas_tecnologia(ids)}
    for licitacion_id in ids:
        fila = filas.get(licitacion_id)
        # El técnico delante: es donde está el objeto.
        paginas = sorted(
            lector.documentos.list_pages_by_licitacion(licitacion_id),
            key=lambda p: p["tipo"] != "technical",
        )
        if fila is None or not legible([p for p in paginas if p["tipo"] == "technical"]):
            continue
        caso = vocabulario.caso(fila, paginas)
        if caso is None:
            continue
        texto, visto = vocabulario.ensenar(caso, paginas)
        preguntas = visto.preguntas
        if not preguntas or (solo_control and "nombrada" not in visto.control):
            continue

        def _lee(t: str, modelo: str, tecs: list[str] = preguntas) -> dict[str, bool | None]:
            return lectura_pliego.leer_tecnologias(t, tecs, model=modelo)

        lecturas = lector.preguntar(licitacion_id, texto, _lee)
        if lecturas is None:
            recuento.sin_respuesta += 1
            return False
        a, b = lecturas
        if solo_control:
            tec = visto.control["nombrada"]
            recuento.anotar_control("nombrada", examen.consenso(a[tec], b[tec]))
            return True
        humana = LicitacionRepository().familias_humanas([licitacion_id]).get(licitacion_id)
        recuento.anotar(
            # Quien lo revisó lo vio entero.
            visto if humana is None else replace(caso, control=visto.control),
            {t: examen.consenso(a[t], b[t]) for t in preguntas},
            humana,
        )
        return True
    return False
