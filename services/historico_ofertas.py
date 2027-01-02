"""Importar las ofertas pasadas de la empresa desde su hoja de cálculo (CU-59).

Dos pasos con el mismo código: :func:`importar_historico` sin ``confirmar`` dice qué
pasaría con cada fila y no escribe nada; con ``confirmar`` vuelve a comprobarlo todo y da
de alta las que se pueden. Así lo que se enseña y lo que se hace no pueden divergir.

* Una oportunidad sigue exigiendo un expediente de Outvey: la fila que no casa con ninguno
  se devuelve con su motivo. Si casan varios, o el órgano no es el que dice la hoja, elige
  la persona.
* Nada sale del outbox: ni avisos, ni correos, ni webhooks, ni tareas de la plantilla.
* Cada oportunidad lleva la fecha en que se presentó y en que se resolvió. Dirección cuenta
  por la segunda y Resultados por ``identified_at``, que aquí es la primera que se conoce:
  con la del día de la importación, cinco años de ofertas caerían en la misma semana.
* ``decision_at`` y ``desglose_al_abrir`` se quedan vacíos. No se sabe cuánto se tardó en
  decidir ni qué puntuaba el Radar aquel día, y por eso lo importado no mueve los pesos.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from typing import Final

from db.audit import log_event
from db.database import now_utc_iso
from db.repositories import historico_ofertas as repo
from db.repositories.historico_ofertas import ExpedienteRow, OfertaPasada
from services.cartera import fin_efectivo
from services.dedupe import id_evl_de_url, uuid_ficha_de_url
from services.historico_reglas import (
    DatoIlegibleError,
    Pistas,
    cabecera_y_filas,
    claves_de_expediente,
    codigo_de_motivo,
    es_el_mismo_organo,
    leer_euros,
    leer_fecha,
    leer_lote,
    parecido_de_organo,
    pistas_de_enlace,
    resultado_de,
    vacia,
)
from services.organizations import alcance_resuelto
from shared.audit_events import PURSUIT_IMPORTED
from shared.dates import a_fecha, hoy_peninsular
from shared.dto import (
    ExpedienteHistorico,
    FilaHistorico,
    FilaHoja,
    FilaRevisada,
    HistoricoIn,
    HojaHistorico,
    PalabraSinReconocer,
    PursuitStatus,
    ResultadoHistorico,
    RevisionHistorico,
    SituacionHistorico,
)
from shared.estados import ESTADOS_PRE_LICITACION
from shared.hoja_calculo import (
    MAX_FILAS,
    HojaDemasiadoGrandeError,
    HojaIlegibleError,
    leer_hojas,
)
from shared.identidad_placsp import (
    expediente_natural,
    expediente_sin_codigo_entidad,
    tramos_expediente,
)

#: Los que caben en la fila para elegir de un vistazo. Con más, falta el órgano o el enlace.
_MAX_CANDIDATOS = 8

_FASE: Final[dict[ResultadoHistorico, PursuitStatus]] = {
    "ganada": "won",
    "perdida": "lost",
    "desierta": "lost",
    "presentada": "submitted",
    "no_presentada": "withdrawn",
    "en_preparacion": "preparing",
}
_DESENLACE: Final[dict[PursuitStatus, str]] = {
    "won": "won",
    "lost": "lost",
    "withdrawn": "cancelled",
}
_ORIGEN: Final = "Importada del histórico de ofertas."


def leer_historico(datos: bytes) -> HojaHistorico:
    """El libro que se acaba de subir, con las columnas que se reconocen por su nombre."""
    tabla = cabecera_y_filas(leer_hojas(datos))
    if not tabla.filas:
        raise HojaIlegibleError("La hoja solo tiene una fila: falta la cabecera o las ofertas.")
    if len(tabla.filas) > MAX_FILAS:
        raise HojaDemasiadoGrandeError(
            f"Hay más de {MAX_FILAS} filas. Pártelas en varios ficheros y súbelos uno a uno."
        )
    varias = len(tabla.leidas) > 1
    return HojaHistorico(
        pestanas=[nombre for nombre in tabla.leidas if nombre],
        pestanas_sin_leer=tabla.sin_leer,
        cabeceras=tabla.cabeceras,
        columnas=tabla.columnas,
        filas=[
            FilaHoja(
                n=corrido if varias else fila.n,
                donde=f"fila {fila.n} de «{pestana}»" if varias else None,
                celdas=fila.celdas,
            )
            for corrido, (pestana, fila) in enumerate(tabla.filas, start=1)
        ],
    )


def importar_historico(user_id: int, body: HistoricoIn) -> RevisionHistorico:
    """Revisa las filas y, con ``confirmar``, importa las que se pueden."""
    with alcance_resuelto(user_id, body.organization_id, write=True) as (organization_id, _):
        casadas = _casar(body.filas)
        ids = sorted({c.expediente["id_externo"] for c in casadas if c.expediente})
        publicado = _Publicado(ids, zip(body.filas, casadas, strict=True))
        ya = repo.existentes(organization_id, ids)
        vistas: dict[tuple[str, str | None], str] = {}
        revisadas: list[FilaRevisada] = []
        ofertas: list[OfertaPasada] = []
        for fila, casada in zip(body.filas, casadas, strict=True):
            revisada, oferta = _revisar(
                fila, casada, body.resultados, publicado, ya, vistas, user_id
            )
            revisadas.append(revisada)
            if oferta is not None:
                ofertas.append(oferta)
        if body.confirmar:
            creadas = repo.importar(organization_id, user_id, ofertas)
            if len(creadas) < len(ofertas):
                # Otra persona abrió alguna entre la lectura y la escritura.
                ya = repo.existentes(organization_id, ids)
            revisadas = [_tras_importar(fila, creadas, ya) for fila in revisadas]
            if creadas:
                cuenta = Counter(fila.situacion for fila in revisadas)
                log_event(
                    event_type=PURSUIT_IMPORTED,
                    user_id=user_id,
                    resource=f"org:{organization_id}",
                    detail={"importadas": len(creadas), "filas": len(revisadas)}
                    | {"ya_existian": cuenta["ya_existe"]},
                )
    desconocidas = Counter(
        fila.resultado
        for fila in body.filas
        if fila.resultado not in body.resultados and resultado_de(fila.resultado) is None
    )
    return RevisionHistorico(
        organization_id=organization_id,
        confirmada=body.confirmar,
        filas=revisadas,
        sin_reconocer=[
            PalabraSinReconocer(texto=texto, filas=n) for texto, n in desconocidas.most_common()
        ],
    )


def _tras_importar(
    fila: FilaRevisada,
    creadas: Mapping[tuple[str, str | None], int],
    ya: Mapping[tuple[str, str | None], int],
) -> FilaRevisada:
    if fila.situacion != "crear" or fila.expediente is None:
        return fila
    unidad = (fila.expediente.licitacion_id, fila.lote_numero)
    creada = creadas.get(unidad)
    return fila.model_copy(
        update={
            "situacion": "creada" if creada is not None else "ya_existe",
            "pursuit_id": creada if creada is not None else ya.get(unidad),
        }
    )


# ── Con qué expediente casa cada fila ───────────────────────────────────────


@dataclass(frozen=True)
class _Casada:
    """El expediente de una fila o, si no hay uno solo, entre cuáles elegir y por qué."""

    expediente: ExpedienteRow | None = None
    candidatos: tuple[ExpedienteRow, ...] = ()
    motivo: str = ""


def _unicos(filas: Iterable[ExpedienteRow]) -> list[ExpedienteRow]:
    """Sin repetir expediente. Un anuncio previo solo cuenta si no hay licitación."""
    unicos = list({fila["id_externo"]: fila for fila in filas}.values())
    return [f for f in unicos if f["estado"] not in ESTADOS_PRE_LICITACION] or unicos


def _casar(filas: Sequence[FilaHistorico]) -> list[_Casada]:
    """Una sola búsqueda para toda la hoja; el reparto por fila se hace aquí."""
    pistas = [
        Pistas(frozenset({fila.licitacion_id}))
        if fila.licitacion_id is not None
        else pistas_de_enlace(fila.enlace)
        for fila in filas
    ]
    encontradas = repo.buscar_expedientes(
        tramos={
            clave
            for fila in filas
            if fila.licitacion_id is None
            for clave in claves_de_expediente(fila.expediente)
        },
        ids={id_ for pista in pistas for id_ in pista.ids},
        id_evls={pista.id_evl for pista in pistas if pista.id_evl},
        fichas={pista.ficha for pista in pistas if pista.ficha},
    )
    indice: dict[tuple[str, str], list[ExpedienteRow]] = defaultdict(list)
    for encontrada in encontradas:
        natural = expediente_natural(encontrada["pedido"])
        referencias = {
            ("id", encontrada["pedido"]),
            ("evl", id_evl_de_url(encontrada["pedido_url"]) or ""),
            ("ficha", uuid_ficha_de_url(encontrada["pedido_url"]) or ""),
            ("exp", ".".join(tramos_expediente(natural))),
            ("exp", ".".join(tramos_expediente(expediente_sin_codigo_entidad(natural)))),
        }
        for referencia in referencias:
            indice[referencia].append(encontrada)

    def casan(claves: Iterable[tuple[str, str]]) -> list[ExpedienteRow]:
        return _unicos(fila for clave in claves for fila in indice.get(clave, ()))

    casadas = []
    for fila, pista in zip(filas, pistas, strict=True):
        claves = [("id", id_) for id_ in pista.ids]
        claves += [("evl", pista.id_evl)] if pista.id_evl else []
        claves += [("ficha", pista.ficha)] if pista.ficha else []
        if por_enlace := casan(claves):
            casadas.append(
                _Casada(por_enlace[0])
                if len(por_enlace) == 1
                else _elegir(fila, por_enlace, f"El enlace lleva a {len(por_enlace)} expedientes.")
            )
            continue
        if fila.licitacion_id is not None:
            casadas.append(_Casada(motivo="El expediente elegido ya no está en Outvey."))
            continue
        por_numero = casan(("exp", clave) for clave in claves_de_expediente(fila.expediente))
        casadas.append(_por_numero(fila, por_numero))
    return casadas


def _por_numero(fila: FilaHistorico, casan: list[ExpedienteRow]) -> _Casada:
    """El número solo identifica junto con el órgano: «1/2024» lo usan cientos."""
    if not casan:
        if fila.expediente:
            return _Casada(motivo=f"En Outvey no hay ningún expediente «{fila.expediente}».")
        if fila.enlace:
            return _Casada(motivo="Ese enlace no lleva a ningún expediente de Outvey.")
        return _Casada(motivo="La fila no dice el expediente ni trae su enlace.")
    if not fila.organo:
        return _elegir(fila, casan, "La hoja no dice el órgano.")
    suyos = [c for c in casan if es_el_mismo_organo(fila.organo, c["organo_contratacion"])]
    if len(suyos) == 1:
        return _Casada(suyos[0])
    if suyos:
        return _elegir(fila, suyos, f"Ese órgano tiene {len(suyos)} con ese número.")
    return _elegir(fila, casan, f"Ninguno con ese número es de «{fila.organo}».")


def _elegir(fila: FilaHistorico, casan: list[ExpedienteRow], motivo: str) -> _Casada:
    casan = sorted(casan, key=lambda c: -parecido_de_organo(fila.organo, c["organo_contratacion"]))
    if len(casan) > _MAX_CANDIDATOS:
        motivo += (
            f" Hay {len(casan)} expedientes con ese número y estos son los {_MAX_CANDIDATOS} "
            "más parecidos: si no está, pon su enlace en la hoja."
        )
    return _Casada(candidatos=tuple(casan[:_MAX_CANDIDATOS]), motivo=motivo)


def _dto(fila: ExpedienteRow) -> ExpedienteHistorico:
    return ExpedienteHistorico(
        licitacion_id=fila["id_externo"],
        expediente=expediente_natural(fila["id_externo"]),
        titulo=fila["titulo"],
        organo=fila["organo_contratacion"],
        fecha_publicacion=a_fecha(fila["fecha_publicacion"]),
    )


# ── Qué se hace con cada fila ───────────────────────────────────────────────


class _Publicado:
    """Los lotes y las adjudicaciones que constan de los expedientes encontrados."""

    def __init__(self, ids: Sequence[str], filas: Iterable[tuple[FilaHistorico, _Casada]]) -> None:
        self._lotes = repo.lotes_de(ids)
        self._pedidos: dict[str, set[str | None]] = defaultdict(set)
        for pedida, casada in filas:
            if casada.expediente:
                with suppress(DatoIlegibleError):
                    self._pedidos[casada.expediente["id_externo"]].add(leer_lote(pedida.lote))
        self._adjudicado: dict[str, dict[str | None, tuple[date | None, float | None]]] = {}
        for fila in repo.adjudicaciones_de(ids):
            self._adjudicado.setdefault(fila["licitacion_id"], {})[fila["lote_numero"]] = (
                a_fecha(fila["fecha"]),
                fila["importe"],
            )

    def lote(self, licitacion_id: str, pedido: str | None) -> tuple[str | None, str | None]:
        """El número tal como está publicado, y qué decirle a la persona si no lo está."""
        if pedido is None:
            return None, None
        publicados = self._lotes.get(licitacion_id)
        if not publicados:
            return None, "No constan sus lotes: se importa por el expediente entero."
        numero = next((n for n in publicados if (n.lstrip("0") or "0") == pedido), None)
        if numero is None:
            raise DatoIlegibleError(f"Ese expediente no tiene lote {pedido}.")
        return numero, None

    def varias_por_entero(self, licitacion_id: str) -> bool:
        """La hoja trae varios lotes de un expediente que no los publica: solo cabe una oferta."""
        return not self._lotes.get(licitacion_id) and len(self._pedidos[licitacion_id]) > 1

    def adjudicacion(
        self, licitacion_id: str, lote: str | None
    ) -> tuple[date | None, float | None] | None:
        """La fecha y el importe adjudicados; el importe, solo si no es de varios lotes."""
        por_lote = self._adjudicado.get(licitacion_id, {})
        if lote is not None:
            return por_lote.get(lote)
        if len(por_lote) <= 1:
            return next(iter(por_lote.values()), None)
        fechas = [fecha for fecha, _ in por_lote.values() if fecha]
        return (min(fechas) if fechas else None), None


def _revisar(
    fila: FilaHistorico,
    casada: _Casada,
    palabras: Mapping[str, ResultadoHistorico],
    publicado: _Publicado,
    ya: Mapping[tuple[str, str | None], int],
    vistas: dict[tuple[str, str | None], str],
    user_id: int,
) -> tuple[FilaRevisada, OfertaPasada | None]:
    """Qué se hará con la fila y, si se va a dar de alta, sus columnas."""
    encontrado = casada.expediente
    revisada = FilaRevisada(
        n=fila.n,
        donde=fila.donde,
        situacion="crear",
        expediente=_dto(encontrado) if encontrado else None,
        candidatos=[_dto(candidato) for candidato in casada.candidatos],
    )

    def no(situacion: SituacionHistorico, nota: str, **datos: object) -> tuple[FilaRevisada, None]:
        return revisada.model_copy(update={"situacion": situacion, "nota": nota} | datos), None

    if encontrado is None and not casada.candidatos:
        sin_pista = not (fila.expediente or fila.enlace or fila.licitacion_id)
        return no("dato" if sin_pista else "sin_expediente", casada.motivo)
    licitacion_id = encontrado["id_externo"] if encontrado else ""
    try:
        lote, aviso_lote = publicado.lote(licitacion_id, leer_lote(fila.lote))
        unidad = (licitacion_id, lote)
        if encontrado and unidad in ya:
            return no(
                "ya_existe",
                "Ya está entre tus oportunidades y se queda como está.",
                lote_numero=lote,
                pursuit_id=ya[unidad],
            )
        if publicado.varias_por_entero(licitacion_id):
            raise DatoIlegibleError(
                "No constan los lotes de este expediente y solo cabe una oferta por él entero. "
                "Deja en la hoja una sola fila suya."
            )
        oferta, notas = _oferta(fila, licitacion_id, lote, encontrado, palabras, publicado, user_id)
    except DatoIlegibleError as exc:
        return no("dato", str(exc))
    if encontrado is None:
        return no("elegir", casada.motivo)
    if unidad in vistas:
        return no(
            "repetida",
            f"Es la misma que la {vistas[unidad]}."
            + ("" if leer_lote(fila.lote) else " Si son lotes distintos, pon cuál es cada uno."),
            lote_numero=lote,
        )
    vistas[unidad] = fila.donde or f"fila {fila.n}"
    notas = [aviso_lote, *notas] if aviso_lote else notas
    return (
        revisada.model_copy(
            update={
                "nota": " ".join(notas) or None,
                "lote_numero": lote,
                "status": oferta["status"],
                "fecha_presentacion": a_fecha(oferta["submitted_at"]),
                "fecha_cierre": a_fecha(oferta["closed_at"]),
                "precio_ofertado_eur": oferta["offer_price_eur"],
                "importe_adjudicado_eur": oferta["awarded_amount_eur"],
                "outcome_reason_code": oferta["outcome_reason_code"],
            }
        ),
        oferta,
    )


def _instante(fecha: date, hoy: date) -> str:
    """Como ``services.pursuits_reglas``: mediodía UTC, y hoy es «ahora»."""
    return now_utc_iso() if fecha == hoy else f"{fecha.isoformat()}T12:00:00+00:00"


def _fin_del_contrato(encontrado: ExpedienteRow, publicado: _Publicado) -> date:
    """La fecha que tendrá en Contratos (``contrato_de_fuente``); sin ninguna, una ya pasada."""
    adjudicacion = publicado.adjudicacion(encontrado["id_externo"], None)
    fin, _ = fin_efectivo(
        fecha_fin_publicada=encontrado["fecha_fin"],
        fecha_inicio=a_fecha(encontrado["fecha_inicio"]) or (adjudicacion and adjudicacion[0]),
        duracion_valor=encontrado["duracion_valor"],
        duracion_unidad=encontrado["duracion_unidad"],
    )
    return a_fecha(fin) or date.min


def _oferta(
    fila: FilaHistorico,
    licitacion_id: str,
    lote: str | None,
    encontrado: ExpedienteRow | None,
    palabras: Mapping[str, ResultadoHistorico],
    publicado: _Publicado,
    user_id: int,
) -> tuple[OfertaPasada, list[str]]:
    """Las columnas de la oportunidad y qué se completó con lo publicado.

    Sin expediente elegido todavía, sirve para decir ya qué le falta a la fila.
    """
    hoy = hoy_peninsular()
    notas: list[str] = []
    resultado = palabras.get(fila.resultado) or resultado_de(fila.resultado)
    if resultado is None:
        raise DatoIlegibleError(
            f"No sabemos en qué quedó: «{fila.resultado}»."
            if fila.resultado
            else "No dice en qué quedó."
        )
    status = _FASE[resultado]
    cerrada = status in _DESENLACE
    presentada = leer_fecha(fila.fecha_presentacion, "Fecha de presentación", hoy)
    if presentada is None and status in ("submitted", "won", "lost"):
        raise DatoIlegibleError("Falta la fecha de presentación.")
    if status == "preparing":
        presentada = None
    cierre = leer_fecha(fila.fecha_resultado, "Fecha del resultado", hoy) if cerrada else None
    adjudicacion = publicado.adjudicacion(licitacion_id, lote)
    if cerrada and cierre is None and encontrado is not None:
        if resultado in ("ganada", "perdida"):
            cierre = adjudicacion[0] if adjudicacion else None
            notas.append("La fecha del resultado es la de la adjudicación publicada.")
        elif resultado == "no_presentada":
            cierre = a_fecha(encontrado["fecha_limite"])
            notas.append("La fecha de cierre es la del fin de plazo publicado.")
        if cierre is None or cierre > hoy or (presentada and cierre < presentada):
            raise DatoIlegibleError("Falta la fecha del resultado, y no consta publicada.")
    if cierre and presentada and cierre < presentada:
        raise DatoIlegibleError("La fecha del resultado es anterior a la de presentación.")

    motivo = fila.motivo or None
    adjudicado = None
    en_vigor = False
    if resultado == "ganada":
        en_vigor = encontrado is not None and _fin_del_contrato(encontrado, publicado) >= hoy
        adjudicado = leer_euros(fila.importe_adjudicado, "Importe adjudicado")
        if adjudicado is None and adjudicacion and adjudicacion[1] is not None:
            adjudicado = adjudicacion[1]
            notas.append("El importe adjudicado es el publicado.")
        if adjudicado is None:
            # Una ganada lleva su importe o dice por qué no.
            motivo = motivo or "Importada del histórico, sin importe adjudicado."
    if resultado == "presentada" and adjudicacion:
        notas.append("Ya hay adjudicación publicada: ciérrala con su resultado.")
    sobran = [
        nombre
        for nombre, texto, se_guarda in (
            ("la fecha de presentación", fila.fecha_presentacion, status != "preparing"),
            ("la fecha del resultado", fila.fecha_resultado, cerrada),
            ("el importe adjudicado", fila.importe_adjudicado, resultado == "ganada"),
            ("el motivo", fila.motivo, cerrada),
        )
        if not se_guarda and not vacia(texto)
    ]
    if sobran:
        *otros, ultimo = sobran
        lista = f"{', '.join(otros)} ni {ultimo}" if otros else ultimo
        notas.append(f"Con ese resultado no se guarda {lista}.")
    va = presentada is not None or status == "preparing"
    conocida = presentada or cierre
    return {
        "licitacion_id": licitacion_id,
        "lote_numero": lote,
        # De lo cerrado no se sabe quién lo llevó, y contárselo a quien sube la hoja
        # falsearía sus cifras. Lo que sigue vivo sí necesita a alguien, también un
        # contrato ganado: el aviso de que se acaba va a su responsable.
        "responsible_user_id": user_id if not cerrada or en_vigor else None,
        "status": status,
        "decision": "go" if va else "no_go",
        "decision_reason": _ORIGEN,
        "outcome": _DESENLACE.get(status, "pending"),
        "offer_price_eur": leer_euros(fila.precio_ofertado, "Precio ofertado"),
        "awarded_amount_eur": adjudicado,
        "outcome_reason": motivo if cerrada else None,
        "outcome_reason_code": (
            "desierto_o_anulado"
            if resultado == "desierta"
            else codigo_de_motivo(fila.motivo, status)
            if status in ("lost", "withdrawn")
            else None
        ),
        "identified_at": _instante(conocida, hoy) if conocida else now_utc_iso(),
        "submitted_at": _instante(presentada, hoy) if presentada else None,
        "closed_at": _instante(cierre, hoy) if cierre else None,
        "adjudicacion_publicada": adjudicacion is not None,
    }, notas
