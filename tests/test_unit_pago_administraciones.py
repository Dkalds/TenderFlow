"""Periodo medio de pago de Hacienda: leer el Excel y dar con la administración de un órgano.

Los dos libros son los publicados en septiembre y octubre de 2026, recortados a unas filas.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from db.repositories.pago_administraciones import EntidadPago, OrganoPublicado
from scraper import pago_administraciones as cargador
from services.pago_administraciones import elegir, nombres_que_busca

_FIXTURES = Path(__file__).parent / "fixtures" / "hacienda"
_ESTADO = ("ADMINISTRACIÓN GENERAL DEL ESTADO", "Sector Público")
_LOCAL = ("ENTIDADES LOCALES", "Sector Público")
_AUTONOMICO = ("COMUNIDADES Y CIUDADES AUTÓNOMAS", "Sector Público")
_APARTE = ("OTRAS ENTIDADES DEL SECTOR PÚBLICO", "Sector Público")


def _libro(mes: str) -> list[EntidadPago]:
    return cargador.leer_libro((_FIXTURES / f"pmp-{mes}.xlsx").read_bytes(), mes)


@pytest.fixture(scope="module")
def septiembre() -> list[EntidadPago]:
    return _libro("2026-09")


def _elegida(filas: list[EntidadPago], nombre: str, *cadena: str) -> tuple[str, float | None]:
    """Como en producción: primero se piden los nombres y de ellos se elige."""
    organo = OrganoPublicado(nombre, cadena)
    buscados = set(nombres_que_busca(organo))
    elegida = elegir(organo, [f for f in filas if buscados & set(f.nombres)])
    return (elegida.nombre, elegida.dias) if elegida else ("", None)


@pytest.mark.parametrize("mes", ["2026-09", "2026-10"])
def test_lee_los_cuatro_niveles_aunque_cambien_las_columnas(mes: str) -> None:
    """En octubre de 2026 las columnas del tipo y del nombre van cambiadas, y hay comas."""
    dias = {(f.nombre, f.alcance): f.dias for f in _libro(mes)}
    esperado = {
        "2026-09": (17.42, 6.21, 27.98, 39.75, 23.75, 24.29),
        "2026-10": (20.51, 6.81, 28.08, 46.34, 30.61, 32.53),
    }[mes]
    assert (
        dias["Administración General del Estado", "conjunto"],
        dias["Agencia Estatal de la Administración Tributaria", "entidad"],
        dias["Comunidad Autónoma de Cataluña", "propia"],
        dias["Institut Català de la Salut (ICS)", "entidad"],
        dias["Ayuntamiento de Getafe", "conjunto"],
        dias["Ayuntamiento de Getafe", "propia"],
    ) == esperado


def test_un_libro_con_otra_forma_falla_y_no_guarda_nada() -> None:
    import io

    import openpyxl

    libro = openpyxl.load_workbook(_FIXTURES / "pmp-2026-09.xlsx")
    for fila in libro["Tabla 5.2"].iter_rows(max_row=5):
        for celda in fila:
            celda.value = None
    salida = io.BytesIO()
    libro.save(salida)
    with pytest.raises(ValueError, match=r"Tabla 5\.2"):
        cargador.leer_libro(salida.getvalue(), "2026-09")


def test_ningun_mes_publicado_es_un_fallo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cargador, "descargar", lambda _mes: None)
    with pytest.raises(RuntimeError, match="2026-12"):
        cargador.cargar(["2026-12"])


@pytest.mark.parametrize(
    ("organo", "cadena", "esperada"),
    [
        pytest.param(
            "Junta de Gobierno del Ayuntamiento de Getafe",
            ("Getafe", "Ayuntamientos", "Madrid", "Comunidad de Madrid", *_LOCAL),
            "Ayuntamiento de Getafe",
            id="la junta de gobierno es su ayuntamiento",
        ),
        pytest.param(
            "Agencia Local de Empleo y Formación (ALEF)",
            ("Getafe", "Ayuntamientos", "Madrid", "Comunidad de Madrid", *_LOCAL),
            "O. Aut. Agencia Local de Empleo y Formación (ALEF)",
            id="un organismo del ayuntamiento tiene la suya",
        ),
        pytest.param(
            "Agencia Municipal de Recaudación",
            ("Getafe", "Ayuntamientos", "Madrid", "Comunidad de Madrid", *_LOCAL),
            "",
            id="el que no está en la lista no hereda la cifra del ayuntamiento",
        ),
        pytest.param(
            "Alcaldía del Ayuntamiento de Arroyomolinos",
            ("Arroyomolinos", "Ayuntamientos", "Madrid", "Comunidad de Madrid", *_LOCAL),
            "Ayuntamiento de Arroyomolinos",
            id="hay otro Arroyomolinos en Cáceres y la jerarquía dice cuál es",
        ),
        pytest.param(
            "Ayuntamiento de Arroyomolinos", (), "", id="sin jerarquía, dos homónimos son ninguno"
        ),
        pytest.param(
            "Subdirección General de Tecnologías",
            ("Ministerio de Hacienda", *_ESTADO),
            "Administración General del Estado",
            id="un ministerio es la Administración General del Estado",
        ),
        pytest.param(
            "Dirección del Servicio de Gestión Económica",
            ("Agencia Estatal de Administración Tributaria", "Ministerio de Hacienda", *_ESTADO),
            "Agencia Estatal de la Administración Tributaria",
            id="la Agencia Tributaria tiene la suya",
        ),
        pytest.param(
            "Mutua Inventada, Mutua de Accidentes",
            ("Ministerio de Trabajo", *_APARTE),
            "",
            id="quien no está en la lista de Hacienda no enseña nada",
        ),
        pytest.param(
            "Dirección Gerencia del Servicio Andaluz de Salud",
            (
                "Servicio Andaluz de Salud",
                "Consejería de Sanidad",
                "Junta de Andalucía",
                *_AUTONOMICO,
            ),
            "Servicio Andaluz de Salud (SAS)",
            id="las siglas que añade Hacienda no impiden reconocerlo",
        ),
        *(
            pytest.param(nombre, (), "", id=f"lo que va entre paréntesis es otro: {nombre}")
            for nombre in (
                "Junta de Andalucía (Servicio Andaluz de Salud)",
                "Generalitat de Catalunya (Institut Català de la Salut)",
                "Ayuntamiento de Getafe (Empresa Municipal de la Vivienda)",
                "Ayuntamiento de Getafe (ALEF)",
            )
        ),
        *(
            pytest.param(nombre, cadena, "", id=f"el cargo es de una sociedad: {nombre}")
            for nombre, cadena in (
                (
                    "Director Gerente de LYMA Getafe",
                    ("Getafe", "Ayuntamientos", "Madrid", "Comunidad de Madrid", *_LOCAL),
                ),
                (
                    "Presidencia del Consejo de Administración de Renfe",
                    ("Ministerio de Transportes", *_ESTADO),
                ),
            )
        ),
    ],
)
def test_elige_la_administracion_o_nada(
    septiembre: list[EntidadPago], organo: str, cadena: tuple[str, ...], esperada: str
) -> None:
    assert _elegida(septiembre, organo, *cadena)[0] == esperada


def test_sin_jerarquia_un_organismo_local_que_se_llama_igual_lo_deja_en_nada() -> None:
    estatal = EntidadPago(
        clave="estado|instituto juventud",
        padre="estado",
        alcance="entidad",
        comunidad="",
        nombres=("instituto juventud",),
        nombre="Instituto de la Juventud",
        periodo="2026-09",
        dias=5.0,
    )
    local = replace(estatal, clave="local|madrid|madrid|ayuntamiento getafe|x", padre="local|x")
    assert _elegida([estatal], "Instituto de la Juventud") == ("Instituto de la Juventud", 5.0)
    assert _elegida([estatal, local], "Instituto de la Juventud") == ("", None)


def test_dos_municipios_iguales_de_la_misma_comunidad_se_guardan_los_dos() -> None:
    """Descartar los dos dejaba como único a un tercero de otra comunidad."""
    import io

    import openpyxl

    libro = openpyxl.load_workbook(_FIXTURES / "pmp-2026-09.xlsx")
    hoja = libro["Tabla 5.2"]
    hoja.append((None, "Andalucía", "Jaén", "Ayuntamiento", "Ejido (El)", *[None] * 2, 1, 1, 70.0))
    salida = io.BytesIO()
    libro.save(salida)
    filas = cargador.leer_libro(salida.getvalue(), "2026-09")
    assert sorted(
        f.dias or 0
        for f in filas
        if f.alcance == "conjunto" and "ayuntamiento el ejido" in f.nombres
    ) == [11.43, 70.0]
    assert _elegida(filas, "Ayuntamiento de El Ejido") == ("", None)
