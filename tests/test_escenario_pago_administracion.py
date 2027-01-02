"""Escenario de cuánto tarda en pagar la administración que licita (CU-60).

Las cifras entran por su camino real, el cargador sobre dos libros de Hacienda recortados, y
lo que ve el usuario sale por la API.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from db.database import connect
from db.repositories.organo_adscripcion import FilaAdscripcion
from db.repositories.organo_adscripcion import guardar as guardar_adscripcion
from scraper import pago_administraciones as cargador
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir

pytestmark = pytest.mark.usefixtures("kdf_barato")

_FIXTURES = Path(__file__).parent / "fixtures" / "hacienda"
_JUNTA = "Junta de Gobierno del Ayuntamiento de Getafe"
_ALEF = "Agencia Local de Empleo y Formación (ALEF)"
_DE_GETAFE = ("Getafe", "Ayuntamientos", "Madrid", "Comunidad de Madrid", "ENTIDADES LOCALES")


def _mes(hace: int) -> str:
    """El mes de hace ``hace``: un dato de más de un año ya no se enseña."""
    hoy = datetime.now(UTC)
    total = hoy.year * 12 + hoy.month - 1 - hace
    return f"{total // 12}-{total % 12 + 1:02d}"


def _expediente(id_externo: str, organo: str, ref: str, *cadena: str) -> None:
    sembrar_licitacion(
        id_externo, f"Expediente {id_externo}", organo_contratacion=organo, organo_ref_fuente=ref
    )
    if cadena:
        guardar_adscripcion(
            [FilaAdscripcion(ref, organo, cadena, (), None, None, "2026-01-01T00:00:00Z")]
        )


def _pago(sesion: Sesion, id_externo: str) -> Any:
    return exigir(sesion.get(f"/licitaciones/{id_externo}"))["pago"]


def test_cu60_a_cuantos_dias_paga_la_administracion(client, api_db, monkeypatch):
    """CU-60 — la cifra de Hacienda, en la ficha del expediente y en la del órgano."""
    hace_tres, hace_cuatro = _mes(3), _mes(4)
    libros = {hace_tres: "pmp-2026-10.xlsx", hace_cuatro: "pmp-2026-09.xlsx"}
    monkeypatch.setattr(
        cargador,
        "descargar",
        lambda mes: (_FIXTURES / libros[mes]).read_bytes() if mes in libros else None,
    )
    meses = [_mes(1), hace_tres, hace_cuatro]
    assert cargador.cargar(meses) > 0
    assert cargador.cargar(meses) == 0  # releer lo mismo no escribe nada

    _expediente("EXP-JUNTA", _JUNTA, "3000001", *_DE_GETAFE)
    _expediente("EXP-ALEF", _ALEF, "3000002", *_DE_GETAFE)
    _expediente(
        "EXP-CACERES",
        "Alcaldía del Ayuntamiento de Arroyomolinos",
        "3000003",
        *("Arroyomolinos", "Ayuntamientos", "Cáceres", "Extremadura", "ENTIDADES LOCALES"),
    )
    _expediente("EXP-SUELTO", "Consorcio de la Zona Franca", "3000004")
    sesion = abrir_sesion("cobros@example.com", client)

    # La junta de gobierno cobra por su ayuntamiento, con la cifra del mes más reciente.
    de_getafe = {
        "administracion": "Ayuntamiento de Getafe",
        "dias": 32.53,
        "periodo": hace_tres,
        "fuente_url": f"https://www.hacienda.gob.es/cdi/pmp/publicacion-pmp-{hace_tres}.xlsx",
    }
    assert _pago(sesion, "EXP-JUNTA") == de_getafe
    # Su agencia de empleo es otra entidad, con otra cifra.
    assert _pago(sesion, "EXP-ALEF")["dias"] == 16.13
    # Este municipio solo sale en los meses de trimestre: se queda con el último que trajo.
    caceres = _pago(sesion, "EXP-CACERES")
    assert (caceres["dias"], caceres["periodo"]) == (43.49, hace_cuatro)
    # Quien no está en la lista no enseña un cero ni la cifra de otro.
    assert _pago(sesion, "EXP-SUELTO") is None

    ficha = exigir(sesion.get("/organos/ficha", params={"organo": _JUNTA}))
    assert ficha["pagos"] == [de_getafe]
    ficha = exigir(sesion.get("/organos/ficha", params={"organo": "Consorcio de la Zona Franca"}))
    assert ficha["pagos"] == []


@pytest.mark.parametrize("sin_cifra", ["Madrid", "Extremadura", None])
def test_dos_ayuntamientos_con_el_mismo_nombre_no_ensenan_la_cifra_de_uno(
    client, api_db, sin_cifra
):
    """Hay un Arroyomolinos en Madrid y otro en Cáceres, y el órgano se llama igual en los dos."""
    alcaldia = "Alcaldía del Ayuntamiento de Arroyomolinos"
    cargador.repo.guardar(
        cargador.leer_libro((_FIXTURES / "pmp-2026-09.xlsx").read_bytes(), _mes(4))
    )
    for n, (provincia, ccaa) in enumerate((("Madrid", "Madrid"), ("Cáceres", "Extremadura"))):
        cadena = ("Arroyomolinos", "Ayuntamientos", provincia, ccaa, "ENTIDADES LOCALES")
        _expediente(f"EXP-{provincia}", alcaldia, f"300001{n}", *cadena)
    if sin_cifra:
        with connect() as c:
            c.execute(
                "UPDATE pago_administraciones SET dias = NULL WHERE nombre LIKE %s "
                "AND comunidad = %s",
                ("%Arroyomolinos", sin_cifra.lower()),
            )
    sesion = abrir_sesion("homonimos@example.com", client)
    ficha = exigir(sesion.get("/organos/ficha", params={"organo": alcaldia}))
    assert ficha["pagos"] == []


def test_la_jerarquia_de_otro_organismo_con_el_mismo_identificador_no_vale(client, api_db):
    """Dos plataformas repiten identificadores cortos: no se le pone la de quien no es."""
    cargador.repo.guardar(
        cargador.leer_libro((_FIXTURES / "pmp-2026-10.xlsx").read_bytes(), _mes(3))
    )
    _expediente("EXP-MIO", _JUNTA, "207", *_DE_GETAFE)
    sembrar_licitacion(
        "EXP-OTRO", "Otro", organo_contratacion="Centro del Mar", organo_ref_fuente="207"
    )
    sesion = abrir_sesion("repetido@example.com", client)
    assert _pago(sesion, "EXP-MIO")["dias"] == 32.53
    assert _pago(sesion, "EXP-OTRO") is None


def test_un_dato_de_hace_mas_de_un_ano_no_se_ensena(client, api_db):
    cargador.repo.guardar(
        cargador.leer_libro((_FIXTURES / "pmp-2026-10.xlsx").read_bytes(), _mes(13))
    )
    _expediente("EXP-VIEJO", _JUNTA, "3000001", *_DE_GETAFE)
    with connect() as c:
        assert c.execute("SELECT count(*) FROM pago_administraciones").fetchone()[0] > 0
    assert _pago(abrir_sesion("viejo@example.com", client), "EXP-VIEJO") is None
