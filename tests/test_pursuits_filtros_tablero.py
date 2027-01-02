"""El tablero de oportunidades filtra en servidor: texto, etiqueta, responsable y plazo.

Con los filtros en el ``WHERE``, el ``total`` es el del conjunto filtrado y no el
de la página. El plazo es el del expediente (``fecha_limite``) y solo cuenta para
oportunidades **abiertas y sin presentar**, el mismo criterio que la carga del
equipo en Dirección (``services/carga_equipo.py``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import pytest

from db.database import connect
from services.pursuits import ventana_de_plazo
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, crear_equipo, exigir, mover, navegador

pytestmark = pytest.mark.usefixtures("kdf_barato")


@dataclass(frozen=True)
class Equipo:
    """Una organización de dos: Ana (dueña) y Luis (miembro)."""

    ana: Sesion
    luis: Sesion
    oid: int
    pursuits: dict[str, int]

    def tablero(self, **filtros: object) -> tuple[set[str], int]:
        return _tablero(self.ana, self.oid, **filtros)


def _dia(desplazamiento: int) -> str:
    return (datetime.now(UTC) + timedelta(days=desplazamiento)).strftime("%Y-%m-%dT10:00:00+00:00")


def _tablero(sesion: Sesion, oid: int, **filtros: object) -> tuple[set[str], int]:
    cuerpo = exigir(sesion.get("/pursuits", params={"organization_id": oid, **filtros}))
    return {item["licitacion_id"] for item in cuerpo["items"]}, int(cuerpo["total"])


@pytest.fixture
def equipo(client) -> Equipo:
    """Cinco oportunidades con plazos distintos; la del mes es de Luis."""
    ana = abrir_sesion("ana@example.com", client, nombre="Ana Ruiz")
    luis = abrir_sesion("luis@example.com", navegador(), nombre="Luis Gómez")
    oid = crear_equipo(ana, "Integradora", member=luis)

    pursuits: dict[str, int] = {}
    for lic, titulo, dias in (
        ("EXP-TB-VENCIDA", "Gestión de nóminas", -3),
        ("EXP-TB-PRESENTADA", "Portal del empleado", -2),
        ("EXP-TB-SEMANA", "Soporte SAP Basis", 3),
        ("EXP-TB-MES", "Migración a la nube", 20),
        ("EXP-TB-LEJOS", "Licencias de ofimática", 60),
    ):
        sembrar_licitacion(lic, titulo, fecha_limite=_dia(dias))
        pursuits[lic] = abrir_oportunidad(ana, lic, oid)["id"]
    mover(ana, pursuits["EXP-TB-MES"], oid=oid, responsible_user_id=luis.user_id)

    # Por SQL y no por el embudo: aquí se prueba el filtro, y el embudo es CU-05.
    with connect() as conn:
        conn.execute(
            "UPDATE pursuits SET status = 'submitted' WHERE id = %s",
            (pursuits["EXP-TB-PRESENTADA"],),
        )
    return Equipo(ana=ana, luis=luis, oid=oid, pursuits=pursuits)


def test_plazo_vencido_7_y_30_dias(equipo) -> None:
    # La presentada también tiene el plazo pasado y no cuenta: ya no pide nada.
    assert equipo.tablero(plazo="vencido") == ({"EXP-TB-VENCIDA"}, 1)
    assert equipo.tablero(plazo="7d") == ({"EXP-TB-SEMANA"}, 1)
    assert equipo.tablero(plazo="30d") == ({"EXP-TB-SEMANA", "EXP-TB-MES"}, 2)
    assert equipo.tablero()[1] == 5


def test_texto_por_titulo_referencia_y_responsable(equipo) -> None:
    # Sin acentos ni mayúsculas, como se escribe deprisa.
    assert equipo.tablero(q="NOMINAS")[0] == {"EXP-TB-VENCIDA"}
    assert equipo.tablero(q="tb-semana")[0] == {"EXP-TB-SEMANA"}
    assert equipo.tablero(q="gomez")[0] == {"EXP-TB-MES"}
    # `%` y `_` son texto, no comodines.
    assert equipo.tablero(q="%")[0] == set()


def test_responsable_y_plazo_se_combinan(equipo) -> None:
    de_luis = equipo.tablero(responsible_user_id=equipo.luis.user_id, plazo="30d")
    assert de_luis == ({"EXP-TB-MES"}, 1)
    de_ana, _ = equipo.tablero(responsible_user_id=equipo.ana.user_id, plazo="30d")
    assert de_ana == {"EXP-TB-SEMANA"}


def test_cada_cifra_de_la_carga_abre_en_el_tablero_las_mismas(equipo) -> None:
    """CU-24: «3 plazos vencidos» enlaza al tablero, y allí tienen que salir tres."""
    with connect() as conn:
        conn.execute(
            "UPDATE pursuits SET responsible_user_id = NULL WHERE id = %s",
            (equipo.pursuits["EXP-TB-LEJOS"],),
        )
        conn.execute(
            "UPDATE pursuits SET next_action = 'Pedir visita', next_action_due = %s WHERE id = %s",
            (_dia(-1)[:10], equipo.pursuits["EXP-TB-SEMANA"]),
        )
    carga = equipo.ana.get("/pursuits/direccion/carga", params={"organization_id": equipo.oid})
    responsables = {r["user_id"]: r for r in exigir(carga)["responsables"]}
    assert set(responsables) == {equipo.ana.user_id, equipo.luis.user_id, None}

    for user_id, persona in responsables.items():
        quien = {"responsible_user_id": user_id} if user_id else {"sin_responsable": True}
        for cifra, filtro in (
            ("abiertas", {}),
            ("presentadas", {"status": "submitted"}),
            ("plazos_proximos", {"plazo": "14d"}),
            ("plazos_vencidos", {"plazo": "vencido"}),
            ("sin_proxima_accion", {"accion": "sin_accion"}),
            ("acciones_vencidas", {"accion": "vencida"}),
        ):
            _, total = equipo.tablero(**quien, **filtro)
            assert total == persona[cifra], (persona["nombre"], cifra)
    ana = responsables[equipo.ana.user_id]
    assert (ana["plazos_vencidos"], ana["plazos_proximos"], ana["acciones_vencidas"]) == (1, 1, 1)


def test_las_que_direccion_no_puede_sumar_se_abren_en_el_tablero(equipo) -> None:
    """CU-24: «3 abiertas sin importe no suman» enlaza al tablero con esas tres."""
    ids = equipo.pursuits
    with connect() as conn:
        # Con base sin IVA solo una; otra tiene precio ofertado y una tercera está cerrada.
        conn.execute(
            "UPDATE licitaciones SET importe_base_sin_iva = 90000, importe_tipo = 'sin_iva' "
            "WHERE id_externo = 'EXP-TB-MES'"
        )
        conn.execute(
            "UPDATE pursuits SET offer_price_eur = 80000 WHERE id = %s", (ids["EXP-TB-LEJOS"],)
        )
    sembrar_licitacion("EXP-TB-CERRADA", "Ya perdida")
    cerrada = abrir_oportunidad(equipo.ana, "EXP-TB-CERRADA", equipo.oid)["id"]
    with connect() as conn:
        conn.execute(
            "UPDATE pursuits SET status = 'lost', outcome = 'lost' WHERE id = %s", (cerrada,)
        )

    # La del plazo vencido no está: Dirección la deja fuera por eso, no por el importe.
    sin_importe = equipo.tablero(sin_importe=True)
    assert sin_importe == ({"EXP-TB-PRESENTADA", "EXP-TB-SEMANA"}, 2)
    cuadro = exigir(equipo.ana.get("/pursuits/direccion", params={"organization_id": equipo.oid}))
    assert cuadro["pipeline_sin_importe"] == sin_importe[1]
    assert cuadro["pipeline_plazo_vencido"] == 1
    assert equipo.tablero(sin_importe=True, plazo="7d") == ({"EXP-TB-SEMANA"}, 1)


def test_etiqueta_de_la_organizacion(equipo) -> None:
    en = {"organization_id": equipo.oid}
    nueva = {"nombre": "Prioritaria", "color": "#059669"}
    prioritaria = exigir(equipo.ana.post("/etiquetas", params=en, json=nueva), 201)["id"]
    for lic in ("EXP-TB-MES", "EXP-TB-LEJOS"):
        objeto = {"objeto_tipo": "oportunidad", "objeto_id": str(equipo.pursuits[lic])}
        aplicada = {"etiqueta_id": prioritaria, **objeto}
        exigir(equipo.ana.post("/etiquetas/aplicar", params=en, json=aplicada))

    assert equipo.tablero(etiqueta=prioritaria) == ({"EXP-TB-MES", "EXP-TB-LEJOS"}, 2)
    assert equipo.tablero(etiqueta=prioritaria, plazo="30d") == ({"EXP-TB-MES"}, 1)

    # Otra organización con la misma etiqueta en la mano no ve nada: el `EXISTS`
    # cruza la etiqueta con la organización de la oportunidad.
    bea = abrir_sesion("bea@example.com", navegador())
    sembrar_licitacion("EXP-TB-BEA", "Otra organización")
    abrir_oportunidad(bea, "EXP-TB-BEA")
    assert _tablero(bea, bea.organization_id, etiqueta=prioritaria) == (set(), 0)


def test_el_tablero_lleva_el_importe_del_expediente_o_el_del_lote(client) -> None:
    """Con el del expediente, dos lotes del mismo pliego enseñarían cada uno el importe entero."""
    ana = abrir_sesion("ana@example.com", client)
    ids: dict[str, int] = {}
    for lic, importe in (
        ("EXP-IMP-ENTERO", 250_000.0),
        ("EXP-IMP-LOTE", 900_000.0),
        ("EXP-IMP-SIN", None),
        ("EXP-IMP-LOTE-SIN", 700_000.0),
    ):
        sembrar_licitacion(lic, "Soporte", importe=importe)
        ids[lic] = abrir_oportunidad(ana, lic)["id"]
    with connect() as conn:
        conn.execute(
            "INSERT INTO lotes (licitacion_id, numero, importe, fecha_extraccion) "
            "VALUES ('EXP-IMP-LOTE', '2', 120000, '2026-09-01T08:00:00+00:00')"
        )
        # Un lote del que no se sabe el importe no hereda el del expediente.
        for lic, lote in (("EXP-IMP-LOTE", "2"), ("EXP-IMP-LOTE-SIN", "9")):
            conn.execute("UPDATE pursuits SET lote_numero = %s WHERE id = %s", (lote, ids[lic]))

    tablero = exigir(ana.get("/pursuits", params={"organization_id": ana.organization_id}))
    assert {i["licitacion_id"]: i["tender_importe"] for i in tablero["items"]} == {
        "EXP-IMP-ENTERO": 250_000.0,
        "EXP-IMP-LOTE": 120_000.0,
        "EXP-IMP-SIN": None,
        "EXP-IMP-LOTE-SIN": None,
    }


def test_los_limites_de_los_parametros(client) -> None:
    ana = abrir_sesion("ana@example.com", client)
    exigir(ana.get("/pursuits", params={"plazo": "mañana"}), 422)
    # El tope de página que anuncia la ruta tiene que caber también en el DTO de respuesta.
    assert exigir(ana.get("/pursuits", params={"limit": 500}))["limit"] == 500


@pytest.mark.parametrize(
    ("plazo", "ventana"),
    [
        (None, (None, None)),
        ("vencido", (None, "2026-10-12")),
        # El techo es exclusivo: «7 días» incluye el día séptimo entero.
        ("7d", ("2026-10-12", "2026-10-20")),
        ("30d", ("2026-10-12", "2026-11-12")),
    ],
)
def test_ventana_de_plazo_cuenta_dias_peninsulares_inclusive(plazo, ventana) -> None:
    assert ventana_de_plazo(plazo, hoy=date(2026, 10, 12)) == ventana
