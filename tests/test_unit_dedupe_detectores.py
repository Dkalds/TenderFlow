"""Los detectores de duplicados sin base de datos: qué marcan, qué cuentan y dónde se quedan.

Los tests de integración recorren cada detector con un par de filas. Con un
par, un ``continue`` cambiado por ``break``, un contador que asigna en vez de
sumar o un watermark que no avanza no se notan: hacen falta varias filas, y
alguna que el detector tenga que saltarse antes de las buenas. Lo destapó el
muestreo de mutación de 2026-12. Aquí el repositorio y el cursor se sustituyen
para poder dar esas filas sin Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from prometheus_client import REGISTRY

import services.dedupe as sd
from db.repositories import dedupe as dedupe_repo
from db.sql_fragments import plegar_organo
from shared.identidad_placsp import expediente_comparable

_UUID = "38d06b2c-6449-44f1-b47f-60ef10cc0ff6"
_UUID2 = "11111111-2222-3333-4444-555555555555"


def _marcadas(source_pair: str, status: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "dedupe_marked_total", {"source_pair": source_pair, "status": status}
        )
        or 0.0
    )


class _Repo:
    """Lo que leen y escriben los detectores, en memoria."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.nuevas: list[dict[str, Any]] = []
        self.otras: list[dict[str, Any]] = []
        self.candidatas: list[dict[str, Any]] = []
        self.por_id: dict[str, dict[str, Any]] = {}
        self.confirmadas: dict[str, str] = {}
        self.pendientes: dict[str, str] = {}
        self.visibles: set[str] = set()
        self.anuladas: dict[str, dict[str, Any]] = {}
        self.anuladas_pedidas: list[list[str]] = []
        self.marcas: list[tuple[str, str, str, float, str]] = []
        self.cursores: dict[str, str] = {}
        self.pedido_desde: list[str] = []
        self.referencias_pedidas: list[tuple[str, list[str], list[str], list[str]]] = []
        parches = {
            "filas_nuevas_de_fuente": self._nuevas,
            "iter_filas_de_otras_fuentes_por_expediente": lambda _f, _e: self.otras,
            "iter_filas_publicables_de_organos": self._publicables,
            "iter_candidatas_por_referencia": self._por_referencia,
            "filas_por_id": lambda ids: [self.por_id[i] for i in ids if i in self.por_id],
            "es_canonica_visible": lambda canonica: canonica in self.visibles,
            "canonical_for": self._canonica,
            "canonicas_de": self._canonicas,
            "marcar_duplicados": self.marcas.extend,
            "marcar_duplicados_por_referencia": self.marcas.extend,
            "republicaciones_de_anuladas": self._anuladas,
        }
        for nombre, funcion in parches.items():
            monkeypatch.setattr(dedupe_repo, nombre, funcion)
        monkeypatch.setattr(sd, "get_cursor", self._get_cursor)
        monkeypatch.setattr(sd, "set_cursor", self._set_cursor)

    def _nuevas(self, _fuente: str, watermark: str) -> list[dict[str, Any]]:
        self.pedido_desde.append(watermark)
        if not watermark:
            return list(self.nuevas)
        return [f for f in self.nuevas if str(f.get("fecha_extraccion") or "") > watermark]

    def _por_referencia(
        self,
        fuente: str,
        expedientes: Sequence[str],
        id_evls: Sequence[str],
        procedimientos: Sequence[str],
    ) -> list[dict[str, Any]]:
        self.referencias_pedidas.append(
            (fuente, list(expedientes), list(id_evls), list(procedimientos))
        )
        return self.candidatas

    def _anuladas(self, _fuente: str, id_evls: Sequence[str]) -> dict[str, dict[str, Any]]:
        self.anuladas_pedidas.append(list(id_evls))
        return {e: c for e, c in self.anuladas.items() if e in id_evls}

    def _publicables(self, organos: Sequence[str]) -> list[dict[str, Any]]:
        return [f for f in self.otras if plegar_organo(f.get("organo_contratacion")) in organos]

    def _canonica(self, licitacion_id: str, *, solo_confirmadas: bool) -> str | None:
        if licitacion_id in self.confirmadas:
            return self.confirmadas[licitacion_id]
        return None if solo_confirmadas else self.pendientes.get(licitacion_id)

    def _canonicas(self, ids: Sequence[str], *, solo_confirmadas: bool) -> dict[str, str]:
        return {
            i: canonica
            for i in ids
            if (canonica := self._canonica(i, solo_confirmadas=solo_confirmadas)) is not None
        }

    def _get_cursor(self, nombre: str) -> dict[str, str] | None:
        valor = self.cursores.get(nombre)
        return {"last_seen_updated": valor} if valor is not None else None

    def _set_cursor(self, nombre: str, *, last_seen_updated: str) -> None:
        self.cursores[nombre] = last_seen_updated


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> _Repo:
    return _Repo(monkeypatch)


def _fila(id_externo: str, **campos: Any) -> dict[str, Any]:
    return {
        "id_externo": id_externo,
        "fuente": "pscp",
        "organo_contratacion": "Departament de Salut",
        "cpv": "72000000",
        "titulo": "Manteniment del SAP de l'hospital",
        "fecha_publicacion": "2026-05-01",
        "fecha_extraccion": "2026-05-02T00:00:00",
        **campos,
    }


def _ted(numero: str, **campos: Any) -> dict[str, Any]:
    return {"id_externo": f"ted:{numero}", "fuente": "ted", **campos}


def _deeplink(id_evl: str) -> str:
    return (
        f"https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl={id_evl}"
    )


def _ficha(uuid: str) -> str:
    return f"https://contractaciopublica.cat/ca/detall-publicacio/{uuid}/1"


# ── detect_duplicates: el mismo expediente en otra fuente ───────────────────


def test_detect_duplicates_cuenta_cada_par_y_no_se_para_en_las_que_salta(repo: _Repo) -> None:
    """Una fila sin órgano, una candidata de otro órgano y un anuncio previo que
    taparía la licitación se saltan sin cortar la pasada."""
    repo.nuevas = [
        _fila("pscp:EXP-0", organo_contratacion=None),
        _fila("pscp:EXP-1", fecha_extraccion="2026-05-03T00:00:00"),
        _fila("pscp:EXP-2", fecha_extraccion="2026-05-05T00:00:00"),
        _fila("pscp:EXP-3", cpv="48000000", fecha_extraccion="2026-05-04T00:00:00"),
        _fila("pscp:EXP-4", cpv="48000000", fecha_extraccion=None),
    ]
    repo.otras = [
        _fila("EXP-1", fuente="placsp", organo_contratacion="Ajuntament de Girona"),
        _fila("EXP-1", fuente="placsp", estado="PRE"),
        _fila("EXP-1", fuente="placsp"),
        _fila("EXP-2", fuente="placsp"),
        _fila("EXP-3", fuente="placsp"),
        _fila("EXP-4", fuente="placsp"),
    ]
    confirmadas_antes = _marcadas("placsp|pscp", "confirmed")

    resultado = sd.detect_duplicates(fuente="pscp")

    assert resultado.as_dict() == {
        "fuente": "pscp",
        "evaluadas": 5,
        "confirmados": 2,
        "pendientes": 2,
    }
    assert repo.marcas == [
        ("pscp:EXP-1", "EXP-1", "departament de salut|EXP-1|7200", 1.0, "confirmed"),
        ("pscp:EXP-2", "EXP-2", "departament de salut|EXP-2|7200", 1.0, "confirmed"),
        ("pscp:EXP-3", "EXP-3", "departament de salut|EXP-3|4800", 0.8, "pending"),
        ("pscp:EXP-4", "EXP-4", "departament de salut|EXP-4|4800", 0.8, "pending"),
    ]
    assert resultado.detalles[0] == {
        "duplicada": "pscp:EXP-1",
        "canonica": "EXP-1",
        "confianza": 1.0,
        "status": "confirmed",
    }
    assert _marcadas("placsp|pscp", "confirmed") - confirmadas_antes == 2
    # La fracción marcada de la pasada: 4 de 5.
    assert REGISTRY.get_sample_value("dedupe_match_rate", {"fuente": "pscp"}) == 0.8
    # El watermark avanza hasta la extracción más reciente, no hasta la última
    # leída, y una fila sin fecha no lo mueve.
    assert repo.cursores == {"dedupe_pscp": "2026-05-05T00:00:00"}


def test_detect_duplicates_no_relee_lo_que_ya_vio(repo: _Repo) -> None:
    repo.nuevas = [_fila("pscp:EXP-1")]
    repo.otras = [_fila("EXP-1", fuente="placsp")]

    sd.detect_duplicates(fuente="pscp")
    segunda = sd.detect_duplicates(fuente="pscp")

    assert repo.pedido_desde == ["", "2026-05-02T00:00:00"]
    assert segunda.evaluadas == 0


# ── detect_republicaciones: el mismo contrato reemitido con otro id ─────────


def test_las_reemisiones_van_a_revision_contadas_y_con_su_canonica(repo: _Repo) -> None:
    """Todas ``pending``: coincidir en órgano, CPV4, mes y título no basta para
    confirmar. Una fila sin título, una sin gemela y la propia canónica se saltan."""
    repo.nuevas = [
        _fila("pscp:sin-titulo", titulo=None),
        _fila("pscp:solitaria", titulo="Un contrato que nadie más publica"),
        _fila("pscp:1", fecha_extraccion="2026-04-01T00:00:00"),
        _fila("pscp:2", fecha_extraccion="2026-05-06T00:00:00"),
        _fila("pscp:3", fecha_extraccion=None),
    ]
    repo.otras = [
        _fila("pscp:1", fecha_extraccion="2026-04-01T00:00:00"),
        _fila("pscp:2"),
        _fila("pscp:3"),
        _fila("pscp:otro-organo", organo_contratacion="Ajuntament de Girona"),
    ]
    pendientes_antes = _marcadas("pscp|pscp", "pending")

    resultado = sd.detect_republicaciones(fuente="pscp")

    assert (resultado.evaluadas, resultado.pendientes, resultado.confirmados) == (5, 2, 0)
    assert [(m[0], m[1], m[3], m[4]) for m in repo.marcas] == [
        ("pscp:2", "pscp:1", 0.8, "pending"),
        ("pscp:3", "pscp:1", 0.8, "pending"),
    ]
    assert resultado.detalles[-1] == {
        "duplicada": "pscp:3",
        "canonica": "pscp:1",
        "confianza": 0.8,
        "status": "pending",
    }
    assert _marcadas("pscp|pscp", "pending") - pendientes_antes == 2
    assert repo.cursores == {"republicacion_pscp": "2026-05-06T00:00:00"}


def test_el_relanzamiento_en_plazo_no_se_esconde_tras_el_expediente_cerrado(
    repo: _Repo,
) -> None:
    """Teguise resolvió 2026/6486 y lo relanzó como 2026/7738: la viva queda visible.

    El aviso TED del relanzamiento sí se marca: su estado no dice si sigue en plazo.
    """
    cerrada = _fila("placsp:6486", fuente="placsp", estado="RES", fecha_publicacion="2026-11-10")
    viva = _fila("placsp:7738", fuente="placsp", estado="PUB", fecha_publicacion="2026-11-26")
    aviso = _fila("ted:823496-2026", fuente="ted", estado="PUB", fecha_publicacion="2026-11-26")
    repo.nuevas = [viva, aviso]
    repo.otras = [cerrada, viva, aviso]

    resultado = sd.detect_republicaciones(fuente="placsp")

    assert resultado.pendientes == 1
    assert [(m[0], m[1]) for m in repo.marcas] == [("ted:823496-2026", "placsp:6486")]


def test_sin_cursor_las_reemisiones_empiezan_donde_se_les_dice(repo: _Repo) -> None:
    sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-05-01")
    repo.cursores["republicacion_pscp"] = "2026-06-01"
    sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-05-01")

    assert repo.pedido_desde == ["2026-05-01", "2026-06-01"]


# ── Referencias cruzadas de TED ──────────────────────────────────────────────


def _candidatas_de_referencia() -> list[dict[str, Any]]:
    return [
        _ted("9-2026", url=_deeplink("EVL1")),
        _ted("7-2026", url=_deeplink("EVL7")),
        {"id_externo": "pscp:a", "fuente": "pscp", "url": _deeplink("EVL1")},
        {"id_externo": "EXP-1", "fuente": "placsp", "url": _deeplink("EVL1")},
        {"id_externo": "EXP-PRE", "fuente": "placsp", "url": _deeplink("EVL2"), "estado": "PRE"},
        {"id_externo": f"pscp:{_UUID}:2026/1", "fuente": "pscp", "url": _ficha(_UUID)},
        {"id_externo": f"pscp:{_UUID2}:2026/2", "fuente": "pscp", "url": _ficha(_UUID2)},
        {"id_externo": "EXP-3", "fuente": "placsp", "organo_contratacion": "Ajuntament de Girona"},
    ]


def test_cada_aviso_ted_cuelga_del_expediente_que_identifica_su_referencia(repo: _Repo) -> None:
    """``idEvl`` manda sobre la ficha catalana y esta sobre BT-22, que además exige
    el mismo órgano. PLACSP gana a otra fuente, y TED nunca es la respuesta."""
    repo.candidatas = _candidatas_de_referencia()
    girona = "Ajuntament de Girona"
    avisos = {
        "evl": ("Otro", sd.ReferenciaCruzada(id_evl="EVL1")),
        "solo-ted": ("Otro", sd.ReferenciaCruzada(id_evl="EVL7")),
        "ficha": ("Otro", sd.ReferenciaCruzada(procedimiento=_UUID)),
        "bt22": (girona, sd.ReferenciaCruzada(expediente="exp-3")),
        "bt22-otro-organo": ("Diputació de Lleida", sd.ReferenciaCruzada(expediente="EXP-3")),
        "vacio": (girona, sd.ReferenciaCruzada()),
        "manda-evl": (
            girona,
            sd.ReferenciaCruzada(id_evl="EVL1", procedimiento=_UUID2, expediente="EXP-3"),
        ),
        "manda-ficha": (girona, sd.ReferenciaCruzada(procedimiento=_UUID2, expediente="EXP-3")),
    }

    assert sd.expedientes_por_referencia(avisos) == {
        "evl": "EXP-1",
        "ficha": f"pscp:{_UUID}:2026/1",
        "bt22": "EXP-3",
        "manda-evl": "EXP-1",
        "manda-ficha": f"pscp:{_UUID2}:2026/2",
    }
    # Solo se piden candidatas para lo que los avisos referencian, sin repetir.
    assert repo.referencias_pedidas == [
        ("ted", [expediente_comparable("EXP-3")], ["EVL1", "EVL7"], [_UUID2, _UUID])
    ]


def test_retirar_marcas_que_tapan_dice_cuantas_quito(
    repo: _Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dedupe_repo, "retirar_marcas_que_tapan_una_licitacion", lambda: 3)

    assert sd.retirar_marcas_que_tapan() == 3


def test_retirar_marcas_reciprocas_dice_cuantas_quito(
    repo: _Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dedupe_repo, "retirar_marcas_reciprocas", lambda: 2)

    assert sd.retirar_marcas_reciprocas() == 2


def test_detect_duplicados_por_referencia_confirma_y_cuenta_cada_par(repo: _Repo) -> None:
    """Un aviso sin pareja y otro cuya pareja es un anuncio previo se saltan sin
    cortar la pasada; uno sin referencia ni se evalúa."""
    repo.candidatas = _candidatas_de_referencia()
    repo.por_id = {f"ted:{n}": _ted(str(n)) for n in range(5)}
    referencias = {
        "ted:0": sd.ReferenciaCruzada(id_evl="NADA"),
        "ted:1": sd.ReferenciaCruzada(id_evl="EVL2"),
        "ted:2": sd.ReferenciaCruzada(id_evl="EVL1"),
        "ted:3": sd.ReferenciaCruzada(procedimiento=_UUID),
        "ted:4": sd.ReferenciaCruzada(),
    }
    antes = _marcadas("placsp|ted", "confirmed")

    resultado = sd.detect_duplicados_por_referencia(fuente="ted", referencias=referencias)

    assert (resultado.evaluadas, resultado.confirmados) == (4, 2)
    assert repo.marcas == [
        ("ted:2", "EXP-1", "idEvl:EVL1", 1.0, "confirmed"),
        ("ted:3", f"pscp:{_UUID}:2026/1", f"procedimiento:{_UUID}", 1.0, "confirmed"),
    ]
    assert resultado.detalles[0] == {
        "duplicada": "ted:2",
        "canonica": "EXP-1",
        "confianza": 1.0,
        "status": "confirmed",
    }
    assert _marcadas("placsp|ted", "confirmed") - antes == 1


def test_un_id_evl_anulado_y_republicado_empareja_con_la_republicacion(repo: _Repo) -> None:
    """FUNDAE anuló el expediente que enlazaba su aviso TED y lo publicó de nuevo."""
    repo.candidatas = _candidatas_de_referencia()
    repo.anuladas = {
        "EVL-ANULADO": {"id_externo": "EXP-2026", "fuente": "placsp", "estado": "PUB"},
        "EVL1": {"id_externo": "NO-DEBE-USARSE", "fuente": "placsp", "estado": "PUB"},
    }
    repo.por_id = {"ted:0": _ted("0"), "ted:1": _ted("1")}

    resultado = sd.detect_duplicados_por_referencia(
        fuente="ted",
        referencias={
            "ted:0": sd.ReferenciaCruzada(id_evl="EVL-ANULADO"),
            "ted:1": sd.ReferenciaCruzada(id_evl="EVL1"),
        },
    )

    assert resultado.confirmados == 2
    assert repo.marcas == [
        ("ted:0", "EXP-2026", "idEvl:EVL-ANULADO", 1.0, "confirmed"),
        ("ted:1", "EXP-1", "idEvl:EVL1", 1.0, "confirmed"),
    ]
    # Solo se pregunta por el idEvl que ninguna fila visible lleva.
    assert repo.anuladas_pedidas == [["EVL-ANULADO"]]


# ── detect_duplicados_euskadi: el RSS vasco que reenvían las agregadas ──────


def test_cada_gemela_del_rss_vasco_se_confirma_salvo_la_que_taparia_una_licitacion(
    repo: _Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    pares = [
        {"duplicada": "euskadi_rss:111", "canonica": "agregadas:A", "estado": "PUB"},
        {"duplicada": "euskadi_rss:222", "canonica": "agregadas:B", "estado": "PRE"},
        {"duplicada": "euskadi_rss:333", "canonica": "agregadas:C", "estado": "PUB"},
    ]
    monkeypatch.setattr(dedupe_repo, "gemelas_euskadi_en_agregadas", lambda: pares)
    antes = _marcadas(f"{sd.FUENTE_EUSKADI}|{sd.FUENTE_AGREGADAS}", "confirmed")

    resultado = sd.detect_duplicados_euskadi()

    assert (resultado.evaluadas, resultado.confirmados) == (3, 2)
    assert repo.marcas == [
        ("euskadi_rss:111", "agregadas:A", "carpeta_euskadi:111", 1.0, "confirmed"),
        ("euskadi_rss:333", "agregadas:C", "carpeta_euskadi:333", 1.0, "confirmed"),
    ]
    assert resultado.detalles[0] == {
        "duplicada": "euskadi_rss:111",
        "canonica": "agregadas:A",
        "confianza": 1.0,
        "status": "confirmed",
    }
    assert _marcadas(f"{sd.FUENTE_EUSKADI}|{sd.FUENTE_AGREGADAS}", "confirmed") - antes == 2


# ── Republicaciones que cita la ficha de la plataforma del comprador ────────


@pytest.mark.parametrize(
    ("fila_canonica", "source_pair"),
    [
        ({"id_externo": "C", "fuente": "bulk_202610"}, "placsp|ted"),
        ({"id_externo": "C", "fuente": "pscp"}, "pscp|ted"),
        (None, "placsp|ted"),
    ],
)
def test_la_ficha_marca_sus_anuncios_ted_y_los_cuenta_con_su_fuente(
    repo: _Repo, fila_canonica: dict[str, Any] | None, source_pair: str
) -> None:
    """El carril bulk es PLACSP; sin fila de la canónica, PLACSP por defecto."""
    repo.por_id = {"ted:1": _ted("1"), "ted:2": _ted("2")}
    if fila_canonica is not None:
        repo.por_id["C"] = fila_canonica
    repo.visibles = {"C"}
    antes = _marcadas(source_pair, "confirmed")

    resultado = sd.marcar_republicaciones_ted("C", ["2", "1", "99"])

    assert (resultado.marcadas, resultado.sin_canonica_visible) == (["ted:1", "ted:2"], [])
    assert repo.marcas == [
        ("ted:1", "C", "publicacion_oficial:ted:1", 1.0, "confirmed"),
        ("ted:2", "C", "publicacion_oficial:ted:2", 1.0, "confirmed"),
    ]
    assert _marcadas(source_pair, "confirmed") - antes == 2


def test_si_la_canonica_no_se_publica_los_anuncios_ted_quedan_como_cara_visible(
    repo: _Repo,
) -> None:
    """Solo una pareja **confirmada** con otra fila les quita los pliegos."""
    repo.por_id = {f"ted:{n}": _ted(str(n)) for n in (1, 2, 3)}
    repo.pendientes = {"ted:2": "Y"}
    repo.confirmadas = {"ted:3": "Z"}

    resultado = sd.marcar_republicaciones_ted("C", ["1", "2", "3"])

    assert resultado.marcadas == []
    assert resultado.sin_canonica_visible == ["ted:1", "ted:2"]
    assert repo.marcas == []


def test_sin_anuncios_ted_guardados_no_hay_nada_que_marcar(repo: _Repo) -> None:
    resultado = sd.marcar_republicaciones_ted("C", ["1"])

    assert (resultado.marcadas, resultado.sin_canonica_visible) == ([], [])


def test_los_pliegos_de_varios_expedientes_salen_solo_de_sus_canonicas_confirmadas(
    repo: _Repo,
) -> None:
    """Un par pendiente puede ser otro contrato: sus pliegos no se enseñan como propios."""
    repo.confirmadas = {"ted:1": "EXP-1"}
    repo.pendientes = {"ted:2": "EXP-2"}

    assert sd.expedientes_del_pliego(["ted:1", "ted:2"]) == {"ted:1": "EXP-1", "ted:2": "ted:2"}
