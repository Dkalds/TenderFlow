"""El motor de las reparaciones masivas, con una de juguete sobre ``empresas``."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import psycopg
import pytest

from db.connection import _PgConnAdapter
from db.database import connect
from db.diario_reparaciones import Cambio
from db.registros_mantenimiento import REPARACION, leer
from scheduler import reparacion_protegida
from scheduler.reparacion_protegida import Estado, Protegida
from scheduler.reprocesos import Avance, Reproceso, correr

pytestmark = pytest.mark.usefixtures("tmp_db")


class Juguete:
    """Renombra las empresas «pendiente». ``malas`` no pasan la comprobación."""

    def __init__(self, n: int) -> None:
        self.malas: set[int] = set()
        self.error: Exception | None = None
        with connect() as c:
            c.execute(
                "INSERT INTO empresas (nombre_canonico, es_ute, created_at, updated_at) "
                "SELECT 'pendiente', 0, '2026-01-01', '2026-01-01' FROM generate_series(1, %s)",
                (n,),
            )

    def pendientes(self) -> list[int]:
        with connect() as c:
            return [
                int(f[0])
                for f in c.execute(
                    "SELECT empresa_id FROM empresas WHERE nombre_canonico = 'pendiente' "
                    "ORDER BY empresa_id"
                ).fetchall()
            ]

    def aplicar(self, conn: _PgConnAdapter, ids: list[int]) -> dict[str, int]:
        conn.execute(
            "UPDATE empresas SET nombre_canonico = 'hecha' WHERE empresa_id = ANY(%s)", (ids,)
        )
        if self.error is not None:
            raise self.error
        return {"renombradas": len(ids)}

    def comprobar(self, _conn: _PgConnAdapter, ids: list[int], hechos: list[Cambio]) -> list[str]:
        assert len(hechos) == len(ids)
        return [f"la {i} está mal" for i in ids if i in self.malas]


@pytest.fixture
def dia() -> Iterator[list[str]]:
    """El día de hoy, que el test cambia con ``dia[0] = …``."""
    hoy = ["2027-01-01"]
    with patch.object(reparacion_protegida, "_hoy", lambda: hoy[0]):
        yield hoy


def protegida(juguete: Juguete, *, lote: int = 100, tope_noche: int = 3000) -> Protegida:
    return Protegida(
        nombre="juguete",
        version=1,
        pendientes=juguete.pendientes,
        aplicar=juguete.aplicar,
        comprobar=juguete.comprobar,
        lote=lote,
        tope_noche=tope_noche,
    )


def noche(operacion: Protegida, cursor: str = "") -> Avance:
    """Los trozos que ``correr`` daría esa noche."""
    while True:
        avance = operacion.trozo(cursor)
        cursor = avance.cursor
        if avance.terminado or avance.pausa:
            return avance


def noches(operacion: Protegida, dia: list[str], n: int = 9) -> Avance:
    """Noches seguidas hasta que acabe; falla si con ``n`` no basta."""
    cursor = ""
    for i in range(n):
        dia[0] = f"2027-02-{i + 1:02d}"
        avance = noche(operacion, cursor)
        cursor = avance.cursor
        if avance.terminado:
            return avance
    raise AssertionError("no termina")


def estado() -> Estado:
    registro = leer(REPARACION, "juguete:v1")
    assert registro is not None
    return Estado(**registro.datos)


def test_sin_pendientes_termina_sin_ensayar() -> None:
    assert noche(protegida(Juguete(0))).terminado
    assert estado().contadas == 0


def test_la_primera_noche_solo_ensaya_el_uno_por_ciento(dia: list[str]) -> None:
    juguete = Juguete(250)
    avance = noche(protegida(juguete))
    assert avance.pausa and not avance.terminado
    assert (estado().hechas, estado().ensayada) == (3, True)
    assert len(juguete.pendientes()) == 247
    # Volver a lanzarlo el mismo día no se salta la espera.
    assert noche(protegida(juguete), avance.cursor).pausa
    assert estado().hechas == 3


def test_el_ensayo_no_prueba_solo_las_mas_antiguas(dia: list[str]) -> None:
    juguete = Juguete(300)
    antes = juguete.pendientes()
    noche(protegida(juguete))
    hechas = set(antes) - set(juguete.pendientes())
    assert max(hechas) > antes[150]


def test_un_ensayo_cortado_acaba_la_noche_siguiente_sin_agrandarse(dia: list[str]) -> None:
    juguete = Juguete(400)
    operacion = protegida(juguete, lote=3)
    cursor = operacion.trozo("").cursor
    operacion.trozo(cursor)
    assert estado().hechas == 3
    dia[0] = "2027-01-02"
    noche(operacion, cursor)
    assert (estado().hechas, estado().ensayada) == (4, True)


def test_los_reintentos_tambien_respetan_el_tope_sin_perder_noches(dia: list[str]) -> None:
    juguete = Juguete(4)
    juguete.malas = set(juguete.pendientes())
    operacion, cursor = ya_ensayada(juguete, tope_noche=4)
    noche(operacion, cursor)
    operacion = protegida(juguete, tope_noche=2, lote=2)
    for dia[0], intentos in (("2027-01-02", [1, 1, 2, 2]), ("2027-01-03", [2, 2, 2, 2])):
        noche(operacion, cursor)
        assert sorted(estado().apartadas.values()) == intentos


def test_despues_respeta_el_tope_por_noche(dia: list[str]) -> None:
    operacion = protegida(Juguete(250), lote=40, tope_noche=100)
    hechas = []
    cursor = ""
    for dia[0] in ("2027-01-01", "2027-01-02", "2027-01-03", "2027-01-04"):
        avance = noche(operacion, cursor)
        cursor = avance.cursor
        hechas.append(estado().hechas)
    assert hechas == [3, 103, 203, 250]
    assert avance.terminado


def ya_ensayada(juguete: Juguete, **kw: int) -> tuple[Protegida, str]:
    operacion = protegida(juguete, **kw)
    avance = operacion.trozo("")
    reparacion_protegida._guardar(
        "juguete:v1", Estado(contadas=len(juguete.pendientes()), ensayada=True)
    )
    return operacion, avance.cursor


def test_un_lote_malo_no_deja_nada_y_solo_aparta_al_culpable(dia: list[str]) -> None:
    juguete = Juguete(100)
    mala = juguete.pendientes()[6]
    juguete.malas = {mala}
    operacion, cursor = ya_ensayada(juguete)

    operacion.trozo(cursor)
    assert (estado().hechas, estado().apartadas) == (99, {str(mala): 1})
    assert juguete.pendientes() == [mala]
    with connect() as c:
        # Lo que se deshizo con el lote tampoco queda en el diario.
        assert c.execute("SELECT count(*) FROM diario_reparaciones").fetchone()[0] == 99


def test_la_apartada_se_reintenta_otra_noche_y_se_deja(dia: list[str]) -> None:
    juguete = Juguete(5)
    mala = juguete.pendientes()[0]
    juguete.malas = {mala}
    operacion, cursor = ya_ensayada(juguete)
    assert noche(operacion, cursor).pausa
    assert estado().apartadas == {str(mala): 1}

    dia[0] = "2027-01-02"
    assert noche(operacion, cursor).terminado
    assert (estado().hechas, estado().apartadas) == (4, {str(mala): 2})


def test_la_apartada_que_sale_a_la_segunda_deja_de_estarlo(dia: list[str]) -> None:
    juguete = Juguete(5)
    juguete.malas = {juguete.pendientes()[0]}
    operacion, cursor = ya_ensayada(juguete)
    noche(operacion, cursor)
    juguete.malas = set()
    dia[0] = "2027-01-02"
    assert noche(operacion, cursor).terminado
    assert (estado().hechas, estado().apartadas) == (5, {})


def test_un_corte_de_conexion_no_aparta_a_nadie(dia: list[str]) -> None:
    juguete = Juguete(5)
    juguete.error = psycopg.OperationalError("server closed the connection")
    operacion, cursor = ya_ensayada(juguete)
    with pytest.raises(psycopg.OperationalError):
        operacion.trozo(cursor)
    assert (estado().hechas, estado().apartadas) == (0, {})
    assert len(juguete.pendientes()) == 5


def test_la_que_no_cabe_en_el_tiempo_se_aparta(dia: list[str]) -> None:
    juguete = Juguete(1)
    juguete.error = psycopg.errors.QueryCanceled("statement timeout")
    operacion, cursor = ya_ensayada(juguete)
    operacion.trozo(cursor)
    assert list(estado().apartadas.values()) == [1]


def test_dos_ensayos_malos_la_descartan_y_deshacen(dia: list[str]) -> None:
    juguete = Juguete(1000)
    antes = juguete.pendientes()
    # Falla la primera quinta parte: el ensayo escribe en las demás y se deshacen.
    juguete.malas = set(antes[:200])
    operacion = protegida(juguete)
    with patch.object(reparacion_protegida, "notify") as notify:
        primera = noche(operacion)
        assert primera.pausa
        assert (estado().ensayos_fallidos, estado().hechas, estado().apartadas) == (1, 0, {})
        assert juguete.pendientes() == antes
        notify.assert_not_called()

        dia[0] = "2027-01-02"
        assert noche(operacion, primera.cursor).terminado
    assert estado().descartada
    assert juguete.pendientes() == antes
    notify.assert_called_once()
    with connect() as c:
        corridas = c.execute(
            "SELECT DISTINCT corrida FROM diario_reparaciones ORDER BY corrida"
        ).fetchall()
    assert [f[0] for f in corridas] == ["juguete:v1", "juguete:v1:2"]


def test_rehacer_empieza_de_cero(dia: list[str]) -> None:
    juguete = Juguete(5)
    assert noches(protegida(juguete), dia).terminado
    assert estado().hechas == 5

    Juguete(2)
    dia[0] = "2027-03-01"
    protegida(juguete).trozo("")
    assert (estado().contadas, estado().hechas, estado().ensayada) == (2, 0, False)


def test_un_ensayo_malo_al_rehacer_no_deshace_la_pasada_anterior(dia: list[str]) -> None:
    juguete = Juguete(5)
    noches(protegida(juguete), dia)
    otras = Juguete(20)
    otras.malas = set(otras.pendientes())
    dia[0] = "2027-03-01"
    with patch.object(reparacion_protegida, "notify"):
        noche(protegida(otras))
    assert estado().ensayos_fallidos == 1
    with connect() as c:
        hechas = c.execute(
            "SELECT count(*) FROM empresas WHERE nombre_canonico = 'hecha'"
        ).fetchone()
    assert hechas[0] == 5


def test_deshacer_a_mano_devuelve_todas_las_pasadas(dia: list[str]) -> None:
    juguete = Juguete(5)
    operacion = protegida(juguete)
    noches(operacion, dia)
    Juguete(2)
    noches(operacion, dia)
    assert juguete.pendientes() == []
    assert operacion.deshacer().revertidas == 7
    assert len(juguete.pendientes()) == 7


def test_correr_guarda_el_cursor_en_la_pausa_y_sigue_con_los_demas(dia: list[str]) -> None:
    juguete = Juguete(5)
    otro = MagicMock(return_value=Avance("", True))
    registro = tuple(
        Reproceso(nombre=nombre, version=1, hecha_al_estrenar=0, trozo=trozo, regla=(), huella="")
        for nombre, trozo in (("juguete", protegida(juguete).trozo), ("otro", otro))
    )
    for dia[0] in ("2027-01-01", "2027-01-02"):
        assert correr(presupuesto_s=60, ceder=lambda: False, registro=registro)
    otro.assert_called_once()
    assert juguete.pendientes() == []
