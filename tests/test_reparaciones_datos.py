"""Las reparaciones que borran historial y eventos o sacan filas del radar.

Cada una lleva su simulacro: se le hace escribir mal a propósito y tiene que dejar las
tablas como estaban y darse por descartada, sin que nadie la pare.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import patch

import pytest

from db import diario_reparaciones
from db.connection import _PgConnAdapter
from db.database import connect
from db.diario_reparaciones import Deshecho, borrar, cambiar
from db.events import append_domain_event
from db.reparaciones_datos import eventos_de_primer_plazo, siguen_en_el_radar
from db.repositories.dedupe import marcar_duplicados
from db.repositories.feedback import FUENTE_REVISION_TI, FeedbackRepository
from db.repositories.ml_dataset import filas_pendientes_ml_tecnologias, guardar_scores_tecnologia
from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
from db.retention import purgar_por_fecha
from db.sql_fragments import (
    UNIVERSO_AVISO_MODIFICACION,
    UNIVERSO_FICHA_RETIRADA,
    UNIVERSO_OTRO_SECTOR,
)
from scheduler import reparacion_protegida
from scheduler.reparacion_protegida import DiarioCaducado, Protegida
from scheduler.reprocesos import main, protegidas
from scraper.puerta_tecnologica import MOTIVO_OTRO_CPV_TI
from tests.recorridos import insertar
from tests.test_reparacion_protegida import noche, noches
from tests.test_ruido_importe_pg import _A, _evento, _historial, _sembrar, _snapshot
from tests.usuarios import crear_organizacion

TABLAS = {
    "licitaciones": "id_externo",
    "adjudicaciones": "id",
    "licitaciones_history": "id",
    "contrato_eventos": "id",
    "licitacion_tecnologia_score": "licitacion_id, tecnologia",
}
AVISO, FICHA = "ted:786-2026", "pscp:vieja"
HELICOPTEROS = "placsp:10000140086701:2026SP0339010200000566"


def filas(sql: str, *parametros: object) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [tuple(f) for f in c.execute(sql, parametros).fetchall()]


def foto() -> dict[str, list[tuple[Any, ...]]]:
    return {t: filas(f"SELECT * FROM {t} ORDER BY {k}") for t, k in TABLAS.items()}  # noqa: S608 -- constantes


def _licitacion(
    c: _PgConnAdapter, id_externo: str, fuente: str, universo: str | None, marca: str | None = None
) -> None:
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion, importe, "
        "tecnologia, inclusion_reason, analysis_universe, fecha_actualizacion_fuente) "
        "VALUES (%s, 'Soporte SAP', %s, '2026-01-02', 1234.56, 'SAP', 'cpv_ti_universe', %s, %s)",
        (id_externo, fuente, universo, marca),
    )
    c.execute(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, fecha_extraccion) "
        "VALUES (%s, 'Acme', 1000.1, '2026-01-02')",
        (id_externo,),
    )
    c.execute(
        "INSERT INTO licitacion_tecnologia_score "
        "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
        "VALUES (%s, 'SAP', 0.9, 0.5, '2026-01-02')",
        (id_externo,),
    )


@pytest.fixture
def dia() -> Iterator[list[str]]:
    hoy = ["2027-01-01"]
    with patch.object(reparacion_protegida, "_hoy", lambda: hoy[0]):
        yield hoy


@pytest.fixture(autouse=True)
def sembrado(tmp_db: object) -> dict[str, int]:
    """Una fila mala de cada clase, y al lado las que se le parecen y están bien."""
    with connect() as c:
        ids = _sembrar(c)
        for tipo, campo, antes in (
            ("prorroga", "fecha_fin", None),
            ("modificacion", "duracion_valor", ""),
            ("prorroga", "fecha_fin", "2026-01-01"),
        ):
            c.execute(
                "INSERT INTO contrato_eventos "
                "(licitacion_id, tipo, fecha, campo, valor_antes, valor_despues) "
                "VALUES (%s, %s, '2026-08-10', %s, %s, '2027-01-01')",
                (_A, tipo, campo, antes),
            )
        _licitacion(c, AVISO, "ted", "technology_observed")
        _licitacion(c, "ted:buena", "ted", "technology_observed")
        c.execute(
            "INSERT INTO contrato_modificaciones (clave, fuente, licitacion_id, fecha_extraccion) "
            "VALUES (%s, 'ted', 'ted:buena', '2026-01-02')",
            (AVISO,),
        )
        _licitacion(c, FICHA, "pscp", None)
        _licitacion(c, "pscp:viva", "pscp", None, "2026-01-02")
        _licitacion(c, "pscp:negativa", "pscp", "sap_training_negatives")
        for id_externo, fuente, cpv, titulo in (
            (HELICOPTEROS, "placsp", "50212000", "Modernización y desarrollo evolutivo NH90"),
            ("placsp:1:licencias", "placsp", "39000000", "95 licencias Microsoft 365 Business"),
            ("placsp:1:software", "placsp", "72267000", "Desarrollo evolutivo de la web"),
            ("placsp_menores:1:web", "placsp_menores", "45259000", "Hosting de la web"),
        ):
            _licitacion(c, id_externo, fuente, "technology_observed")
            c.execute(
                "UPDATE licitaciones SET cpv = %s, titulo = %s WHERE id_externo = %s",
                (cpv, titulo, id_externo),
            )
    return ids


def _borra_sin_eventos(conn: _PgConnAdapter, ids: list[Any]) -> dict[str, int]:
    return {"historial": borrar(conn, "licitaciones_history", "t.id = ANY(%s)", (ids,))}


def _borra_de_mas(conn: _PgConnAdapter, ids: list[Any]) -> dict[str, int]:
    return {"eventos": borrar(conn, "contrato_eventos", "t.licitacion_id = %s", (_A,))}


def _pierde_el_importe(conn: _PgConnAdapter, ids: list[Any]) -> dict[str, int]:
    valores = {"analysis_universe": UNIVERSO_FICHA_RETIRADA, "importe": None}
    return {"filas": cambiar(conn, "licitaciones", valores, "t.id_externo = ANY(%s)", (ids,))}


def _la_deja_en_el_radar(conn: _PgConnAdapter, ids: list[Any]) -> dict[str, int]:
    valores = {"analysis_universe": UNIVERSO_AVISO_MODIFICACION}
    return {"filas": cambiar(conn, "licitaciones", valores, "t.id_externo = ANY(%s)", (ids,))}


SIMULACROS = {
    "historial-importe": _borra_sin_eventos,
    "eventos-plazo": _borra_de_mas,
    "pscp-huerfanas": _pierde_el_importe,
    "avisos-modificacion": _la_deja_en_el_radar,
    "otro-sector": _la_deja_en_el_radar,
}


def test_todas_tienen_simulacro() -> None:
    # La de separar empresas tiene el suyo en tests/test_empresas_dudosas_integration.py.
    assert set(SIMULACROS) == set(protegidas()) - {"separar-empresas"}


@pytest.mark.parametrize("nombre", SIMULACROS)
def test_simulacro_escribe_mal_y_se_deshace_sola(nombre: str, dia: list[str]) -> None:
    antes = foto()
    mala: Protegida[Any] = replace(protegidas()[nombre], aplicar=SIMULACROS[nombre])
    with patch("scheduler.reparacion_protegida.notify") as aviso:
        noches(mala, dia)
    assert foto() == antes
    estado = mala.estado()
    assert estado is not None and estado.descartada
    aviso.assert_called_once()


@pytest.mark.parametrize("nombre", SIMULACROS)
def test_repara_y_se_puede_deshacer(nombre: str, dia: list[str]) -> None:
    antes = foto()
    operacion = protegidas()[nombre]
    assert operacion.pendientes()
    noches(operacion, dia)
    estado = operacion.estado()
    assert estado is not None
    assert (operacion.pendientes(), estado.apartadas) == ([], {})
    assert foto() != antes

    assert operacion.deshacer().conservadas == 0
    assert foto() == antes


@pytest.mark.parametrize("nombre", SIMULACROS)
def test_pasados_los_30_dias_se_deshace_entera_o_se_niega(nombre: str, dia: list[str]) -> None:
    antes = foto()
    operacion = protegidas()[nombre]
    noches(operacion, dia)
    reparado = foto()
    with connect() as c:
        c.execute("UPDATE diario_reparaciones SET registrado_at = now() - interval '31 days'")
    purgar_por_fecha([("diario_reparaciones", "registrado_at", 30)], dlq_days=0, apply=True)

    if nombre in ("pscp-huerfanas", "avisos-modificacion", "otro-sector"):
        # De lo que se cambió en la fila ya no hay copia: tampoco vuelve su etiqueta.
        with pytest.raises(DiarioCaducado):
            operacion.deshacer()
        assert main(["--deshacer", nombre]) == 1
        assert foto() == reparado
        estado = operacion.estado()
        assert estado is not None and not estado.descartada
    else:
        assert main(["--deshacer", nombre]) == 0
        assert foto() == antes
        # Repetirlo no es una purga: es que no queda nada.
        assert operacion.deshacer() == Deshecho(0, 0)


def test_deshacer_cortado_a_medias_se_termina_aunque_caduque_lo_ya_deshecho(
    dia: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    antes = foto()
    operacion = protegidas()["historial-importe"]
    noches(operacion, dia)
    deshacer_transaccion = diario_reparaciones._deshacer_transaccion
    llamadas: list[int] = []

    def _se_corta_en_la_segunda(*args: Any) -> set[int]:
        llamadas.append(1)
        if len(llamadas) == 2:
            raise SystemExit
        return deshacer_transaccion(*args)

    with monkeypatch.context() as m:
        m.setattr(diario_reparaciones, "_deshacer_transaccion", _se_corta_en_la_segunda)
        with pytest.raises(SystemExit):
            operacion.deshacer()
    assert foto() != antes
    with connect() as c:
        c.execute("UPDATE diario_reparaciones SET registrado_at = now() - interval '31 days'")
    purgar_por_fecha([("diario_reparaciones", "registrado_at", 30)], dlq_days=0, apply=True)

    assert operacion.deshacer().revertidas
    assert foto() == antes


def test_un_ensayo_deshecho_que_caduca_no_impide_deshacer(dia: list[str]) -> None:
    """Lo deshecho caduca siempre; lo que la pasada buena borró del historial, no."""
    antes = foto()
    buena = protegidas()["historial-importe"]
    noche(buena)
    assert foto() != antes
    with connect() as c:
        # El ensayo acabó mal: una de sus dos filas no pasó la comprobación.
        c.execute(
            "UPDATE registros_mantenimiento "
            'SET datos = datos || \'{"ensayada": false, "apartadas": {"0": 1}}\''
        )
    dia[0] = "2027-01-02"
    noche(buena, "en curso")
    assert foto() == antes
    for dia[0] in ("2027-01-03", "2027-01-04", "2027-01-05"):
        noche(buena, "en curso")
    with connect() as c:
        c.execute("UPDATE diario_reparaciones SET registrado_at = now() - interval '31 days'")
    purgar_por_fecha([("diario_reparaciones", "registrado_at", 30)], dlq_days=0, apply=True)
    assert buena.deshacer().revertidas
    assert foto() == antes


def test_el_historial_pierde_solo_el_ruido_y_sus_eventos(
    sembrado: dict[str, int],
    dia: list[str],
) -> None:
    noches(protegidas()["historial-importe"], dia)
    quedan = [f[0] for f in filas("SELECT id FROM licitaciones_history ORDER BY id")]
    assert quedan == sorted(sembrado[k] for k in ("a2", "b1", "c1"))
    assert filas("SELECT history_id FROM contrato_eventos WHERE history_id IS NOT NULL") == [
        (sembrado["a2"],),
        (sembrado["b1"],),
    ]


def test_un_cambio_pequeno_posterior_a_v156_no_es_ruido(sembrado: dict[str, int]) -> None:
    """Desde entonces el detector ya tolera el redondeo: si dejó fila, la fuente lo cambió."""
    ruido = protegidas()["historial-importe"].pendientes()
    with connect() as c:
        c.execute("UPDATE licitaciones SET importe = 1000005.0 WHERE id_externo = 'ted:buena'")
        nueva = _historial(c, "ted:buena", _snapshot("ted:buena", 1000000.0), "importe")
        c.execute(
            "UPDATE licitaciones_history SET captured_at = '2026-11-07T10:00:00+00:00' "
            "WHERE id = %s",
            (nueva,),
        )
    assert protegidas()["historial-importe"].pendientes() == ruido


def test_un_evento_de_otra_clase_aparta_su_fila_de_historial(
    sembrado: dict[str, int],
    dia: list[str],
) -> None:
    """Borrarla dejaría el evento citando una fila que no existe."""
    with connect() as c:
        _evento(c, sembrado["a3"], _A, "anulacion", "estado")
    operacion = protegidas()["historial-importe"]
    # Con el ensayo hecho: un fallo de uno sobre uno la descartaría entera.
    with patch.object(type(operacion), "_cerrar_ensayo", _ensayo_bueno):
        noches(operacion, dia)
    assert operacion.pendientes() == [sembrado["a3"]]


def _ensayo_bueno(self: Protegida[Any], estado: Any) -> Any:
    estado.ensayada = True
    return self._pausar(estado)


def test_un_plazo_ampliado_conserva_su_evento(dia: list[str]) -> None:
    assert len(eventos_de_primer_plazo()) == 2
    noches(protegidas()["eventos-plazo"], dia)
    assert filas("SELECT valor_antes FROM contrato_eventos WHERE campo = 'fecha_fin'") == [
        ("2026-01-01",)
    ]


def _de_otro_sector(*ids: str) -> None:
    """Filas del radar que la regla sacaría si nada las sostuviera."""
    with connect() as c:
        for id_externo in ids:
            _licitacion(c, id_externo, id_externo.split(":")[0], "technology_observed")
            c.execute(
                "UPDATE licitaciones SET cpv = '60112000', titulo = 'Desarrollo evolutivo' "
                "WHERE id_externo = %s",
                (id_externo,),
            )


def test_lo_que_una_persona_sigue_o_reviso_como_ti_no_sale() -> None:
    """Fuera del radar dejaría de actualizarse sin avisar a nadie."""
    con_trabajo = (
        *("placsp:1:seguida", "placsp:1:oportunidad", "placsp:1:revisada", "ted:1-2026"),
        "placsp:1:avisada",
    )
    _de_otro_sector(*con_trabajo, "placsp:1:corregida", "ted:de-la-seguida")
    with connect() as c:
        c.execute(
            "INSERT INTO follows (user_key, target_type, target_id, kind) VALUES "
            "('uk', 'licitacion', 'placsp:1:seguida', 'seguir'), "
            "('uk', 'licitacion', 'ted:1-2026', 'seguir')"
        )
    organizacion = crear_organizacion("otro-sector")
    append_domain_event(
        "watchlist_rule.matched",
        1,
        "watchlist_rule",
        {
            "rule_id": 1,
            "user_key": "uk",
            "total_matches": 2,
            "licitaciones": ["placsp:1:otra", "placsp:1:avisada"],
        },
        organization_id=organizacion,
    )
    insertar(
        "pursuits",
        organization_id=organizacion,
        licitacion_id="placsp:1:oportunidad",
        status="identified",
        created_at="2026-09-01",
        updated_at="2026-09-01",
    )
    for expediente, relevante in (
        ("placsp:1:revisada", True),
        ("placsp:1:corregida", True),
        ("placsp:1:corregida", False),  # Vale la última revisión.
    ):
        FeedbackRepository().insert(
            expediente=expediente, relevante=relevante, nota="", source=FUENTE_REVISION_TI
        )
    # El aviso escondido detrás de la seguida es lo que la mantiene al día.
    marcar_duplicados([("ted:de-la-seguida", "placsp:1:seguida", "idEvl:S", 1.0, "confirmed")])
    assert protegidas()["otro-sector"].pendientes() == [HELICOPTEROS, "placsp:1:corregida"]


def test_la_que_tapa_a_otra_del_radar_no_sale_sea_de_la_fuente_que_sea() -> None:
    _de_otro_sector("placsp_agregadas:1:a", "placsp:1:b", "placsp:1:c", "placsp:1:d")
    with connect() as c:
        euskadi = "euskadi_rss_recent_technology_observed"
        _licitacion(c, "euskadi_rss:exp1", "euskadi_rss", euskadi)
        _licitacion(c, "pscp:1", "pscp", None)
    marcar_duplicados(
        [
            ("euskadi_rss:exp1", "placsp_agregadas:1:a", "carpeta_euskadi:exp1", 1.0, "confirmed"),
            ("pscp:1", "placsp:1:b", "expediente:b", 1.0, "pending"),
            # Las dos son de otro sector: salen juntas.
            ("placsp:1:d", "placsp:1:c", "misma_adjudicacion:placsp:1:c", 1.0, "confirmed"),
        ]
    )
    assert protegidas()["otro-sector"].pendientes() == [HELICOPTEROS, "placsp:1:c", "placsp:1:d"]


def test_el_aviso_escondido_detras_de_una_que_se_queda_no_sale() -> None:
    """Es quien refresca a la canónica, que entró por él y no es de otro sector."""
    evl = "https://contrataciondelestado.es/wps/poc?idEvl="
    _de_otro_sector("ted:por-marca", "ted:por-evl", "ted:de-una-retirada")
    with connect() as c:
        for id_externo in ("placsp:1:por-marca", "placsp:1:por-evl", "placsp:1:retirada"):
            _licitacion(c, id_externo, "placsp", "technology_observed")
            c.execute(
                "UPDATE licitaciones SET cpv = '79952000', tecnologia = NULL, "
                "inclusion_reason = 'referencia_ted' WHERE id_externo = %s",
                (id_externo,),
            )
        c.execute(
            "UPDATE licitaciones SET analysis_universe = %s WHERE id_externo = 'placsp:1:retirada'",
            (UNIVERSO_OTRO_SECTOR,),
        )
        c.execute(
            "DELETE FROM licitacion_tecnologia_score WHERE licitacion_id = 'placsp:1:retirada'"
        )
        for id_externo, url in (
            ("ted:por-evl", f"{evl}A%2fB%3d"),
            ("placsp:1:por-evl", f"{evl}A%2FB%3D"),
        ):
            c.execute("UPDATE licitaciones SET url = %s WHERE id_externo = %s", (url, id_externo))
    marcar_duplicados(
        [
            ("ted:por-marca", "placsp:1:por-marca", "idEvl:M", 1.0, "confirmed"),
            ("ted:de-una-retirada", "placsp:1:retirada", "idEvl:R", 1.0, "confirmed"),
        ]
    )
    assert protegidas()["otro-sector"].pendientes() == [HELICOPTEROS, "ted:de-una-retirada"]


def test_la_que_entro_por_otro_cpv_de_informatica_no_sale() -> None:
    """La fila solo guarda el principal: lo que la sostiene es el motivo."""
    _de_otro_sector("placsp:1:varios-cpv")
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET inclusion_reason = %s WHERE id_externo = %s",
            (MOTIVO_OTRO_CPV_TI, "placsp:1:varios-cpv"),
        )
    assert protegidas()["otro-sector"].pendientes() == [HELICOPTEROS]


def test_el_expediente_de_un_aviso_ted_que_se_queda_no_sale() -> None:
    """El aviso está escondido detrás: sin el expediente no quedaría ninguna de las dos."""
    evl = "https://contrataciondelestado.es/wps/poc?idEvl="
    ajeno, propio = "50711000", "72267000"
    with connect() as c:
        for id_externo, cpv, url in (
            ("placsp:1:por-marca", ajeno, None),
            ("ted:por-marca", propio, None),
            ("placsp:1:por-evl", ajeno, f"{evl}A%2FB%3D"),
            ("ted:por-evl", propio, f"{evl}A%2fB%3d"),
            # Estas dos salen juntas: el aviso es del mismo sector que su expediente.
            ("placsp:1:sale", ajeno, f"{evl}C"),
            ("ted:sale", ajeno, f"{evl}C"),
        ):
            _licitacion(c, id_externo, id_externo.split(":")[0], "technology_observed")
            c.execute(
                "UPDATE licitaciones SET cpv = %s, url = %s, titulo = 'Desarrollo evolutivo' "
                "WHERE id_externo = %s",
                (cpv, url, id_externo),
            )
    marcar_duplicados(
        [
            ("ted:por-marca", "placsp:1:por-marca", "expediente:1", 1.0, "confirmed"),
            ("ted:sale", "placsp:1:sale", "idEvl:C", 1.0, "confirmed"),
        ]
    )
    assert protegidas()["otro-sector"].pendientes() == [HELICOPTEROS, "placsp:1:sale", "ted:sale"]


@pytest.mark.parametrize(
    ("nombre", "retirada", "universo"),
    [
        ("avisos-modificacion", AVISO, UNIVERSO_AVISO_MODIFICACION),
        ("pscp-huerfanas", FICHA, UNIVERSO_FICHA_RETIRADA),
        ("otro-sector", HELICOPTEROS, UNIVERSO_OTRO_SECTOR),
    ],
)
def test_la_retirada_no_vuelve_al_radar(
    nombre: str,
    retirada: str,
    universo: str,
    dia: list[str],
) -> None:
    assert protegidas()[nombre].pendientes() == [retirada]
    noches(protegidas()[nombre], dia)
    assert filas(
        "SELECT id_externo, ml_tecnologias, importe FROM licitaciones WHERE analysis_universe = %s",
        universo,
    ) == [(retirada, None, 1234.56)]

    # Ni el modelo la puntúa otra vez ni el pliego le devuelve la etiqueta.
    pendientes = {f["id_externo"] for f in filas_pendientes_ml_tecnologias(force=True)}
    assert retirada not in pendientes and "ted:buena" in pendientes
    # Tampoco si leyó el lote antes de que se retirara y escribe después.
    guardar_scores_tecnologia(
        scores=[(retirada, "SAP", 0.99, 0.5), ("ted:buena", "SAP", 0.99, 0.5)], sin_score=[]
    )
    TecnologiaPliegoRepository().merge_many_with_lock(
        [retirada], lambda _id, _estado: {"pliego_scores": [("SAP", 0.99)], "threshold_aplicado": 0}
    )
    with connect() as c:
        assert siguen_en_el_radar(c, [retirada, "ted:buena"]) == ["ted:buena"]


def test_de_lo_que_se_borra_no_cuelga_nada_mas() -> None:
    """``borrar`` anota las filas de su tabla: un ``CASCADE`` se llevaría otras sin diario."""
    assert (
        filas(
            "SELECT conrelid::regclass::text FROM pg_constraint WHERE contype = 'f' "
            "AND confrelid = ANY(%s::regclass[])",
            ["contrato_eventos", "licitaciones_history", "licitacion_tecnologia_score"],
        )
        == []
    )


def test_sin_corrida_no_se_escribe() -> None:
    """Un cambio que el diario no podría deshacer no llega a la tabla."""
    escribir: tuple[Callable[[_PgConnAdapter], object], ...] = (
        lambda c: borrar(c, "contrato_eventos", "true"),
        lambda c: cambiar(c, "licitaciones", {"tecnologia": None}, "true"),
    )
    antes = foto()
    for escritura in escribir:
        with pytest.raises(Exception, match="corrida"), connect() as c:
            escritura(c)
    assert foto() == antes
