"""TED publica cada rectificación como un anuncio entero: solo la última es la vigente.

Los identificadores del primer caso son reales: 529135, 674672, 775149 y 821175 de
2026 son versiones del mismo procedimiento (BT-04), publicadas en meses distintos.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect, connect_read
from db.repositories.dedupe import (
    CLAVE_POR_VALOR,
    marcar_duplicados_por_referencia,
    retirar_marcas_por_valor,
)
from services.dedupe import emparejar_rectificaciones_ted
from tests.conectores_comun import parsear_ted

_GIGAFACTORY = ("ted:529135-2026", "ted:674672-2026", "ted:775149-2026", "ted:821175-2026")


@pytest.fixture()
def bd(tmp_db):
    return tmp_db


def _guardar(id_externo: str, publicada: str, *, fuente: str = "ted", estado: str = "PUB") -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, cpv, importe, "
            "fecha_publicacion, fuente, estado, fecha_extraccion) VALUES "
            "(%s, 'Selección de factorías de inteligencia artificial', 'EuroHPC', '72000000', "
            "100, %s, %s, %s, '2026-12-01')",
            (id_externo, publicada, fuente, estado),
        )


def _marcar(dup: str, canonica: str, status: str, por: str | None = None) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
            "confianza, status, resolved_at, resolved_by) VALUES (%s, %s, 'x', 0.8, %s, %s, %s)",
            (dup, canonica, status, por and "2026-12-01", por),
        )


def _por_valor(dup: str) -> None:
    clave = f"{CLAVE_POR_VALOR}100"
    marcar_duplicados_por_referencia([(dup, "EXP-V", clave, 1.0, "confirmed")])


def _marcas() -> dict[str, tuple[str, str]]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT licitacion_id, canonical_id, status FROM licitaciones_duplicados"
        ).fetchall()
    return {f[0]: (f[1], f[2]) for f in filas}


def test_solo_la_ultima_rectificacion_sigue_visible(bd) -> None:
    for mes, id_externo in enumerate(_GIGAFACTORY, start=7):
        _guardar(id_externo, f"2026-{mes:02d}-28")
    # El detector por título las había cruzado al revés: la nueva detrás de la vieja.
    _marcar(_GIGAFACTORY[3], _GIGAFACTORY[2], "confirmed", "auto:importe+fecha_limite")
    _marcar(_GIGAFACTORY[1], _GIGAFACTORY[0], "rejected", "auto:sin_evidencia")

    for _ in range(2):  # y repetirlo no cambia nada
        emparejar_rectificaciones_ted({"bc712395": _GIGAFACTORY})
        assert _marcas() == dict.fromkeys(_GIGAFACTORY[:3], (_GIGAFACTORY[3], "confirmed"))
    with connect_read() as c:
        visibles = c.execute("SELECT id_externo FROM licitaciones_unicas").fetchall()
    assert [f[0] for f in visibles] == [_GIGAFACTORY[3]]

    # Llega otra el mismo día que la vigente: manda el número, que TED asigna creciente.
    _guardar("ted:1000001-2026", "2026-10-28")
    emparejar_rectificaciones_ted({"bc712395": [*_GIGAFACTORY, "ted:1000001-2026"]})
    assert _marcas() == dict.fromkeys(_GIGAFACTORY, ("ted:1000001-2026", "confirmed"))


def test_las_versiones_siguen_al_expediente_de_la_otra_fuente(bd) -> None:
    _guardar("EXP-R", "2026-07-01", fuente="placsp")
    _guardar("ted:1-2026", "2026-07-01")
    _guardar("ted:2-2026", "2026-08-01")
    _marcar("ted:1-2026", "EXP-R", "confirmed")

    emparejar_rectificaciones_ted({"p": ["ted:1-2026", "ted:2-2026"]})

    assert _marcas() == dict.fromkeys(("ted:1-2026", "ted:2-2026"), ("EXP-R", "confirmed"))


@pytest.mark.parametrize("llega_antes", ["la-rectificacion", "la-gemela"])
def test_una_pareja_por_valor_no_arrastra_a_las_demas_versiones(bd, llega_antes: str) -> None:
    """Es la más débil: si heredara, la pareja exacta que llega después ya no entraría."""
    grupo = {"p": ["ted:1-2026", "ted:2-2026"]}
    todas = dict.fromkeys(grupo["p"], ("EXP-R", "confirmed"))
    _guardar("EXP-V", "2026-07-01", fuente="placsp_agregadas")
    _guardar("ted:1-2026", "2026-07-01")
    _guardar("ted:2-2026", "2026-08-01")
    if llega_antes == "la-rectificacion":
        # La vieja ya colgaba de la nueva, así que cambia de canónica con ella.
        emparejar_rectificaciones_ted(grupo)
        _por_valor("ted:2-2026")
        emparejar_rectificaciones_ted(grupo)
        assert _marcas() == dict.fromkeys(grupo["p"], ("EXP-V", "confirmed"))
    else:
        # Solo la vieja casa por valor: la vigente es la nueva, y sigue visible.
        _por_valor("ted:1-2026")
        emparejar_rectificaciones_ted(grupo)
        assert _marcas() == {"ted:1-2026": ("ted:2-2026", "confirmed")}

    _guardar("EXP-R", "2026-07-01", fuente="placsp")
    marcar_duplicados_por_referencia([("ted:2-2026", "EXP-R", "idEvl:x", 1.0, "confirmed")])
    for _ in range(2):  # y repetirlo no cambia nada
        emparejar_rectificaciones_ted(grupo)
        assert _marcas() == todas


def test_si_la_vigente_pierde_su_pareja_por_valor_la_vieja_vuelve_detras_de_ella(bd) -> None:
    grupo = {"p": ["ted:1-2026", "ted:2-2026"]}
    _guardar("EXP-V", "2026-07-01", fuente="placsp_agregadas")
    _guardar("ted:1-2026", "2026-07-01")
    _guardar("ted:2-2026", "2026-08-01")
    _por_valor("ted:2-2026")
    emparejar_rectificaciones_ted(grupo)

    retirar_marcas_por_valor(["ted:2-2026"])
    emparejar_rectificaciones_ted(grupo)

    assert _marcas() == {"ted:1-2026": ("ted:2-2026", "confirmed")}


def test_no_se_pisa_lo_que_decidio_una_persona(bd) -> None:
    for n in range(1, 5):
        _guardar(f"ted:{n}-2026", f"2026-0{n}-01")
    _marcar("ted:1-2026", "ted:2-2026", "rejected", "revisor")
    # Quien revisó eligió la vieja: marcarla detrás de la nueva escondería las dos.
    _marcar("ted:4-2026", "ted:3-2026", "confirmed", "revisor")
    # El detector por título propone la nueva detrás de la vieja: ahí queda el rechazo.
    _guardar("ted:5-2026", "2026-05-01")
    _guardar("ted:6-2026", "2026-06-01")
    _marcar("ted:6-2026", "ted:5-2026", "rejected", "revisor")
    antes = _marcas()

    emparejar_rectificaciones_ted(
        {
            "a": ["ted:1-2026", "ted:2-2026"],
            "b": ["ted:3-2026", "ted:4-2026"],
            "c": ["ted:5-2026", "ted:6-2026"],
        }
    )

    assert _marcas() == antes


def test_la_ultima_que_no_se_publica_no_esconde_a_las_demas(bd) -> None:
    _guardar("ted:1-2026", "2026-07-01")
    _guardar("ted:2-2026", "2026-08-01")
    with connect() as c:
        c.execute("UPDATE licitaciones SET titulo = 'Lote 2' WHERE id_externo = 'ted:2-2026'")

    emparejar_rectificaciones_ted({"p": ["ted:1-2026", "ted:2-2026"]})

    assert _marcas() == {}


def test_si_la_vigente_se_empareja_despues_las_viejas_van_con_ella(bd) -> None:
    """El expediente llega cuando el aviso ya salió de la ventana: nadie repasa las viejas."""
    _guardar("EXP-R", "2026-07-01", fuente="placsp")
    _guardar("ted:1-2026", "2026-07-01")
    _guardar("ted:2-2026", "2026-08-01")
    emparejar_rectificaciones_ted({"p": ["ted:1-2026", "ted:2-2026"]})

    marcar_duplicados_por_referencia([("ted:2-2026", "EXP-R", "k", 1.0, "confirmed")])

    assert _marcas() == dict.fromkeys(("ted:1-2026", "ted:2-2026"), ("EXP-R", "confirmed"))


def test_la_adjudicacion_no_es_una_version_y_ninguna_marca_lleva_a_una_escondida(bd) -> None:
    """Un ``can-*`` trae sus adjudicaciones: esconderlo las sacaría de las métricas."""
    _guardar("ted:1-2026", "2026-07-01")
    _guardar("ted:2-2026", "2026-08-01")
    _guardar("ted:3-2026", "2026-09-01", estado="RES")
    _marcar("ted:3-2026", "ted:1-2026", "pending")

    emparejar_rectificaciones_ted({"p": ["ted:1-2026", "ted:2-2026", "ted:3-2026"]})

    assert _marcas() == {
        "ted:1-2026": ("ted:2-2026", "confirmed"),
        "ted:3-2026": ("ted:2-2026", "pending"),
    }


class _Respuesta:
    def __init__(self, avisos: list[dict[str, Any]]) -> None:
        self._avisos = avisos

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {"notices": self._avisos}


class _Api:
    """Contesta por número de anuncio y por BT-04, como la API de TED."""

    def __init__(self, procedimientos: dict[str, list[str]]) -> None:
        self.procedimientos = procedimientos
        self.consultas: list[str] = []

    def post(self, url: str, json: dict[str, Any], timeout: float) -> _Respuesta:
        self.consultas.append(json["query"])
        campo, _, resto = json["query"].partition(" IN (")
        pedidos = set(resto.partition(")")[0].split())
        return _Respuesta(
            [
                {"publication-number": numero, "procedure-identifier": proc.upper()}
                for proc, numeros in self.procedimientos.items()
                for numero in numeros
                if (proc if campo == "procedure-identifier" else numero) in pedidos
            ]
        )


def test_las_versiones_de_cada_procedimiento_se_piden_a_la_api(monkeypatch) -> None:
    """Las viejas ya salieron de la ventana de la pasada, y BT-04 no se guarda."""
    from scraper.connectors import ted

    monkeypatch.setattr(ted, "_PAGE_SIZE", 2)
    monkeypatch.setattr(ted, "_PAGE_PAUSE_S", 0)
    api = _Api({"p-1": ["11-2026", "22-2026"], "p-2": ["33-2026"], "p-3": ["44-2026", "55-2026"]})
    recibidos: dict[str, list[str]] = {}
    monkeypatch.setattr("services.dedupe.emparejar_rectificaciones_ted", recibidos.update)

    ted.TedConnector(session=api).emparejar_rectificaciones(["p-3", "p-1", "p-2", "p-1"])

    assert api.consultas == [
        "procedure-identifier IN (p-1 p-2) AND notice-type IN (cn*)",
        "procedure-identifier IN (p-3) AND notice-type IN (cn*)",
    ]
    assert recibidos == {
        "p-1": ["ted:11-2026", "ted:22-2026"],
        "p-2": ["ted:33-2026"],
        "p-3": ["ted:44-2026", "ted:55-2026"],
    }


def test_la_rectificacion_de_una_convocatoria_seguida_entra_aunque_sea_de_otro_sector(
    bd, monkeypatch
) -> None:
    """Llega con otro número: quien sigue la primera se quedaría con el plazo viejo."""
    from scraper.connectors import ted

    monkeypatch.setattr(ted, "_PAGE_PAUSE_S", 0)
    api = _Api({"p": ["111111-2026", "222222-2026"]})
    rectificacion = {
        "publication-number": "222222-2026",
        "procedure-identifier": "P",
        "classification-cpv": ["60112000", "72267000"],
        "description-proc": None,
    }
    _guardar("ted:111111-2026", "2026-07-01")

    assert parsear_ted(rectificacion, ted.TedConnector(session=api)) is None
    with connect() as c:
        c.execute(
            "INSERT INTO follows (user_key, target_type, target_id, kind) "
            "VALUES ('uk', 'licitacion', 'ted:111111-2026', 'seguir')"
        )
    parsed = parsear_ted(rectificacion, ted.TedConnector(session=api))
    assert parsed.licitacion.id_externo == "ted:222222-2026"


def test_el_reproceso_empareja_lo_que_ya_estaba_guardado(bd, monkeypatch) -> None:
    from scheduler.reprocesos import _rectificaciones_ted
    from scraper.connectors import ted

    monkeypatch.setattr(ted, "_PAGE_PAUSE_S", 0)
    api = _Api({"p": ["111111-2026", "222222-2026"]})
    monkeypatch.setattr(ted.requests, "Session", lambda: api)
    _guardar("ted:111111-2026", "2026-07-01")
    _guardar("ted:222222-2026", "2026-09-01")

    avance = _rectificaciones_ted("")

    assert avance.contadores == {"evaluadas": 2, "escondidas": 1}
    assert _marcas() == {"ted:111111-2026": ("ted:222222-2026", "confirmed")}
    assert _rectificaciones_ted(avance.cursor).terminado
